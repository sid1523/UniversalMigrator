"""CLI for `umig py-migrate` (Python 3 -> C11, C++17, Java 17, Rust, C#, JS, TS)."""
from __future__ import annotations

import random

from compiler_pipeline.py_target import ROUTE, TARGETS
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
    return run_cli(ROUTE, argv, prog="umig py-migrate", description=__doc__, targets=TARGETS,
                   generate=_gen_random_python, suffix=".py")


if __name__ == "__main__":
    raise SystemExit(main())
