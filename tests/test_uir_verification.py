"""Opt-in typed UIR proofs and publication boundaries."""
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from universal_migrator.uir import Lit, Return, T_I64
from universal_migrator.uir.pipeline import main, migrate_source

HAS_Z3 = importlib.util.find_spec("z3") is not None
IDENTITY = "def ident(x: int) -> int:\n    return x + 0\n"


class OptInTests(unittest.TestCase):
    def test_missing_solver_never_falls_back_to_cache(self):
        with patch.dict(sys.modules, {"universal_migrator.uir.verification": None}):
            self.assertIn("ident", migrate_source(IDENTITY, "python", "python"))
            with self.assertRaisesRegex(ValueError, "z3-solver"):
                migrate_source(IDENTITY, "python", "python", contracts={})

    def test_manifest_validation_and_protection(self):
        with TemporaryDirectory() as tmp:
            src, spec, out = (Path(tmp) / s for s in ("in.py", "spec.json", "out.py"))
            src.write_text(IDENTITY)
            args = [str(src), "--contracts", str(spec), "--to", "python", "--force", "-o"]
            with contextlib.redirect_stderr(io.StringIO()):
                for raw in ("{}", "null", '{"ident": {}, "ident": {}}'):
                    spec.write_text(raw)
                    self.assertEqual(main([*args, str(out)]), 2)
                    self.assertFalse(out.exists())
                spec.write_text('{"ident":{}}')
                self.assertEqual(main([*args, str(spec)]), 2)
                self.assertEqual(spec.read_text(), '{"ident":{}}')


@unittest.skipUnless(HAS_Z3, "install .[smt]")
class VerificationTests(unittest.TestCase):
    def test_cli_invoice(self):
        root = Path(__file__).resolve().parents[1] / "examples" / "uir_project"
        spec = root / "pricing.contracts.json"
        with TemporaryDirectory() as tmp:
            out, report = Path(tmp) / "pricing.py", Path(tmp) / "report.json"
            args = [str(root / "pricing.py"), "--library", "--export", "total", "--to", "python",
                    "--contracts", str(spec), "--check", "--report", str(report), "-o", str(out)]
            self.assertEqual(main(args), 0)
            doc = json.loads(report.read_text())
            self.assertEqual(doc["fidelity"], "unverified")
            self.assertEqual(doc["contracts_digest"], hashlib.sha256(spec.read_bytes()).hexdigest())
            self.assertEqual(doc["output_digest"], hashlib.sha256(out.read_bytes()).hexdigest())
            row = doc["verification"]["functions"]["total"]
            self.assertIn("optimizer preserves result", row["after"]["proved"])
            self.assertIn("nonzero divisor", row["before"]["proved"])
            self.assertEqual(main([*args, "--no-opt", "--force"]), 0)
            self.assertFalse(json.loads(report.read_text())["verification"]["optimizer_checked"])

    def test_counterexample_withholds_output_and_report(self):
        with TemporaryDirectory() as tmp:
            src, out, report = (Path(tmp) / s for s in ("in.py", "out.py", "report.json"))
            src.write_text(IDENTITY.replace("+ 0", "+ 1"))
            out.write_text("old")
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(main([str(src), "--to", "python", "--force", "--verify-uir",
                                       "-o", str(out), "--report", str(report)]), 2)
            self.assertIn("x=9223372036854775807", err.getvalue())
            self.assertEqual(out.read_text(), "old")
            self.assertFalse(report.exists())

    def test_optimizer_change_with_weak_postcondition(self):
        def corrupt(mod):
            mod.functions[0].body = [Return(Lit(T_I64, 0))]

        with patch("universal_migrator.uir.verification.optimize_uir", corrupt):
            with self.assertRaisesRegex(ValueError, "optimizer preserves result"):
                migrate_source(IDENTITY, "python", "python", contracts={"ident": {"ensures": ["True"]}})

    def test_no_vacuity_or_spec_execution(self):
        for spec in ({"unknown": {}}, {"ident": {"require": []}}, {"ident": {"requires": "x > 0"}},
                     {"ident": {"requires": ["x > 0", "x < 0"]}},
                     {"ident": {"requires": ["result == 1"]}}, {"ident": {"ensures": ["x + 1"]}},
                     {"ident": {"ensures": ["__import__('sys').exit()"]}},
                     {"ident": {"ensures": ["result == x + 1"]}}):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                migrate_source(IDENTITY, "python", "python", contracts=spec)

    def test_typed_frontends(self):
        for lang, src in {
            "c": "int add(int x,int y){return x+y;}",
            "cpp": "int add(int x,int y){return x+y;}",
            "java": "class A { static int add(int x,int y){return x+y;} }",
            "csharp": "class A { static int add(int x,int y){return x+y;} }",
            "rust": "fn add(x: i32, y: i32) -> i32 { x+y }",
        }.items():
            with self.subTest(lang=lang):
                spec = {"add": {"requires": ["0 <= x <= 100", "0 <= y <= 100"], "ensures": ["result == x+y"]}}
                migrate_source(src, lang, "python", contracts=spec)
                with self.assertRaisesRegex(ValueError, "i32 range"):
                    migrate_source(src, lang, "python", contracts={})

    def test_calls_must_prove_preconditions(self):
        src = """def inc(x: int) -> int:
    return x + 1
def caller(y: int) -> int:
    if y < 10:
        return inc(y)
    return y
"""
        spec = {"inc": {"requires": ["x < 10"]}, "caller": {"ensures": ["result >= y"]}}
        migrate_source(src, "python", "rust", contracts=spec)
        with self.assertRaisesRegex(ValueError, "inc requires.*y=10"):
            migrate_source(src.replace("y < 10", "y <= 10"), "python", "rust", contracts=spec)

    @unittest.skipUnless(shutil.which("node") and shutil.which("tsc"), "Node and TypeScript required")
    def test_ecma_frontends(self):
        for lang, signature in (("javascript", "(x)"), ("typescript", "(x: number): number")):
            src = f"export function ident{signature} {{ return x - 0; }}"   # x + 0 could join text
            migrate_source(src, lang, "python", contracts={"ident": {"ensures": ["result == x"]}})

    def test_checked_min_abs_and_list_read(self):
        src = "def f(xs: list[int]) -> int: return min(100, abs(xs[0]))"
        with self.assertRaisesRegex(ValueError, r"xs\[0\]=-9223372036854775808"):
            migrate_source(src, "python", "python", contracts={"f": {"requires": ["len(xs) > 0"]}})
        with self.assertRaisesRegex(ValueError, "unsupported"):
            migrate_source("def f(xs: list[int]) -> int:\n    xs[0] = 1\n    return 1",
                           "python", "python", contracts={})

    def test_unsolved_obligation_stops_migration(self):
        import z3
        with patch.object(z3.Solver, "check", return_value=z3.unknown):
            with self.assertRaisesRegex(ValueError, "inconclusive"):
                migrate_source(IDENTITY, "python", "python", contracts={})

    def test_bounds_and_short_circuit(self):
        src = """def f(xs: list[int], i: int) -> bool:
    return i >= 0 and i < len(xs) and xs[i] > 0
"""
        migrate_source(src, "python", "python", contracts={})
        with self.assertRaisesRegex(ValueError, "index in bounds"):
            migrate_source(src.replace("i < len", "i <= len"), "python", "python", contracts={})
        migrate_source("def f(xs: list[int], i: int) -> int: return xs[i]", "python", "python",
                       contracts={"f": {"requires": ["0 <= i < len(xs)"]}})

    def test_guarded_division_and_reassignment(self):
        src = """def f(x: int) -> int:
    y = 1
    if x != 0:
        y = 9 // x
    return y
"""
        migrate_source(src, "python", "python", contracts={"f": {"ensures": ["x != -2 or result == -5"]}})
        with self.assertRaisesRegex(ValueError, "nonzero divisor"):
            migrate_source(src.replace("x != 0", "x != 1"), "python", "python", contracts={})
        migrate_source("int f(int x){return 9/x;}", "c", "python",
                       contracts={"f": {"requires": ["x == -2"], "ensures": ["result == -4"]}})

    def test_unsupported_or_partial_bodies_fail_closed(self):
        for body in ("if x > 0: return x", "while x > 0: x -= 1\n    return x",
                     "return f(x)", "print(x)\n    return x"):
            with self.subTest(body=body), self.assertRaises(ValueError):
                migrate_source(f"def f(x: int) -> int:\n    {body}", "python", "python", contracts={})

    def test_repository_withholds_good_files(self):
        with TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "src", Path(tmp) / "out"
            src.mkdir()
            (src / "a.py").write_text(IDENTITY)
            (src / "b.py").write_text(IDENTITY.replace("+ 0", "+ 1"))
            args = [str(src), "--repo-tree", "--from", "python", "--to", "python", "--verify-uir", "-o", str(out)]
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(args), 2)
            self.assertFalse(out.exists())
            (src / "b.py").write_text(IDENTITY)
            self.assertEqual(main(args), 0)
            self.assertTrue((out / "a.py").is_file())
