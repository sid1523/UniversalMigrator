"""CLI entrypoint for `umig java-python`."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from compiler_pipeline.routes.contract import RouteError

from . import migrate


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="umig java-python",
        description="Migrate Java programs and libraries to Python 3.12+ using javac 17 attributed trees.",
    )
    parser.add_argument("sources", nargs="+", type=Path, help="Java files or directories")
    parser.add_argument("--out", type=Path, required=True, help="Output directory (must not exist)")
    parser.add_argument("--main", help="Fully qualified main class name")
    parser.add_argument("--library", action="append", default=[], type=Path, help="Additional Java library sources")
    parser.add_argument("--classpath", action="append", default=[], help="Compile classpath JAR/dir")
    parser.add_argument("--compare", action="append", metavar="ARGS", help="Compare JVM vs Python output (space-separated args)")
    parser.add_argument("--stdin", type=Path, help="Standard input file for --compare runs")
    parser.add_argument("--trusted", action="store_true", help="Required when executing JVM and generated Python with --compare")
    parser.add_argument("--no-daemon", action="store_true", help="Spawn a fresh JVM per invocation instead of using the warm worker")
    args = parser.parse_args(argv)
    try:
        stdin_bytes = args.stdin.read_bytes() if args.stdin else b""
        compare_runs = (
            [{"args": a.split(), "stdin": stdin_bytes} for a in args.compare]
            if args.compare is not None
            else ()
        )
        report = migrate(
            args.sources,
            args.out,
            main=args.main,
            libraries=args.library,
            classpath=args.classpath,
            compare_runs=compare_runs,
            trusted=args.trusted,
            use_daemon=not args.no_daemon,
        )
        print(f"java-python ({report['status']}): {len(report['files'])} files -> {args.out}")
        if report["traps"]:
            print(f"  traps: {len(report['traps'])}")
        return 0
    except RouteError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
