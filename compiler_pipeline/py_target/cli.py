"""CLI for `umig py-migrate` (Python 3 -> C11, C++17, Java 17, Rust, C#, JS, TS)."""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.routes.contract import RouteError

from . import TARGETS, migrate


def _gen_random_python(seed: int) -> str:
    rng = random.Random(seed)
    a = rng.randint(-40, 40)
    b = rng.randint(1, 20)
    mode = rng.randint(0, 3)
    s1 = rng.randint(1, 5)
    s2 = rng.randint(3, 8)
    return f"""from dataclasses import dataclass

@dataclass
class Pair:
    x: int
    y: int

def score(p: Pair) -> int:
    return p.x * 3 + p.y

def classify(n: int) -> int:
    match n:
        case 0:
            return 10
        case 1 | 2:
            return 20
        case _:
            return 30

def main() -> None:
    a: int = {a}
    b: int = {b}
    print(a + b, a - b, a // b, a % b)
    p: Pair = Pair(a, b)
    print(score(p))
    print(classify({mode}))
    s: set[int] = {{{s1}, {s2}, {s1}}}
    s.add(9)
    print(len(s), {s1} in s, 99 in s)
    d: dict[str, int] = {{"k": {a}}}
    print(d.setdefault("k", 1), d.setdefault("m", {b}), len(d))

main()
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="umig py-migrate", description=__doc__)
    parser.add_argument("sources", nargs="*", type=Path, help="Python .py source file(s)")
    parser.add_argument("--to", dest="target", required=True, choices=TARGETS, help="Target language")
    parser.add_argument("--out", "-o", type=Path, help="Output directory (must not already exist)")
    parser.add_argument("--no-build", action="store_true", help="Skip target compiler/check gate")
    parser.add_argument("--compare", action="store_true", help="Run differential check against CPython")
    parser.add_argument("--trusted", action="store_true", help="Authorize executing compiled binaries")
    parser.add_argument("--library", action="store_true", help="Emit library target without main()")
    parser.add_argument("--export", action="append", default=[], help="Exported symbol(s) in library mode")
    parser.add_argument("--random", metavar="FIRST:LAST", help="Run seeded random differential suite")
    args = parser.parse_args(argv)

    if args.random:
        if not args.trusted:
            print("--random executes generated binaries and requires --trusted", file=sys.stderr)
            return 2
        try:
            lo_s, hi_s = args.random.split(":", 1)
            lo, hi = int(lo_s), int(hi_s)
        except ValueError:
            print(f"invalid --random range: {args.random!r} (expected FIRST:LAST)", file=sys.stderr)
            return 2
        passed = 0
        for seed in range(lo, hi):
            with TemporaryDirectory(prefix=f"umig-py-rand-{seed}-") as tmp:
                py = Path(tmp) / f"rand_{seed}.py"
                out_dir = Path(tmp) / "out"
                py.write_text(_gen_random_python(seed), encoding="utf-8")
                try:
                    migrate([py], out_dir, target=args.target, build=True, compare=True, trusted=True)
                    passed += 1
                except RouteError as exc:
                    print(f"seed {seed} FAILED: {exc}", file=sys.stderr)
                    return 1
        print(json.dumps({"target": args.target, "range": args.random, "passed": passed, "status": "tested-only"}))
        return 0

    if not args.sources or args.out is None:
        parser.error("sources and --out are required unless --random is used")

    try:
        report = migrate(
            args.sources,
            args.out,
            target=args.target,
            build=not args.no_build,
            compare=args.compare,
            trusted=args.trusted,
            library=args.library,
            exports=args.export,
        )
    except RouteError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
