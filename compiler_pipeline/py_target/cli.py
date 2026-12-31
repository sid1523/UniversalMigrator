"""CLI for `umig py-migrate` (Python 3 -> Rust, C++17, JS, TS, C11, C#, Java 17)."""
from __future__ import annotations

import argparse
from pathlib import Path
import random
import sys

from compiler_pipeline.py_target import DIRECT_TARGETS, ROUTE, TARGETS, migrate
from compiler_pipeline.routes.contract import RouteError
from compiler_pipeline.routes.engine_route import run_cli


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
    raw = list(sys.argv[1:] if argv is None else argv)
    # Delegate --random or UIR-only options cleanly to engine_route.run_cli.
    if "--random" in raw or "--help" in raw or "-h" in raw:
        return run_cli(ROUTE, raw, prog="umig py-migrate", description=__doc__, targets=TARGETS,
                       generate=_gen_random_python, suffix=".py")

    parser = argparse.ArgumentParser(prog="umig py-migrate", description=__doc__)
    parser.add_argument("sources", nargs="+", type=Path, help="Python source file(s)")
    parser.add_argument("--to", required=True, choices=TARGETS, help="Target language")
    parser.add_argument("--out", required=True, type=Path, help="Output directory (must not exist)")
    parser.add_argument("--no-build", action="store_true", help="Emit target source without compiling")
    parser.add_argument("--compare", action="store_true", help="Compare CPython vs target output")
    parser.add_argument("--trusted", action="store_true", help="Required with --compare")
    parser.add_argument("--library", action="store_true", help="Emit a library module without main")
    parser.add_argument("--fallback", choices=("none", "uir"), default="none", help="Opt into UIR fallback for direct targets")
    parser.add_argument("--adapters", type=Path, help="JSON file of adapter rules")
    parser.add_argument("--adapter-pack", action="append", default=[], help="Built-in adapter pack name (repeatable)")
    parser.add_argument("--verify-functions", action="store_true", help="Run Z3/LIR formal verification sidecar")
    parser.add_argument("--sign-cert", action="store_true", help="Sign an Ed25519 certificate manifest")
    parser.add_argument("--cert-key", type=Path, help="PEM private key for --sign-cert")
    args = parser.parse_args(raw)

    if args.to in DIRECT_TARGETS and len(args.sources) == 1 and args.fallback != "uir":
        try:
            report = migrate(
                args.sources,
                args.out,
                target=args.to,
                build=not args.no_build,
                compare=args.compare,
                trusted=args.trusted,
                library=args.library,
                fallback=args.fallback,
                adapters=args.adapters,
                adapter_packs=tuple(args.adapter_pack),
                verify_functions=args.verify_functions,
                sign_cert=args.sign_cert,
                cert_key=args.cert_key,
            )
            print(f"py-migrate ({report['status']}, {report.get('tier', 'direct-compiler')}): {len(report['files'])} files -> {args.out}")
            return 0
        except RouteError as exc:
            print(str(exc), file=sys.stderr)
            return 1

    ignored = [
        option
        for option, given in (
            ("--adapter-pack", args.adapter_pack),
            ("--verify-functions", args.verify_functions),
            ("--sign-cert", args.sign_cert),
            ("--cert-key", args.cert_key),
        )
        if given
    ]
    if ignored:
        parser.error(f"{', '.join(ignored)}: only for one source file to {', '.join(DIRECT_TARGETS)} without --fallback uir")

    forwarded = [str(s) for s in args.sources] + ["--to", args.to, "--out", str(args.out)]
    if args.adapters:
        forwarded += ["--adapters", str(args.adapters)]
    if args.no_build:
        forwarded.append("--no-build")
    if args.compare:
        forwarded.append("--compare")
    if args.trusted:
        forwarded.append("--trusted")
    if args.library:
        forwarded.append("--library")
    return run_cli(ROUTE, forwarded, prog="umig py-migrate", description=__doc__, targets=TARGETS,
                   generate=_gen_random_python, suffix=".py")


if __name__ == "__main__":
    raise SystemExit(main())
