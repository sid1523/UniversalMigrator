"""Direct C++17 backend (Phase 7.3) parity tests against CPython."""
from __future__ import annotations

import ast
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from compiler_pipeline.py_direct.cpp import Cpp
from compiler_pipeline.py_direct.types import Unsupported
from compiler_pipeline.py_direct.walker import Walker

GPP = shutil.which("g++")
REPO_ROOT = Path(__file__).resolve().parent.parent
HOLDOUT_DIR = REPO_ROOT / "benchmarks" / "regression_holdout_v1" / "python"


def _translate_cpp(source: str) -> str:
    return Cpp(Walker(ast.parse(source), "cpp").build()).program()


def _run_both(source: str) -> tuple[subprocess.CompletedProcess[str], subprocess.CompletedProcess[str]]:
    py = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", source],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    cpp_code = _translate_cpp(source)
    with tempfile.TemporaryDirectory() as tmp:
        src_path = Path(tmp) / "prog.cpp"
        exe_path = Path(tmp) / ("prog.exe" if sys.platform == "win32" else "prog")
        src_path.write_text(cpp_code, encoding="utf-8")
        comp = subprocess.run(
            [GPP, "-std=c++17", "-O1", str(src_path), "-o", str(exe_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
            check=False,
        )
        if comp.returncode != 0:
            raise AssertionError(f"g++ failed (rc={comp.returncode}):\n{comp.stderr}\n")
        cpp = subprocess.run(
            [str(exe_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
    return py, cpp


def _compile_and_run_cpp(source: str) -> subprocess.CompletedProcess[str]:
    cpp_code = _translate_cpp(source)
    with tempfile.TemporaryDirectory() as tmp:
        src_path = Path(tmp) / "prog.cpp"
        exe_path = Path(tmp) / ("prog.exe" if sys.platform == "win32" else "prog")
        src_path.write_text(cpp_code, encoding="utf-8")
        comp = subprocess.run(
            [GPP, "-std=c++17", "-O1", str(src_path), "-o", str(exe_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
            check=False,
        )
        if comp.returncode != 0:
            raise AssertionError(f"g++ failed (rc={comp.returncode}):\n{comp.stderr}\n")
        return subprocess.run(
            [str(exe_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )


@unittest.skipUnless(GPP, "g++ is required")
class TestPyDirectCpp(unittest.TestCase):
    def assertMatchesCPython(self, source: str) -> None:  # noqa: N802
        py, cpp = _run_both(source)
        self.assertEqual(
            (cpp.returncode, cpp.stdout, cpp.stderr),
            (py.returncode, py.stdout, py.stderr),
            f"\n--- CPYTHON (rc={py.returncode}) ---\nOUT: {py.stdout!r}\nERR: {py.stderr!r}\n"
            f"--- C++17 (rc={cpp.returncode}) ---\nOUT: {cpp.stdout!r}\nERR: {cpp.stderr!r}",
        )

    def test_determinism(self) -> None:
        src = (
            "def add(a: int, b: int) -> int:\n"
            "    return a + b\n"
            "print(add(2, 3))\n"
        )
        self.assertEqual(_translate_cpp(src), _translate_cpp(src))

    def test_arithmetic_div_mod_shifts_pow_round(self) -> None:
        self.assertMatchesCPython(
            """
print(7 // 2, -7 // 2, 7 // -2, -7 // -2)
print(7 % 3, -7 % 3, 7 % -3, -7 % -3)
print(1 << 10, 1024 >> 3, -17 >> 2, ~0, ~5, ~-6)
print(2 ** 10, 0 ** 0, (-3) ** 3, (-3) ** 2, pow(2, 10, 1000))
print(round(2.5), round(3.5), round(-2.5), round(-3.5))
print(repr(round(-0.1)), repr(round(-0.0, 2)), repr(round(2.675, 2)), repr(round(1.005, 2)))
print(repr(float('nan')), repr(float('inf')), repr(float('-inf')), repr(-0.0), repr(1.0), repr(1e20), repr(1e-6))
print(7.5 // 2.0, -7.5 // 2.0, 7.5 % 2.0, -7.5 % 2.0)
try:
    print(1 << -1)
except ValueError as e:
    print("shift_err:", e)
try:
    print(1 // 0)
except ZeroDivisionError as e:
    print("div0:", e)
"""
        )

    def test_int_overflow_traps_exit_70(self) -> None:
        cpp = _compile_and_run_cpp(
            """
x = 9223372036854775807
print(x + 1)
"""
        )
        self.assertEqual(cpp.returncode, 70, f"stderr={cpp.stderr!r}")
        self.assertIn("migrated program stopped:", cpp.stderr)

    def test_negative_int_pow_traps_exit_70(self) -> None:
        cpp = _compile_and_run_cpp(
            """
x = 2
y = -3
print(x ** y)
"""
        )
        self.assertEqual(cpp.returncode, 70, f"stderr={cpp.stderr!r}")
        self.assertIn("migrated program stopped:", cpp.stderr)

    def test_strings_unicode_fstrings_and_count(self) -> None:
        self.assertMatchesCPython(
            """
s = "héllo 🌍!"
print(len(s), s[0], s[1], s[6], s[-1], s[1:7], s[::-1])
print("abc".count(""), "abc".count("", 10), "abc".count("", 2, 1), "aaaa".count("aa"))
print("hello world".find("wo"), "hello world".rfind("o"), "hello world".index("lo"))
print("  hi  ".strip(), "xxhiyy".lstrip("x"), "xxhiyy".rstrip("y"))
print("a,b,c".split(","), "a,b,c".rsplit(",", 1), "a  b\\tc".split())
print("a\\nb\\r\\nc\\n".splitlines())
print("-".join(["x", "y", "z"]))
print("banana".replace("a", "o", 2), "abc".replace("", "-"))
print("hello".startswith("he"), "hello".startswith("lo", 3), "hello".endswith("lo"))
print("hi".ljust(5, "."), "hi".rjust(5, "."), "hi".center(5, "."), "-7".zfill(4))
print("hELLo".upper(), "hELLo".lower(), "hELLo".capitalize(), "hi there".title(), "AbC".swapcase(), "AbC".casefold())
print("123".isdigit(), "abc".isalpha(), "a1".isalnum(), " \\t\\n".isspace(), "AB".isupper(), "ab".islower())
print("a:b:c".partition(":"), "a:b:c".rpartition(":"))
print("pre_x".removeprefix("pre_"), "x_suf".removesuffix("_suf"))
print("a\\tb\\tcc".expandtabs(4))
print(ord("é"), chr(0x1F30D), ord("🌍"))
print(f"{False:>6}", f"{True:>6}", f"{42:05d}", f"{3.14159:.2f}", f"{1234567:,}", f"{255:#x}", f"{'hi':*^6}")
"""
        )

    def test_bytes_lists_dicts_sets_deques_tuples(self) -> None:
        self.assertMatchesCPython(
            """
from collections import Counter, defaultdict, deque

b = b"hi\\x00\\xff"
print(len(b), b[0], b[-1], b.hex(), b[:2], repr(b))
print(b"caf\\xc3\\xa9".decode("utf-8"), "café".encode("utf-8").hex())
bmap = {b"a": 1, b"b": 2}
print(bmap[b"a"], b"b" in bmap)

xs = [1, 2, 3, 4]
alias = xs
alias.append(5)
print(xs, xs[1:4], xs[::-1])
print(xs.pop(1), xs)
xs.insert(0, 99)
xs.reverse()
print(xs, xs.count(99), xs.index(99))

d = {"b": 2, "a": 1, "c": 3}
print(list(d.keys()), list(d.values()), list(d.items()))
print(d.get("z", 9), d.setdefault("d", 4), d.pop("a"))
d2 = {"x": 10}
print(d | d2)
try:
    for k in d:
        d["new"] = 99
except RuntimeError as e:
    print("mut_dict:", e)

c = Counter(["a", "b", "a", "c", "a", "b"])
print(c["a"], c["z"], c.total(), c.most_common(2))
dd = defaultdict(list)
dd["k"].append(7)
print(dd["k"])

s1 = {1, 2, 3}
s2 = {2, 3, 4}
print(len(s1 | s2), len(s1 & s2), len(s1 - s2), len(s1 ^ s2), s1.issubset(s1 | s2), s1.isdisjoint({5}))

q = deque([1, 2, 3])
q.appendleft(0)
q.append(4)
q.rotate(1)
print(q.popleft(), q.pop(), list(q))

t = (1, "a", True)
print(t[0], t[1], t[2], repr((42,)))
vt = tuple([10, 20, 30]) + tuple([40])
print(len(vt), vt[2], vt[1:3], vt.index(30), vt.count(20))
"""
        )

    def test_classes_inheritance_dataclasses_enums_exceptions_closures(self) -> None:
        self.assertMatchesCPython(
            """
from dataclasses import dataclass, field
from enum import Enum

class Base:
    count: int = 0
    def __init__(self, x: int) -> None:
        self.x = x
        Base.count += 1
    def show(self) -> str:
        return f"B({self.x})"

class Sub(Base):
    def __init__(self, x: int, y: int) -> None:
        super().__init__(x)
        self.y = y
    def show(self) -> str:
        return super().show() + f"+S({self.y})"

s = Sub(1, 2)
fn = s.show
print(fn(), isinstance(s, Base), isinstance(s, Sub), Base.count)

@dataclass(frozen=True, order=True)
class Point:
    x: int
    y: int

@dataclass
class Bag:
    items: list[int] = field(default_factory=list)
    total: int = 0
    def __post_init__(self) -> None:
        self.total = sum(self.items)

p1 = Point(1, 2)
p2 = Point(1, 3)
print(p1 < p2, p1 == Point(1, 2), repr(p1))
print(sorted([Point(2, 0), Point(1, 5), Point(1, 2)]))
b = Bag([1, 2, 3, 4])
print(b.total, repr(b))

class Color(Enum):
    RED = 1
    GREEN = 2

c = Color.RED
print(c.name, c.value, Color(2), Color["RED"])

class AppError(ValueError):
    pass

def risky(n: int) -> int:
    if n < 0:
        raise AppError("neg")
    if n == 0:
        raise ZeroDivisionError("zero")
    return 10 // n

for n in (-1, 0, 2):
    try:
        print("ok", risky(n))
    except AppError as e:
        print("app", e, repr(e))
    except ZeroDivisionError as e:
        print("div", e)
    finally:
        print("fin", n)

def make_acc(start: int):
    total = start
    def add(x: int) -> int:
        nonlocal total
        total += x
        return total
    return add

acc = make_acc(10)
print(acc(3), acc(4), acc(-2))
"""
        )

    def test_math_and_prelude_modules(self) -> None:
        self.assertMatchesCPython(
            """
import bisect
import functools
import heapq
import itertools
import math

print(f"{math.sqrt(2.0):.10f}", f"{math.pi:.10f}", f"{math.e:.10f}", f"{math.tau:.10f}")
print(math.floor(2.7), math.ceil(2.1), math.trunc(-2.9), math.isqrt(1000000))
print(math.gcd(48, 18), math.lcm(12, 18), math.factorial(6), math.comb(6, 2), math.perm(6, 2))
print(math.isnan(math.nan), math.isinf(math.inf), math.isfinite(1.0), math.isclose(1.0, 1.0 + 1e-10))
print(f"{math.hypot(3.0, 4.0):.1f}", f"{math.copysign(1.0, -2.0):.1f}", f"{math.log(8.0, 2.0):.1f}")

h: list[int] = []
heapq.heappush(h, 5)
heapq.heappush(h, 1)
heapq.heappush(h, 3)
print(heapq.heappop(h), heapq.heappop(h), heapq.heappop(h))
arr = [4, 2, 7, 1, 9]
heapq.heapify(arr)
print(heapq.nlargest(2, arr), heapq.nsmallest(2, arr))

sorted_arr = [1, 3, 3, 7]
print(bisect.bisect_left(sorted_arr, 3), bisect.bisect_right(sorted_arr, 3))
bisect.insort(sorted_arr, 4)
print(sorted_arr)

print(functools.reduce(lambda a, b: a + b, [1, 2, 3, 4], 10))
print(list(itertools.accumulate([1, 2, 3, 4])))
print(list(itertools.chain([1, 2], [3, 4])))
"""
        )

    def test_yield_raises_unsupported(self) -> None:
        with self.assertRaises(Unsupported):
            _translate_cpp(
                """
def gen(n: int):
    for i in range(n):
        yield i
print(list(gen(3)))
"""
            )

    def test_regression_holdout_benchmarks(self) -> None:
        paths = sorted(HOLDOUT_DIR.glob("*.py"))
        self.assertEqual(len(paths), 4)
        for p in paths:
            with self.subTest(benchmark=p.name):
                self.assertMatchesCPython(p.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
