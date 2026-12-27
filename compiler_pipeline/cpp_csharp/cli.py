"""Translate C++17 to C#, build it with Roslyn and optionally compare both programs."""
from __future__ import annotations

from compiler_pipeline.cpp_csharp import ROUTE
from compiler_pipeline.routes.engine_route import run_cli


def main(argv: list[str] | None = None) -> int:
    return run_cli(ROUTE, argv, prog="umig cpp-csharp", description=__doc__, targets=("csharp",))


if __name__ == "__main__":
    raise SystemExit(main())
