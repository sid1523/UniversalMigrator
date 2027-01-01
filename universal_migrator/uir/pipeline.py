"""End-to-end UIR migration pipeline (single-file, multi-file, and repository migration)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import sys
from typing import Any

from universal_migrator.cache import TRANSLATION_CACHE, content_digest
from universal_migrator.errors import Unsupported
from universal_migrator.io import (
    is_linked,
    json_bytes,
    parse_manifest,
    read_bounded_bytes,
)
from universal_migrator.languages import has_suffix
from universal_migrator.uir.artifacts import check_path, publish, reserve
from universal_migrator.uir.check import check_target
from universal_migrator.uir.closure import prune_to_exports, validate_project_calls
from universal_migrator.uir.discovery import jdk_key
from universal_migrator.uir.disposition import (
    enforce_dispositions,
    summarize_dispositions,
)
from universal_migrator.uir.emitters import EMITTERS
from universal_migrator.uir.frontends import parse_to_uir
from universal_migrator.uir.nodes import UIRModule, UIRStmt
from universal_migrator.uir.optimizer import optimize_uir
from universal_migrator.uir.typecheck import infer_types

LANGS = tuple(EMITTERS)
MAX_SOURCE_BYTES = 8 * 1024 * 1024
MAX_TOTAL_SOURCE_BYTES = 64 * 1024 * 1024
SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__",
    ".pytest_cache", ".ruff_cache", ".mypy_cache", "build", "dist", "target", "bin", "obj",
})
EXT_BY_LANG = {
    "python": (".py",),
    "javascript": (".js", ".mjs"),
    "typescript": (".ts", ".mts"),
    "c": (".c", ".h"),
    "cpp": (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".h"),
    "java": (".java",),
    "rust": (".rs",),
    "csharp": (".cs",),
}
TARGET_EXT_BY_LANG = {
    "python": ".py",
    "javascript": ".mjs",
    "typescript": ".ts",
    "c": ".c",
    "cpp": ".cpp",
    "java": ".java",
    "rust": ".rs",
    "csharp": ".cs",
}
OUT_FILE_BY_LANG = {
    "python": "migrated.py",
    "javascript": "migrated.mjs",
    "typescript": "migrated.ts",
    "c": "migrated.c",
    "cpp": "migrated.cpp",
    "java": "Main.java",
    "rust": "migrated.rs",
    "csharp": "Program.cs",
}


def _merge_unique(dst: list, seen: dict[str, object], items: list, kind: str) -> None:
    for item in items:
        existing = seen.get(item.name)
        if existing is not None:
            if existing != item:
                raise ValueError(f"conflicting duplicate {kind} definition in merge: {item.name}")
            continue
        seen[item.name] = item
        dst.append(item)


def merge_modules(modules: list[UIRModule], name: str, source_lang: str) -> UIRModule:
    merged = UIRModule(name=name, source_lang=source_lang)
    seen_consts: dict[str, object] = {}
    seen_enums: dict[str, object] = {}
    seen_structs: dict[str, object] = {}
    seen_funcs: dict[str, object] = {}
    for m in modules:
        merged.source_files.extend(m.source_files)
        merged.resolutions.extend(m.resolutions)
        merged.dispositions.extend(m.dispositions)
        _merge_unique(merged.constants, seen_consts, m.constants, "constant")
        _merge_unique(merged.enums, seen_enums, m.enums, "enum")
        _merge_unique(merged.structs, seen_structs, m.structs, "struct")
        _merge_unique(merged.functions, seen_funcs, m.functions, "function")
        merged.main_body.extend(m.main_body)
        for known in ("generics", "failing"):   # what the frontend of Rust says about its functions
            if hasattr(m, known):
                setattr(merged, known, getattr(merged, known, {}) | getattr(m, known))
        merged.uses_cli |= m.uses_cli
        merged.uses_files |= m.uses_files
        merged.uses_math |= m.uses_math
        merged.uses_regex |= m.uses_regex
        merged.uses_json |= m.uses_json
    return merged


def _finish(mod: UIRModule, target: str, include_main: bool, optimize: bool, *, linked=False,
            allow_corrections=False, contracts=None, verify_lir=False) -> str:
    enforce_dispositions(mod.dispositions, allow_partial=False)
    if not allow_corrections:
        for record in mod.resolutions:
            if record["method"] == "identifier_correction":
                raise ValueError(f"{record['location']} unresolved {record['kind']} {record['source']!r}, "
                                 f"did you mean {record['target']!r}? Use --allow-corrections to opt in")
    from universal_migrator.uir.c_rules import (
        settle_braces,
        settle_c,
        settle_c_text,
        settle_char_buffers,
        settle_scopes,
    )
    from universal_migrator.uir.classes import settle_classes, settle_errors
    from universal_migrator.uir.closed import (
        bind_implicit_this,
        check_text,
        drop_idle_references,
        drop_read_references,
        inherited_method_types,
        map_puts,
        narrow_wrapping,
        reject_copies,
        reject_references,
        settle_containers,
        settle_fields,
        settle_indexes,
        settle_lists,
        settle_operators,
        settle_widths,
        signed_bytes,
        spell_characters,
        spell_values,
        validate_closed,
    )
    from universal_migrator.uir.copies import settle_clones
    from universal_migrator.uir.error_flags import lower_errors
    from universal_migrator.uir.frontends.rust_tuples import settle_tuples
    from universal_migrator.uir.globals import settle_globals
    from universal_migrator.uir.library import settle_keys, settle_library, settle_shown
    from universal_migrator.uir.maps import (
        check_map_loops,
        in_key_order,
        lower_map_loops,
    )
    from universal_migrator.uir.python_rules import settle_python_rules
    from universal_migrator.uir.references import settle_boxes, settle_number_pointers
    from universal_migrator.uir.rust_compare import settle_compared
    from universal_migrator.uir.rust_keys import settle_keys_of_rust
    from universal_migrator.uir.rust_library import own_names, settle_rust_library
    from universal_migrator.uir.rust_rules import (
        settle_containers_of_rust,
        settle_rust_numbers,
    )
    from universal_migrator.uir.sequences import mark_ends, settle_sequences
    from universal_migrator.uir.sharing import settle_sharing
    from universal_migrator.uir.source_checks import settle_source_checks
    from universal_migrator.uir.source_rules import (
        reject_changed_globals,
        reject_identity,
        reject_null_text,
        settle_counts,
        settle_floats,
        usual_conversions,
    )
    from universal_migrator.uir.steps import (
        settle_chosen,
        settle_steps,
        settle_text_pointers,
    )
    from universal_migrator.uir.type_names import rename_types
    from universal_migrator.uir.whole_numbers import check_whole_numbers, loose_numbers

    settle_scopes(mod)
    mark_ends(mod)
    settle_errors(mod, target)
    settle_classes(mod, target)
    bind_implicit_this(mod)
    rename_types(mod, target)
    settle_globals(mod, target)
    settle_number_pointers(mod)
    settle_braces(mod)
    settle_c(mod)
    settle_text_pointers(mod)
    settle_steps(mod)
    settle_char_buffers(mod)
    lower_map_loops(mod)
    settle_containers_of_rust(mod)
    loose = loose_numbers(mod)
    if mod.source_lang != "rust":   # settle_rust_library does it, more than once
        infer_types(mod)
    settle_tuples(mod, last=False)
    settle_rust_library(mod)
    settle_tuples(mod)
    if mod.source_lang == "rust":
        settle_keys_of_rust(mod)
    settle_rust_numbers(mod, loose)
    settle_compared(mod)
    own_names(mod, target)
    settle_c_text(mod)
    check_map_loops(mod)
    settle_counts(mod)
    settle_floats(mod)
    reject_identity(mod, target)
    reject_changed_globals(mod)
    usual_conversions(mod, target)
    reject_null_text(mod, target)
    in_key_order(mod, target)
    settle_clones(mod, target)
    settle_sequences(mod)
    settle_chosen(mod, target)
    settle_library(mod)
    settle_keys(mod)
    settle_python_rules(mod, target)
    settle_shown(mod, target)
    settle_source_checks(mod, target)
    inherited_method_types(mod)
    narrow_wrapping(mod)
    signed_bytes(mod)
    map_puts(mod)
    spell_characters(mod)
    if linked:
        validate_project_calls(mod)
    drop_read_references(mod)
    settle_boxes(mod, target)
    validate_closed(mod, target)
    reject_copies(mod, target)
    reject_references(mod, target)
    drop_read_references(mod)
    settle_sharing(mod, target)
    check_text(mod, target)
    settle_fields(mod, target)
    settle_indexes(mod, target)
    spell_values(mod, target)
    settle_operators(mod, target)   # first, since what it adds is settled too
    settle_containers(mod, target)
    check_whole_numbers(mod, target, loose)
    settle_lists(mod)
    settle_widths(mod, target)
    drop_idle_references(mod, target)
    from compiler_pipeline.ir_verify import (
        verify_lir_transformation,
        verify_uir_pipeline,
    )
    from compiler_pipeline.lir import (
        contract_for_language,
        from_uir,
        lower_lir_for_target,
        optimize_lir,
    )
    from compiler_pipeline.lir_emit import _check_target_constraints, emit_lir

    lower_errors(mod, target)
    _check_target_constraints(mod, target)
    source_lir = from_uir(mod, source_contract=contract_for_language(mod.source_lang))
    if contracts is not None:
        try:
            from universal_migrator.uir.verification import verify_uir
        except ImportError as exc:
            raise ValueError("UIR verification requires z3-solver, install universal-migrator[smt]") from exc
        mod.verification = verify_uir(mod, contracts, optimize=optimize)
        opt_lir = from_uir(mod, source_contract=contract_for_language(mod.source_lang)) if optimize else source_lir
    elif optimize:
        optimize_uir(mod)
        opt_lir = optimize_lir(from_uir(mod, source_contract=contract_for_language(mod.source_lang)))
    else:
        opt_lir = source_lir
    target_lir = lower_lir_for_target(opt_lir, contract_for_language(target))
    if verify_lir:
        rep, _ = verify_uir_pipeline(source_lir, target, post_opt_mod=mod if optimize else None, optimize=optimize)
        mod.lir_verification = rep
        if rep["status"] not in ("VERIFIED", "BOUNDED_VERIFIED"):
            raise ValueError(f"LIR transformation verification failed: {rep['status']}")
    else:
        ver = verify_lir_transformation(opt_lir, target_lir, use_smt=False, finite_limit=64)
        mem = ver["memory_equivalence"]
        mod.lir_verification = ver
        if mem["status"] in ("UNSOUND_LOWERING", "MISMATCH"):
            raise ValueError(f"LIR memory-model verification failed: {mem['status']}")
        if ver["status"] in ("COUNTEREXAMPLE", "MISMATCH", "UNSOUND_LOWERING"):
            raise ValueError(f"LIR transformation verification failed: {ver['status']}")
    code = emit_lir(target_lir, target, include_main=include_main)
    mod.resolutions[:] = target_lir.get("module_flags", {}).get("resolutions", mod.resolutions)
    return code


def _has_non_comment_code(source: str, source_lang: str) -> bool:
    import re

    text = source
    if source_lang == "python":
        lines = [line.split("#", 1)[0].strip() for line in text.splitlines()]
        return any(lines)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//.*", "", text)
    return bool(text.strip())


def migrate_source(
    source: str,
    source_lang: str,
    target_lang: str,
    *,
    module_name: str = "module",
    include_dirs: list[pathlib.Path] | None = None,
    defines: dict[str, str] | None = None,
    current_file: pathlib.Path | None = None,
    include_main: bool = True,
    optimize: bool = True,
    allow_corrections: bool = False,
    use_cache: bool = True,
    contracts: dict | None = None,
    verify_lir: bool = False,
) -> str:
    if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise ValueError(f"source exceeds {MAX_SOURCE_BYTES} byte limit")

    def _compute() -> str:
        mod = parse_to_uir(
            source,
            source_lang,
            module_name=module_name,
            include_dirs=include_dirs,
            defines=defines,
            current_file=current_file,
        )
        if (not (mod.constants or mod.enums or mod.structs or mod.functions or mod.main_body)
                and _has_non_comment_code(source, source_lang)):
            raise ValueError(
                "source produced zero lowered declarations or statements; "
                "use project/entry mode or select an implementation file"
            )
        return _finish(mod, target_lang, include_main, optimize, allow_corrections=allow_corrections,
                       contracts=contracts, verify_lir=verify_lir)

    if (contracts is None and not verify_lir and use_cache and source_lang not in ("javascript", "typescript")
            and current_file is None and not include_dirs):
        key_payload = json.dumps(
            [
                "lir-pipeline-v18", bool(allow_corrections),
                jdk_key() if "java" in (source_lang, target_lang) and ("math" in source or "Math" in source) else None,
                source_lang,
                target_lang,
                module_name,
                sorted((defines or {}).items()),
                bool(include_main),
                bool(optimize),
            ],
            separators=(",", ":"),
        )
        key = content_digest(source, key_payload)
        return TRANSLATION_CACHE.get_or_compute(key, _compute)
    return _compute()


def _reader(digests: dict[str, str] | None = None, root: pathlib.Path | None = None):
    total = 0

    def read(path: pathlib.Path) -> str:
        nonlocal total
        if root is not None and not check_path(path).is_relative_to(root):
            raise ValueError(f"source outside project: {path}")
        data = read_bounded_bytes(path, MAX_SOURCE_BYTES, reject_links=True, error_cls=ValueError)
        total += len(data)
        if total > MAX_TOTAL_SOURCE_BYTES:
            raise ValueError(f"total source bytes exceed {MAX_TOTAL_SOURCE_BYTES} byte limit")
        if digests is not None:
            digests[path.as_posix()] = hashlib.sha256(data).hexdigest()
        return data.decode("utf-8-sig")

    return read


def _select_exports(mod: UIRModule, exports: list[str]) -> UIRModule:
    selected = prune_to_exports(mod, exports)
    declarations = [*selected.functions, *selected.constants, *selected.enums, *selected.structs]
    requested = {s.split(".")[0] for s in exports}
    if missing := requested.difference(d.name for d in declarations):
        raise ValueError("missing library export: " + ", ".join(sorted(missing)))
    for decl in declarations:
        decl.is_public = decl.name in requested
    return selected


def migrate_project(
    root: pathlib.Path, entry: str | pathlib.Path, target_lang: str, *,
    source_lang: str | None = None, include_main: bool = True, optimize: bool = True,
    allow_corrections: bool = False,
    console_function: str | None = None,
    contracts: dict | None = None,
    verify_lir: bool = False,
    exports: list[str] | None = None, source_digests: dict[str, str] | None = None,
    include_dirs: list[pathlib.Path] | None = None, defines: dict[str, str] | None = None,
) -> tuple[UIRModule, str]:
    """Compile a selected local import graph as one self-contained target."""
    root = check_path(pathlib.Path(root))
    entry = pathlib.Path(entry)
    if not root.is_dir() or entry.anchor or ".." in entry.parts:
        raise ValueError("entry must be a project-relative file")
    path = check_path(root / entry)
    lang = source_lang or _detect([path])
    if not has_suffix(path, EXT_BY_LANG.get(lang, ())):
        raise ValueError(f"entry extension does not match {lang}: {entry}")
    if lang not in ("c", "cpp") and (defines or include_dirs):
        raise ValueError("preprocessor options require C or C++ input")
    digests = source_digests if source_digests is not None else {}
    read = _reader(digests, root)
    if console_function is not None and (lang != "python" or target_lang != "cpp" or exports or not include_main):
        raise ValueError("console linking requires a Python to C++ executable")
    if lang == "python":
        from universal_migrator.uir.python_project import link_python
        mod = link_python(root, path, read, exports, console=console_function is not None)
        if console_function is not None:
            from universal_migrator.uir.nodes import (
                T_I64,
                T_VOID,
                Call,
                ExprStmt,
                Return,
            )
            candidates = [f for f in mod.functions if f.is_public and f.name == console_function]
            if len(candidates) != 1 or candidates[0].params:
                raise ValueError("console entry must be a declared zero-argument function")
            fn = candidates[0]
            infer_types(mod)
            if fn.return_ty not in (T_VOID, T_I64):
                raise ValueError("console entry must return None or an integer exit status")
            call = Call(fn.name, [], fn.return_ty)
            mod.main_body.append(Return(call) if fn.return_ty == T_I64 else ExprStmt(call))
    elif lang in ("typescript", "javascript"):
        from universal_migrator.uir.frontends.ecma import link_ecma
        mod = link_ecma(root, path, read)
    elif lang in ("java", "csharp", "rust"):
        from universal_migrator.uir.static_project import link_static
        mod = link_static(path, lang, read)
    elif lang in ("c", "cpp"):
        from universal_migrator.uir.binding import bind_c_project
        from universal_migrator.uir.frontends.c_cpp_fe import CCppFrontend
        includes = [check_path(root / d) for d in (include_dirs or [])]
        if any(not d.is_relative_to(root) for d in includes):
            raise ValueError("include directories must be inside the project")
        mod = CCppFrontend(read(path), lang, path.stem, [*includes, root, root / "include"],
                           defines, path, read_include=read, linked=True).parse()
        mod.source_files = list(digests)
        bind_c_project(mod)
    else:
        raise ValueError(f"unsupported project language: {lang}")
    if exports:
        mod = _select_exports(mod, exports)
    if not (mod.main_body or mod.functions or mod.structs or mod.constants or mod.enums):
        raise ValueError("entry produced no declarations or executable statements")
    return mod, _finish(mod, target_lang, include_main, optimize, linked=True,
                        allow_corrections=allow_corrections, contracts=contracts, verify_lir=verify_lir)


def _detect(sources: list[pathlib.Path]) -> str:
    candidates = {lang for lang, exts in EXT_BY_LANG.items() if all(has_suffix(p, exts) for p in sources)}
    if len(candidates) != 1:
        raise ValueError("cannot infer a unique language, specify --from or a project --entry")
    return candidates.pop()


def migrate_files(
    files: list[pathlib.Path],
    source_lang: str,
    target_lang: str,
    *,
    module_name: str = "module",
    include_dirs: list[pathlib.Path] | None = None,
    defines: dict[str, str] | None = None,
    include_main: bool = True,
    exports: list[str] | None = None,
    extra_main: list[UIRStmt] | None = None,
    contracts: dict | None = None,
    verify_lir: bool = False,
    source_digests: dict[str, str] | None = None,
    optimize: bool = True,
    allow_corrections: bool = False,
) -> tuple[UIRModule, str]:
    if not files:
        raise ValueError("no matching source files")
    inc = list(dict.fromkeys([*(include_dirs or []), *(pathlib.Path(f).parent for f in files)]))
    read = _reader(source_digests)
    mods: list[UIRModule] = []
    for f in files:
        p = pathlib.Path(f)
        if source_lang == "python" and len(files) > 1:
            # A different translation unit may provide the exact spelling.
            from universal_migrator.uir.frontends.python_fe import parse_python_to_uir
            m = parse_python_to_uir(read(p), p.stem, recover_names=False)
        else:
            m = parse_to_uir(read(p), source_lang, module_name=p.stem, include_dirs=inc,
                             defines=defines, current_file=p, read_include=read)
        m.source_files.append(p.as_posix())
        mods.append(m)
    merged = merge_modules(mods, module_name, source_lang)
    if exports:
        merged = _select_exports(merged, exports) if not include_main else prune_to_exports(merged, exports)
    if extra_main:
        merged.main_body = list(extra_main)
    return merged, _finish(merged, target_lang, include_main, optimize, allow_corrections=allow_corrections,
                           contracts=contracts, verify_lir=verify_lir)


def _collect_source_files(sources: list[pathlib.Path], source_lang: str) -> list[pathlib.Path]:
    exts = EXT_BY_LANG[source_lang]
    files: list[pathlib.Path] = []
    for src in sources:
        if is_linked(src.lstat()):
            raise ValueError(f"symbolic link source rejected: {src}")
        if src.is_dir():
            root_resolved = src.resolve()
            for dirpath, dirnames, filenames in os.walk(root_resolved, followlinks=False):
                folder = pathlib.Path(dirpath)
                kept: list[str] = []
                for d in sorted(dirnames):
                    if d in SKIP_DIRS:
                        continue
                    dp = folder / d
                    try:
                        if not is_linked(dp.lstat()):
                            kept.append(d)
                    except OSError:
                        continue
                dirnames[:] = kept
                for name in sorted(filenames):
                    child = folder / name
                    if not has_suffix(child, exts):
                        continue
                    try:
                        if is_linked(child.lstat()) or not child.is_file():
                            continue
                        if not child.resolve().is_relative_to(root_resolved):
                            continue
                    except OSError:
                        continue
                    files.append(child)
        else:
            files.append(src)
    return files


def _repo_include_dirs(root: pathlib.Path, files: list[pathlib.Path], extra: list[pathlib.Path] | None) -> list[pathlib.Path]:
    inc: list[pathlib.Path] = []
    seen: set[pathlib.Path] = set()
    public = (root / "include", root / "src" / "include", root / "single_include")
    candidates = [root, public[0], root / "src", *public[1:], *(extra or [])]
    # Do not flatten a public include hierarchy into the global search path.
    # A nested compatibility shim such as compat/stdint.h must not intercept
    # <stdint.h>. Quoted includes still search the including file's directory.
    for parent in dict.fromkeys(f.parent for f in files):
        if not any(parent.is_relative_to(base) for base in public):
            candidates.append(parent)
    for cand in dict.fromkeys(candidates):
        try:
            res = cand.resolve()
        except OSError:
            continue
        if res not in seen and res.is_dir():
            seen.add(res)
            inc.append(res)
    return inc


def _map_repo_output_paths(root: pathlib.Path, files: list[pathlib.Path], target_lang: str) -> dict[pathlib.Path, pathlib.Path]:
    ext = TARGET_EXT_BY_LANG[target_lang]
    grouped: dict[tuple[pathlib.Path, str], list[pathlib.Path]] = {}
    rels: dict[pathlib.Path, pathlib.Path] = {}
    for f in files:
        rel = f.resolve().relative_to(root)
        rels[f] = rel
        grouped.setdefault((rel.parent, rel.stem), []).append(f)

    out_map: dict[pathlib.Path, pathlib.Path] = {}
    header_suffixes = {".h", ".hpp", ".hh", ".inl"}
    for f in files:
        rel = rels[f]
        siblings = grouped[(rel.parent, rel.stem)]
        if len(siblings) == 1:
            out_map[f] = rel.with_suffix(ext)
        elif f.suffix.lower() in header_suffixes:
            tag = f.suffix.lstrip(".").lower()
            out_map[f] = rel.with_name(f"{rel.stem}_{tag}{ext}")
        else:
            non_hdr = [s for s in siblings if s.suffix.lower() not in header_suffixes]
            if len(non_hdr) == 1:
                out_map[f] = rel.with_suffix(ext)
            else:
                tag = f.suffix.lstrip(".").lower()
                out_map[f] = rel.with_name(f"{rel.stem}_{tag}{ext}")

    seen_targets: dict[str, pathlib.Path] = {}
    for f, rel_out in out_map.items():
        norm = rel_out.as_posix().casefold()
        prev = seen_targets.get(norm)
        if prev is not None:
            raise ValueError(
                f"output path collision: {rels[prev].as_posix()} and {rels[f].as_posix()} both map to {rel_out.as_posix()}"
            )
        seen_targets[norm] = f
    return out_map


def migrate_file_to_uir_result(
    file_path: pathlib.Path,
    source_lang: str,
    target_lang: str,
    *,
    include_dirs: list[pathlib.Path] | None = None,
    defines: dict[str, str] | None = None,
    include_main: bool = True,
    optimize: bool = True,
    allow_corrections: bool = False,
    reader=None,
    contracts: dict | None = None,
    verify_lir: bool = False,
) -> tuple[UIRModule, str]:
    text = (reader or _reader())(file_path)
    mod = parse_to_uir(
        text,
        source_lang,
        module_name=file_path.stem,
        include_dirs=include_dirs,
        defines=defines,
        current_file=file_path,
        read_include=reader,
    )
    mod.source_files.append(file_path.as_posix())
    return mod, _finish(mod, target_lang, include_main, optimize, allow_corrections=allow_corrections,
                        contracts=contracts, verify_lir=verify_lir)


def migrate_repository(
    source_dir: pathlib.Path,
    output_dir: pathlib.Path,
    source_lang: str,
    target_lang: str,
    *,
    files: list[pathlib.Path] | None = None,
    include_dirs: list[pathlib.Path] | None = None,
    defines: dict[str, str] | None = None,
    include_main: bool = True,
    optimize: bool = True,
    allow_corrections: bool = False,
    overwrite: bool = False,
    report_path: pathlib.Path | None = None,
    check: bool = False,
    verify_uir: bool = False,
    verify_lir: bool = False,
) -> dict[str, Any]:
    """Migrate a repository file tree file-by-file into mirrored relative paths."""
    root = check_path(pathlib.Path(source_dir))
    out_root = check_path(pathlib.Path(output_dir))
    if out_root == root or out_root.is_relative_to(root) or root.is_relative_to(out_root):
        raise ValueError(f"output directory must not overlap source directory: {output_dir}")

    src_files = sorted(
        (check_path(pathlib.Path(f)) for f in files) if files is not None else _collect_source_files([root], source_lang)
    )
    if not src_files:
        raise ValueError("no matching source files")

    inc_dirs = _repo_include_dirs(root, src_files, include_dirs) if source_lang in ("c", "cpp") else []
    out_rel_map = _map_repo_output_paths(root, src_files, target_lang)

    destinations = [out_root / out_rel_map[src] for src in src_files]
    if report_path is not None:
        destinations.append(report_path)
    reserve(destinations, [root], overwrite)
    digests: dict[str, str] = {}
    reader = _reader(digests)
    staged: list[tuple[pathlib.Path, bytes]] = []
    file_results: list[dict[str, Any]] = []
    file_inc: list[pathlib.Path] = []
    for src_file in src_files:
        rel_src = src_file.relative_to(root).as_posix()
        rel_out = out_rel_map[src_file]
        out_path = out_root / rel_out
        rec: dict[str, Any] = {
            "source_file": rel_src,
            "output_file": rel_out.as_posix(),
            "output_path": str(out_path),
            "status": "failed",
            "error": None,
            "constants": 0,
            "enums": 0,
            "structs": 0,
            "functions": 0,
            "main_stmts": 0,
        }
        try:
            parent = src_file.parent
            if inc_dirs and (not file_inc or parent != file_inc[0]):
                file_inc = [parent, *(d for d in inc_dirs if d != parent)]
            mod, code = migrate_file_to_uir_result(
                src_file,
                source_lang,
                target_lang,
                include_dirs=file_inc,
                defines=defines,
                include_main=include_main,
                optimize=optimize,
                allow_corrections=allow_corrections,
                reader=reader,
                contracts={} if verify_uir else None,
                verify_lir=verify_lir,
            )
            if mod.verification is not None:
                rec["verification"] = mod.verification
            if mod.lir_verification is not None:
                rec["lir_verification"] = mod.lir_verification
            if check:
                rec["check"] = check_target(code, target_lang, library=not (include_main and mod.main_body))
            rec["resolutions"] = mod.resolutions
            rec["dispositions"] = mod.dispositions
            rec["disposition_summary"] = summarize_dispositions(mod.dispositions)
            rec["source_digest"] = digests[src_file.as_posix()]
            payload = code.encode("utf-8")
            rec["output_digest"] = hashlib.sha256(payload).hexdigest()
            staged.append((out_path, payload))
            rec["status"] = "migrated"
            rec["constants"] = len(mod.constants)
            rec["enums"] = len(mod.enums)
            rec["structs"] = len(mod.structs)
            rec["functions"] = len(mod.functions)
            rec["main_stmts"] = len(mod.main_body)
        except Exception as exc:
            rec["error"] = f"{type(exc).__name__}: {exc}"
        file_results.append(rec)

    failed_count = len(file_results) - len(staged)
    if failed_count:
        staged.clear()
        for row in file_results:
            if row["status"] == "migrated":
                row["status"] = "withheld"
    rep_doc = {
        "schema": "uir-repo-report-v1",
        "source_dir": str(root),
        "output_dir": str(out_root),
        "source_language": source_lang,
        "target_language": target_lang,
        "total_files": len(file_results),
        "source_digests": digests,
        "defines": defines or {},
        "include_dirs": [str(p) for p in inc_dirs],
        "fidelity": "unverified",
        "migrated_files": len(staged),
        "failed_files": failed_count,
        "withheld_files": len(file_results) - len(staged) - failed_count,
        "files": file_results,
    }
    if report_path is not None:
        reserve([report_path], [pathlib.Path(p) for p in digests], overwrite)
    # A failed run publishes no code, but a new report still says which files failed and why. An earlier
    # report belongs to the output that is kept, so a failed run leaves it alone.
    if report_path is not None and not (failed_count and report_path.exists()):
        staged.append((report_path, json_bytes(rep_doc)))
    publish(staged, overwrite)
    return rep_doc


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="umig universal",
        description=(
            "[FROZEN / DEPRECATED] Unified IR (UIR) migration pipeline (equivalence not verified). "
            "Prefer compiler-backed flagship routes: java-csharp, c-rust, java-python, "
            "ts-python, csharp-java, cpp-csharp, rust-c, rust-cpp (or opt-in --chained pivots)."
        ),
    )
    p.add_argument("source", type=pathlib.Path, nargs="+", help="Source file(s) or repository directory")
    p.add_argument("-o", "--output", type=pathlib.Path, required=True, help="Output file or directory")
    p.add_argument("--from", dest="source_lang", choices=LANGS, help="Infer from file or --entry extension if omitted")
    p.add_argument("--entry", type=pathlib.Path, help="Link local dependencies starting from this project-relative file")
    p.add_argument("--export", dest="exports", action="append", help="Only emit this symbol and its dependencies (repeatable, requires --library)")
    p.add_argument("--to", dest="target_lang", required=True, choices=LANGS)
    p.add_argument("--include-dir", action="append", default=[], help="Header include search directory")
    p.add_argument("--define", action="append", default=[], help="Preprocessor define NAME or NAME=VAL")
    p.add_argument("--library", action="store_true", help="Emit library without main()")
    p.add_argument("--check", action="store_true", help="Require a target compiler or syntax check before publishing")
    verification = p.add_mutually_exclusive_group()
    verification.add_argument("--verify-uir", action="store_true",
                              help="Prove safety of all top-level UIR functions (requires Z3)")
    verification.add_argument("--contracts", type=pathlib.Path,
                              help="Prove safety and JSON contracts for named UIR functions (requires Z3)")
    p.add_argument("--verify-lir", action="store_true",
                   help="Verify unified LIR semantic variants and memory-model equivalence across transformations")
    p.add_argument("--allow-corrections", action="store_true", help="Allow unverified one-edit identifier corrections")
    p.add_argument("--no-opt", action="store_true", help="Disable UIR optimization pass")
    p.add_argument("--repo-tree", action="store_true", help="Migrate directory file-by-file preserving relative layout")
    p.add_argument("--force", action="store_true", help="Overwrite an existing regular output file")
    p.add_argument("--report", type=pathlib.Path, help="Write optional JSON migration report (fidelity: unverified)")
    a = p.parse_args(argv)

    defines: dict[str, str] = {}
    for d in a.define:
        if "=" in d:
            k, v = d.split("=", 1)
            defines[k] = v
        else:
            defines[d] = "1"
    inc_dirs = [pathlib.Path(d) for d in a.include_dir]

    try:
        if a.entry and (a.repo_tree or len(a.source) != 1 or not a.source[0].is_dir()):
            raise ValueError("--entry requires one project directory and cannot be combined with --repo-tree")
        if a.exports and (not a.library or a.repo_tree):
            raise ValueError("--export requires --library without --repo-tree")
        if not a.source_lang:
            a.source_lang = _detect([a.entry] if a.entry else a.source)
        if a.repo_tree:
            if a.contracts:
                raise ValueError("--contracts requires a single linked or merged module")
            if len(a.source) != 1 or not a.source[0].is_dir():
                raise ValueError("--repo-tree requires a single source directory")
            rep = migrate_repository(
                a.source[0],
                a.output,
                a.source_lang,
                a.target_lang,
                include_dirs=inc_dirs,
                defines=defines,
                include_main=not a.library,
                optimize=not a.no_opt, allow_corrections=a.allow_corrections,
                overwrite=a.force,
                report_path=a.report,
                check=a.check,
                verify_uir=a.verify_uir,
                verify_lir=a.verify_lir,
            )
            for row in rep["files"]:
                if row["error"]:
                    print(f"{row['source_file']}: {row['error']}", file=sys.stderr)
            return 0 if rep["failed_files"] == 0 else 2

        out = a.output
        if out.is_dir() or (not out.suffix and not out.exists()):
            out = out / OUT_FILE_BY_LANG[a.target_lang]
        protected = a.source + ([a.contracts] if a.contracts else [])
        reserve([out] + ([a.report] if a.report else []), protected, a.force)
        contracts = {} if a.verify_uir else None
        contracts_digest = None
        if a.contracts:
            raw = read_bounded_bytes(check_path(a.contracts), 65536, reject_links=True, error_cls=ValueError)
            contracts_digest = hashlib.sha256(raw).hexdigest()
            contracts = parse_manifest(raw.decode("utf-8-sig"))
            if not isinstance(contracts, dict) or not contracts:
                raise ValueError("--contracts expects a nonempty JSON object keyed by function")
        source_digests: dict[str, str] = {}
        if a.entry or (a.exports and a.source_lang == "python" and len(a.source) == 1 and a.source[0].is_file()):
            mod, code = migrate_project(
                a.source[0] if a.entry else a.source[0].parent, a.entry or a.source[0].name,
                a.target_lang, source_lang=a.source_lang,
                include_main=not a.library, optimize=not a.no_opt, allow_corrections=a.allow_corrections, exports=a.exports,
                source_digests=source_digests, include_dirs=inc_dirs, defines=defines,
                contracts=contracts,
                verify_lir=a.verify_lir,
            )
        else:
            files = _collect_source_files(a.source, a.source_lang)
            mod, code = migrate_files(
                files, a.source_lang, a.target_lang, include_dirs=inc_dirs, defines=defines,
                include_main=not a.library, optimize=not a.no_opt, allow_corrections=a.allow_corrections, exports=a.exports,
                source_digests=source_digests,
                contracts=contracts,
                verify_lir=a.verify_lir,
            )
        if not (mod.functions or mod.structs or mod.constants or mod.enums or (not a.library and mod.main_body)):
            raise ValueError("no declarations or executable statements to emit")
        if a.entry and not a.library and not mod.main_body:
            raise ValueError("entry has no executable statements, use --library for definitions")
        # Extraction of a single file may also have discovered local imports.
        if not a.entry:
            reserve([out] + ([a.report] if a.report else []), [pathlib.Path(f) for f in source_digests], a.force)
        validation = check_target(code, a.target_lang, library=a.library or not mod.main_body) if a.check else None
        payload = code.encode("utf-8")
        staged = [(out, payload)]
        if a.report is not None:
            rep = {
                "schema": "uir-report-v1",
                "fidelity": "unverified",
                "experimental": True,
                "source_language": a.source_lang,
                "target_language": a.target_lang,
                "entry": a.entry.as_posix() if a.entry else None,
                "exports": a.exports,
                "check": validation,
                "resolutions": mod.resolutions,
                "dispositions": mod.dispositions,
                "disposition_summary": summarize_dispositions(mod.dispositions),
                "source_files": sorted(source_digests),
                "source_digests": source_digests,
                "defines": defines,
                "include_dirs": a.include_dir,
                "functions": [f.name for f in mod.functions],
                "output_file": out.as_posix(),
                "output_digest": hashlib.sha256(payload).hexdigest(),
                "include_main": not a.library,
                "optimized": not a.no_opt,
            }
            if mod.verification is not None:
                rep["verification"] = mod.verification
                if contracts_digest is not None:
                    rep["contracts_digest"] = contracts_digest
            if mod.lir_verification is not None:
                rep["lir_verification"] = mod.lir_verification
            staged.append((a.report, json_bytes(rep)))
        publish(staged, a.force)
    except (OSError, ValueError, RecursionError, SyntaxError, Unsupported) as exc:
        print(f"universal migration rejected: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
