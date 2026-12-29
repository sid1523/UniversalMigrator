"""Phase 7.1 tests: typed frontend capabilities and fail-closed refusals on dynamic/monkey-patching code."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from compiler_pipeline.py_direct import Unsupported, translate

NODE = shutil.which("node")


def _run_both(source: str) -> tuple[subprocess.CompletedProcess[str], subprocess.CompletedProcess[str]]:
    py = subprocess.run([sys.executable, "-X", "utf8", "-c", source], capture_output=True, text=True, encoding="utf-8", timeout=15, check=False)
    js_code = translate(source, "javascript")
    with tempfile.TemporaryDirectory() as tmp:
        js_path = Path(tmp) / "prog.js"
        js_path.write_text(js_code, encoding="utf-8")
        js = subprocess.run([NODE, str(js_path)], capture_output=True, text=True, encoding="utf-8", timeout=15, check=False)
    return py, js


class TestPyDirectRefusals(unittest.TestCase):
    def assertRefused(self, source: str, needle: str = "") -> None:  # noqa: N802
        with self.assertRaises(Unsupported) as ctx:
            translate(source, "javascript")
        if needle:
            self.assertIn(needle.lower(), str(ctx.exception).lower())

    def test_refuses_dynamic_eval_exec_and_introspection(self) -> None:
        for fn, src in (
            ("eval", "print(eval('1 + 2'))"),
            ("exec", "exec('x = 1')"),
            ("compile", "c = compile('1 + 2', '<s>', 'eval')"),
            ("__import__", "m = __import__('math')"),
            ("setattr", "class A:\n    def __init__(self):\n        self.x = 1\na = A()\nsetattr(a, 'x', 2)"),
            ("delattr", "class A:\n    def __init__(self):\n        self.x = 1\na = A()\ndelattr(a, 'x')"),
            ("getattr", "class A:\n    def __init__(self):\n        self.x = 1\na = A()\nprint(getattr(a, 'x'))"),
            ("globals", "print(globals())"),
            ("locals", "def f():\n    return locals()\nprint(f())"),
            ("vars", "class A:\n    pass\nprint(vars(A()))"),
        ):
            with self.subTest(fn=fn):
                self.assertRefused(src, fn)

    def test_refuses_monkey_patching(self) -> None:
        self.assertRefused(
            """
class A:
    def f(self) -> int:
        return 1

A.f = lambda self: 2
""",
            "monkey-patching",
        )
        self.assertRefused(
            """
class A:
    pass

A.extra = 1
""",
            "monkey-patching",
        )
        self.assertRefused(
            """
class A:
    pass
class B:
    pass
a = A()
a.__class__ = B
""",
        )
        self.assertRefused(
            """
class A:
    def __init__(self) -> None:
        self.x = 1
a = A()
a.__dict__["x"] = 2
""",
        )
        self.assertRefused(
            """
import math
math.sqrt = lambda x: 0.0
""",
        )


@unittest.skipUnless(NODE, "node is required")
class TestPyDirectFrontendFeatures(unittest.TestCase):
    def assertMatchesCPython(self, source: str) -> None:  # noqa: N802
        py, js = _run_both(source)
        self.assertEqual(py.returncode, 0, f"CPython failed: {py.stderr}")
        self.assertEqual(
            (js.returncode, js.stdout, js.stderr),
            (py.returncode, py.stdout, py.stderr),
            f"\n--- CPYTHON ---\n{py.stdout!r}\n--- NODE ---\nrc={js.returncode} out={js.stdout!r} err={js.stderr!r}",
        )

    def test_classes_inheritance_and_declared_class_var_mutation(self) -> None:
        self.assertMatchesCPython(
            """
class Counter:
    count: int = 0
    def __init__(self, step: int) -> None:
        self.step = step
    def bump(self) -> int:
        Counter.count += self.step
        return Counter.count

class DoubleCounter(Counter):
    def __init__(self, step: int) -> None:
        super().__init__(step * 2)
    def label(self) -> str:
        return f"step={self.step}"

c = Counter(1)
d = DoubleCounter(3)
print(c.bump(), d.bump(), d.label(), Counter.count)
"""
        )

    def test_dataclasses_frozen_order_and_post_init(self) -> None:
        self.assertMatchesCPython(
            """
from dataclasses import dataclass, field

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
b = Bag([1, 2, 3])
print(b.total, repr(b))
"""
        )

    def test_exceptions_hierarchy_try_finally(self) -> None:
        self.assertMatchesCPython(
            """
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
"""
        )

    def test_closures_nonlocal_and_generators(self) -> None:
        self.assertMatchesCPython(
            """
def make_acc(start: int):
    total = start
    def add(x: int) -> int:
        nonlocal total
        total += x
        return total
    return add

acc = make_acc(10)
print(acc(3), acc(4))

def squares(n: int):
    for i in range(n):
        yield i * i

def chained(n: int):
    yield -1
    yield from squares(n)

print(list(chained(5)))
"""
        )


if __name__ == "__main__":
    unittest.main()
