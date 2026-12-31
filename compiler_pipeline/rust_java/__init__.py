"""Dedicated Rust 2021 -> Java 17 route (`umig rust-java`) on ``engine_route``.

Reuses:
- ``compiler_pipeline.rust_c._check_rust_source`` for ``rustc --edition=2021 --emit=metadata`` validation
- ``compiler_pipeline.rust_c.types.load_program`` for multi-file ``mod`` discovery
- ``compiler_pipeline.routes.engine_route`` for build, ``rustc -C overflow-checks=yes`` comparison, and atomic reporting
- ``universal_migrator.uir`` Rust frontend + ``compiler_pipeline.lir_emit.java_emit``
"""
from __future__ import annotations

from pathlib import Path
import re
import shutil

from compiler_pipeline.routes import engine_route
from compiler_pipeline.routes.contract import RouteError
from compiler_pipeline.rust_c import RustParseError, _check_rust_source
from compiler_pipeline.rust_c.types import load_program
from universal_migrator.uir.frontends.brace_tokens import tokenize
from universal_migrator.uir.pipeline import _finish, _reader, migrate_source
from universal_migrator.uir.static_project import link_static

TARGET = "java"
_HAS_FILE_LINE = re.compile(r"^.+:\d+:")
_NEAR_LINE = re.compile(r"\bnear line (\d+)\b")
_LINE_COL = re.compile(r"\bline (\d+)(?::\d+)?\b")


def _is_lib(entry: Path) -> bool:
    try:
        return not load_program([entry]).has_main()
    except RustParseError:
        return entry.name == "lib.rs" or "fn main" not in entry.read_text(encoding="utf-8-sig")


def _check_rust(files: list[Path]) -> tuple[bool, str]:
    if shutil.which("rustc") is None:
        return False, "missing compiler: rustc"
    entry = files[0]
    return _check_rust_source(entry, is_lib=_is_lib(entry))


def _load_module_files(files: list[Path]) -> list[Path]:
    try:
        prog = load_program(files)
        found = [Path(p) for p in prog.source_files if Path(p).is_file()]
        return found or list(files)
    except RustParseError:
        return list(files)


def _locate_refusal(files: list[Path], message: str) -> tuple[Path, int]:
    """Attach a real ``file:line`` location to an engine refusal message."""
    entry = files[0]
    if (m := _NEAR_LINE.search(message)) or (m := _LINE_COL.search(message)):
        return entry, int(m.group(1))
    candidates: list[str] = []
    if "order of a map's keys" in message:
        candidates.extend(("keys", "values", "iter", "into_iter", "HashMap"))
    for pat in (
        r"\bmethod (\w+)",
        r"\bunknown name (\w+)",
        r"\bunresolved function (\w+)",
        r"\btype (\w+)",
        r"\bfunction (\w+)",
        r"\bbits of a (\w+)",
        r"\bgeneric enum (\w+)",
        r"\bfor ([A-Za-z_]\w*)",
    ):
        for found in re.findall(pat, message):
            if found not in candidates:
                candidates.append(found)
    if candidates:
        for path in files:
            try:
                toks = tokenize(path.read_text(encoding="utf-8-sig"), lang="rust")
            except OSError:
                continue
            use_lines = set()
            in_use = False
            for tok in toks:
                if tok.kind == "IDENT" and tok.text == "use":
                    in_use = True
                if in_use:
                    use_lines.add(tok.line)
                    if tok.text == ";":
                        in_use = False
            for sym in candidates:
                for tok in toks:
                    if tok.kind == "IDENT" and tok.text == sym and tok.line not in use_lines:
                        return path, tok.line
            if "order of a map's keys" in message:
                for tok in toks:
                    if tok.kind == "IDENT" and tok.text == "for" and tok.line not in use_lines:
                        return path, tok.line
    return entry, 1


def _format_refusal(files: list[Path], exc: Exception) -> str:
    msg = str(exc)
    if _HAS_FILE_LINE.match(msg):
        return msg
    path, line = _locate_refusal(files, msg)
    return f"{path}:{line}: {msg}"


def _wrap_panic_exit(java_code: str) -> str:
    """Exit with Rust's panic status (101) when ``Main.main`` throws a ``RuntimeException``."""
    marker = "    public static void main(String[] args) {\n        _um_args = args;\n"
    idx = java_code.find(marker)
    if idx < 0:
        return java_code
    body_start = idx + len(marker)
    closing = "\n    }\n}"
    end = java_code.rfind(closing)
    if end < body_start:
        return java_code
    head = java_code[:body_start]
    body = java_code[body_start:end]
    tail = java_code[end:]
    wrapped = (
        f"{head}"
        "        try {\n"
        f"{body}\n"
        "        } catch (RuntimeException _um_panic) {\n"
        '            System.err.println("thread \'main\' panicked at " + String.valueOf(_um_panic.getMessage()));\n'
        "            System.exit(101);\n"
        "        }"
        f"{tail}"
    )
    return wrapped


def _lower(files: list[Path], target: str, library: bool, exports: list[str]) -> str:
    loaded = _load_module_files(files)
    try:
        if len(loaded) == 1 and not exports:
            text = loaded[0].read_text(encoding="utf-8-sig")
            code = migrate_source(
                text,
                "rust",
                target,
                module_name=loaded[0].stem,
                include_main=not library,
                use_cache=False,
            )
        else:
            root = loaded[0].resolve()
            mod = link_static(root, "rust", _reader())
            reached = {Path(p).resolve() for p in mod.source_files}
            if library and not exports and (left := [f for f in loaded if f.resolve() not in reached]):
                raise ValueError(f"{root}:1: these files are not modules of {root.name}, so they would be missing from the output: "
                                 + ", ".join(f.name for f in left[:8]))
            if exports:
                from universal_migrator.uir.pipeline import _select_exports

                mod = _select_exports(mod, exports)
            code = _finish(mod, target, include_main=not library, optimize=True, linked=True)
    except (ValueError, SyntaxError, RuntimeError) as exc:
        raise ValueError(_format_refusal(loaded, exc)) from exc
    if not library:
        code = _wrap_panic_exit(code)
    return code


ROUTE = engine_route.EngineRoute(
    source="rust",
    label="Rust",
    schema="rust-java-v1",
    frontend="rustc --edition=2021 metadata + UIR + umig-lir-v1",
    check=_check_rust,
    run_source=engine_route.run_rust_source,
    lower=_lower,
    compare_stderr=False,
)


def migrate(sources, destination, **options) -> dict[str, object]:
    """Translate Rust 2021 source file(s) to standalone Java 17 via UIR + LIR."""
    return engine_route.migrate(ROUTE, sources, destination, target=TARGET, **options)


__all__ = ["ROUTE", "TARGET", "RouteError", "migrate"]
