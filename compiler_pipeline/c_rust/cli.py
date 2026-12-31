"""Translate C sources into a dependency-free Cargo library or executable."""
import argparse
import random
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from . import migrate
from .project import sources as collect_c_sources
from compiler_pipeline.routes.cert_hooks import maybe_verify_and_sign
from compiler_pipeline.routes.contract import RouteError


def batch(first, last):
    """Generate deterministic kernels with different expressions and pointer operations."""
    if not 0 <= first < last <= 2**31 or last - first > 512:
        raise ValueError("use a nonnegative range of 1 to 512 seeds")
    functions, calls = [], []
    for seed in range(first, last):
        rng = random.Random(seed)
        op = rng.choice(["+", "-", "^", "*", "|", "&"])
        step = rng.choice(["i++", "++i", "i += 1"])
        offset = rng.randrange(256)
        mask = rng.getrandbits(32)
        shift = rng.randrange(1, 16)
        functions.append(f"""static unsigned mix_{seed}(unsigned char *p, int n) {{
    unsigned x = {mask}u;
    for (int i = 0; i < n; {step}) {{
        x = (x {op} p[i]) + (x >> {shift});
        if (x & 1u) x ^= x << {shift};
        else x += {offset}u;
        p[i] = (unsigned char)x;
    }}
    return x;
}}""")
        calls.append(f"""    for (int i = 0; i < 64; i++) data[i] = (unsigned char)(i * 37);
    printf("%d %u", {seed}, mix_{seed}(data, {rng.randrange(1, 65)}));
    for (int j = 0; j < 64; ++j) printf(" %u", (unsigned)data[j]);
    puts("");""")
    return "\n".join([
        "#include <ctype.h>",
        "#include <math.h>",
        "#include <stdio.h>",
        "#include <string.h>",
        "enum Mode { MODE_ADD = 1, MODE_XOR = 2, MODE_MUL = 3 };",
        "struct Stats { int count; double sum; unsigned hash; };",
        "static void update_stats(struct Stats *st, const int *vals, int n, enum Mode mode) {",
        "    for (int i = 0; i < n; i++) {",
        "        st->count++;",
        "        st->sum += (double)vals[i];",
        "        switch (mode) {",
        "        case MODE_ADD: st->hash += (unsigned)vals[i]; break;",
        "        case MODE_XOR: st->hash ^= (unsigned)vals[i]; break;",
        "        case MODE_MUL:",
        "        default: st->hash = st->hash * 31u + (unsigned)vals[i]; break;",
        "        }",
        "    }",
        "}",
        "static int rec_sum(const int *vals, int n) {",
        "    if (n <= 0) return 0;",
        "    return vals[0] + rec_sum(vals + 1, n - 1);",
        "}",
        *functions,
        "int main(void) {",
        "    unsigned char data[64];",
        "    int nums[5] = {3, -1, 7, 12, 4};",
        "    struct Stats st = {0};",
        f"    update_stats(&st, nums, 5, (enum Mode){1 + (first % 3)});",
        '    printf("stats %d %.2f %u %d %d\\n", st.count, st.sum, st.hash, rec_sum(nums, 5), isdigit(\'7\') != 0);',
        *calls,
        "    return 0;",
        "}",
        "",
    ])


def main(argv=None):
    parser = argparse.ArgumentParser(prog="umig c-rust", description=__doc__)
    parser.add_argument("sources", nargs="*", type=Path, help="C files or flat source directories")
    parser.add_argument("--out", required=True, type=Path, help="new Cargo project directory")
    parser.add_argument("--tests", action="append", type=Path, default=[], help="C test driver with main(void)")
    parser.add_argument("--compare", action="store_true", help="compare original and translated program output and exit")
    parser.add_argument("--trusted", action="store_true", help="allow native execution of trusted C and Rust programs")
    parser.add_argument("--no-build", action="store_true", help="emit sources only, without compilation or execution")
    parser.add_argument("--c-abi", action="store_true", help="also emit an opt-in C-ABI bridge crate (ffi/) and header (include/migrated.h)")
    parser.add_argument("--frontend", choices=("auto", "clang", "pycparser"), default="auto", help="C frontend parser (default: auto)")
    parser.add_argument("--compile-commands", type=Path, help="optional compile_commands.json for include/define flags")
    parser.add_argument("--memory", choices=("typed", "flat", "hybrid"), default="typed",
                        help="typed: slices, structs and owned blocks; flat: one checked byte array; hybrid: per-function partition via analysis_bridge")
    parser.add_argument("--long-bytes", type=int, choices=(4, 8),
                        help="with --memory flat: size of a C long, so that every host writes the same crate (default: as on this host)")
    parser.add_argument("--verify-abi-layout", action="store_true",
                        help="probe C and Rust #[repr(C)] struct layouts with native compilers and fail closed on mismatch")
    parser.add_argument("--analysis", action="store_true",
                        help="run static points-to and interval analysis bridge and record static_analysis in report.json")
    parser.add_argument("--verify-functions", action="store_true",
                        help="run formal per-function equivalence verification sidecar (umig-lir-v1 / Z3)")
    parser.add_argument("--sign-cert", action="store_true",
                        help="emit a signed hybrid Ed25519 certificate verifiable with `umig verify-cert`")
    parser.add_argument("--cert-key", type=Path, default=None,
                        help="optional Ed25519 private key PEM used with --sign-cert")
    parser.add_argument("--random", metavar="FIRST:LAST", help="compare a generated batch of seeded C byte kernels")
    args = parser.parse_args(argv)
    try:
        if args.random:
            if args.sources or args.tests or args.no_build:
                parser.error("--random requires a build and generates its own source")
            first, last = map(int, args.random.split(":"))
            with TemporaryDirectory() as tmp:
                path = Path(tmp) / "batch.c"
                path.write_text(batch(first, last), encoding="utf-8")
                report = migrate(path, args.out, compare=True, trusted=args.trusted, memory=args.memory,
                                 verify_abi_layout=args.verify_abi_layout, analysis=args.analysis)
                if args.verify_functions or args.sign_cert:
                    maybe_verify_and_sign(
                        args.out, "c", "rust",
                        source_files=[path],
                        verify_functions=args.verify_functions,
                        sign_cert=args.sign_cert,
                        cert_key=args.cert_key,
                        report=report,
                    )
            print(f"{last - first} seeded kernels matched")
        else:
            if not args.sources:
                parser.error("provide at least one C source file or directory")
            report = migrate(args.sources, args.out, tests=args.tests, compare=args.compare,
                             trusted=args.trusted, build=not args.no_build, c_abi=args.c_abi, long_bytes=args.long_bytes,
                             frontend=args.frontend, compile_commands=args.compile_commands, memory=args.memory,
                             verify_abi_layout=args.verify_abi_layout, analysis=args.analysis)
            if args.verify_functions or args.sign_cert:
                maybe_verify_and_sign(
                    args.out, "c", "rust",
                    source_files=collect_c_sources(args.sources),
                    verify_functions=args.verify_functions,
                    sign_cert=args.sign_cert,
                    cert_key=args.cert_key,
                    report=report,
                )
        print(f"{report['status']} - Cargo {report['kind']}, {len(report['functions'])} functions in {args.out}")
        return 0
    except (OSError, ValueError, RouteError) as exc:
        print(f"C to Rust migration rejected: {exc}", file=sys.stderr)
        return 1
