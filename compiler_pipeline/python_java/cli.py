"""CLI for `umig python-java` (Python 3 -> Java 17)."""
from __future__ import annotations

import random

from compiler_pipeline.python_java import ROUTE
from compiler_pipeline.routes.engine_route import run_cli


def _gen_random_python_java(seed: int) -> str:
    rng = random.Random(seed)
    a = rng.randint(-50, 50)
    b = rng.randint(1, 20)
    c = rng.randint(0, 12)
    mode = rng.randint(0, 3)
    s1 = rng.randint(1, 5)
    s2 = rng.randint(3, 8)
    word = rng.choice(("alpha", "beta", "gamma", "delta"))
    sep = rng.choice((":", "-", "::"))
    return f"""from dataclasses import dataclass
import math

@dataclass(order=True)
class Pair:
    x: int
    y: int = 1

def classify(n: int) -> int:
    match n:
        case 0:
            return 10
        case 1 | 2:
            return 20
        case _:
            return 30

def with_fin(v: int) -> int:
    acc: int = 0
    try:
        acc = v * 2
        if v < 0:
            return -v
        return acc + 3
    finally:
        print("fin", acc)

def main() -> None:
    a: int = {a}
    b: int = {b}
    q, r = divmod(a, b)
    print(q, r, a // b, a % b)
    print("fmt", "{{:+d}} {{:04x}} {{:,d}}".format(a, abs(a) + 16, 1234567 + b))
    print("dbg", f"{{a=}}")
    print("base", bin(a), oct(a), hex(a), a.bit_length(), a.bit_count())
    p1: Pair = Pair(a, b)
    p2: Pair = Pair(a)
    p3: Pair = Pair(a, b)
    print("dc", p1 == p3, p1 == p2, p2 < p1, p1 <= p3)
    print("cls", classify({mode}), with_fin(a))
    s: set[int] = {{{s1}, {s2}, {s1}}}
    s.add(9)
    print("set", len(s), {s1} in s, 99 in s)
    d: dict[str, int] = {{"k": {a}}}
    d2 = d.copy()
    d2.update({{"m": {b}}})
    print("dict", d2.setdefault("k", 1), d2.setdefault("n", {c}), len(d), len(d2))
    w = "{word}"
    print("str", w.center(9, "*"), w.ljust(7, "."), w.rjust(7, "0"), w.swapcase())
    p, m, t = f"{{w}}{sep}tail".partition("{sep}")
    print("part", p, m, t)
    print("math", math.factorial({c}), pow(b, 5, 1000000007), math.prod([1, 2, 3, {b}]))
    try:
        int("nope", 16)
    except ValueError:
        print("ve")
    try:
        xs: list[int] = [1, 2]
        print(xs[{b + 5}])
    except IndexError:
        print("ie")

main()
"""


def main(argv: list[str] | None = None) -> int:
    return run_cli(
        ROUTE,
        argv,
        prog="umig python-java",
        description=__doc__,
        targets=("java",),
        generate=_gen_random_python_java,
        suffix=".py",
    )


if __name__ == "__main__":
    raise SystemExit(main())
