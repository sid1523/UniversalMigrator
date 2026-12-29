"""CLI entrypoint for `umig csharp-java`."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from compiler_pipeline.routes.contract import RouteError

from . import migrate


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="umig csharp-java",
        description="Migrate C# programs and libraries to Java 17 using Roslyn SemanticModel.",
    )
    parser.add_argument("sources", nargs="+", type=Path, help="C# files or directories")
    parser.add_argument("--out", type=Path, required=True, help="Output directory (must not exist)")
    parser.add_argument("--main", help="Main class name")
    parser.add_argument("--no-build", action="store_true", help="Emit Java without javac compilation")
    parser.add_argument("--compare", action="append", metavar="ARGS", help="Compare C# vs Java output (space-separated args)")
    parser.add_argument("--stdin", type=Path, help="Standard input file for --compare runs")
    parser.add_argument("--trusted", action="store_true", help="Required when executing C# and Java with --compare or --tests")
    parser.add_argument("--tests", action="append", default=[], type=Path, help="xUnit/NUnit C# test files or directories to translate to JUnit 5 and compare with CLR (requires --trusted)")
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
            build=not args.no_build,
            compare_runs=compare_runs,
            tests=args.tests,
            trusted=args.trusted,
        )
        print(f"csharp-java ({report['status']}): {len(report['files'])} files -> {args.out}")
        if report["traps"]:
            print(f"  traps: {len(report['traps'])}")
        if "tests_gate" in report:
            tg = report["tests_gate"]
            print(f"  tests-gate: {tg['same']}/{tg['tests']} matched (clr={tg['passed_on_clr']}, java={tg['passed_on_java']})")
        return 0
    except RouteError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
