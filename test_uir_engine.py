"""Regressions for dependency-driven inference and runtime API discovery."""
from __future__ import annotations

import json
import math
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from compiler_pipeline.library import catalog_bindings
from test_uir import _run_java, _run_python_code
from test_uir_projects import run
from universal_migrator import stdlib_registry as registry
from universal_migrator.uir import discovery
from universal_migrator.uir.frontends import parse_to_uir
from universal_migrator.uir.nodes import T_ANY, T_BOOL, T_I64, T_STR
from universal_migrator.uir.pipeline import main, migrate_project, migrate_source
from universal_migrator.uir.typecheck import infer_types


def infer(source):
    return infer_types(parse_to_uir(source, "python")).functions


class InferenceTests(unittest.TestCase):
    def test_propagation_in_both_directions(self):
        chain = [f"def f{i}(x):\n    return f{i + 1}(x)\n" for i in range(80)]
        chain.append("def f80(x):\n    return x\n")
        for order in (chain, reversed(chain)):
            functions = infer("".join(order) + "print(f0('sentinel'))")
            self.assertEqual(len(functions), 81)
            for fn in functions:
                self.assertEqual((fn.params[0].ty, fn.return_ty), (T_STR, T_STR))

    def test_mutual_recursion_with_base_case(self):
        functions = infer(
            "def odd(n):\n    if n == 0:\n        return False\n    return even(n - 1)\n"
            "def even(n):\n    if n == 0:\n        return True\n    return odd(n - 1)\n"
            "print(odd(7))"
        )
        for fn in functions:
            self.assertEqual((fn.params[0].ty, fn.return_ty), (T_I64, T_BOOL))

    def test_conflicting_evidence_stays_dynamic(self):
        fn, = infer("def f(x):\n    return x\na=1\nb='s'\nprint(f(a))\nprint(f(b))")
        self.assertEqual((fn.params[0].ty, fn.return_ty), (T_ANY, T_ANY))

    def test_invalid_recursive_hypothesis(self):
        with self.assertRaisesRegex(ValueError, "recursive return"):
            infer("def bad(n):\n    if n == 0:\n        return 0\n    return bad(n-1) + 0.125\nprint(bad(4))")


class ResolutionTests(unittest.TestCase):
    def test_behavior_over_name_and_held_out_validation(self):
        sample = next(c for c in discovery._python() if c.symbol == "math.degrees")
        same = discovery.Candidate("other.name", 1, sample.values)
        different = discovery.Candidate(sample.symbol, 1, (*sample.values[:-1], -1.0))
        self.assertEqual(discovery.match(sample, (different, same)), same)
        for options in [(same, sample), (different,), ()]:
            with self.assertRaisesRegex(ValueError, "behavioral match"):
                discovery.match(sample, options)
        self.assertFalse(discovery._equivalent(0.0, -0.0))
        self.assertFalse(discovery._equivalent(math.inf, -math.inf))
        self.assertTrue(discovery._equivalent(math.nan, math.nan))

    def test_rejections_and_existing_intrinsics_do_not_need_jdk(self):
        with patch.object(discovery, "jdk_key", return_value=None):
            with self.assertRaisesRegex(ValueError, "JDK"):
                migrate_source("import math\nprint(math.degrees(1))", "python", "java", use_cache=False)
            self.assertIn("Math.sqrt", migrate_source("import math\nprint(math.sqrt(4.0))", "python", "java"))
            for call in ("degrees('s')", "degrees(2, 3)", "log1p(1)", "not_a_function(4)", "cos(1, 2)"):
                with self.subTest(call=call), self.assertRaises(ValueError):
                    migrate_source(f"import math\nprint(math.{call})", "python", "rust")
        with self.assertRaisesRegex(ValueError, "checked overflow"):
            migrate_source("class A { static int f(int n) {return Math.addExact(n,1);} }", "java", "python")

    def test_shadowed_and_local_bindings(self):
        with self.assertRaisesRegex(ValueError, "shadowed"):
            migrate_source("import math\ndef f(math):\n    return math.degrees(1)", "python", "java")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "math.py").write_text("def degrees(x):\n    return x + 2\n")
            (root / "app.py").write_text("import math\nprint(math.degrees(40))")
            mod, code = migrate_project(root, "app.py", "python")
            self.assertFalse(mod.resolutions)
            self.assertEqual(_run_python_code(code, root).stdout, "42\n")

    @unittest.skipUnless(discovery.jdk_key(), "needs JDK 17+")
    def test_project_report_and_generated_java(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            src = root / "src"
            src.mkdir()
            (src / "ops.py").write_text(
                "from math import degrees as angle\ndef convert(x):\n    return angle(x)\n"
            )
            (src / "app.py").write_text(
                "import math as m\nfrom ops import convert\nprint(convert(m.pi))\n"
                "print(m.copysign(16777217, -1))\nprint(m.ulp(1))\n"
            )
            output, report = root / "Main.java", root / "report.json"
            with patch.object(discovery, "_java", wraps=discovery._java) as batch:
                rc = main([str(src), "--entry", "app.py", "--to", "java", "-o", str(output),
                           "--report", str(report)])
                self.assertEqual(rc, 0)
                batch.assert_called_once()
            records = json.loads(report.read_text())["resolutions"]
            self.assertEqual({r["target"] for r in records}, {"Math.toDegrees", "Math.copySign", "Math.ulp"})
            self.assertTrue(all(r["method"] == "differential" and r["validation_cases"] for r in records))
            result = _run_java(output.read_text(), root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(list(map(float, result.stdout.splitlines())), [180.0, -16777217.0, math.ulp(1)])

    @unittest.skipUnless(discovery.jdk_key(), "needs JDK 17+")
    def test_reverse_runtime_selection(self):
        java = "class Main { public static void main(String[] args) { System.out.println(Math.toRadians(180.0)); } }"
        with TemporaryDirectory() as directory:
            code = migrate_source(java, "java", "python")
            self.assertIn("_um_math.radians(", code)
            self.assertAlmostEqual(float(_run_python_code(code, Path(directory)).stdout), math.pi)
            with self.assertRaisesRegex(ValueError, "behavioral match"):
                migrate_source(java.replace("toRadians", "log1p"), "java", "python")

    def test_native_contract_dispatch(self):
        for target, tool in (("rust", "rustc"), ("c", "gcc"), ("cpp", "g++"), ("csharp", None)):
            with self.subTest(target=target), TemporaryDirectory() as directory:
                root = Path(directory)
                (root / "app.py").write_text("import math\nprint(int(math.degrees(math.pi)))")
                mod, code = migrate_project(root, "app.py", target)
                self.assertEqual(mod.resolutions[0]["method"], "catalog_contract")
                self.assertEqual(mod.resolutions[0]["validation_cases"], 0)
                if tool and shutil.which(tool):
                    result = run(code, target, root)
                    self.assertEqual(result.stdout, "180\n", result.stderr)

    def test_catalog_resolution_and_isolation(self):
        call = registry.translate_call("rust", "python", "Vec::len", {"xs": "data"})
        self.assertEqual(call["operation"], "list.len")
        categories = ("math.f64",)
        first = catalog_bindings("python", "java", categories)
        first["math.sqrt"][2]["template"] = "broken"
        self.assertNotEqual(catalog_bindings("python", "java", categories)["math.sqrt"][2]["template"], "broken")
        row = registry._OP_SPECS[0]
        with patch.object(registry, "_OP_SPECS", [row, row]), self.assertRaisesRegex(ValueError, "duplicate"):
            registry._build_registry()
        with patch.object(registry, "_OP_SPECS", [(*row[:-1], row[-1][:-1])]), self.assertRaises(ValueError):
            registry._build_registry()
