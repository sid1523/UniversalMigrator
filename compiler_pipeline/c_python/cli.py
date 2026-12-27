"""CLI for `umig c-python` (C11 -> standalone Python 3)."""
from __future__ import annotations

import argparse
from collections.abc import Sequence
import json
from pathlib import Path
import random
import sys
from tempfile import TemporaryDirectory

from compiler_pipeline.c_python import (
    RouteError,
    VALID_DATA_MODELS,
    migrate,
)


def _gen_random_c(seed: int) -> str:
    rng = random.Random(seed)
    a = rng.randint(-50, 50)
    b = rng.randint(1, 20)
    mask = rng.getrandbits(32)
    shift = rng.randint(1, 15)
    mode = rng.randint(0, 3)
    fill = rng.randint(1, 200)
    return f"""#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef struct {{
    int x;
    int y;
}} Pair;

static uint32_t mix(uint32_t v, int n) {{
    for (int i = 0; i < n; i++) {{
        v = (v ^ (v >> {shift})) * 2654435761u + (uint32_t)i;
    }}
    return v;
}}

static long score(Pair p, long bonus) {{
    long total = (long)p.x * 3L + (long)p.y;
    switch ({mode}) {{
    case 0:
        total += bonus;
    case 1:
        total += 7L;
        break;
    case 2:
        total -= bonus;
        break;
    default:
        total = total ^ bonus;
        break;
    }}
    return total;
}}

int main(void) {{
    int a = {a};
    int b = {b};
    Pair p = {{ .y = b, .x = a }};
    uint32_t m = mix({mask}u, 5);
    uint8_t buf[8];
    uint8_t copy[8];
    memset(buf, {fill}, 8);
    memcpy(copy, buf, 8);
    char text[32];
    strncpy(text, "hello", 31);
    text[31] = '\\0';
    strncat(text, "_world", 4);
    printf("%+d %d %ld %#x %08X %d %s\\n", a / b, a % b, score(p, 5L), m & 0xFFFFu, m, memcmp(buf, copy, 8), text);
    putchar('!');
    putchar('\\n');
    return 0;
}}
"""


def _parse_defines(raw: Sequence[str]) -> dict[str, str]:
    defines: dict[str, str] = {}
    for item in raw:
        if "=" in item:
            k, v = item.split("=", 1)
            defines[k] = v
        else:
            defines[item] = ""
    return defines


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="umig c-python", description=__doc__)
    parser.add_argument("sources", nargs="*", type=Path, help="C source file(s), entry first")
    parser.add_argument("--out", "-o", type=Path, help="Output directory (must not already exist)")
    parser.add_argument("-I", "--include-dir", dest="include_dirs", action="append", type=Path, default=[], help="Extra header search directory")
    parser.add_argument("-D", "--define", dest="defines", action="append", default=[], help="Preprocessor define NAME or NAME=VALUE")
    parser.add_argument("--data-model", choices=VALID_DATA_MODELS, default="host", help="Assumed C ABI for long (default: host gcc)")
    parser.add_argument("--no-build", action="store_true", help="Skip CPython syntax check gate")
    parser.add_argument("--compare", action="store_true", help="Build original with gcc and compare stdout and exit code")
    parser.add_argument("--check-stderr", action="store_true", help="Also compare stderr during --compare")
    parser.add_argument("--arg", dest="run_args", action="append", default=[], help="Command-line argument passed to both programs during --compare")
    parser.add_argument("--stdin", dest="stdin_text", default=None, help="Input text passed to stdin during --compare (use @path to read a file)")
    parser.add_argument("--trusted", action="store_true", help="Authorize executing compiled binaries")
    parser.add_argument("--library", action="store_true", help="Emit library target without main()")
    parser.add_argument("--export", action="append", default=[], help="Exported symbol(s) in library mode")
    parser.add_argument("--no-trap-ub", action="store_true", help="Omit runtime UB guards for 64-bit INT_MIN / -1")
    parser.add_argument("--random", metavar="FIRST:LAST", help="Run seeded random differential suite")
    args = parser.parse_args(argv)

    if args.random:
        if not args.trusted:
            print("--random executes generated binaries and requires --trusted", file=sys.stderr)
            return 2
        try:
            low, high = map(int, args.random.split(":", 1))
        except ValueError:
            print(f"invalid --random range: {args.random!r} (expected FIRST:LAST)", file=sys.stderr)
            return 2
        for seed in range(low, high):
            with TemporaryDirectory(prefix=f"umig-rand-{seed}-") as tmp:
                source = Path(tmp) / f"rand_{seed}.c"
                source.write_text(_gen_random_c(seed), encoding="utf-8")
                try:
                    migrate(
                        [source],
                        Path(tmp) / "out",
                        compare=True,
                        trusted=True,
                        data_model=args.data_model,
                        trap_ub=not args.no_trap_ub,
                    )
                except RouteError as exc:
                    print(f"seed {seed} FAILED: {exc}", file=sys.stderr)
                    return 1
        print(json.dumps({"target": "python", "range": args.random, "passed": max(0, high - low), "status": "tested-only"}))
        return 0

    if not args.sources or args.out is None:
        parser.error("sources and --out are required unless --random is used")

    compare_runs = None
    if args.run_args or args.stdin_text is not None:
        stdin_payload: str | bytes = ""
        if args.stdin_text is not None:
            if args.stdin_text.startswith("@"):
                stdin_payload = Path(args.stdin_text[1:]).read_bytes()
            else:
                stdin_payload = args.stdin_text
        compare_runs = [{"args": args.run_args, "stdin": stdin_payload}]

    try:
        result = migrate(
            args.sources,
            args.out,
            build=not args.no_build,
            compare=args.compare,
            trusted=args.trusted,
            library=args.library,
            exports=args.export,
            include_dirs=args.include_dirs,
            defines=_parse_defines(args.defines),
            data_model=args.data_model,
            trap_ub=not args.no_trap_ub,
            compare_runs=compare_runs,
            compare_stderr=args.check_stderr,
        )
    except RouteError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
