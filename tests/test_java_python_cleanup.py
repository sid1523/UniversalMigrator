"""Unit and live JDK 17 differential tests for `java-python` Layer-2 cleanup (Tickets 2.2 & 2.3)."""
from __future__ import annotations

from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline.java_python import RUNTIME_PY, migrate
from compiler_pipeline.java_python.cleanup import (
    cleanup_python,
    referenced_runtime_names,
    strip_redundant_parens,
    treeshake_runtime,
)
from compiler_pipeline.routes.contract import RouteError
from compiler_pipeline.routes.javac_toolchain import find_jdk17


def _has_jdk17() -> bool:
    try:
        find_jdk17()
        return True
    except RouteError:
        return False


class JavaPythonCleanupUnitTests(unittest.TestCase):
    def test_jstr_folding(self):
        src = (
            "from java_rt import _jstr, _chr\n"
            "def f(a, b):\n"
            "    s1 = _jstr('hello')\n"
            "    s2 = _jstr(_jstr(a))\n"
            "    s3 = _jstr(_jstr(_jstr(a) + _jstr(':')) + _jstr(b))\n"
            "    s4 = _jstr(_chr(65))\n"
            "    return s1 + s2 + s3 + s4\n"
        )
        out, stats = cleanup_python(src)
        self.assertIn("s1 = 'hello'", out)
        self.assertIn("s2 = _jstr(a)", out)
        self.assertIn("s3 = _jstr(a) + ':' + _jstr(b)", out)
        self.assertIn("s4 = _chr(65)", out)
        self.assertNotIn("_jstr(_jstr(", out)
        self.assertNotIn("_jstr('", out)
        self.assertEqual(stats.jstr_folded, 6)

    def test_fixed_width_literal_and_nested_folding(self):
        src = (
            "from java_rt import _i8, _i16, _i32, _i64, _u16\n"
            "def f(x):\n"
            "    a = _i32(5)\n"
            "    b = _i32(-42)\n"
            "    c = _i32(3000000000)\n"
            "    d = _i64(1000000000000)\n"
            "    e = _i64(99999999999999999999)\n"
            "    g = _i32(_i32(x))\n"
            "    h = _i64(_i32(x))\n"
            "    k = _i32(_i64(x))\n"
            "    m = _i32(True)\n"
            "    n = _i8(127) + _i16(-32768) + _u16(65535)\n"
            "    return a + b + c + d + e + g + h + k + m + n\n"
        )
        out, stats = cleanup_python(src)
        self.assertIn("a = 5", out)
        self.assertIn("b = -42", out)
        self.assertIn("c = _i32(3000000000)", out)  # overflow must be kept
        self.assertIn("d = 1000000000000", out)
        self.assertIn("e = _i64(99999999999999999999)", out)  # overflow must be kept
        self.assertIn("g = _i32(x)", out)
        self.assertIn("h = _i32(x)", out)
        self.assertIn("k = _i32(_i64(x))", out)  # narrowing must be kept
        self.assertIn("m = _i32(True)", out)  # bool must be kept
        self.assertIn("n = 127 + -32768 + 65535", out)
        self.assertGreaterEqual(stats.int_wraps_folded, 8)

    def test_strip_redundant_parens_preserves_comments_strings_and_precedence(self):
        src = (
            "# keep (this comment)\n"
            "def f(a, b, c):\n"
            "    s = '((keep literal parens))'\n"
            "    if ((a < b)):\n"
            "        return ((a + b) * c)\n"
            "    while ((a > 0)):\n"
            "        a -= 1\n"
            "    t = (a, b)\n"
            "    return ((s, t))\n"
        )
        out = strip_redundant_parens(src)
        self.assertIn("# keep (this comment)", out)
        self.assertIn("'((keep literal parens))'", out)
        self.assertIn("if a < b:", out)
        self.assertIn("return (a + b) * c", out)
        self.assertIn("while a > 0:", out)
        self.assertIn("t = (a, b)", out)
        self.assertIn("return (s, t)", out)

    def test_selective_sorted_imports(self):
        src = (
            "import sys\n"
            "import java_rt as _rt\n"
            "from java_rt import JSystem, _i32, _jstr, JPattern, JMatcher, JCRC32, _trap\n"
            "def f(x):\n"
            "    JSystem.out.println(_jstr(x))\n"
        )
        out, stats = cleanup_python(src)
        self.assertNotIn("import sys", out)
        self.assertNotIn("import java_rt as _rt", out)
        self.assertIn("from java_rt import JSystem, _jstr", out)
        self.assertNotIn("JPattern", out)
        self.assertNotIn("JCRC32", out)
        self.assertNotIn("_i32", out)
        self.assertEqual(stats.imports_before, 9)
        self.assertEqual(stats.imports_after, 2)

    def test_treeshake_runtime_keeps_transitive_deps_and_class_attrs(self):
        rt_src = RUNTIME_PY.read_text(encoding="utf-8")
        small = treeshake_runtime(rt_src, {"JSystem"})
        self.assertLess(len(small.splitlines()), len(rt_src.splitlines()) // 2)
        ns: dict = {}
        exec(compile(small, "java_rt_small.py", "exec"), ns)
        self.assertIn("JSystem", ns)
        self.assertIn("_jstr", ns)  # transitive dep of _PrintStream
        self.assertIn("_PrintStream", ns)

        # JBigInteger.ZERO/ONE/TEN post-class assignments must be preserved.
        bi_rt = treeshake_runtime(rt_src, {"JBigInteger"})
        ns_bi: dict = {}
        exec(compile(bi_rt, "java_rt_bi.py", "exec"), ns_bi)
        self.assertEqual(ns_bi["JBigInteger"].ZERO.toString(), "0")
        self.assertEqual(ns_bi["JBigInteger"].TEN.toString(), "10")

    def test_referenced_runtime_names(self):
        src = "from java_rt import JSystem, _i32, _jstr\n"
        self.assertEqual(referenced_runtime_names(src), {"JSystem", "_i32", "_jstr"})

    def test_interval_dewrap_positive_and_negative(self):
        src = (
            "from java_rt import _i32, _i64\n"
            "def guarded_ok(ch: int):\n"
            "    if ch >= 48 and ch <= 57:\n"
            "        return _i32(ch - 48)\n"
            "    if ch >= 0 and ch < 2147483647:\n"
            "        return _i32(ch + 1)\n"
            "    return 0\n"
            "def guarded_overflow_kept(x: int):\n"
            "    if x >= 0 and x <= 2147483647:\n"
            "        return _i32(x + 1)\n"
            "    return 0\n"
            "def unguarded_kept(x: int):\n"
            "    return _i32(x + 1)\n"
            "def i32_sum_overflow_vs_i64_safe(a: int, b: int):\n"
            "    x = _i32(a)\n"
            "    y = _i32(b)\n"
            "    s32 = _i32(x + y)\n"
            "    s64 = _i64(x + y)\n"
            "    return s32 + s64\n"
            "def bitmask_ok(data):\n"
            "    return _i32(data[0] & 255)\n"
            "def untyped_param_kept(x):\n"
            "    if x >= 0 and x <= 10:\n"
            "        return _i32(x + 1)\n"
            "    return 0\n"
            "def loop_bounded_ok():\n"
            "    i = 0\n"
            "    while i < 100:\n"
            "        i = _i32(i + 1)\n"
            "    return i\n"
        )
        out, stats = cleanup_python(src)
        self.assertGreaterEqual(stats.int_wraps_proved, 5)
        # Positive: guarded ranges inside i32
        self.assertIn("return ch - 48", out)
        self.assertIn("return ch + 1", out)
        # Negative: boundary 2147483647 + 1 overflows i32 -> KEPT
        self.assertIn("if x >= 0 and x <= 2147483647:\n        return _i32(x + 1)", out)
        # Negative: unguarded x + 1 -> KEPT
        self.assertIn("def unguarded_kept(x: int):\n    return _i32(x + 1)", out)
        # i32 + i32 overflows i32 (KEPT), fits strictly in i64 (DROPPED)
        self.assertIn("s32 = _i32(x + y)", out)
        self.assertIn("s64 = x + y", out)
        # Bitmask 0..255 fits strictly in i32 (DROPPED)
        self.assertIn("return data[0] & 255", out)
        # Negative: untyped param might be float -> KEPT
        self.assertIn("def untyped_param_kept(x):\n    if x >= 0 and x <= 10:\n        return _i32(x + 1)", out)
        # Bounded loop: i in [0, 99] -> i + 1 in [1, 100] -> _i32 dropped (kept as while due to `return i`)
        self.assertIn("i = i + 1", out)
        self.assertNotIn("for i in range(", out)

    def test_while_to_for_lowering_positive_and_negative(self):
        src = (
            "from java_rt import _i32, _new_array\n"
            "def ok_plain():\n"
            "    acc = 0\n"
            "    i = 0\n"
            "    while i < 10:\n"
            "        acc += i\n"
            "        i += 1\n"
            "    return acc\n"
            "def ok_brk_shape():\n"
            "    arr = _new_array([5], 0, 'int')\n"
            "    i = 0\n"
            "    while i < len(arr):\n"
            "        _brk_1 = False\n"
            "        try:\n"
            "            if arr[i] == 3:\n"
            "                _brk_1 = True\n"
            "                break\n"
            "            arr[i] = i\n"
            "        finally:\n"
            "            if not _brk_1:\n"
            "                i = _i32(i + 1)\n"
            "    return arr\n"
            "def ok_sequential_reuse():\n"
            "    s = 0\n"
            "    i = 0\n"
            "    while i < 4:\n"
            "        s += i\n"
            "        i += 1\n"
            "    i = 0\n"
            "    while i < 3:\n"
            "        s += i\n"
            "        i += 1\n"
            "    return s\n"
            "def bad_continue():\n"
            "    acc = 0\n"
            "    i = 0\n"
            "    while i < 10:\n"
            "        if i == 5:\n"
            "            continue\n"
            "        acc += i\n"
            "        i += 1\n"
            "    return acc\n"
            "def bad_mutated_bound(n: int):\n"
            "    acc = 0\n"
            "    i = 0\n"
            "    while i < n:\n"
            "        acc += i\n"
            "        n -= 1\n"
            "        i += 1\n"
            "    return acc\n"
            "def bad_mutated_index():\n"
            "    acc = 0\n"
            "    i = 0\n"
            "    while i < 10:\n"
            "        i += 2\n"
            "        acc += i\n"
            "        i += 1\n"
            "    return acc\n"
            "def bad_post_loop_read():\n"
            "    i = 0\n"
            "    while i < 10:\n"
            "        i += 1\n"
            "    return i\n"
            "def bad_mutated_len(lst):\n"
            "    i = 0\n"
            "    while i < len(lst):\n"
            "        lst.append(1)\n"
            "        i += 1\n"
            "def bad_unbounded_i32_stop(n: int):\n"
            "    acc = 0\n"
            "    i = 0\n"
            "    while i < n:\n"
            "        acc += i\n"
            "        i = _i32(i + 1)\n"
            "    return acc\n"
        )
        out, stats = cleanup_python(src)
        self.assertEqual(stats.loops_lowered, 4)
        self.assertIn("def ok_plain():\n    acc = 0\n    for i in range(0, 10):", out)
        self.assertIn("for i in range(0, len(arr)):", out)
        self.assertNotIn("_brk_1", out)
        self.assertIn("for i in range(0, 4):", out)
        self.assertIn("for i in range(0, 3):", out)
        # All negative cases must remain `while`.
        for fn_name in (
            "bad_continue",
            "bad_mutated_bound",
            "bad_mutated_index",
            "bad_post_loop_read",
            "bad_mutated_len",
            "bad_unbounded_i32_stop",
        ):
            m = re.search(rf"def {fn_name}\([^)]*\):.*?(?=\ndef |\Z)", out, re.S)
            self.assertIsNotNone(m, fn_name)
            self.assertIn("while i < ", m.group(0), fn_name)
            self.assertNotIn("for i in range(", m.group(0), fn_name)

    def test_cleanup_is_deterministic(self):
        src = (
            "import java_rt as _rt\n"
            "from java_rt import JSystem, _i32, _jstr, JPattern\n"
            "def f(ch: int):\n"
            "    if ((ch >= 48) and (ch <= 57)):\n"
            "        return _i32((ch - 48))\n"
            "    return _jstr(_jstr('x'))\n"
        )
        out1, stats1 = cleanup_python(src)
        out2, stats2 = cleanup_python(src)
        self.assertEqual(out1, out2)
        self.assertEqual(stats1, stats2)


@unittest.skipUnless(_has_jdk17(), "JDK 17+ required")
class JavaPythonCleanupDifferentialTests(unittest.TestCase):
    def test_codec_oop_cleanup_metrics_and_jvm_equivalence(self):
        fixture_dir = Path(__file__).resolve().parents[1] / "compiler_pipeline" / "java_python" / "fixtures" / "codec_oop"
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_dir = root / "raw"
            clean_dir = root / "clean"
            rep_raw = migrate([fixture_dir], raw_dir, main="codec.CodecSuiteDriver", compare_runs=[{"args": []}], trusted=True, clean=False)
            rep_clean = migrate([fixture_dir], clean_dir, main="codec.CodecSuiteDriver", compare_runs=[{"args": []}], trusted=True, clean=True)
            self.assertEqual(rep_raw["status"], "tested-only")
            self.assertEqual(rep_clean["status"], "tested-only")

            raw_m = (raw_dir / "migrated.py").read_text(encoding="utf-8")
            clean_m = (clean_dir / "migrated.py").read_text(encoding="utf-8")
            raw_rt = (raw_dir / "java_rt.py").read_text(encoding="utf-8")
            clean_rt = (clean_dir / "java_rt.py").read_text(encoding="utf-8")

            self.assertLess(len(clean_rt.splitlines()), len(raw_rt.splitlines()) * 0.5)
            self.assertLess(clean_m.count("_jstr("), raw_m.count("_jstr(") * 0.55)
            self.assertLess(clean_m.count("_i32("), raw_m.count("_i32("))
            self.assertGreaterEqual(len(re.findall(r"for .* in range\(", clean_m)), 2)
            self.assertNotIn("import java_rt as _rt", clean_m)

    def test_overflow_continue_postloop_and_strings_match_jvm(self):
        java = """
        public class CleanupProbe {
            static int wrapAdd(int a, int b) {
                return a + b;
            }
            static int boundedGuard(int ch) {
                if (ch >= 48 && ch <= 57) {
                    return ch - 48;
                }
                return -1;
            }
            static int loopWithContinue(int n) {
                int acc = 0;
                for (int i = 0; i < n; i++) {
                    if (i % 2 == 0) continue;
                    acc += i;
                }
                return acc;
            }
            static int loopWithPostRead() {
                int i = 0;
                while (i < 5) {
                    i++;
                }
                return i;
            }
            static int fixedLoopSum() {
                int[] xs = {1, 2, 3, 4, 5};
                int s = 0;
                for (int i = 0; i < xs.length; i++) {
                    s += xs[i];
                }
                return s;
            }
            public static void main(String[] args) {
                System.out.println(wrapAdd(Integer.MAX_VALUE, 1));
                System.out.println(wrapAdd(Integer.MIN_VALUE, -1));
                System.out.println(boundedGuard(55) + ":" + boundedGuard(10));
                System.out.println(loopWithContinue(10));
                System.out.println(loopWithPostRead());
                System.out.println(fixedLoopSum());
                System.out.println("a=" + 1 + ",b=" + true + ",c=" + "ok");
            }
        }
        """
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "CleanupProbe.java"
            src.write_text(java, encoding="utf-8")
            out = root / "clean"
            rep = migrate([src], out, main="CleanupProbe", compare_runs=[{"args": []}], trusted=True, clean=True)
            self.assertEqual(rep["status"], "tested-only")
            code = (out / "migrated.py").read_text(encoding="utf-8")
            # Overflowing wrapAdd must retain _i32!
            self.assertIn("_i32(a + b)", code)
            # Guarded subtraction inside boundedGuard must drop _i32!
            self.assertIn("return ch - 48", code)
            # fixedLoopSum's loop over JArray xs must lower to for i in range(...)!
            self.assertIn("for i in range(0, len(xs)):", code)
            # loopWithPostRead must NOT lower to for range.
            m = re.search(r"def loopWithPostRead\(\):.*?(?=\n    @staticmethod|\n    def |\Z)", code, re.S)
            self.assertIsNotNone(m)
            self.assertIn("while i < 5:", m.group(0))


if __name__ == "__main__":
    unittest.main()
