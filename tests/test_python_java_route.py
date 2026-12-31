"""Live differential tests for compiler-backed Python 3 -> Java 17 (`umig python-java`)."""
from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.flagship_cert import manifest_from_route_report
from compiler_pipeline.py_target import migrate as py_migrate
from compiler_pipeline.python_java import RouteError, migrate
from compiler_pipeline.python_java.cli import main as python_java_main
from universal_migrator.cli import main as umig_main
from universal_migrator.schemas import validate_against_schema
from universal_migrator.strangle_exec import execute_strangle_plan
from universal_migrator.strangle_plan import build_strangle_plan

_ROOT = Path(__file__).resolve().parents[1]
_UNSEEN = ("ledger.py", "lru.py", "primes.py", "stats.py")
_NEW_DIR = _ROOT / "benchmarks" / "python_java_new"
_SUITE_DIR = _ROOT / "benchmarks" / "python_java_suite"


@unittest.skipUnless(shutil.which("javac"), "needs JDK 17+ javac")
class PythonJavaRouteTests(unittest.TestCase):
    def test_unseen_python_to_java_matches_cpython(self):
        for name in _UNSEEN:
            src = _ROOT / "benchmarks" / "unseen" / name
            with self.subTest(program=name), TemporaryDirectory(prefix="umig-pj-unseen-") as tmp:
                out = Path(tmp) / "out"
                rep = migrate([src], out, build=True, compare=True, trusted=True)
                self.assertEqual(validate_against_schema(rep, "python-java-v1"), [])
                self.assertEqual(rep["status"], "tested-only")
                self.assertFalse(rep["proof"])
                self.assertTrue(rep["comparison"]["matched"])
                self.assertEqual(rep["files"], ["Main.java"])
                self.assertTrue((out / "Main.java").is_file())
                self.assertTrue((out / "report.json").is_file())

    def test_new_python_benchmarks_match_cpython(self):
        programs = sorted(_NEW_DIR.glob("*.py"))
        self.assertEqual(len(programs), 10)
        for src in programs:
            with self.subTest(program=src.name), TemporaryDirectory(prefix="umig-pj-new-") as tmp:
                out = Path(tmp) / "out"
                rep = migrate([src], out, build=True, compare=True, trusted=True)
                self.assertEqual(validate_against_schema(rep, "python-java-v1"), [])
                self.assertEqual(rep["status"], "tested-only")
                self.assertFalse(rep["proof"])
                self.assertTrue(rep["comparison"]["matched"])

    def test_harder_python_suite_matches_cpython(self):
        programs = sorted(_SUITE_DIR.glob("*.py"))
        self.assertEqual(len(programs), 10)
        for src in programs:
            with self.subTest(program=src.name), TemporaryDirectory(prefix="umig-pj-suite-") as tmp:
                out = Path(tmp) / "out"
                rep = migrate([src], out, build=True, compare=True, trusted=True)
                self.assertEqual(validate_against_schema(rep, "python-java-v1"), [])
                self.assertEqual(rep["status"], "tested-only")
                self.assertFalse(rep["proof"])
                self.assertTrue(rep["comparison"]["matched"])

    def test_edge_cases_exceptions_and_multifile_project(self):
        edge_src = """
class Token:
    def __init__(self, v: int):
        self.v = v

class Finder:
    def find(self, x: int) -> int:
        return x * 2

def main() -> None:
    t1 = Token(5)
    t2 = Token(5)
    f = Finder()
    print("ref", t1 == t2, t1 == t1, f.find(7), "abc".find("b"))
    s = "hello world"
    print("unann", s.find("world"))
    low = -9223372036854775808
    print("min", f"{low:+d}", bin(low), oct(low), hex(low), low.bit_length(), low.bit_count())
    try:
        print(float("not-a-float"))
    except ValueError:
        print("flt-ok")

main()
"""
        with TemporaryDirectory(prefix="umig-pj-edge-") as tmp:
            p = Path(tmp) / "edge.py"
            p.write_text(edge_src, encoding="utf-8")
            rep = migrate([p], Path(tmp) / "out", build=True, compare=True, trusted=True)
            self.assertEqual(rep["status"], "tested-only")
            self.assertTrue(rep["comparison"]["matched"])
            # A number that needs more than 64 bits stops the program; no handler of the program may take it.
            for i, big in enumerate(("low // -1", "x + x + x", "x * 4")):
                p.write_text(f"def main():\n    x = 2 ** 62\n    low = -9223372036854775808\n    try:\n        print({big})\n    except Exception:\n        print('caught')\n    finally:\n        print('fin')\nmain()\n", encoding="utf-8")
                with self.assertRaisesRegex(RouteError, r"java=70(.|\n)*integer overflow"):
                    migrate([p], Path(tmp) / f"big{i}", build=True, compare=True, trusted=True)

        with TemporaryDirectory(prefix="umig-pj-mf-") as tmp:
            root = Path(tmp)
            (root / "models.py").write_text(
                "from dataclasses import dataclass\n\n"
                "@dataclass(order=True)\n"
                "class Score:\n"
                "    points: int\n"
                "    bonus: int = 0\n",
                encoding="utf-8",
            )
            (root / "helpers.py").write_text(
                "from models import Score\n\n"
                "def describe(s: Score) -> str:\n"
                "    return '{}:{:02d}'.format(s.points, s.bonus)\n",
                encoding="utf-8",
            )
            (root / "app.py").write_text(
                "from models import Score\n"
                "from helpers import describe\n\n"
                "def main() -> None:\n"
                "    a = Score(10)\n"
                "    b = Score(10, 5)\n"
                "    print(describe(a), describe(b), a < b, a == Score(10, 0))\n\n"
                "main()\n",
                encoding="utf-8",
            )
            rep = migrate([root / "app.py", root / "helpers.py", root / "models.py"], root / "out", build=True, compare=True, trusted=True)
            self.assertEqual(rep["status"], "tested-only")
            self.assertTrue(rep["comparison"]["matched"])

    def test_py_migrate_java_shares_same_pipeline(self):
        src = _ROOT / "benchmarks" / "unseen" / "ledger.py"
        with TemporaryDirectory(prefix="umig-pj-shared-") as tmp:
            out_a = Path(tmp) / "out_a"
            out_b = Path(tmp) / "out_b"
            rep_a = migrate([src], out_a, build=True, compare=True, trusted=True)
            rep_b = py_migrate([src], out_b, target="java", build=True, compare=True, trusted=True)
            self.assertEqual(validate_against_schema(rep_a, "python-java-v1"), [])
            self.assertEqual(validate_against_schema(rep_b, "py-target-v1"), [])
            self.assertEqual(rep_a["status"], "tested-only")
            self.assertEqual(rep_b["status"], "tested-only")
            self.assertEqual(
                (out_a / "Main.java").read_text(encoding="utf-8"),
                (out_b / "Main.java").read_text(encoding="utf-8"),
            )

    def test_source_error_and_unsupported_construct_refused(self):
        with TemporaryDirectory(prefix="umig-pj-err-") as tmp:
            bad = Path(tmp) / "bad.py"
            bad.write_text("def broken(:\n    pass\n", encoding="utf-8")
            out_bad = Path(tmp) / "out_bad"
            with self.assertRaises(RouteError):
                migrate([bad], out_bad, build=True)
            rep_bad = json.loads((out_bad / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep_bad["status"], "source_error")
            self.assertRegex(rep_bad["errors"][0], r"bad\.py:1:")

            cases = (
                ("eval.py", "x = eval('1 + 1')\nprint(x)\n", r"eval\.py:1:"),
                ("bad_spec.py", "x = 7\nprint(f'{x:#x}')\n", r"bad_spec\.py:2:"),
                ("tup_idx.py", "def f(es: list[tuple[int, int]]) -> int:\n    for e in es:\n        return e[0]\n    return 0\nprint(f([]))\n", r"tup_idx\.py:\d+:"),
                ("fin_break.py", "for i in range(3):\n    try:\n        break\n    finally:\n        print(i)\n", r"fin_break\.py:3:"),
                ("bad_dc.py", "from dataclasses import dataclass\n@dataclass\nclass P:\n    x: int\n    y: int\nprint(P(1))\n", r"bad_dc\.py:6:"),
            )
            for fname, src, pattern in cases:
                with self.subTest(case=fname):
                    p = Path(tmp) / fname
                    p.write_text(src, encoding="utf-8")
                    out = Path(tmp) / f"out_{fname}"
                    with self.assertRaises(RouteError):
                        migrate([p], out, build=True)
                    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
                    self.assertEqual(rep["status"], "rejected")
                    self.assertRegex(rep["errors"][0], pattern)

    def test_cli_library_random_strangle_and_cert(self):
        with TemporaryDirectory(prefix="umig-pj-cli-") as tmp:
            lib = Path(tmp) / "mathmod.py"
            lib.write_text("def triple(x: int) -> int:\n    return x * 3\n", encoding="utf-8")
            out_lib = Path(tmp) / "out_lib"
            self.assertEqual(umig_main(["python-java", str(lib), "--library", "--out", str(out_lib)]), 0)
            rep_lib = json.loads((out_lib / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(validate_against_schema(rep_lib, "python-java-v1"), [])
            self.assertEqual(rep_lib["status"], "compiled")

            self.assertEqual(python_java_main(["--random", "0:10", "--trusted"]), 0)

            repo = Path(tmp) / "proj"
            repo.mkdir()
            (repo / "pyproject.toml").write_text(
                '[project]\nname = "demo"\nversion = "0.1.0"\n[project.scripts]\ncalc = "calc:add_one"\n',
                encoding="utf-8",
            )
            (repo / "calc.py").write_text("def add_one(x: int) -> int:\n    return x + 1\n", encoding="utf-8")
            plan = build_strangle_plan(repo, target_language="java")
            self.assertIn("umig python-java", plan["steps"][0]["suggested_route"])
            out_strangle = Path(tmp) / "strangle"
            srep = execute_strangle_plan(repo, out_strangle, target_language="java")
            self.assertEqual(srep["status"], "completed", srep)
            step_dir = Path(srep["steps"][0]["output_dir"])
            step_report = json.loads((step_dir / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(step_report["schema"], "python-java-v1")
            manifest = manifest_from_route_report("calc", step_report, step_dir)
            self.assertIn("report.json", manifest["artifacts"])


if __name__ == "__main__":
    unittest.main()
