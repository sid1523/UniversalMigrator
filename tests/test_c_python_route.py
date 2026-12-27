"""Tests for the dedicated ``umig c-python`` route on ``engine_route.py``."""
from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.c_python import (
    ASSUMED_LONG_BYTES,
    RouteError,
    cli,
    host_sizeof_long,
    migrate,
)
from compiler_pipeline.flagship_cert import manifest_from_route_report
from compiler_pipeline.routes import get_route, prefer_compiler_route
from universal_migrator.doctor import collect_report
from universal_migrator.schemas import validate_against_schema
from universal_migrator.strangle_plan import build_strangle_plan

ROOT = Path(__file__).resolve().parents[1]
UNSEEN_DIR = ROOT / "benchmarks" / "unseen"
NEW_DIR = ROOT / "benchmarks" / "c_python_new"


@unittest.skipUnless(shutil.which("gcc"), "needs gcc")
class CPythonRouteTests(unittest.TestCase):
    def test_unseen_c_benchmarks_match(self):
        c_files = sorted(UNSEEN_DIR.glob("*.c"))
        self.assertEqual(len(c_files), 4)
        for src in c_files:
            with self.subTest(program=src.name), TemporaryDirectory() as tmp:
                out = Path(tmp) / "out"
                rep = migrate(src, out, compare=True, trusted=True)
                self.assertEqual(rep["schema"], "c-python-v1")
                self.assertEqual(rep["status"], "tested-only")
                self.assertFalse(rep["proof"])
                self.assertTrue(rep["comparison"]["matched"])
                self.assertIn(f"assumed sizeof(long)={ASSUMED_LONG_BYTES}", rep["frontend"])
                self.assertEqual(validate_against_schema(rep, "c-python-v1"), [])

    def test_new_c_programs_match(self):
        c_files = sorted(NEW_DIR.glob("*.c"))
        self.assertEqual(len(c_files), 10)
        for src in c_files:
            lines = len(src.read_text(encoding="utf-8").splitlines())
            self.assertGreaterEqual(lines, 30, src.name)
            self.assertLessEqual(lines, 100, src.name)
            with self.subTest(program=src.name), TemporaryDirectory() as tmp:
                out = Path(tmp) / "out"
                rep = migrate(src, out, compare=True, trusted=True)
                self.assertEqual(rep["status"], "tested-only")
                self.assertTrue(rep["comparison"]["matched"])
                self.assertFalse(rep["proof"])

    def test_source_error_uses_gcc(self):
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "broken.c"
            out = Path(tmp) / "out"
            src.write_text("int main(void) { return missing_var; }\n", encoding="utf-8")
            with self.assertRaises(RouteError):
                migrate(src, out)
            saved = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["status"], "source_error")
            self.assertEqual(validate_against_schema(saved, "c-python-v1"), [])

    def test_ub_and_platform_refusals_report_file_line(self):
        cases = {
            "div_zero.c": "#include <stdio.h>\nint main(void) {\n    int x = 10 / 0;\n    printf(\"%d\\n\", x);\n    return 0;\n}\n",
            "mod_zero.c": "int main(void) {\n    int x = 10 % 0;\n    return x;\n}\n",
            "int_min_div.c": "#include <limits.h>\nint main(void) {\n    int x = INT_MIN / -1;\n    return x;\n}\n",
            "shift_big.c": "#include <stdint.h>\nint main(void) {\n    uint32_t x = 1u;\n    return (int)(x << 32);\n}\n",
            "shift_neg.c": "#include <stdint.h>\nint main(void) {\n    int32_t x = -1 << 2;\n    return x;\n}\n",
            "signed_ovf.c": "#include <limits.h>\nint main(void) {\n    int x = INT_MAX + 1;\n    return x;\n}\n",
            "unseq.c": "int main(void) {\n    int i = 0;\n    i = i++;\n    return i;\n}\n",
            "null_deref.c": "#include <stddef.h>\nint main(void) {\n    int *p = NULL;\n    return *p;\n}\n",
            "uaf.c": "#include <stdlib.h>\nint main(void) {\n    int *p = (int *)malloc(4 * sizeof(int));\n    if (!p) return 1;\n    p[0] = 7;\n    free(p);\n    return p[0];\n}\n",
            "double_free.c": "#include <stdlib.h>\nint main(void) {\n    int *p = (int *)malloc(4 * sizeof(int));\n    if (!p) return 1;\n    free(p);\n    free(p);\n    return 0;\n}\n",
            "oob.c": "int main(void) {\n    int a[4] = {1, 2, 3, 4};\n    return a[4];\n}\n",
            "uninit.c": "int main(void) {\n    int x;\n    return x;\n}\n",
            "ldouble.c": "int main(void) {\n    long double x = 1.0L;\n    return (int)x;\n}\n",
        }
        if host_sizeof_long() != ASSUMED_LONG_BYTES:
            cases["long_type.c"] = "int main(void) {\n    long x = 42L;\n    return (int)x;\n}\n"

        for name, code in cases.items():
            with self.subTest(case=name), TemporaryDirectory() as tmp:
                src = Path(tmp) / name
                out = Path(tmp) / "out"
                src.write_text(code, encoding="utf-8")
                with self.assertRaisesRegex(RouteError, rf"{name}:\d+:"):
                    migrate(src, out, compare=True, trusted=True)
                saved = json.loads((out / "report.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["status"], "rejected")
                self.assertRegex(saved["errors"][0], rf"^{name}:\d+:")

    def test_swap_aliasing_and_non_func_call_refusal(self):
        with TemporaryDirectory() as tmp:
            alias_c = Path(tmp) / "alias.c"
            alias_c.write_text(
                "#include <stdio.h>\n"
                "typedef struct { int x; int y; } V;\n"
                "static void swap_v(V *a, V *b) { V t = *a; *a = *b; *b = t; }\n"
                "int main(void) {\n"
                "    V p = {3, 9};\n"
                "    swap_v(&p, &p);\n"
                '    printf("%d %d\\n", p.x, p.y);\n'
                "    return 0;\n"
                "}\n",
                encoding="utf-8",
            )
            rep = migrate(alias_c, Path(tmp) / "out", compare=True, trusted=True)
            self.assertEqual(rep["status"], "tested-only")

            non_fn = Path(tmp) / "non_fn.c"
            non_fn.write_text("int main(void) { int x = 5; return x(); }\n", encoding="utf-8")
            with self.assertRaises(RouteError):
                migrate(non_fn, Path(tmp) / "bad")

    def test_multifile_cli_random_and_registrations(self):
        self.assertEqual(prefer_compiler_route("c", "python"), "umig c-python")
        self.assertIsNotNone(get_route("c", "python"))
        self.assertIn("c_python", collect_report()["capabilities"])

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.16)\nproject(demo LANGUAGES C)\nadd_executable(demo app.c lib.c)\n", encoding="utf-8")
            (root / "lib.h").write_text("int mul_add(int a, int b, int c);\n", encoding="utf-8")
            (root / "lib.c").write_text('#include "lib.h"\nint mul_add(int a, int b, int c) { return a * b + c; }\n', encoding="utf-8")
            (root / "app.c").write_text('#include <stdio.h>\n#include "lib.h"\nint main(void) { printf("%d\\n", mul_add(3, 4, 5)); return 0; }\n', encoding="utf-8")

            plan = build_strangle_plan(root, target_language="python")
            self.assertTrue(plan["steps"])
            self.assertIn("umig c-python", plan["steps"][0]["suggested_route"])

            out = root / "out"
            rc = cli.main([str(root / "app.c"), str(root / "lib.c"), str(root / "lib.h"), "--out", str(out), "--compare", "--trusted"])
            self.assertEqual(rc, 0)
            rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep["status"], "tested-only")
            manifest = manifest_from_route_report("demo", rep, out)
            self.assertEqual(manifest["evidence"]["functions"]["demo"]["status"], "tested-only")

            rc_rand = cli.main(["--random", "0:3", "--trusted"])
            self.assertEqual(rc_rand, 0)


if __name__ == "__main__":
    unittest.main()
