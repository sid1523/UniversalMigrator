"""CLI for `umig python-java` (Python 3 -> Java 17)."""
from __future__ import annotations

from compiler_pipeline.py_target.cli import _gen_random_python
from compiler_pipeline.python_java import ROUTE
from compiler_pipeline.routes.engine_route import run_cli


def main(argv: list[str] | None = None) -> int:
    return run_cli(
        ROUTE,
        argv,
        prog="umig python-java",
        description=__doc__,
        targets=("java",),
        generate=_gen_random_python,
        suffix=".py",
    )


if __name__ == "__main__":
    raise SystemExit(main())
