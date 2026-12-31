"""Phase 7.2 tests: direct Rust 2021 backend semantics, safety, determinism, and holdout benchmarks."""
from __future__ import annotations

import ast
from concurrent.futures import ThreadPoolExecutor
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from compiler_pipeline.native_tools import msvc_rust_env, rust_linker_available
from compiler_pipeline.py_direct.rust import Rust
from compiler_pipeline.py_direct.types import Unsupported
from compiler_pipeline.py_direct.walker import Walker

REPO_ROOT = Path(__file__).resolve().parent.parent
HOLDOUT_DIR = REPO_ROOT / "benchmarks" / "regression_holdout_v1" / "python"


def _emit_rust(source: str) -> str:
    return Rust(Walker(ast.parse(source), "rust").build()).program()


def _assert_safe_rust(tc: unittest.TestCase, code: str) -> None:
    tc.assertTrue(code.startswith("#![forbid(unsafe_code)]"), "missing #![forbid(unsafe_code)] header")
    body = code.replace("#![forbid(unsafe_code)]", "")
    tc.assertIsNone(re.search(r"\bunsafe\s*[{\(a-z]", body), "found unsafe construct in generated Rust")


def _compile_and_run_rust(source: str) -> tuple[str, subprocess.CompletedProcess[str]]:
    code = _emit_rust(source)
    with tempfile.TemporaryDirectory() as tmp:
        rs_path = Path(tmp) / "prog.rs"
        exe_path = Path(tmp) / ("prog.exe" if os.name == "nt" else "prog")
        rs_path.write_text(code, encoding="utf-8")
        comp = subprocess.run(
            ["rustc", "--edition=2021", "-C", "debuginfo=0", str(rs_path), "-o", str(exe_path)],
            env=msvc_rust_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
            check=False,
        )
        if comp.returncode != 0:
            raise AssertionError(f"rustc failed (rc={comp.returncode}):\n{comp.stderr}\n--- SNIPPET ---\n{code[-2000:]}")
        run = subprocess.run(
            [str(exe_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
            check=False,
        )
    return code, run


def _run_both(source: str) -> tuple[str, subprocess.CompletedProcess[str], subprocess.CompletedProcess[str]]:
    with ThreadPoolExecutor(max_workers=2) as pool:
        py_fut = pool.submit(
            subprocess.run,
            [sys.executable, "-X", "utf8", "-c", source],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
            check=False,
        )
        rs_fut = pool.submit(_compile_and_run_rust, source)
        py = py_fut.result()
        code, rs = rs_fut.result()
    return code, py, rs


@unittest.skipUnless(rust_linker_available(), "rustc + linker required")
class TestPyDirectRust(unittest.TestCase):
    def assertMatchesCPython(self, source: str) -> str:  # noqa: N802
        code, py, rs = _run_both(source)
        _assert_safe_rust(self, code)
        self.assertEqual(
            (rs.returncode, rs.stdout, rs.stderr),
            (py.returncode, py.stdout, py.stderr),
            f"\n--- CPYTHON ---\nrc={py.returncode} out={py.stdout!r} err={py.stderr!r}"
            f"\n--- RUST ---\nrc={rs.returncode} out={rs.stdout!r} err={rs.stderr!r}",
        )
        return code

    def test_determinism(self) -> None:
        src = """
def add(a: int, b: int) -> int:
    return a + b

d = {"b": 2, "a": 1, "c": 3}
print(add(2, 3), list(d.keys()))
"""
        a = _emit_rust(src)
        b = _emit_rust(src)
        self.assertEqual(a, b)
        _assert_safe_rust(self, a)

    def test_arithmetic_divmod_shifts_pow_round(self) -> None:
        self.assertMatchesCPython(
            """
print(7 // 3, -7 // 3, 7 // -3, -7 // -3)
print(7 % 3, -7 % 3, 7 % -3, -7 % -3)
print(divmod(-7, 3), divmod(7, -3))
print(1 << 10, 1024 >> 3, (-8) >> 1, (-1) >> 100)
print(2 ** 10, (-3) ** 3, pow(2, 10, 1000))
print(repr(1.0), repr(-0.0), repr(float("inf")), repr(float("-inf")), repr(float("nan")))
print(repr(1e-5), repr(1e-4), repr(1e15), repr(1e16))
print(round(2.5), round(3.5), round(-2.5), round(-3.5), round(-0.5))
print(repr(round(-0.0, 2)), repr(round(2.675, 2)), repr(round(1234.0, -2)))
try:
    print(1 << -1)
except ValueError as e:
    print("shift_err:", e)
try:
    print(10 // 0)
except ZeroDivisionError as e:
    print("div_err:", e)
"""
        )

    def test_int_overflow_traps_exit_70(self) -> None:
        src = """
x = 9223372036854775807
print(x + 1)
"""
        code, rs = _compile_and_run_rust(src)
        _assert_safe_rust(self, code)
        self.assertEqual(rs.returncode, 70, f"expected trap exit 70, got {rs.returncode}: {rs.stderr!r}")
        self.assertTrue(rs.stderr.startswith("migrated program stopped:"), f"unexpected stderr: {rs.stderr!r}")

    def test_strings_unicode_and_fstrings(self) -> None:
        self.assertMatchesCPython(
            """
s = "café🚀!"
print(len(s), s[0], s[3], s[4], s[-1], s[1:5], s[::-1])
print("abc".count("", 10), "abc".count("", 0), "banana".count("na"), "banana".count("na", 3))
print("  hi  ".strip(), "xxhixx".lstrip("x"), "xxhixx".rstrip("x"))
print("a,,b,c".split(","), "a  b\tc".split(), "a,b,c".rsplit(",", 1))
print("a\\nb\\r\\nc\\r".splitlines())
print("-".join(["x", "y", "z"]))
print("a-b-c".replace("-", "+", 1), "abc".replace("", "-"))
print("hello".find("ll"), "hello".rfind("l"), "hello".startswith("he"), "hello".endswith("lo"))
print("abc".ljust(6, "."), "abc".rjust(6, "."), "abc".center(6, "."), "abc".center(7, "."), "-42".zfill(5))
print("hELLo".upper(), "hELLo".lower(), "hELLo".capitalize(), "hello world".title(), "AbC".swapcase(), "AbC".casefold())
print("123".isdigit(), "abc".isalpha(), "a1".isalnum(), "   ".isspace(), "AB".isupper(), "ab".islower(), "123".isdecimal(), "123".isnumeric())
print("a=b=c".partition("="), "a=b=c".rpartition("="))
print("foobar".removeprefix("foo"), "foobar".removesuffix("bar"))
print("a\\tb\\tc".expandtabs(4))
print(b"hi".hex(), "café".encode("utf-8").decode("utf-8"))
print(ord("🚀"), chr(128640))
print(f"{False:>6}|", f"{True}", f"{42:05d}", f"{-42:+06d}", f"{3.14159:.2f}", f"{1234567:,}")
print(f"{255:#x}", f"{255:#X}", f"{10:b}", f"{8:o}", f"{0.25:.1%}")
"""
        )

    def test_bytes_lists_dicts_sets_deques_tuples(self) -> None:
        self.assertMatchesCPython(
            """
from collections import Counter, defaultdict, deque

b1 = b"abc"
b2 = bytes([97, 98, 99])
print(b1 == b2, b1[0], b1[1:], b1 + b"d", b1 * 2, b1.hex())
bmap = {b"k1": 10, b"k2": 20}
bset = {b"k1", b"k2", b"k1"}
print(bmap[b"k1"], len(bset), b"k2" in bset)

xs = [1, 2, 3]
alias = xs
alias.append(4)
print(xs, xs[1:3], xs[::-1], len(xs))
xs[1:3] = [20, 30, 40]
print(xs)
print(xs.pop(), xs.pop(0), xs)
xs.insert(1, 99)
xs.reverse()
print(xs)

d = {"z": 1, "a": 2, "m": 3}
d["a"] = 20
d["b"] = 4
print(list(d.keys()), list(d.values()), list(d.items()))
print(d.get("missing", -1), d.setdefault("x", 99), d.pop("z"))

c = Counter(["a", "b", "a", "c", "a", "b"])
print(c["a"], c["missing"], c.total(), c.most_common(2))
dd: defaultdict[str, list[int]] = defaultdict(list)
dd["nums"].append(1)
dd["nums"].append(2)
print(dd["nums"], dd["empty"])

dq = deque([1, 2, 3])
dq.appendleft(0)
dq.append(4)
dq.rotate(2)
print(dq.popleft(), dq.pop(), list(dq))

s1 = {1, 2, 3}
s2 = {2, 3, 4}
print(sorted(s1 | s2), sorted(s1 & s2), sorted(s1 - s2), sorted(s1 ^ s2))
print(s1.issubset(s1 | s2), s1.isdisjoint({9}))

t = (1, "hi", True)
print(t[0], t[1], t[2], t + (4, 5))
"""
        )

    def test_classes_inheritance_dataclasses_enums_exceptions_closures(self) -> None:
        self.assertMatchesCPython(
            """
from dataclasses import dataclass, field
from enum import Enum

class Animal:
    count: int = 0
    def __init__(self, name: str) -> None:
        self.name = name
        Animal.count += 1
    def speak(self) -> str:
        return self.name + ":..."

class Dog(Animal):
    def __init__(self, name: str, loud: bool) -> None:
        super().__init__(name)
        self.loud = loud
    def speak(self) -> str:
        base = super().speak()
        return base + ("WOOF" if self.loud else "woof")
    @property
    def tag(self) -> str:
        return f"dog:{self.name}"
    @staticmethod
    def kind() -> str:
        return "canine"
    @classmethod
    def label(cls) -> str:
        return "DogClass"

a: Animal = Dog("Rex", True)
d = Dog("Tiny", False)
print(a.speak(), isinstance(a, Dog), isinstance(a, Animal))
print(d.speak(), d.tag, Dog.kind(), Dog.label(), Animal.count)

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
pm = {p1: "one", p2: "two"}
print(p1 < p2, p1 == Point(1, 2), repr(p1), pm[Point(1, 2)])
b = Bag([1, 2, 3])
print(b.total, repr(b))

class Color(Enum):
    RED = 1
    GREEN = 2
    BLUE = 3

print(Color.RED, repr(Color.GREEN), Color(3).name, Color["RED"].value)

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
        print("app", e)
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
print(acc(3), acc(4))
"""
        )

    def test_system_exit(self) -> None:
        self.assertMatchesCPython(
            """
import sys
print("before")
sys.exit(3)
print("after")
"""
        )

    def test_math_and_prelude_modules(self) -> None:
        self.assertMatchesCPython(
            """
import math
import heapq
import bisect
import functools
import itertools

print(round(math.sqrt(9.0), 3), math.floor(2.9), math.ceil(2.1), math.trunc(-2.9))
print(math.isqrt(26), math.gcd(12, 18), math.lcm(4, 6), math.factorial(6), math.comb(6, 2), math.perm(5, 2))
print(math.isnan(math.nan), math.isinf(math.inf), math.isfinite(math.pi), math.isclose(0.1 + 0.2, 0.3))
print(round(math.sin(math.pi / 2), 6), round(math.cos(0.0), 6), round(math.log(math.e), 6))
print(round(math.tau, 6), round(math.hypot(3.0, 4.0), 6), round(math.copysign(5.0, -1.0), 1))

h: list[int] = []
for v in [5, 1, 8, 3]:
    heapq.heappush(h, v)
print(heapq.heappop(h), heapq.heappop(h), heapq.nsmallest(2, [9, 2, 7, 1]), heapq.nlargest(2, [9, 2, 7, 1]))

arr = [1, 3, 5, 7]
print(bisect.bisect_left(arr, 3), bisect.bisect_right(arr, 3))
bisect.insort(arr, 4)
print(arr)

print(functools.reduce(lambda a, b: a + b, [1, 2, 3, 4], 10))
print(list(itertools.accumulate([1, 2, 3, 4])))
print(list(itertools.chain([1, 2], [3, 4])))
"""
        )

    def test_generators_refused(self) -> None:
        with self.assertRaises(Unsupported):
            _emit_rust(
                """
def gen():
    yield 1
print(list(gen()))
"""
            )

    def test_holdout_benchmarks(self) -> None:
        files = sorted(HOLDOUT_DIR.glob("*.py"))
        self.assertEqual(len(files), 4, f"expected 4 holdout benchmarks, got {files}")
        for path in files:
            with self.subTest(benchmark=path.name):
                self.assertMatchesCPython(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
