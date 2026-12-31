"""Live tests for `umig java-python --tests` (JUnit 5 -> pytest side-by-side gate)."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline.java_python import migrate
from compiler_pipeline.java_python.cli import main as cli_main
from compiler_pipeline.java_python.tests_gate import (
    compare_test_outcomes,
    parse_junit_files,
    run_and_compare_tests,
    generate_pytest_files,
)
from compiler_pipeline.routes.conformance import utf8_env
from compiler_pipeline.routes.contract import RouteError
from compiler_pipeline.routes.javac_toolchain import compile_helper_jar, find_jdk17, route_cache_root
from universal_migrator.schemas import validate_against_schema


def _has_jdk17() -> bool:
    try:
        find_jdk17()
        return True
    except RouteError:
        return False


_CALC_JAVA = """\
package demo;

public class Calc {
    public static int add(int a, int b) {
        return a + b;
    }

    public static long squareLong(long x) {
        return x * x;
    }

    public static double sqrtApprox(double x) {
        if (x < 0.0) {
            throw new IllegalArgumentException("negative: " + x);
        }
        return Math.sqrt(x);
    }

    public static String normalize(String s) {
        if (s == null) return null;
        if (s.equals("boom")) throw new CalcException("kaboom");
        return s.trim().toLowerCase();
    }

    public static boolean isEven(int n) {
        return (n & 1) == 0;
    }

    public static boolean not(boolean b) {
        return !b;
    }

    public static int[] range(int n) {
        int[] out = new int[n];
        for (int i = 0; i < n; i++) out[i] = i;
        return out;
    }

    public static double[] halves(double[] xs) {
        double[] out = new double[xs.length];
        for (int i = 0; i < xs.length; i++) out[i] = xs[i] / 2.0;
        return out;
    }

    public static String[] upperAll(String[] xs) {
        String[] out = new String[xs.length];
        for (int i = 0; i < xs.length; i++) out[i] = xs[i].toUpperCase();
        return out;
    }
}
"""

_CALC_EXC_JAVA = """\
package demo;

public class CalcException extends RuntimeException {
    public CalcException(String msg) {
        super(msg);
    }
}
"""

_CALC_TEST_JAVA = """\
package demo;

import static org.junit.jupiter.api.Assertions.*;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Disabled;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

public class CalcTest {
    private int setupCount;
    private static int teardownCount;

    @BeforeEach
    void setUp() {
        setupCount = 10;
    }

    @AfterEach
    void tearDown() {
        teardownCount++;
    }

    @Test
    void testAssertionsAndFixture() {
        assertEquals(15, Calc.add(setupCount, 5));
        assertNotEquals(16, Calc.add(setupCount, 5));
        assertTrue(Calc.isEven(setupCount));
        assertFalse(Calc.isEven(setupCount + 1));
        assertNull(Calc.normalize(null));
        assertNotNull(Calc.normalize("Hi"));
        assertEquals("hi", Calc.normalize("  Hi  "));
        assertEquals(3.0, Calc.sqrtApprox(9.0), 1e-9);
        assertEquals(Double.NaN, Double.NaN);
        assertNotEquals(0.0, -0.0);
        assertArrayEquals(new int[]{0, 1, 2}, Calc.range(3));
        assertArrayEquals(new double[]{1.0, 2.5}, Calc.halves(new double[]{2.0, 5.0}), 1e-9);
        assertArrayEquals(new String[]{"A", "B"}, Calc.upperAll(new String[]{"a", "b"}));
        assertTrue(teardownCount >= 0);
    }

    @Test
    void testAssertThrowsStdAndCustom() {
        IllegalArgumentException iae = assertThrows(
            IllegalArgumentException.class,
            () -> Calc.sqrtApprox(-1.0)
        );
        assertTrue(iae.getMessage().contains("negative"));

        CalcException ce = assertThrows(
            CalcException.class,
            () -> Calc.normalize("boom"),
            "expected CalcException"
        );
        assertEquals("kaboom", ce.getMessage());
    }

    @ParameterizedTest
    @ValueSource(ints = {0, 2, -4, 100})
    void testEvenInts(int v) {
        assertTrue(Calc.isEven(v));
    }

    @ParameterizedTest
    @ValueSource(longs = {-3L, 0L, 5L})
    void testSquareLongs(long v) {
        assertEquals(v * v, Calc.squareLong(v));
        assertTrue(Calc.squareLong(v) >= 0L);
    }

    @ParameterizedTest
    @ValueSource(doubles = {0.0, 4.0, 9.0, 2.25})
    void testSqrtDoubles(double v) {
        double r = Calc.sqrtApprox(v);
        assertEquals(v, r * r, 1e-9);
    }

    @ParameterizedTest
    @ValueSource(strings = {"Alpha", "  BETA  ", "Gamma"})
    void testNormalizeStrings(String s) {
        String out = Calc.normalize(s);
        assertNotNull(out);
        assertEquals(out, out.toLowerCase());
    }

    @ParameterizedTest
    @ValueSource(booleans = {true, false})
    void testNotBooleans(boolean b) {
        assertEquals(b, Calc.not(Calc.not(b)));
    }

    @Test
    @Disabled("known pending feature")
    void testDisabledSingle() {
        fail("should never run");
    }

    @ParameterizedTest
    @ValueSource(ints = {1, 3})
    @Disabled("skip whole parameterized test")
    void testDisabledParam(int v) {
        assertTrue(Calc.isEven(v));
    }
}
"""


class ParserValidationTests(unittest.TestCase):
    def _parse(self, code: str):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "BadTest.java"
            p.write_text(code, encoding="utf-8")
            return parse_junit_files([p])

    def test_rejects_unsupported_annotations_and_constructs(self):
        bad_cases = {
            "repeated": "@RepeatedTest(3) void t() {}",
            "before_all": "@BeforeAll static void b() {}",
            "csv_source": '@ParameterizedTest @CsvSource({"a,1"}) void t(String a) {}',
            "param_without_vs": "@ParameterizedTest void t(int x) {}",
            "vs_classes": "@ParameterizedTest @ValueSource(classes = {String.class}) void t(Class<?> c) {}",
            "vs_empty": "@ParameterizedTest @ValueSource(ints = {}) void t(int x) {}",
            "junit4_expected": "@Test(expected = RuntimeException.class) void t() {}",
            "vs_type_mismatch": '@ParameterizedTest @ValueSource(strings = {"a"}) void t(int x) {}',
            "test_with_params": "@Test void t(int x) {}",
            "unknown_ann": "@CustomAnnotation void t() {}",
            "empty_suite": "void helper() {}",
        }
        for label, body in bad_cases.items():
            with self.subTest(case=label):
                with self.assertRaises(RouteError):
                    self._parse(f"public class BadTest {{ {body} }}")

    def test_compare_test_outcomes_detects_mismatch_and_failure(self):
        res = compare_test_outcomes(
            {"A.t1": {"status": "passed", "error": None}},
            {"A.t1": {"status": "failed", "error": "boom"}},
        )
        self.assertFalse(res["jvm_matched"])
        self.assertEqual(res["failed"], 1)
        self.assertEqual(len(res["mismatches"]), 1)

        both_failed = compare_test_outcomes(
            {"A.t1": {"status": "failed", "error": "x"}},
            {"A.t1": {"status": "failed", "error": "x"}},
        )
        self.assertTrue(both_failed["jvm_matched"])
        self.assertEqual(len(both_failed["failures"]), 1)

        missing = compare_test_outcomes(
            {"A.t1": {"status": "passed", "error": None}},
            {},
        )
        self.assertFalse(missing["jvm_matched"])
        self.assertEqual(len(missing["mismatches"]), 1)


@unittest.skipUnless(_has_jdk17(), "JDK 17+ required")
class JavaPythonTestsGateLiveTests(unittest.TestCase):
    def _write_calc_project(self, root: Path, test_code: str = _CALC_TEST_JAVA) -> tuple[Path, Path]:
        src = root / "src" / "demo"
        src.mkdir(parents=True)
        (src / "Calc.java").write_text(_CALC_JAVA, encoding="utf-8")
        (src / "CalcException.java").write_text(_CALC_EXC_JAVA, encoding="utf-8")
        tests = root / "jtests" / "demo"
        tests.mkdir(parents=True)
        # Note: replace `fail(...)` in disabled test because fail() isn't in shim
        test_file = tests / "CalcTest.java"
        test_file.write_text(test_code.replace('fail("should never run");', 'assertTrue(false);'), encoding="utf-8")
        return root / "src", root / "jtests"

    def test_live_full_junit5_differential_gate(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir, tests_dir = self._write_calc_project(root)
            out = root / "out"
            rep = migrate([src_dir], out, tests=[tests_dir], trusted=True)

            self.assertEqual(validate_against_schema(rep, "java-python-v1"), [])
            self.assertEqual(rep["status"], "tested-only")
            self.assertFalse(rep["proof"])
            tg = rep["tests_gate"]
            self.assertTrue(tg["jvm_matched"])
            # 2 @Test + 4 ints + 3 longs + 4 doubles + 3 strings + 2 booleans + 1 disabled @Test + 2 disabled @ParameterizedTest = 21
            self.assertEqual(tg["total"], 21)
            self.assertEqual(tg["passed"], 18)
            self.assertEqual(tg["skipped"], 3)
            self.assertEqual(tg["failed"], 0)
            self.assertEqual(tg["files"], ["tests/test_calc_test.py"])

            on_disk = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(on_disk["tests_gate"], tg)

            # Verify emitted pytest file runs cleanly standalone!
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", str(out / "tests"), "-q", "-o", "addopts=", "-p", "no:xdist"],
                cwd=str(out),
                env=utf8_env(),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertIn("18 passed", proc.stdout)
            self.assertIn("3 skipped", proc.stdout)

            # Determinism check: second run emits byte-identical test file.
            out2 = root / "out2"
            migrate([src_dir], out2, tests=[tests_dir], trusted=False)
            self.assertEqual(
                (out / "tests/test_calc_test.py").read_bytes(),
                (out2 / "tests/test_calc_test.py").read_bytes(),
            )

    def test_tests_without_trusted_emits_only(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir, tests_dir = self._write_calc_project(root)
            out = root / "out"
            rep = migrate([src_dir], out, tests=[tests_dir], trusted=False)

            self.assertEqual(validate_against_schema(rep, "java-python-v1"), [])
            self.assertEqual(rep["status"], "compiled")
            tg = rep["tests_gate"]
            self.assertEqual(tg["total"], 21)
            self.assertEqual(tg["passed"], 0)
            self.assertEqual(tg["skipped"], 3)
            self.assertEqual(tg["failed"], 0)
            self.assertFalse(tg["jvm_matched"])
            self.assertTrue((out / "tests/test_calc_test.py").is_file())

    def test_cli_repeatable_tests_flag(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            src.mkdir()
            (src / "MathOps.java").write_text(
                "public class MathOps { public static int inc(int x) { return x + 1; } public static int dec(int x) { return x - 1; } }",
                encoding="utf-8",
            )
            t1 = root / "IncTest.java"
            t1.write_text(
                "import static org.junit.jupiter.api.Assertions.*; import org.junit.jupiter.api.Test; "
                "public class IncTest { @Test void incWorks() { assertEquals(4, MathOps.inc(3)); } }",
                encoding="utf-8",
            )
            t2 = root / "DecTest.java"
            t2.write_text(
                "import static org.junit.jupiter.api.Assertions.*; import org.junit.jupiter.api.Test; "
                "public class DecTest { @Test void decWorks() { assertEquals(2, MathOps.dec(3)); } }",
                encoding="utf-8",
            )
            out = root / "out"
            rc = cli_main([str(src), "--out", str(out), "--tests", str(t1), "--tests", str(t2), "--trusted"])
            self.assertEqual(rc, 0)
            rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep["tests_gate"]["total"], 2)
            self.assertEqual(rep["tests_gate"]["passed"], 2)
            self.assertTrue(rep["tests_gate"]["jvm_matched"])
            self.assertEqual(rep["tests_gate"]["files"], ["tests/test_dec_test.py", "tests/test_inc_test.py"])

    def test_class_level_disabled_honored(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            src.mkdir()
            (src / "S.java").write_text("public class S { public static int id(int x) { return x; } }", encoding="utf-8")
            t = root / "STest.java"
            t.write_text(
                'import static org.junit.jupiter.api.Assertions.*; import org.junit.jupiter.api.*; '
                '@Disabled("whole class") public class STest { @Test void a() { assertEquals(1, 2); } @Test void b() { assertEquals(3, 4); } }',
                encoding="utf-8",
            )
            out = root / "out"
            rep = migrate([src], out, tests=[t], trusted=True)
            tg = rep["tests_gate"]
            self.assertEqual(tg["total"], 2)
            self.assertEqual(tg["passed"], 0)
            self.assertEqual(tg["skipped"], 2)
            self.assertEqual(tg["failed"], 0)
            self.assertTrue(tg["jvm_matched"])

    def test_live_mismatch_detection_fails_closed(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            src.mkdir()
            math_java = src / "Adder.java"
            math_java.write_text("public class Adder { public static int add(int a, int b) { return a + b; } }", encoding="utf-8")
            t_file = root / "AdderTest.java"
            t_file.write_text(
                "import static org.junit.jupiter.api.Assertions.*; import org.junit.jupiter.api.Test; "
                "public class AdderTest { @Test void testAdd() { assertEquals(5, Adder.add(2, 3)); } }",
                encoding="utf-8",
            )
            out = root / "out"
            migrate([math_java], out, tests=[t_file], trusted=False)

            # Mutate the migrated Python module so Python disagrees with JVM!
            migrated_py = out / "migrated.py"
            broken = migrated_py.read_text(encoding="utf-8").replace("return _i32(a + b)", "return _i32(a - b)")
            if broken == migrated_py.read_text(encoding="utf-8"):
                broken = migrated_py.read_text(encoding="utf-8").replace("a + b", "a - b")
            migrated_py.write_text(broken, encoding="utf-8")

            jdk_home, _ = find_jdk17()
            jp_dir = Path(__file__).resolve().parent.parent / "compiler_pipeline" / "java_python"
            jar = compile_helper_jar(jdk_home, sorted(jp_dir.glob("*.java")), route_cache_root("java-python"), jar_name="java-python-translator.jar")
            _, parsed, id_map, _ = generate_pytest_files(
                jdk_home, jar, [math_java], [], [t_file], migrated_py.read_text(encoding="utf-8"), [], None
            )
            with self.assertRaises(RouteError) as ctx:
                run_and_compare_tests(
                    jdk_home, [math_java], [], parsed, [], out, id_map, ["tests/test_adder_test.py"]
                )
            self.assertIn("differ", str(ctx.exception))

    def test_live_failing_test_fails_closed(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            src.mkdir()
            (src / "FailMod.java").write_text("public class FailMod { public static int one() { return 1; } }", encoding="utf-8")
            t_file = root / "FailTest.java"
            t_file.write_text(
                "import static org.junit.jupiter.api.Assertions.*; import org.junit.jupiter.api.Test; "
                "public class FailTest { @Test void testBoom() { assertEquals(2, FailMod.one()); } }",
                encoding="utf-8",
            )
            with self.assertRaises(RouteError) as ctx:
                migrate([src], root / "out", tests=[t_file], trusted=True)
            self.assertIn("failing", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
