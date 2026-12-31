"""CLI for `umig rust-c` (Rust 2021 -> C11 or C++17)."""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.routes.cert_hooks import maybe_verify_and_sign
from compiler_pipeline.routes.contract import RouteError

from . import migrate


def _gen_random_rust(seed: int) -> str:
    rng = random.Random(seed)
    a = rng.randint(-50, 50)
    b = rng.randint(1, 25)
    u8a = rng.randint(0, 255)
    u8b = rng.randint(0, 255)
    u32a = rng.randint(0, 0xFFFFFFFF)
    u32b = rng.randint(0, 0xFFFFFFFF)
    s_outer = rng.randint(-100, 100)
    s_inner = rng.randint(-100, 100)
    mode = rng.randint(0, 3)
    return f"""struct Pair {{
    x: i32,
    y: i32,
}}
impl Pair {{
    fn score(&self) -> i32 {{
        self.x.wrapping_mul(3).wrapping_add(self.y)
    }}
}}
fn main() {{
    let a: i32 = {a};
    let b: i32 = {b};
    println!("{{}} {{}} {{}} {{}}", a + b, a - b, a / b, a % b);
    let x: u8 = {u8a};
    let y: u8 = {u8b};
    println!("{{}} {{}} {{}} {{}}", x.wrapping_add(y), x.wrapping_sub(y), x.leading_zeros(), x.trailing_zeros());
    let u: u32 = {u32a};
    let v: u32 = {u32b};
    println!("{{}} {{}} {{}}", u.wrapping_add(v), u.count_ones(), u.swap_bytes());
    let s = {s_outer};
    {{
        let s = {s_inner};
        println!("{{}}", s);
    }}
    println!("{{}}", s);
    let p = Pair {{ x: a, y: b }};
    println!("{{}}", p.score());
    let m = match {mode} {{
        0 => 10,
        1 | 2 => 20,
        _ => 30,
    }};
    println!("{{}}", m);
}}
"""


def main(argv: list[str] | None = None, *, default_target: str = "c") -> int:
    prog_name = "umig rust-cpp" if default_target == "cpp" else "umig rust-c"
    parser = argparse.ArgumentParser(prog=prog_name, description=__doc__)
    parser.add_argument("sources", nargs="*", type=Path, help="Rust .rs source file(s)")
    parser.add_argument("--out", "-o", type=Path, help="Output directory (must not already exist)")
    parser.add_argument("--target", choices=("c", "cpp"), default=default_target, help="Target language (c or cpp)")
    parser.add_argument("--no-build", action="store_true", help="Skip native gcc/g++ compilation check")
    parser.add_argument("--compare", action="store_true", help="Run differential check against rustc")
    parser.add_argument("--trusted", action="store_true", help="Authorize executing compiled binaries")
    parser.add_argument("--elide-proved-checks", action="store_true", help="Elide overflow checks proven safe by interval analysis")
    parser.add_argument("--frontend", choices=("auto", "rustc-syn", "builtin"), default="auto", help="Rust frontend parser (default auto)")
    parser.add_argument("--verify-functions", action="store_true", help="Run formal per-function equivalence verification sidecar")
    parser.add_argument("--sign-cert", action="store_true", help="Emit a signed Ed25519 certificate (certificate.json)")
    parser.add_argument("--cert-key", type=Path, help="Ed25519 private PEM key for --sign-cert (if omitted, a new key signs once and is not kept)")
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
            with TemporaryDirectory(prefix=f"umig-rs-rand-{seed}-") as tmp:
                rs = Path(tmp) / f"rand_{seed}.rs"
                out_dir = Path(tmp) / "out"
                rs.write_text(_gen_random_rust(seed), encoding="utf-8")
                try:
                    migrate(
                        [rs],
                        out_dir,
                        target=args.target,
                        build=True,
                        compare=True,
                        trusted=True,
                        elide_proved_checks=args.elide_proved_checks,
                    )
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
            elide_proved_checks=args.elide_proved_checks,
            frontend=args.frontend,
        )
        cert_info = maybe_verify_and_sign(
            args.out,
            "rust",
            args.target,
            source_files=args.sources,
            verify_functions=args.verify_functions,
            sign_cert=args.sign_cert,
            cert_key=args.cert_key,
            report=report,
        )
    except RouteError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    output = dict(report)
    if cert_info:
        output["certification"] = cert_info
    print(json.dumps(output, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
