"""CLI entrypoint for `umig ts-python`."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from compiler_pipeline.routes.contract import RouteError

from . import migrate


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="umig ts-python",
        description="Migrate TypeScript/JavaScript ES modules to Python 3.12+ using ts.createProgram + TypeChecker.",
    )
    parser.add_argument("sources", nargs="+", type=Path, help="TS/JS files or directories")
    parser.add_argument("--out", type=Path, required=True, help="Output directory (must not exist)")
    parser.add_argument("--entry", type=Path, help="Entry TS/JS module")
    parser.add_argument("--compare", action="store_true", help="Compare Node.js vs generated Python output")
    parser.add_argument("--trusted", action="store_true", help="Required when executing Node and Python with --compare")
    parser.add_argument("--no-daemon", action="store_true", help="Spawn a fresh Node.js process per invocation instead of using the warm worker")
    parser.add_argument("--adapters", type=Path, help="JSON file of user adapter rules applied before emitting traps")
    args = parser.parse_args(argv)
    try:
        report = migrate(
            args.sources,
            args.out,
            entry=args.entry,
            compare=args.compare,
            trusted=args.trusted,
            use_daemon=not args.no_daemon,
            adapters=args.adapters,
        )
        print(f"ts-python ({report['status']}): {len(report['files'])} files -> {args.out}")
        if report["traps"]:
            print(f"  traps: {len(report['traps'])}")
        return 0
    except RouteError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
