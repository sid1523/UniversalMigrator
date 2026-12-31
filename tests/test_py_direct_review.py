"""Differential regressions from the review of Phase 7: every program must behave as in CPython on each target."""
from __future__ import annotations

import subprocess
import sys

import pytest

from compiler_pipeline.py_direct import Unsupported, translate
from test_py_direct_stdlib import _enabled_targets, _run_target

SAME = {
    'loops and continue': '''\
def main() -> None:
    n = 6
    for i in range(n):
        if i % 2: continue
        print(i)
    for i in range(n, 0, -2):
        if i == 4: continue
        print(i)
    for i in range(0, n, 3):
        for j in range(i):
            if j == 1: continue
            if j == 4: break
            print(i, j)
        else: print("no break")
    i = 0
    while i < 5:
        i += 1
        if i == 3: continue
        try:
            if i == 4: continue
            print("w", i)
        finally: print("fin", i)
    print([k for k in range(n) if k != 2], sum(k for k in range(0, 10, 4)))
    for i, c in enumerate("abc"):
        if c == "b": continue
        print(i, c)
    for i in range(3): i += 10; print(i)
main()
''',
    'finally': '''\
def f() -> None:
    try: print("a")
    finally: raise ValueError("from finally")
def g(k: int) -> int:
    x = 1
    try:
        x = 2
        return x
    finally:
        x = 3
        print("x", x)
def h() -> None:
    try: raise KeyError("k")
    except KeyError: raise
    finally: print("h")
def main() -> None:
    try: f()
    except ValueError as e: print(e)
    print(g(1))
    try: h()
    except LookupError as e: print("L", e)
    try: print("body")
    except ValueError: print("no")
    else: print("else")
    finally: print("end")
main()
''',
    'iterators left early': '''\
def main() -> None:
    it = iter([1, 2, 3, 4])
    for v in it:
        if v == 2: break
    print(list(it))
    z = zip([1, 2, 3], [4, 5, 6])
    for a, b in z:
        if a == 1: break
    print(list(z))
    e = enumerate("abc")
    print(next(e))
    for i, c in e:
        print(i, c)
        break
    print(next(e))
main()
''',
    'caches': '''\
from functools import lru_cache, cache
calls = 0
@lru_cache(maxsize=None)
def fib(n: int) -> int:
    global calls
    calls += 1
    return n if n < 2 else fib(n - 1) + fib(n - 2)
@cache
def sq(x: int) -> int:
    print("sq", x)
    return x * x
def main() -> None:
    print(fib(20), calls)
    print(sq(3), sq(3))
main()
''',
    'class attributes of subclasses': '''\
class A:
    k = 1
    def show(self) -> str: return "A" + str(self.k)
class B(A):
    k = 2
class C(B): pass
def main() -> None:
    xs: list[A] = [A(), B(), C()]
    for x in xs: print(x.show(), x.k)
    B.k = 20
    for x in xs: print(x.k)
main()
''',
    'sums, next and repr': '''\
def main() -> None:
    none: list[float] = []
    print(sum(none), sum([0.1] * 10), sum([1e16, 1.0, -1e16]), sum([0.5], 1))
    xs = [4, 2, 0, 1]
    print(next(8 // x for x in xs), next((i for i, x in enumerate(xs) if x == 9), -1))
    print(repr("\\u200b\\ue000\\xad\\x85\\u3000\\U0001f600\\u00e9"))
    try: print(5.5 % 0)
    except ZeroDivisionError as e: print(type(e).__name__)   # its text differs between Python 3.12 and 3.13
main()
''',
}

# (program, part of the reason, targets)
ALL = ("javascript", "rust", "cpp")
REFUSED = [
    ("n = 1\ng = (n * v for v in [1, 2])\nn = 10\nprint(list(g))\n", "not used up at once", ALL),
    ("def f(x: int) -> int:\n    print(x)\n    return x\nfor v in (f(i) for i in range(3)):\n    print(v)\n", "not used up at once", ALL),
    ("class A:\n    @classmethod\n    def make(cls) -> 'A': return cls()\nclass B(A): pass\nB.make()\n", "which subclass", ALL),
    ("class A:\n    @classmethod\n    def what(cls) -> str: return cls.name()\n    @staticmethod\n    def name() -> str: return 'a'\n"
     "class B(A):\n    @staticmethod\n    def name() -> str: return 'b'\nprint(B.what())\n", "which subclasses replace", ALL),
    ("class E(Exception):\n    def __str__(self) -> str: return 'custom'\ntry:\n    raise E('x')\nexcept E as e:\n    print(e)\n", "of its own", ("rust",)),
    ("print(())\n", "empty tuple", ("rust",)),
    ("def f(n: int) -> int: return f(n + 1)\ntry:\n    f(0)\nexcept RecursionError:\n    print('deep')\n", "RecursionError", ("rust", "cpp")),
]


@pytest.mark.parametrize("target", _enabled_targets())
@pytest.mark.parametrize("name", SAME)
def test_program_behaves_as_in_cpython(name: str, target: str) -> None:
    source = SAME[name]
    want = subprocess.run([sys.executable, "-X", "utf8", "-c", source], capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    got = _run_target(source, target)
    assert (got.returncode, got.stdout) == (0, want.stdout), got.stderr


@pytest.mark.parametrize(("source", "why", "targets"), REFUSED, ids=[r[1].replace(" ", "-") for r in REFUSED])
def test_what_would_differ_is_refused(source: str, why: str, targets: tuple[str, ...]) -> None:
    for target in targets:
        with pytest.raises(Unsupported, match=why):
            translate(source, target)
