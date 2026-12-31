"""Regression tests for the 7 known bugs in compiler_pipeline/py_direct/ (CPython vs Node)."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from compiler_pipeline.py_direct import translate

NODE = shutil.which("node")


def _run_both(source: str) -> tuple[subprocess.CompletedProcess[str], subprocess.CompletedProcess[str]]:
    py = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", source],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    js_code = translate(source, "javascript")
    with tempfile.TemporaryDirectory() as tmp:
        js_path = Path(tmp) / "prog.js"
        js_path.write_text(js_code, encoding="utf-8")
        js = subprocess.run(
            [NODE, str(js_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
    return py, js


@unittest.skipUnless(NODE, "node is required")
class TestPyDirectKnownBugs(unittest.TestCase):
    def assertMatchesCPython(self, source: str) -> None:  # noqa: N802
        py, js = _run_both(source)
        self.assertEqual(py.returncode, 0, f"CPython failed: {py.stderr}")
        self.assertEqual(
            (js.returncode, js.stdout, js.stderr),
            (py.returncode, py.stdout, py.stderr),
            f"\n--- SOURCE ---\n{source}\n--- CPYTHON ---\n{py.stdout!r}\n--- NODE ---\nrc={js.returncode} out={js.stdout!r} err={js.stderr!r}",
        )

    def test_bug1_bytes_dict_set_and_tuple_keys(self) -> None:
        self.assertMatchesCPython(
            """
d = {b"abc": 1, b"def": 2}
print(d[b"abc"])
print(d[b"def"])
print(b"abc" in d, b"xyz" in d)
s = {b"a", b"a", b"b"}
print(len(s), b"a" in s, b"c" in s)
td = {(b"a", 1): 10, (b"b", 2): 20}
print(td[(b"a", 1)], td[(b"b", 2)])
print((b"a", 1) in td, (b"a", 2) in td)
# Ensure str and bytes keys do not collide
t1 = {(b"97", 0): 1}
print(len(t1), t1[(b"97", 0)])
"""
        )

    def test_bug2_str_count_empty_past_end(self) -> None:
        self.assertMatchesCPython(
            """
print("abc".count("", 10))
print("abc".count("", 3))
print("abc".count("", 2, 1))
print("abc".count("", 0, -10))
print("abc".count("", -10, -5))
print("abc".count("", -10))
print("abc".count("", 0, 10))
print("".count("", 1))
print("".count("", 0))
print("".count("", 5, 10))
"""
        )

    def test_bug3_round_negative_zero_keeps_sign(self) -> None:
        self.assertMatchesCPython(
            """
print(repr(round(-0.0, -1)))
print(repr(round(-0.0, 0)))
print(repr(round(-0.0, 2)))
print(repr(round(-0.4, -1)))
print(repr(round(0.0, -1)))
print(repr(round(-0.0)))
"""
        )

    def test_bug4_final_and_unique_keep_class_attributes(self) -> None:
        self.assertMatchesCPython(
            """
from typing import final
from enum import Enum, unique

@final
class Config:
    VERSION: int = 5
    NAME: str = "app"
    LIMIT = 42

print(Config.VERSION, Config.NAME, Config.LIMIT)

@unique
class Color(Enum):
    RED = 1
    BLUE = 2

print(Color.RED.value, Color.BLUE.value)
"""
        )

    def test_bug5_bool_format_spec(self) -> None:
        self.assertMatchesCPython(
            """
print(repr(f"{False}"))
print(repr(f"{True}"))
print(repr(f"{False:}"))
print(repr(f"{False:>6}"))
print(repr(f"{True:<6}"))
print(repr(f"{False:06}"))
print(repr(f"{True:06}"))
print(repr(f"{False!s:>6}"))
"""
        )

    def test_bug6_nan_equality_in_containers(self) -> None:
        self.assertMatchesCPython(
            """
x = float("nan")
print(x == x)
print([x] == [x])
print((x,) == (x,))
print(x in [x])
print([x].count(x))
print({1: x} == {1: x})
print([[x]] == [[x]])
"""
        )

    def test_bug7_walker_state_does_not_leak_between_calls(self) -> None:
        from compiler_pipeline.py_direct.walker import Walker

        self.assertFalse(hasattr(Walker, "nested_functions"))
        self.assertFalse(hasattr(Walker, "lambdas"))

        src1 = """
def outer(x: int) -> int:
    def helper(y: int) -> int:
        return y + x
    return helper(1)

f = lambda z: z * 2
print(outer(10), f(5))
"""
        src2 = """
def outer(x: str) -> str:
    def helper(y: str) -> str:
        return y + x
    return helper("hi ")

f = lambda z: z + "!"
print(outer("there"), f("ok"))
"""
        self.assertMatchesCPython(src1)
        self.assertMatchesCPython(src2)

    def test_bug7_hash_is_nontrivial_and_consistent(self) -> None:
        from compiler_pipeline.py_direct.types import Unsupported

        with self.assertRaises(Unsupported):
            translate('print(hash("abc"))', "javascript")

        # Load the emitted runtime from a frozen dataclass that calls hash() inside __hash__.
        js_code = translate(
            """
from dataclasses import dataclass

@dataclass(frozen=True)
class Box:
    a: int
    b: str

b = Box(1, "x")
print(b in {b: 1}, b.__hash__() == b.__hash__())
print({b"a": 1}[b"a"])
""",
            "javascript",
        )
        probe = js_code + """
const checks = [
  py_hash(1n) === py_hash(1n),
  py_hash(1n) === py_hash(1.0),
  py_hash(true) === py_hash(1n),
  py_hash("abc") !== py_hash("def"),
  py_hash(py_bytes([97, 98, 99])) !== py_hash(py_bytes([100, 101, 102])),
  py_hash(py_tuple([1n, "a"])) !== py_hash(py_tuple([1n, "b"])),
  py_hash(42n) !== 0n,
  py_key(py_bytes([97])) !== py_key("b97"),
  py_key("abc") !== py_key(py_bytes([97, 98, 99])),
];
console.log(checks.join(","));
"""
        with tempfile.TemporaryDirectory() as tmp:
            js_path = Path(tmp) / "prog.js"
            js_path.write_text(probe, encoding="utf-8")
            js = subprocess.run([NODE, str(js_path)], capture_output=True, text=True, encoding="utf-8", timeout=15, check=False)
        self.assertEqual(js.returncode, 0, js.stderr)
        lines = js.stdout.strip().splitlines()
        self.assertEqual(lines[-1], ",".join(["true"] * 9))

    def test_bug7_py_input_works(self) -> None:
        source = """
a = input("prompt: ")
b = input("")
print(a, b)
"""
        py = subprocess.run([sys.executable, "-X", "utf8", "-c", source], input="hello\nworld\n", capture_output=True, text=True, encoding="utf-8", timeout=15, check=False)
        js_code = translate(source, "javascript")
        with tempfile.TemporaryDirectory() as tmp:
            js_path = Path(tmp) / "prog.js"
            js_path.write_text(js_code, encoding="utf-8")
            js = subprocess.run([NODE, str(js_path)], input="hello\nworld\n", capture_output=True, text=True, encoding="utf-8", timeout=15, check=False)
        self.assertEqual((js.returncode, js.stdout, js.stderr), (py.returncode, py.stdout, py.stderr))

    def test_subscript_and_attr_assignment_eval_rhs_first(self) -> None:
        self.assertMatchesCPython(
            """
def trace(label: str, val: int) -> int:
    print(label)
    return val

def trace_s(label: str) -> str:
    print(label)
    return label

table: dict[str, int] = {}
table[trace_s("lhs")] = trace("rhs", 42)
print(table["lhs"])

class Box:
    def __init__(self) -> None:
        self.x = 0

def get_box(b: Box) -> Box:
    print("attr_lhs")
    return b

box = Box()
get_box(box).x = trace("attr_rhs", 7)
print(box.x)

idx = 0
arr = [0, 0]
def bump_and_val() -> int:
    global idx
    idx = 1
    return 99

arr[idx] = bump_and_val()
print(arr)
"""
        )


if __name__ == "__main__":
    unittest.main()
