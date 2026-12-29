"""Live differential tests for compiler-backed Python 3 -> all 7 targets (`umig py-migrate`)."""
from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.py_target import TARGETS, RouteError, migrate
from compiler_pipeline.py_target.cli import main as py_migrate_main
from compiler_pipeline.routes.node_toolchain import find_node, find_typescript
from compiler_pipeline.routes.roslyn_toolchain import find_csc
from universal_migrator.schemas import validate_against_schema
from universal_migrator.strangle_exec import execute_strangle_plan
from universal_migrator.strangle_plan import build_strangle_plan


def _ready_targets() -> list[str]:
    ready: list[str] = []
    if shutil.which("gcc") or shutil.which("clang"):
        ready.append("c")
    if shutil.which("g++") or shutil.which("clang++"):
        ready.append("cpp")
    if shutil.which("javac"):
        ready.append("java")
    if shutil.which("rustc"):
        ready.append("rust")
    if shutil.which("dotnet") or find_csc() is not None:
        ready.append("csharp")
    try:
        find_node()
        ready.append("javascript")
        find_typescript()
        ready.append("typescript")
    except (ValueError, RuntimeError):
        pass
    return [t for t in TARGETS if t in ready]


READY = _ready_targets()


class PyTargetRouteTests(unittest.TestCase):
    def _run_diff(self, source: str, targets: list[str] | None = None, extra_files: dict[str, str] | None = None, fallback: str = "none") -> None:
        for target in (targets if targets is not None else READY):
            with self.subTest(target=target):
                with TemporaryDirectory(prefix=f"umig-py-t-{target}-") as tmp:
                    root = Path(tmp)
                    entry = root / "app.py"
                    entry.write_text(source, encoding="utf-8")
                    paths = [entry]
                    for rel, content in (extra_files or {}).items():
                        p = root / rel
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_text(content, encoding="utf-8")
                        paths.append(p)
                    out = root / "out"
                    rep = migrate(paths, out, target=target, build=True, compare=True, trusted=True, fallback=fallback)
                    self.assertEqual(validate_against_schema(rep, "py-target-v1"), [])
                    self.assertEqual(rep["status"], "tested-only")
                    self.assertFalse(rep["proof"])
                    self.assertTrue(rep["comparison"]["matched"])
                    self.assertTrue((out / "report.json").is_file())

    def test_match_walrus_sets_dicts_and_fstrings_all_targets(self):
        code = """
def classify(n: int) -> str:
    match n:
        case 0:
            return "zero"
        case 1 | 2:
            return "small"
        case x if x > 10:
            return "big"
        case _:
            return "mid"

def main() -> None:
    xs: list[int] = [1, 2, 3, 4]
    if (n := len(xs)) > 2:
        print(n)
    print(classify(0), classify(2), classify(5), classify(20))

    s: set[int] = {1, 2, 2, 3}
    s.add(4)
    s.discard(2)
    s.discard(99)
    print(len(s), 1 in s, 2 in s)

    d: dict[str, int] = {"a": 10}
    v1: int = d.setdefault("a", 99)
    v2: int = d.setdefault("b", 20)
    print(v1, v2, d["b"])

    num: int = 255
    print(f"{num:x} {num:X} {num:04x} {13:b} {3.14159:.2f}")

main()
"""
        self._run_diff(code, fallback="uir")

    def test_enum_dataclass_inheritance_nested_lambda_and_try_finally(self):
        code = """
from dataclasses import dataclass
from enum import Enum

class Status(Enum):
    OK = 1
    ERR = 2

@dataclass
class Base:
    x: int

def make_score(base: int) -> int:
    def add_offset(v: int) -> int:
        return v + base
    mul2 = lambda k: k * 2
    return add_offset(mul2(5))

def with_cleanup(n: int) -> int:
    acc: int = 0
    try:
        acc = n + 1
    finally:
        acc += 10
    return acc

def main() -> None:
    print(Status.OK.value, Status.ERR.value)
    b: Base = Base(7)
    print(b.x)
    print(make_score(3))
    print(with_cleanup(5))

main()
"""
        self._run_diff(code)

    def test_tuple_returns_stdlib_helpers_and_math(self):
        code = """
import json
import math

def pair_sum_diff(a: int, b: int) -> tuple[int, int]:
    return (a + b, a - b)

def main() -> None:
    s, d = pair_sum_diff(19, 7)
    print(s, d)
    print("hello_world".removeprefix("hello_").removesuffix("ld"))
    print("42".zfill(5), "-7".zfill(4))
    print("hello world".title(), "pYTHON".capitalize())
    print(math.gcd(12, 18), math.isqrt(20), math.comb(6, 2), math.perm(5, 2))
    print(json.dumps([1, 2, 3]))
    b: bytes = bytes([65, 66, 255])
    print(b.decode("utf-8") if b[2] < 128 else b.hex(":"))

main()
"""
        self._run_diff(code, fallback="uir")

    def test_multifile_project_and_library_mode(self):
        app = """
from helper import scaled_add

def main() -> None:
    print(scaled_add(3, 4, 10))

main()
"""
        helper = """
def scaled_add(a: int, b: int, k: int) -> int:
    return (a + b) * k
"""
        self._run_diff(app, extra_files={"helper.py": helper})

        with TemporaryDirectory(prefix="umig-py-lib-") as tmp:
            lib = Path(tmp) / "mathmod.py"
            lib.write_text("def triple(x: int) -> int:\n    return x * 3\n", encoding="utf-8")
            for target in READY:
                with self.subTest(target=target):
                    out = Path(tmp) / f"out_{target}"
                    rep = migrate([lib], out, target=target, build=True, library=True)
                    self.assertEqual(rep["status"], "compiled")
                    self.assertFalse(rep["proof"])

    def test_source_error_rejected(self):
        with TemporaryDirectory(prefix="umig-py-err-") as tmp:
            bad = Path(tmp) / "bad.py"
            bad.write_text("def broken(:\n    pass\n", encoding="utf-8")
            out = Path(tmp) / "out"
            with self.assertRaises(RouteError):
                migrate([bad], out, target="cpp", build=True)
            rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep["status"], "source_error")

    def test_cli_random_across_targets(self):
        for target in ("cpp", "rust", "java", "javascript"):
            if target in READY:
                with self.subTest(target=target):
                    self.assertEqual(py_migrate_main(["--to", target, "--random", "0:3", "--trusted"]), 0)

    def test_strangle_plan_and_exec_python_targets(self):
        with TemporaryDirectory(prefix="umig-py-strangle-") as tmp:
            repo = Path(tmp) / "proj"
            repo.mkdir()
            (repo / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "0.1.0"\n[project.scripts]\ncalc = "calc:add_one"\n', encoding="utf-8")
            (repo / "calc.py").write_text("def add_one(x: int) -> int:\n    return x + 1\n", encoding="utf-8")
            for target in ("cpp", "java", "javascript"):
                if target not in READY:
                    continue
                with self.subTest(target=target):
                    plan = build_strangle_plan(repo, target_language=target)
                    self.assertTrue(plan["steps"])
                    self.assertIn(f"umig py-migrate --to {target}", plan["steps"][0]["suggested_route"])
                    out = Path(tmp) / f"out_{target}"
                    rep = execute_strangle_plan(repo, out, target_language=target)
                    self.assertEqual(rep["status"], "completed", rep)
                    self.assertEqual(rep["steps"][0]["status"], "migrated")


if __name__ == "__main__":
    unittest.main()
