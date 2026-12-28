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


def resolve_frontend(frontend: str = "auto") -> str:
    """Resolve ``auto|clang|builtin``. ``auto`` falls back ONLY when ``clang++`` is absent."""
    if frontend == "auto":
        return "clang" if find_clangxx() else "builtin"
    if frontend in ("clang", "builtin"):
        return frontend
    raise ValueError(f"unsupported frontend {frontend!r}; expected auto, clang, or builtin")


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
    if exports:
        raise ValueError("C++ input: exported symbols are not supported on this route")
    active = resolve_frontend(frontend)
    units = [f for f in files if f.suffix.lower() not in HEADERS]
    dirs = sorted({f.parent for f in files} | {Path(d) for d in include_dirs})
    try:
        if active == "clang":
            # Never silently fall back to builtin on a Clang parse error or semantic refusal.
            items = parse_cpp_with_clang(units, dirs, compile_commands=compile_commands)
        else:
            items = parse(units, dirs)
        code = Translator(items, library).translate()
    except RecursionError:
        raise ValueError("C++ input: templates or expressions nested too deeply") from None
    return f"{USINGS}\n{code}\n{RUNTIME.read_text(encoding='utf-8')}"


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
    active = resolve_frontend(frontend)
    label = CLANG_FRONTEND_LABEL if active == "clang" else BUILTIN_FRONTEND_LABEL

    def _lower(files, target, library, exports):
        return to_csharp(
            files, target, library, exports,
            frontend=active,
            include_dirs=include_dirs,
            compile_commands=compile_commands,
        )

    route = replace(ROUTE, frontend=label, lower=_lower)
    return engine_route.migrate(route, sources, destination, target="csharp", **options)


__all__ = ["ROUTE", "RouteError", "migrate", "resolve_frontend", "to_csharp"]
