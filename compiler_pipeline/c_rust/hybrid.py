"""Per-function memory mode (``--memory hybrid``) for ``umig c-rust``.

The program runs on flat memory (``c_mem::Mem``). A function that only computes with numbers is written as
plain Rust in ``pub mod typed`` instead, and its flat counterpart is nothing but a call to it. A function is
reported as typed only if the program really runs the typed version.
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from pycparser import c_ast as c

from .program import Program, walk
from .types import _TYPE, Structs, kind, reject

_NUMBERS = {"i8", "u8", "i16", "u16", "i32", "u32", "i64", "u64", "f32", "f64"}
_CTYPE_PURE = frozenset({
    "isdigit", "isalpha", "isalnum", "isspace", "isxdigit",
    "isupper", "islower", "isprint", "ispunct", "iscntrl", "isgraph",
    "tolower", "toupper",
})


class _Names:
    """What one C file declares. Files are kept apart: each may give the same name another meaning."""

    def __init__(self, unit: c.FileAST):
        from .project import _register_enum, _register_struct

        self.typedefs: dict[str, str] = {}
        self.structs = Structs()
        self.enums: dict[str, dict[str, int]] = {}
        self.enum_names: set[str] = set()
        self.consts: dict[str, int] = {}
        self.variables: set[str] = set()
        self.functions: dict[str, c.FuncDef] = {}
        self.other: set[str] = set()    # names that typed Rust knows with another meaning
        unused: list[str] = []
        for entry in unit.ext:
            if isinstance(entry, c.FuncDef):
                self.functions[entry.decl.name] = entry
                continue
            if isinstance(entry, c.Decl) and entry.name:
                if not isinstance(entry.type, c.FuncDecl):
                    self.variables.add(entry.name)
                continue
            if not isinstance(entry, (c.Typedef, c.Decl)):
                continue
            of = entry.type.type if isinstance(entry.type, c.TypeDecl) else entry.type
            try:
                if isinstance(of, c.Enum) and of.values is not None:
                    _register_enum(of, of.name or entry.name, self.enums, self.enum_names, self.consts, unused)
                elif isinstance(of, c.Struct) and of.decls is not None:
                    _register_struct(of, of.name or entry.name, self.structs, self.typedefs, self.enums, self.enum_names, self.consts, unused)
                if entry.name and not isinstance(of, (c.Struct, c.Union)):
                    self.typedefs[entry.name] = self.kind(entry.type)
            except ValueError:
                self.typedefs.pop(entry.name, None)    # a function that needs this name is refused below and stays flat
            if entry.name in _TYPE and self.typedefs.get(entry.name) != _TYPE[entry.name]:
                self.other.add(entry.name)

    def kind(self, node) -> str:
        if any(isinstance(n, c.Enum) for n in walk(node)):
            reject(node, "uses an enum type, whose sign the compiler chooses")
        if any(isinstance(n, c.IdentifierType) and " ".join(n.names) in self.other for n in walk(node)):
            reject(node, "uses a type that this file defines in its own way")
        return kind(node, typedefs=self.typedefs, structs=self.structs, enums=self.enum_names)

    def signature(self, node: c.FuncDef) -> tuple[str, list[str]]:
        decl = node.decl.type
        given = decl.args.params if decl.args else []
        if any(isinstance(p, c.EllipsisParam) for p in given):
            reject(node, "takes a variable number of arguments")
        ret, params = self.kind(decl.type), [t for t in (self.kind(p.type) for p in given) if t != "()"]
        if ret not in _NUMBERS | {"()"} or not set(params) <= _NUMBERS:
            reject(node, "takes or returns something other than numbers")
        return ret, params

    def check(self, node: c.FuncDef, typed: set[str], functions: set[str]) -> None:
        """Refuse what the typed version could not share with the flat program: memory, output and text."""
        called = {id(n.name) for n in walk(node.body) if isinstance(n, c.FuncCall)}
        for n in walk(node.body):
            if isinstance(n, c.FuncCall) and not (
                isinstance(n.name, c.ID) and (n.name.name in typed or n.name.name in _CTYPE_PURE)
            ):
                reject(n, f"calls {n.name.name if isinstance(n.name, c.ID) else 'a function pointer'}, which is not typed")
            if isinstance(n, c.ID) and id(n) not in called and n.name in self.variables | functions:
                reject(n, f"uses {n.name}, which lives in flat memory")
            if isinstance(n, c.Constant) and n.type == "string":
                reject(n, "uses text, which lives in flat memory")
            if isinstance(n, (c.Typedef, c.Struct, c.Union, c.Enum, c.StructRef)):
                reject(n, "uses a struct, or declares a type of its own")
            if isinstance(n, c.Decl):
                if n.storage:
                    reject(n, f"declares {n.name} as {n.storage[0]}")
            if isinstance(n, (c.Decl, c.Typename)) and self.kind(n.type).rstrip("*") not in _NUMBERS | {"()"}:
                reject(n, "uses something other than numbers and arrays of numbers")


def _typed_functions(unit: c.FileAST, wanted: set[str], functions: set[str]) -> tuple[list[str], dict[str, tuple[str, list[str]]], dict[str, str]]:
    """Rust of the functions of one file that can be typed, their signatures, and why the others cannot."""
    names = _Names(unit)
    defs = {n: f for n, f in names.functions.items() if n in wanted}
    signatures: dict[str, tuple[str, list[str]]] = {}
    refused: dict[str, str] = {}

    def lower(subset: dict[str, c.FuncDef]) -> list[str]:
        program = Program(names.structs, names.typedefs, names.enums, names.enum_names, names.consts)
        program.definitions, program.signatures, program.table_functions = dict(subset), {n: signatures[n] for n in subset}, set()
        program.analyze()
        for name in sorted(subset):
            program.function(name)
        program.finish()
        if any(program.needs[program.label(key)] for key in program.order):
            raise ValueError("needs the state of the typed runtime")
        return [program.fill(program.done[key].text) for key in program.order]

    def callees(name: str, seen: set[str]) -> set[str]:
        if name not in seen and name in defs:
            seen.add(name)
            for n in walk(defs[name].body):
                if isinstance(n, c.FuncCall) and isinstance(n.name, c.ID):
                    callees(n.name.name, seen)
        return seen

    changed = True
    while changed:
        changed = False
        for name in sorted(defs):
            try:
                signatures[name] = names.signature(defs[name])
                names.check(defs[name], set(defs), functions)
            except ValueError as exc:
                refused[name] = str(exc)
                del defs[name]
                changed = True
        for name in [] if changed else sorted(defs):
            try:
                lower({n: defs[n] for n in callees(name, set())})
            except ValueError as exc:
                refused[name] = str(exc)
                del defs[name]
                changed = True
                break
    return lower(defs) if defs else [], {n: signatures[n] for n in defs}, refused


def _typed_module(units: list[c.FileAST], wanted: set[str]) -> tuple[str, dict[str, tuple[str, list[str]]], dict[str, str]]:
    from .project import _simplify_rust_code

    count = Counter(e.decl.name for unit in units for e in unit.ext if isinstance(e, c.FuncDef))
    refused = {n: "several files define a function of this name" for n in wanted if count[n] > 1}
    parts: list[str] = []
    signatures: dict[str, tuple[str, list[str]]] = {}
    for unit in units:
        text, found, why = _typed_functions(unit, wanted - set(refused) - {"main"}, set(count))
        # A static function is private in Rust, but its flat counterpart is outside the module.
        parts += [re.sub(r"\Afn ", "pub fn ", _simplify_rust_code(t)) for t in text]
        signatures.update(found)
        refused.update(why)
    if not signatures:
        return "", {}, refused
    body = "\n".join(f"    {line}" if line else "" for line in "\n\n".join(parts).splitlines())
    return ("/// The functions that only compute with numbers. The flat functions of the same name call them.\n"
            "pub mod typed {\n    use super::c_rt;\n\n"
            f"{body}\n}}"), signatures, refused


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
    from . import HOST_LONG
    from .analysis_bridge import analyze_c_sources
    from .flat import _parse, translate_flat

    roots = sorted({p.parent for p in files})
    size = HOST_LONG if long_bytes is None else long_bytes
    units = [(p, _parse(p, read, roots, cc_flags.get(p.resolve(), ()), size, frontend=frontend)) for p in files]
    analysis = analyze_c_sources(files, frontend=frontend, units=units)
    advice = {name: info["memory_recommendation"] for name, info in analysis["functions"].items()}
    why_not_whole = ""
    if set(advice.values()) == {"typed"} and translate_typed_fn is not None and long_bytes is None:
        try:
            result, report = translate_typed_fn()
        except ValueError as exc:
            why_not_whole = str(exc)
        else:
            report.update(memory="hybrid", static_analysis=analysis,
                          hybrid_partition={"mode": "typed-only", "typed": sorted(advice), "flat": [], "demoted": {}})
            return result, report

    module, typed, refused = _typed_module([unit for _, unit in units], {n for n, a in advice.items() if a == "typed"})
    result, report = translate_flat(files, drivers, read, hashes, cc_flags, c_abi=c_abi, long_bytes=long_bytes, frontend=frontend, typed=typed)
    if module:
        entry = "src/main.rs" if "src/main.rs" in result else "src/lib.rs"
        result[entry] = result[entry].rstrip() + "\n\n" + module + "\n"
    report.update(memory="hybrid", static_analysis=analysis,
                  hybrid_partition={"mode": "mixed" if typed else "flat-only", "typed": sorted(typed),
                                    "flat": sorted(set(advice) - set(typed)), "demoted": dict(sorted(refused.items()))})
    if why_not_whole:
        report["hybrid_partition"]["whole_program_refused"] = why_not_whole
    return result, report


__all__ = ["translate_hybrid"]
