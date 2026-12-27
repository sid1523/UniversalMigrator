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
            self.assertTrue(rep_bad["errors"])

            unsup = Path(tmp) / "unsup.py"
            unsup.write_text("x = eval('1 + 1')\nprint(x)\n", encoding="utf-8")
            out_unsup = Path(tmp) / "out_unsup"
            with self.assertRaises(RouteError):
                migrate([unsup], out_unsup, build=True)
            rep_unsup = json.loads((out_unsup / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep_unsup["status"], "rejected")
            self.assertTrue(rep_unsup["errors"])

    def test_cli_library_random_strangle_and_cert(self):
        with TemporaryDirectory(prefix="umig-pj-cli-") as tmp:
            lib = Path(tmp) / "mathmod.py"
            lib.write_text("def triple(x: int) -> int:\n    return x * 3\n", encoding="utf-8")
            out_lib = Path(tmp) / "out_lib"
            self.assertEqual(umig_main(["python-java", str(lib), "--library", "--out", str(out_lib)]), 0)
            rep_lib = json.loads((out_lib / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(validate_against_schema(rep_lib, "python-java-v1"), [])
            self.assertEqual(rep_lib["status"], "compiled")

            self.assertEqual(python_java_main(["--random", "0:2", "--trusted"]), 0)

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
