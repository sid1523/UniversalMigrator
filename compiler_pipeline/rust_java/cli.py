"""CLI for `umig rust-java` (Rust 2021 -> Java 17)."""
from __future__ import annotations

from compiler_pipeline.routes.engine_route import run_cli
from compiler_pipeline.rust_c.cli import _gen_random_rust
from compiler_pipeline.rust_java import ROUTE, TARGET


def main(argv: list[str] | None = None) -> int:
    return run_cli(
        ROUTE,
        argv,
        prog="umig rust-java",
        description=__doc__,
        targets=(TARGET,),
        generate=_gen_random_rust,
        suffix=".rs",
    )


if __name__ == "__main__":
    raise SystemExit(main())
