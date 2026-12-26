"""CLI entrypoint for `umig rust-cpp` (Rust 2021 -> C++17)."""
from __future__ import annotations

from .cli import main as _main


def main(argv: list[str] | None = None) -> int:
    return _main(argv, default_target="cpp")


if __name__ == "__main__":
    raise SystemExit(main())
