"""Tests for the dedicated ``umig c-python`` route on ``engine_route.py``."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.c_python import (
    RouteError,
    cli,
    host_sizeof_long,
    migrate,
    resolve_long_bytes,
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
        expected_long = resolve_long_bytes("host")
        for src in c_files:
            with self.subTest(program=src.name), TemporaryDirectory() as tmp:
                out = Path(tmp) / "out"
                rep = migrate(src, out, compare=True, trusted=True)
                self.assertEqual(rep["schema"], "c-python-v1")
                self.assertEqual(rep["status"], "tested-only")
                self.assertFalse(rep["proof"])
                self.assertTrue(rep["comparison"]["matched"])
                self.assertIn(f"assumed sizeof(long)={expected_long}", rep["frontend"])
                self.assertEqual(validate_against_schema(rep, "c-python-v1"), [])

    def test_new_c_programs_match(self):
        c_files = sorted(NEW_DIR.glob("*.c"))
        self.assertEqual(len(c_files), 20)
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

    def test_ub_and_unsupported_refusals_report_file_line(self):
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
            "ret_local.c": "int *bad(void) {\n    int x = 1;\n    return &x;\n}\nint main(void) { return 0; }\n",
            "int_to_ptr.c": "int main(void) {\n    int *p = (int *)0x1234;\n    return p == 0;\n}\n",
            "ptr_to_i32.c": "int main(void) {\n    int x = 1;\n    int *p = &x;\n    return (int)p;\n}\n",
            "neg_malloc.c": "#include <stdlib.h>\nint main(void) {\n    int *p = (int *)malloc(-4);\n    return p == NULL;\n}\n",
            "union_ty.c": "union U { int i; double d; };\nint main(void) { return 0; }\n",
            "volatile_ty.c": "int main(void) { volatile int x = 1; return x; }\n",
            "bitfield.c": "struct S { unsigned a : 3; };\nint main(void) { return 0; }\n",
            "flex_arr.c": "struct S { int n; int data[]; };\nint main(void) { return 0; }\n",
            "variadic.c": "int sum(int n, ...) { return n; }\nint main(void) { return sum(1); }\n",
            "printf_ptr.c": "#include <stdio.h>\nint main(void) { int x = 0; printf(\"%p\\n\", (void *)&x); return 0; }\n",
            "setjmp_use.c": "#include <setjmp.h>\nint main(void) { jmp_buf b; if (setjmp(b)) return 1; return 0; }\n",
        }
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

        # Explicit data-model mismatch against host gcc must refuse `long` with file:line.
        wrong_dm = "lp64" if host_sizeof_long() == 4 else "llp64"
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "long_mismatch.c"
            out = Path(tmp) / "out"
            src.write_text("int main(void) {\n    long x = 42L;\n    return (int)x;\n}\n", encoding="utf-8")
            with self.assertRaisesRegex(RouteError, r"long_mismatch\.c:\d+:"):
                migrate(src, out, data_model=wrong_dm, compare=True, trusted=True)

    def test_runtime_ub_trap_and_extended_cli_flags(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Runtime 64-bit INT_MIN / -1 trap when not statically constant.
            trap_c = root / "trap64.c"
            trap_c.write_text(
                "#include <limits.h>\n"
                "#include <stdint.h>\n"
                "#include <stdio.h>\n"
                "static int64_t div64(int64_t a, int64_t b) { return a / b; }\n"
                "int main(void) {\n"
                "    int64_t a = LLONG_MIN;\n"
                "    int64_t b = -1;\n"
                '    printf("%lld\\n", (long long)div64(a, b));\n'
                "    return 0;\n"
                "}\n",
                encoding="utf-8",
            )
            trap_out = root / "trap_out"
            migrate(trap_c, trap_out, build=True)
            proc = subprocess.run([sys.executable, str(trap_out / "migrated.py")], capture_output=True, text=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("OverflowError", proc.stderr)

            # Extra include dir (-I), define (-D), stderr comparison, and CLI args.
            inc_dir = root / "inc"
            inc_dir.mkdir()
            (inc_dir / "cfg.h").write_text("#ifndef CFG_SCALE\n#define CFG_SCALE 2\n#endif\n", encoding="utf-8")
            app_c = root / "app.c"
            app_c.write_text(
                '#include <stdio.h>\n#include "cfg.h"\n'
                "int main(void) {\n"
                '    printf("scaled=%d\\n", 7 * CFG_SCALE);\n'
                '    fprintf(stderr, "diag\\n");\n'
                "    return 0;\n"
                "}\n",
                encoding="utf-8",
            )
            out_flags = root / "out_flags"
            rc = cli.main([
                str(app_c), "-I", str(inc_dir), "-D", "CFG_SCALE=5",
                "--out", str(out_flags), "--compare", "--check-stderr", "--trusted",
            ])
            self.assertEqual(rc, 0)
            rep = json.loads((out_flags / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep["status"], "tested-only")
            self.assertEqual(rep["comparison"]["runs"], 1)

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

    def test_multifile_error_attribution_and_registrations(self):
        self.assertEqual(prefer_compiler_route("c", "python"), "umig c-python")
        self.assertIsNotNone(get_route("c", "python"))
        self.assertIn("c_python", collect_report()["capabilities"])

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Second unit error must cite lib_bad.c, not entry.c.
            (root / "entry.c").write_text('#include <stdio.h>\nint helper(void);\nint main(void) { printf("%d\\n", helper()); return 0; }\n', encoding="utf-8")
            (root / "lib_bad.c").write_text("int helper(void) {\n    int a = 1;\n    goto end;\nend:\n    return a;\n}\n", encoding="utf-8")
            with self.assertRaisesRegex(RouteError, r"lib_bad\.c:\d+:"):
                migrate([root / "entry.c", root / "lib_bad.c"], root / "bad_out")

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

            rc_rand = cli.main(["--random", "0:5", "--trusted"])
            self.assertEqual(rc_rand, 0)

    def test_struct_fixed_size_array_field_with_unsigned_suffix_matches_gcc(self):
        code = """
#include <stdint.h>
#include <stdio.h>
#define BUF_CAP 6u
typedef struct {
    int32_t items[BUF_CAP];
    uint32_t len;
} FixedBuf;
int main(void) {
    FixedBuf fb;
    fb.len = BUF_CAP;
    for (uint32_t i = 0; i < fb.len; i++) {
        fb.items[i] = (int32_t)(i * 10u + 3u);
    }
    int32_t total = 0;
    for (uint32_t i = 0; i < fb.len; i++) {
        total += fb.items[i];
    }
    printf("len=%u total=%d\\n", fb.len, total);
    return 0;
}
"""
        with TemporaryDirectory(prefix="umig-cpy-arr-") as tmp:
            root = Path(tmp)
            src = root / "fixed.c"
            src.write_text(code, encoding="utf-8")
            rep = migrate([src], root / "out", build=True, compare=True, trusted=True)
            self.assertEqual(rep["status"], "tested-only")
            self.assertTrue(rep["comparison"]["matched"])


if __name__ == "__main__":
    unittest.main()
