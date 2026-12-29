"""C++17 to C# (`umig cpp-csharp`): a typed lowering of its own on the shared route harness."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from compiler_pipeline.routes import engine_route
from compiler_pipeline.routes.contract import RouteError

from .clang_frontend import (
    BUILTIN_FRONTEND_LABEL,
    CLANG_FRONTEND_LABEL,
    find_clangxx,
    parse_cpp_with_clang,
)
from .lower import Translator
from .parser import parse

RUNTIME = Path(__file__).parent / "runtime" / "Std.cs"
HEADERS = {".h", ".hh", ".hpp", ".hxx"}
USINGS = "".join(f"using {name};\n" for name in ("System", "System.Collections.Generic", "System.Linq", "System.Text", "Std"))


def _frontends(frontend: str, compile_commands: Path | None = None) -> tuple[str, ...]:
    """The parsers to try, in order.

    ``auto`` starts with the builtin one: it is the faster of the two, takes more programs, and gives the same result on a
    machine with clang as on one without. Clang gets what the builtin one refuses, and builds that need its flags.
    """
    if frontend == "auto":
        if compile_commands is not None and find_clangxx():
            return ("clang",)
        return ("builtin", "clang") if find_clangxx() else ("builtin",)
    if frontend in ("clang", "builtin"):
        return (frontend,)
    raise ValueError(f"unsupported frontend {frontend!r}; expected auto, clang, or builtin")


def resolve_frontend(frontend: str = "auto") -> str:
    """The parser that ``auto|clang|builtin`` starts with."""
    return _frontends(frontend)[0]


def to_csharp(
    files,
    target,
    library,
    exports,
    *,
    frontend: str = "auto",
    include_dirs=(),
    compile_commands: Path | None = None,
):
    """C# for C++ source files. ``ValueError`` names the place of what is not supported."""
    return _translate(files, library, exports, _frontends(frontend, compile_commands), include_dirs, compile_commands)[0]


def _translate(files, library, exports, frontends, include_dirs, compile_commands) -> tuple[str, str]:
    """C# and the parser it came from. If all of ``frontends`` refuse the source, the first one's reason is raised."""
    if exports:
        raise ValueError("C++ input: exported symbols are not supported on this route")
    units = [f for f in files if f.suffix.lower() not in HEADERS]
    if not units:
        raise ValueError("at least one implementation file is required")
    dirs = sorted({f.parent for f in files} | {Path(d) for d in include_dirs})
    refusal: ValueError | None = None
    for name in frontends:
        try:
            items = parse_cpp_with_clang(units, dirs, compile_commands=compile_commands) if name == "clang" else parse(units, dirs)
            code = Translator(items, library).translate()
            return f"{USINGS}\n{code}\n{RUNTIME.read_text(encoding='utf-8')}", name
        except RecursionError:
            refusal = refusal or ValueError("C++ input: templates or expressions nested too deeply")
        except ValueError as exc:
            refusal = refusal or exc
    raise refusal


ROUTE = engine_route.EngineRoute(
    source="cpp",
    label="C++",
    schema="cpp-csharp-v1",
    frontend=BUILTIN_FRONTEND_LABEL,
    check=engine_route.check_cpp,
    run_source=engine_route.run_cpp_source,
    lower=to_csharp,
)


def migrate(
    sources,
    destination,
    *,
    frontend: str = "auto",
    include_dirs=(),
    compile_commands: Path | None = None,
    **options,
) -> dict[str, object]:
    """Translate C++17 source file(s), entry first, to one C# project."""
    frontends = _frontends(frontend, compile_commands)
    chosen, code, refusal = frontends[0], "", None
    files = [Path(sources).resolve()] if isinstance(sources, (str, Path)) else [Path(p).resolve() for p in sources]
    if files and all(f.is_file() for f in files):
        try:
            code, chosen = _translate(files, options.get("library", False), options.get("exports", ()), frontends, include_dirs, compile_commands)
        except ValueError as exc:
            refusal = exc

    def check(paths):
        # clang must read a source with flags of its own; the plain compiler may not know them
        if chosen != "clang":
            return engine_route.check_cpp(paths)
        failed = refusal is not None and str(refusal).startswith(("clang++ failed on ", "clang++ is not installed", "at least one"))
        return (False, str(refusal)) if failed else (True, "")

    def lower(*_args):
        if refusal is not None:
            raise refusal
        return code

    label = CLANG_FRONTEND_LABEL if chosen == "clang" else BUILTIN_FRONTEND_LABEL
    route = replace(ROUTE, frontend=label, check=check, lower=lower)
    return engine_route.migrate(route, sources, destination, target="csharp", **options)


__all__ = ["ROUTE", "RouteError", "migrate", "resolve_frontend", "to_csharp"]
