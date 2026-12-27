"""C++17 to C# (`umig cpp-csharp`): a typed lowering of its own on the shared route harness."""
from __future__ import annotations

from pathlib import Path

from compiler_pipeline.routes import engine_route
from compiler_pipeline.routes.contract import RouteError

from .lower import Translator
from .parser import parse

RUNTIME = Path(__file__).parent / "runtime" / "Std.cs"
HEADERS = {".h", ".hh", ".hpp", ".hxx"}
USINGS = "".join(f"using {name};\n" for name in ("System", "System.Collections.Generic", "System.Linq", "System.Text", "Std"))


def to_csharp(files, target, library, exports):
    """C# for C++ source files. ``ValueError`` names the place of what is not supported."""
    if exports:
        raise ValueError("C++ input: exported symbols are not supported on this route")
    units = [f for f in files if f.suffix.lower() not in HEADERS]
    try:
        code = Translator(parse(units, sorted({f.parent for f in files})), library).translate()
    except RecursionError:
        raise ValueError("C++ input: templates or expressions nested too deeply") from None
    return f"{USINGS}\n{code}\n{RUNTIME.read_text(encoding='utf-8')}"


ROUTE = engine_route.EngineRoute(
    source="cpp",
    label="C++",
    schema="cpp-csharp-v1",
    frontend="g++ -std=c++17 -fsyntax-only (no compiler syntax tree) + own C++ parser and typed lowering",
    check=engine_route.check_cpp,
    run_source=engine_route.run_cpp_source,
    lower=to_csharp,
)


def migrate(sources, destination, **options) -> dict[str, object]:
    """Translate C++17 source file(s), entry first, to one C# project."""
    return engine_route.migrate(ROUTE, sources, destination, target="csharp", **options)


__all__ = ["ROUTE", "RouteError", "migrate"]
