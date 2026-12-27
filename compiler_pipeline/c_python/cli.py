"""CLI for `umig c-python` (C11 -> standalone Python 3)."""
from __future__ import annotations

import random

from compiler_pipeline.c_python import ROUTE
from compiler_pipeline.routes.engine_route import run_cli


def _gen_random_c(seed: int) -> str:
    rng = random.Random(seed)
    a = rng.randint(-40, 40)
    b = rng.randint(1, 20)
    mask = rng.getrandbits(32)
    shift = rng.randint(1, 15)
    return f"""#include <stdint.h>
#include <stdio.h>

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

static int score(Pair p) {{
    return p.x * 3 + p.y;
}}

int main(void) {{
    int a = {a};
    int b = {b};
    Pair p = {{ a, b }};
    uint32_t m = mix({mask}u, 5);
    printf("%d %d %d %u\\n", a / b, a % b, score(p), m);
    return 0;
}}
"""


def main(argv: list[str] | None = None) -> int:
    return run_cli(
        ROUTE,
        argv,
        prog="umig c-python",
        description=__doc__,
        targets=("python",),
        generate=_gen_random_c,
        suffix=".c",
    )


if __name__ == "__main__":
    raise SystemExit(main())
