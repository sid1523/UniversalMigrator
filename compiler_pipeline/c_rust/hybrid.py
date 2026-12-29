"""Per-function hybrid memory mode (``--memory hybrid``) for ``umig c-rust``.

Partitions functions using :func:`compiler_pipeline.c_rust.analysis_bridge.analyze_c_sources`:
clean functions emit idiomatic safe Rust slices/scalars in ``pub mod typed`` (with safe
``c_mem::Mem`` bridge wrappers), while union/pointer-cast/pool-allocator functions run on
``c_mem::Mem`` inside the same ``#![forbid(unsafe_code)]`` crate.
"""
from __future__ import annotations

from pathlib import Path
from pycparser import c_ast as c

from .program import Program, walk
from .types import _TYPE, Structs, kind, reject


_SCALAR_TY_TO_READ = {
    "i8": "m.ri8",
    "u8": "m.ru8",
    "i16": "m.ri16",
    "u16": "m.ru16",
    "i32": "m.ri32",
    "u32": "m.ru32",
    "i64": "m.ri64",
    "u64": "m.ru64",
    "f32": "m.rf32",
    "f64": "m.rf64",
    "usize": "m.ru64",
    "isize": "m.ri64",
}


def _collect_typed_subset(
    units: list[tuple[Path, c.FileAST]],
    candidate_names: set[str],
    all_func_names: set[str],
) -> tuple[dict[str, c.FuncDef], dict[str, str], dict[str, str], Structs, dict[str, dict[str, int]], set[str], dict[str, int]]:
    """Extract clean standalone typed function definitions and their referenced typedefs/enums."""
    from .project import _register_enum, _register_struct

    typedefs: dict[str, str] = {}
    structs = Structs()
    enums: dict[str, dict[str, int]] = {}
    enum_names: set[str] = set()
    consts: dict[str, int] = {}
    scratch_parts: list[str] = []
    global_names: set[str] = set()
    defs: dict[str, c.FuncDef] = {}
    demoted: dict[str, str] = {}

    for _path, unit in units:
        for entry in unit.ext:
            if isinstance(entry, c.Typedef):
                if getattr(entry.coord, "line", 0) == 1:
                    continue
                inner = entry.type
                try:
                    if isinstance(inner, c.TypeDecl) and isinstance(inner.type, c.Struct):
                        sname = inner.type.name or entry.name
                        _register_struct(inner.type, sname, structs, typedefs, enums, enum_names, consts, scratch_parts)
                        typedefs[entry.name] = f"struct:{sname}"
                    elif isinstance(inner, c.TypeDecl) and isinstance(inner.type, c.Enum):
                        _register_enum(inner.type, inner.type.name or entry.name, enums, enum_names, consts, scratch_parts)
                        typedefs[entry.name] = "i32"
                    elif isinstance(inner, c.TypeDecl) and isinstance(inner.type, c.Union):
                        typedefs[entry.name] = f"union:{inner.type.name or entry.name}"
                    else:
                        typedefs[entry.name] = kind(inner, typedefs=typedefs, structs=structs, enums=enum_names)
                except ValueError:
                    continue
            elif isinstance(entry, c.Decl) and entry.name is None:
                try:
                    if isinstance(entry.type, c.Struct) and entry.type.name:
                        _register_struct(entry.type, entry.type.name, structs, typedefs, enums, enum_names, consts, scratch_parts)
                    elif isinstance(entry.type, c.Enum) and entry.type.name:
                        _register_enum(entry.type, entry.type.name, enums, enum_names, consts, scratch_parts)
                except ValueError:
                    continue
            elif isinstance(entry, c.FuncDef):
                if entry.decl.name in candidate_names:
                    defs[entry.decl.name] = entry
            elif isinstance(entry, c.Decl) and entry.name and not isinstance(entry.type, c.FuncDecl):
                global_names.add(entry.name)

    # Iteratively demote any candidate referencing globals or flat-only functions.
    changed = True
    while changed:
        changed = False
        for name in sorted(list(defs)):
            defn = defs[name]
            locals_and_params = {
                p.name for p in (defn.decl.type.args.params if defn.decl.type.args else []) if getattr(p, "name", None)
            } | {
                n.name for n in walk(defn.body) if isinstance(n, c.Decl) and n.name
            }
            reason = ""
            for node in walk(defn.body):
                if isinstance(node, c.FuncCall) and isinstance(node.name, c.ID):
                    callee = node.name.name
                    if callee in all_func_names and callee not in defs:
                        reason = f"calls flat-partitioned function {callee}"
                        break
                if isinstance(node, c.ID) and node.name in global_names and node.name not in locals_and_params:
                    reason = f"references file-scope global {node.name}"
                    break
            if reason:
                demoted[name] = reason
                del defs[name]
                changed = True

    return defs, demoted, typedefs, structs, enums, enum_names, consts


def _build_bridge_wrapper(name: str, ret: str, params: list[str], writes: set[str], has_state: bool) -> str | None:
    """Emit a safe bridge wrapper connecting ``c_mem::Mem`` to a clean ``typed`` function."""
    if has_state or ret not in (*_SCALAR_TY_TO_READ, "()"):
        return None
    if not params:
        return f"pub fn bridge_{name}(_m: &mut super::c_mem::Mem) -> {ret} {{ {name}() }}"

    # Allow pure scalar functions and single const/mut byte-slice functions (ptr, len).
    if all(p in _SCALAR_TY_TO_READ for p in params):
        sig_args = ", ".join(f"a{i}: {p}" for i, p in enumerate(params))
        call_args = ", ".join(f"a{i}" for i in range(len(params)))
        return f"pub fn bridge_{name}(_m: &mut super::c_mem::Mem, {sig_args}) -> {ret} {{ {name}({call_args}) }}"

    # Common C pattern: (const uint8_t *p, int/size_t n) -> scalar
    if (
        len(params) == 2
        and params[0] in ("const u8*", "u8*")
        and params[1] in ("i32", "u32", "i64", "u64", "usize")
        and 0 not in writes
    ):
        len_expr = "n as u64" if params[1] != "u64" else "n"
        return (
            f"pub fn bridge_{name}(m: &mut super::c_mem::Mem, p: u64, n: {params[1]}) -> {ret} {{\n"
            f"    {name}(m.bytes(p, {len_expr}), n)\n"
            f"}}"
        )
    return None


def _emit_typed_module(
    units: list[tuple[Path, c.FileAST]],
    typed_candidates: list[str],
    all_func_names: set[str],
) -> tuple[str, list[str], dict[str, str], list[str]]:
    """Lower the clean typed subset into a ``pub mod typed { ... }`` Rust module."""
    from .project import _RUNTIME, _simplify_rust_code, _tree_shake_c_rt

    defs, demoted, typedefs, structs, enums, enum_names, consts = _collect_typed_subset(
        units, set(typed_candidates), all_func_names
    )
    if not defs:
        return "", [], demoted, []

    verified: list[str] = []
    bridge_names: list[str] = []
    mod_parts: list[str] = []

    # Try lowering the clean subset together; if one function fails typed lowering, demote it and retry.
    while defs:
        program = Program(structs, typedefs, enums, enum_names, consts)
        signatures: dict[str, tuple[str, list[str]]] = {}
        failed_one: tuple[str, str] | None = None
        for name in sorted(defs):
            defn = defs[name]
            try:
                fdecl = defn.decl.type
                ret_ty = kind(fdecl.type, typedefs=typedefs, structs=structs, enums=enum_names)
                param_tys: list[str] = []
                if fdecl.args:
                    for p in fdecl.args.params:
                        if isinstance(p, c.EllipsisParam):
                            reject(p, "variadic function requires flat memory")
                        pt = kind(p.type, typedefs=typedefs, structs=structs, enums=enum_names)
                        if pt != "()":
                            param_tys.append(pt)
                if ret_ty.endswith("*") or any(t.endswith("**") or t.startswith(("struct:", "union:", "fn#", "h:")) for t in [ret_ty, *param_tys]):
                    reject(defn, f"signature of {name} is not a scalar/slice typed hybrid target")
                signatures[name] = (ret_ty, param_tys)
            except ValueError as exc:
                failed_one = (name, str(exc))
                break
        if failed_one is not None:
            demoted[failed_one[0]] = failed_one[1]
            del defs[failed_one[0]]
            continue

        program.definitions = dict(defs)
        program.signatures = signatures
        program.table_functions = set()
        try:
            program.analyze()
            for name in sorted(defs):
                program.function(name)
            program.finish()
        except ValueError as exc:
            # Find the single failing function cleanly so we never discard valid typed siblings.
            prog_single_failed = False
            for name in sorted(list(defs)):
                try:
                    p_one = Program(structs, typedefs, enums, enum_names, consts)
                    p_one.definitions = {name: defs[name]}
                    p_one.signatures = {name: signatures[name]}
                    p_one.table_functions = set()
                    p_one.analyze()
                    p_one.function(name)
                    p_one.finish()
                except ValueError as single_exc:
                    demoted[name] = str(single_exc)
                    del defs[name]
                    prog_single_failed = True
            if not prog_single_failed:
                for name in sorted(list(defs)):
                    demoted[name] = str(exc)
                defs.clear()
            continue

        mod_parts = []
        for key in program.order:
            mod_parts.append(_simplify_rust_code(program.fill(program.done[key].text)))
        if any("c_rt::" in part for part in mod_parts):
            rt_shaken = _tree_shake_c_rt(_RUNTIME.read_text(encoding="utf-8").rstrip(), mod_parts)
            if rt_shaken:
                mod_parts.append(rt_shaken)

        for name in sorted(defs):
            verified.append(name)
            ret_ty, param_tys = signatures[name]
            has_state = any(program.needs[program.label(k)] for k in program.order if k[0] == name)
            writes = set(program.writes.get(name, ()))
            # Rewrite public signature names to avoid colliding with outer crate items.
            wrapper = _build_bridge_wrapper(name, ret_ty, param_tys, writes, has_state)
            if wrapper:
                mod_parts.append(wrapper)
                bridge_names.append(f"typed::bridge_{name}")
        break

    if not mod_parts or not verified:
        return "", [], demoted, []

    indented = "\n\n".join(mod_parts)
    body = "\n".join(f"    {line}" if line else "" for line in indented.splitlines())
    code = (
        "/// Clean scalar/slice functions partitioned to safe typed Rust by `analysis_bridge`.\n"
        "pub mod typed {\n"
        "    #![allow(unused, non_snake_case, non_camel_case_types, non_upper_case_globals, arithmetic_overflow, unconditional_panic)]\n"
        f"{body}\n"
        "}"
    )
    return code, verified, demoted, bridge_names


def translate_hybrid(
    files: list[Path],
    drivers: list[Path],
    read,
    hashes: dict[Path, str],
    cc_flags: dict[Path, list[str]],
    *,
    c_abi: bool = False,
    long_bytes: int | None = None,
    frontend: str = "pycparser",
    translate_typed_fn=None,
) -> tuple[dict[str, str], dict]:
    """Translate C sources in per-function ``--memory hybrid`` mode."""
    from .analysis_bridge import analyze_c_sources
    from .flat import _parse, translate_flat

    analysis = analyze_c_sources(files, frontend=frontend)
    func_map: dict[str, dict] = analysis["functions"]
    typed_candidates = sorted(n for n, info in func_map.items() if info["memory_recommendation"] == "typed")
    flat_candidates = sorted(n for n, info in func_map.items() if info["memory_recommendation"] == "flat")
    all_func_names = set(func_map)

    if not flat_candidates and translate_typed_fn is not None and long_bytes is None:
        try:
            result, report = translate_typed_fn()
            report["memory"] = "hybrid"
            report["static_analysis"] = analysis
            report["hybrid_partition"] = {
                "mode": "typed-only",
                "typed": typed_candidates,
                "flat": [],
                "demoted": {},
                "bridge_wrappers": [],
            }
            return result, report
        except ValueError as exc:
            result, report = translate_flat(files, drivers, read, hashes, cc_flags, c_abi=c_abi, long_bytes=long_bytes, frontend=frontend)
            report["memory"] = "hybrid"
            report["static_analysis"] = analysis
            report["hybrid_partition"] = {
                "mode": "flat-fallback",
                "typed": [],
                "flat": typed_candidates,
                "demoted": {n: str(exc) for n in typed_candidates},
                "bridge_wrappers": [],
            }
            return result, report

    result, report = translate_flat(files, drivers, read, hashes, cc_flags, c_abi=c_abi, long_bytes=long_bytes, frontend=frontend)
    report["memory"] = "hybrid"
    report["static_analysis"] = analysis

    if not typed_candidates:
        report["hybrid_partition"] = {
            "mode": "flat-only",
            "typed": [],
            "flat": flat_candidates,
            "demoted": {},
            "bridge_wrappers": [],
        }
        return result, report

    roots = sorted({p.parent for p in files})
    units = [
        (p, _parse(p, read, roots, cc_flags.get(p.resolve(), ()), report["long_bytes"], frontend=frontend))
        for p in files
    ]
    typed_mod, verified_typed, demoted, bridge_names = _emit_typed_module(units, typed_candidates, all_func_names)
    final_flat = sorted(set(flat_candidates) | set(demoted))
    if typed_mod:
        entry_key = "src/main.rs" if "src/main.rs" in result else "src/lib.rs"
        result[entry_key] = result[entry_key].rstrip() + "\n\n" + typed_mod + "\n"
    report["hybrid_partition"] = {
        "mode": "mixed" if verified_typed else "flat-only",
        "typed": verified_typed,
        "flat": final_flat,
        "demoted": demoted,
        "bridge_wrappers": bridge_names,
    }
    return result, report


__all__ = ["_TYPE", "translate_hybrid"]
