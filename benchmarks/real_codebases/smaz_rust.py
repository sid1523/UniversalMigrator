"""Replay the pinned Smaz vectors against the C original and its generated Cargo project."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from compiler_pipeline.c_rust import migrate

FIXTURE = ROOT / "validation/corpus/smaz/expected.json"


def driver(cases):
    """Test defined inputs only. On short writes the API specifies a length, not bytes."""
    lines = ['#include "smaz.h"', '#include <assert.h>', '#include <string.h>', '#include <stdio.h>',
             'int main(void) {']
    for number, case in enumerate(cases):
        operation = case["op"].split("_")[0]
        if operation not in ("compress", "decompress"):
            raise ValueError(operation)
        src = bytes.fromhex(case["input_hex"])
        size, expected = int(case["outlen"]), int(case["expected_len"])
        lines.extend(["    {", f"        char src[{max(1, len(src))}] = {{{','.join(map(str, src)) or '0'}}};",
                      f"        char dest[{max(1, size)}];",
                      f"        int n = smaz_{operation}(src, {len(src)}, dest, {size});",
                      f"        assert(n == {expected});"])
        if case.get("expected_hex"):
            raw = bytes.fromhex(case["expected_hex"])
            if len(raw) != expected or len(raw) > size:
                raise ValueError(f"invalid fixture {number}")
            lines.extend([f"        char want[{len(raw)}] = {{{','.join(map(str, raw))}}};",
                          "        assert(memcmp(dest, want, n) == 0);"])
        lines.extend([f'        printf("%d %d\\n", {number}, n);', "    }"])
    return "\n".join([*lines, "    return 0;", "}", ""])


def replay(source, destination, *, trusted=False):
    cases = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]
    with TemporaryDirectory() as tmp:
        tests = Path(tmp) / "vectors.c"
        tests.write_text(driver(cases), encoding="utf-8", newline="\n")
        report = migrate(source, destination, tests=tests, trusted=trusted)
    return len(cases), report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="pinned smaz.c with smaz.h alongside it")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--trusted", action="store_true", required=True, help="allow execution of these sources")
    args = parser.parse_args()
    count, result = replay(args.source, args.out, trusted=args.trusted)
    print(f"{count} Smaz cases matched in C and Rust ({result['status']})")
