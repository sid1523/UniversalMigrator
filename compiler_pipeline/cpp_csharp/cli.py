"""Translate C++17 to C#, build it with Roslyn and optionally compare both programs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from compiler_pipeline.cpp_csharp import RouteError, migrate


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="umig cpp-csharp", description=__doc__)
    parser.add_argument("sources", nargs="*", type=Path, help="C++ source file(s), entry first")
    parser.add_argument("--out", "-o", type=Path, help="Output directory (must not already exist)")
    parser.add_argument("--no-build", action="store_true", help="Skip target compiler/check gate")
    parser.add_argument("--compare", action="store_true", help="Run and compare with the original C++ program")
    parser.add_argument("--trusted", action="store_true", help="Authorize executing compiled binaries")
    parser.add_argument("--library", action="store_true", help="Emit library target without main()")
    parser.add_argument("--export", action="append", default=[], help="Exported symbol(s) in library mode")
    parser.add_argument(
        "--frontend",
        choices=("auto", "clang", "builtin"),
        default="auto",
        help="C++ frontend parser: auto tries the builtin parser, then Clang when clang++ is on PATH (default: auto)",
    )
    parser.add_argument(
        "--compile-commands",
        type=Path,
        help="Optional compile_commands.json for include/define flags (used with Clang frontend)",
    )
    parser.add_argument(
        "-I", "--include-dir",
        dest="include_dirs",
        action="append",
        type=Path,
        default=[],
        help="Additional include directory",
    )
    args = parser.parse_args(argv)
    if not args.sources or args.out is None:
        parser.error("sources and --out are required")
    try:
        result = migrate(
            args.sources,
            args.out,
            build=not args.no_build,
            compare=args.compare,
            trusted=args.trusted,
            library=args.library,
            exports=args.export,
            frontend=args.frontend,
            include_dirs=args.include_dirs,
            compile_commands=args.compile_commands,
        )
    except (RouteError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
