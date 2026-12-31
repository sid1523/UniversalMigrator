"""Java to C#: the same programs on the JVM and as generated C# must behave the same."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline import java_csharp
from compiler_pipeline.java_csharp import JavaCSharpError
from compiler_pipeline.java_csharp.cli import differential, main as cli
from compiler_pipeline.java_csharp.generate import program

if java_csharp.csc() is None:
    raise unittest.SkipTest('no Roslyn csc compiler')

CONFORMANCE = Path(java_csharp.__file__).parent / 'conformance'


JUNIT4 = r'''package u;
import static org.junit.Assert.*;
import static org.hamcrest.Matchers.*;
import java.util.*;
import org.junit.*;
public class U {
    static StringBuilder log = new StringBuilder();
    int n;
    @BeforeClass public static void first() { log.append("F"); }
    @Before public void set() { n = 4; log.append("b"); }
    @After public void end() { log.append("a"); }
    @Test public void a1() { assertEquals(4, n); assertEquals("m", 1.0, 1.05, 0.1); assertArrayEquals(new int[][] {{1}}, new int[][] {{1}}); }
    @Test(expected = NoSuchElementException.class) public void a2() { new ArrayList<Integer>().iterator().next(); }
    @Test(expected = IllegalStateException.class) public void a3Fails() { }
    @Test(expected = IllegalStateException.class, timeout = 500) public void a4Fails() { throw new IllegalArgumentException("x"); }
    @Ignore("later") @Test public void a5() { fail(); }
    @Test public void a6() { assertThat(Arrays.asList(3, 1), containsInAnyOrder(1, 3)); assertThat("abc", allOf(containsString("b"), not(startsWith("b")))); assertThat(5, is(greaterThan(4))); assertThat(null, nullValue()); }
    @Test public void a7Fails() { assertThat(Arrays.asList(3, 1), contains(1, 3)); }
    @Test public void a8() { Assume.assumeTrue(n == 5); fail(); }
    @Test public void a9() { assertEquals("Fbababababababab", log.toString()); }
   
}
class WithRule { @Rule public Object r = null; @Test public void ruled() { } }
@org.junit.runner.RunWith(org.junit.runners.Parameterized.class) class WithRunner { @Test public void run() { } }
'''


class JavaCSharp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        try:
            java_csharp.toolchain()   # not on import: every pytest worker would start its own JVM at once
        except JavaCSharpError as error:
            raise unittest.SkipTest(str(error)) from error

    def setUp(self):
        self._temporary = TemporaryDirectory()
        self.root = Path(self._temporary.name)
        self.addCleanup(self._temporary.cleanup)

    def write(self, name, text):
        path = self.root / name
        path.write_text(text, encoding='utf-8')
        return path

    def test_a_test_program_that_stops_printing_is_ended(self):
        from compiler_pipeline.java_csharp.suite import _watched

        code, output, _, silent = _watched([sys.executable, '-c', 'import time; print("PASS a#b", flush=True); time.sleep(60)'], None, 3)
        self.assertEqual((code, output.split()), (None, ['PASS', 'a#b']))
        code, output, errors, silent = _watched([sys.executable, '-c', 'import sys, time; time.sleep(1); print("x", flush=True); sys.exit("why")'], None, 30)
        self.assertEqual((code, output.strip(), errors.strip()), (1, 'x', 'why'))
        self.assertGreater(silent, 0.5)

    def _check_conformance_shard(self, shard: int, total: int, *, idiomatic: bool = False):
        names = sorted(p.stem for p in CONFORMANCE.glob('*.java') if p.stem != 'Runner')
        self.assertEqual(len(names), 39)
        subset = [n for idx, n in enumerate(names) if idx % total == shard]
        self.assertTrue(subset)
        label = f'idiom-conf-{shard}' if idiomatic else f'conf-{shard}'
        result = java_csharp.compare(
            sorted(CONFORMANCE.glob('*.java')),
            self.root / label,
            main='Runner',
            runs=[{'args': [n]} for n in subset],
            idiomatic=idiomatic,
            idiomatic_bounded=idiomatic,
        )
        self.assertEqual(
            {n: r['output'] for n, r in zip(subset, result['runs'])},
            dict.fromkeys(subset, 'match'),
            [r for r in result['runs'] if r['output'] != 'match'],
        )
        self.assertEqual({r['java_exit'] for r in result['runs']}, {0})   # two programs that fail alike would match as well
        self.assertEqual([k for k, f in result['functions'].items() if f['status'] == 'mismatch'], [])
        if idiomatic:
            self.assertIn('idiomatic_rewrites', result['migration'])
        else:
            self.assertGreaterEqual(sum(f['status'] == 'tested-only' for f in result['functions'].values()), 30)

    def test_conformance_programs_agree_call_by_call_0(self):
        self._check_conformance_shard(0, 4)

    def test_conformance_programs_agree_call_by_call_1(self):
        self._check_conformance_shard(1, 4)

    def test_conformance_programs_agree_call_by_call_2(self):
        self._check_conformance_shard(2, 4)

    def test_conformance_programs_agree_call_by_call_3(self):
        self._check_conformance_shard(3, 4)

    def test_an_object_stream_of_a_class_written_by_hand_stops_by_name(self):
        source = self.write('Held.java', 'import java.io.*; public class Held { public static void main(String[] a) throws IOException { try { new ObjectOutputStream(new ByteArrayOutputStream()).writeObject(new IllegalStateException("x")); } catch (Throwable t) { } System.out.println("went on"); } }')
        done = subprocess.run(java_csharp.run_command(java_csharp.build(java_csharp.migrate([source], self.root / 'out', main='Held'))), capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout), (70, ''))   # Java writes it, so a NotSerializableException would be wrong
        self.assertIn('an object stream with java.lang.IllegalStateException', done.stderr)

    def test_keep_takes_a_constructor_of_a_library_that_only_reflection_reaches(self):
        source = self.write('Kept.java', 'public class Kept { public static void main(String[] a) throws Exception { System.out.println(new Shelf.Bean(1, 2).s); Class<?> c = Class.forName("Shelf$" + a[0]); System.out.println(((Shelf.Bean) c.getConstructor(String[].class).newInstance((Object) a)).s); } }')
        library = self.write('Shelf.java', 'public class Shelf { public static class Bean { public final String s; public Bean(String[] a) { s = "array " + a.length; } public Bean(int... n) { s = "ints " + n.length; } } }')
        for spelling, code, output in ((None, 70, 'ints 2\n'), ('[Ljava.lang.String;', 0, 'ints 2\narray 1\n'), ('java.lang.String[]', 0, 'ints 2\narray 1\n')):
            with self.subTest(spelling):
                keep = [f'Shelf$Bean#<init>({spelling})'] if spelling else []
                done = subprocess.run([*java_csharp.run_command(java_csharp.build(java_csharp.migrate([source], self.root / 'out', main='Kept', libraries=[library], keep=keep))), 'Bean'], capture_output=True, text=True, timeout=60)
                self.assertEqual((done.returncode, done.stdout), (code, output), done.stderr)
                if not spelling:
                    self.assertIn('Shelf$Bean#<init>([Ljava.lang.String;)', done.stderr)

    def _check_random_shard(self, start: int, stop: int):
        result = differential(range(start, stop), self.root)
        self.assertEqual(result['different'], [])
        self.assertEqual(result['matched'], stop - start)

    def test_random_programs_agree_9000_9050(self):
        self._check_random_shard(9000, 9050)

    def test_random_programs_agree_9050_9100(self):
        self._check_random_shard(9050, 9100)

    def test_random_programs_agree_9100_9150(self):
        self._check_random_shard(9100, 9150)

    def test_random_programs_agree_9150_9200(self):
        self._check_random_shard(9150, 9200)

    def test_random_programs_agree_9200_9250(self):
        self._check_random_shard(9200, 9250)

    def test_a_wrong_translation_is_caught_and_named(self):
        source = self.write('Sum.java', 'public class Sum { static int inc(int x) { return x + 1; } static int twice(int x) { return inc(inc(x)); } static int idle() { return 3; } public static void main(String[] a) { System.out.println(twice(5) > 0); } }')
        real = java_csharp.build

        def sabotaged(migration, **options):
            path = next(f for f in migration.files if f.name == 'Sum.cs')
            text = path.read_text(encoding='utf-8')
            self.assertIn('return x + 1;', text)
            path.write_text(text.replace('return x + 1;', 'return x + 2;'), encoding='utf-8')
            return real(migration, **options)

        java_csharp.build = sabotaged
        self.addCleanup(setattr, java_csharp, 'build', real)
        result = java_csharp.compare([source], self.root / 'out', main='Sum')
        self.assertEqual(result['runs'][0]['output'], 'match')   # the printed output alone would have hidden it
        self.assertEqual(result['status'], 'mismatch')
        self.assertIn('Sum#inc(int)', result['culprits'])
        self.assertEqual(result['functions']['Sum#idle()']['status'], 'unverified')

    def test_unsupported_code_is_rejected_with_every_reason(self):
        source = self.write('Bad.java', 'class Bad {\n  native int f();\n  static Object g() throws Exception {\n    return Bad.class.getProtectionDomain();\n  }\n}\n')
        with self.assertRaises(JavaCSharpError) as caught:
            java_csharp.migrate([source], self.root / 'out')
        text = '\n'.join(caught.exception.details)
        self.assertIn('Bad.java:2', text)
        self.assertIn('Bad.java:4', text)
        self.assertFalse((self.root / 'out' / 'src').exists())

    def test_a_super_call_that_csharp_would_give_to_another_overload_is_rejected(self):
        source = self.write('Over.java', 'class Over {\n  static class A { String f(String s) { return "a"; } }\n  static class B extends A { String f(Object o) { return "b"; } }\n  static class C extends B {\n    String f(String s) { return super.f(s); }\n  }\n}\n')
        with self.assertRaises(JavaCSharpError) as caught:
            java_csharp.migrate([source], self.root / 'out')
        self.assertIn('Over.java:5 (Over.C): a super call that C# would give to another overload', '\n'.join(caught.exception.details))

    def test_java_errors_are_reported_as_such(self):
        source = self.write('Broken.java', 'class Broken { int f() { return "x"; } }')
        with self.assertRaisesRegex(JavaCSharpError, 'Broken.java:1'):
            java_csharp.migrate([source], self.root / 'out')

    def test_an_accepted_gap_stops_the_program_even_when_the_exception_is_swallowed(self):
        source = self.write('Gap.java', 'public class Gap { public static void main(String[] a) { try { System.out.println(Gap.class.getProtectionDomain()); } catch (Throwable t) { System.out.println("hidden"); } } }')
        with self.assertRaises(JavaCSharpError):
            java_csharp.migrate([source], self.root / 'out', main='Gap')
        migration = java_csharp.migrate([source], self.root / 'out', main='Gap', accept=['java.lang.Class#getProtectionDomain()'])
        done = subprocess.run(java_csharp.run_command(java_csharp.build(migration)), capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 70)
        self.assertIn('getProtectionDomain', done.stderr)

    def test_command_line_writes_a_library_and_its_project(self):
        shutil.copyfile(CONFORMANCE / 'Basics.java', self.root / 'Basics.java')
        self.assertEqual(cli([str(self.root / 'Basics.java'), '--out', str(self.root / 'lib')]), 0)
        self.assertTrue((self.root / 'lib' / 'migrated.dll').is_file())
        csproj = (self.root / 'lib' / 'Migrated.csproj').read_text(encoding='utf-8')
        self.assertIn('<OutputType>Library', csproj)
        self.assertRegex(csproj, r'<TargetFramework>(net8\.0|net10\.0|net48)</TargetFramework>')

    def test_a_projects_own_tests_gate_the_migration(self):
        greeting = '''package app;
import java.io.*;
public class Greeting {
  public static String read() throws IOException {
    try (BufferedReader r = new BufferedReader(new InputStreamReader(Greeting.class.getResourceAsStream("/app/word.txt")))) { return r.readLine(); }
  }
  public static int half(int x) { if (x % 2 != 0) throw new IllegalArgumentException("odd " + x); return x / 2; }
}
'''
        tests = '''package app;
import static org.junit.jupiter.api.Assertions.*;
import org.junit.jupiter.api.*;
import org.junit.jupiter.params.ParameterizedTest;
import org.junitpioneer.jupiter.*;
import org.junit.jupiter.params.provider.ValueSource;
public class GreetingTest {
  @Test public void reads() throws Exception { assertEquals("hello", Greeting.read()); }
  @ParameterizedTest @ValueSource(ints = {2, 4, 10}) public void halves(int x) { assertEquals(x, 2 * Greeting.half(x)); }
  @Test public void rejectsOdd() { assertThrows(IllegalArgumentException.class, () -> Greeting.half(3)); }
  @Test public void readsByAddress() throws Exception {
    java.net.URL u = Greeting.class.getResource("/app/word.txt");
    assertEquals("", u.getHost());
    assertEquals("hello", java.nio.file.Files.readAllLines(java.nio.file.Paths.get(u.toURI())).get(0));
  }
  @Test public void isWrong() { assertEquals(3, Greeting.half(8)); }
  static final java.util.List<String> log = new java.util.ArrayList<>();
  @BeforeEach public void outer() { log.clear(); log.add("outer"); }
  @Nested class Inner {
    @BeforeEach void inner() { log.add("inner"); }
    @Test void hooksRunFromTheOutside() { assertEquals("[outer, inner]", log.toString()); }
    @Nested class Deeper { @Test void seesBoth() { assertEquals(2, log.size()); } }
  }
  @TestFactory public java.util.List<DynamicTest> made() { return java.util.List.of(DynamicTest.dynamicTest("good", () -> assertEquals(1, Greeting.half(2))), DynamicTest.dynamicTest("bad", () -> Greeting.half(3))); }
  @Test @DefaultLocale(language = "tr", country = "TR") @DefaultTimeZone("Asia/Tokyo") public void elsewhere() { assertEquals("\\u0130", "i".toUpperCase()); assertEquals("Asia/Tokyo", java.util.TimeZone.getDefault().getID()); }
  @Test public void home() { assertEquals("I", "i".toUpperCase()); assertEquals("en_US", java.util.Locale.getDefault().toString()); }
}
'''
        for name, text in {'src/app/Greeting.java': greeting, 'src/app/word.txt': 'hello\n', 'test/app/GreetingTest.java': tests}.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text, encoding='utf-8')
        out = self.root / 'out'
        self.assertEqual(cli([str(self.root / 'src'), '--tests', str(self.root / 'test'), '--resources', str(self.root / 'src'), '--out', str(out), '--trusted']), 0)
        result = json.loads((out / 'tests.json').read_text(encoding='utf-8'))
        self.assertEqual((result['tests'], result['same'], result['passed_on_jvm']), (10, 10, 8), result['different'])

    def test_junit4_tests_run_and_the_rest_is_named(self):
        files = {'src/m/M.java': 'package m; public class M { }',
                 'src/org/junit/runner/RunWith.java': 'package org.junit.runner; public @interface RunWith { Class<?> value(); }',
                 'src/org/junit/runners/Parameterized.java': 'package org.junit.runners; public class Parameterized { }',
                 'src/org/junit/Rule.java': 'package org.junit; public @interface Rule { }',
                 'test/u/U.java': JUNIT4,
                 'test/u/AllTests.java': 'package u;\nimport org.junit.runners.Suite;\n@Suite.SuiteClasses({U.class}) public class AllTests { }'}
        for name, text in files.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text, encoding='utf-8')
        out = self.root / 'out'
        self.assertEqual(cli([str(self.root / 'src'), '--tests', str(self.root / 'test'), '--out', str(out), '--trusted']), 0)
        result = json.loads((out / 'tests.json').read_text(encoding='utf-8'))
        self.assertEqual((result['tests'], result['same'], result['passed_on_jvm']), (9, 9, 4), result['different'])
        self.assertEqual(result['not_run'], {'u.WithRule#ruled': '@Rule', 'u.WithRunner#run': '@RunWith'})

    def test_random_programs_are_reproducible(self):
        self.assertEqual(program(7), program(7))
        self.assertNotEqual(program(7), program(8))

    def test_idiomatic_rewrites_preserve_behavior(self):
        from compiler_pipeline.java_csharp.idiomatic import AST_REWRITES, apply_rewrites

        sample = (
            'string t = "if (x is string) { string y = (string)x; }";\n'
            'for (int i = 0; i < arr.Length; i++) { int item = arr[i]; sum += item; }\n'
            'switch (code) { case 1: return "one"; case 2: return "two"; default: return "other"; }\n'
        )
        rewritten, counts = apply_rewrites(sample)
        self.assertEqual(counts['indexed_array_foreach'], 1)
        self.assertEqual(counts['constant_switch_expression'], 1)
        self.assertIn('string t = "if (x is string) { string y = (string)x; }";', rewritten)
        self.assertIn('foreach (int item in arr) {', rewritten)
        self.assertIn('return code switch { 1 => "one", 2 => "two", _ => "other" };', rewritten)

        # AST-moved rewrites must not be handled by regexes in idiomatic.py.
        ast_only_text = (
            'int a = java.lang.Integer.valueOf(1).intValue();\n'
            'string s = name == null ? "none" : name;\n'
            'if (obj is string) { string v = (string)obj; return v.Length; }\n'
            'string dc = (string)(string)obj;\n'
            'if (flag) { return true; } else { return false; }\n'
        )
        self.assertEqual(apply_rewrites(ast_only_text)[0], ast_only_text)
        for name in AST_REWRITES:
            self.assertNotIn(name, counts)

        bounded_sample = (
            'int idx = JavaString.indexOf(s, "ab");\n'
            'bool st = JavaString.startsWith(s, "pre");\n'
            'bool en = JavaString.endsWith(s, "suf");\n'
            'string rep = JavaString.replace(s, "old", "new");\n'
            'string jn = JavaString.join(",", new string[] { "a", "b" });\n'
            'string pad = JavaString.format(java.util.Locale.ROOT, "%05d", 42);\n'
            'int ab = JavaMath.abs(-12);\n'
            'double ce = JavaMath.ceil(-2.5);\n'
            'double fl = JavaMath.floor(2.7);\n'
            'double sq = JavaMath.sqrt(9.0);\n'
            'int cm = JavaString.compareTo(s, "abc");\n'
            'bool ei = JavaString.equalsIgnoreCase(s, "Hello");\n'
            'string sb = new java.lang.StringBuilder().append("foo").append("-").append("bar").toString();\n'
        )
        # Default proved-only mode must leave bounded patterns untouched.
        self.assertEqual(apply_rewrites(bounded_sample)[0], bounded_sample)
        b_out, b_counts = apply_rewrites(bounded_sample, include_bounded=True)
        self.assertEqual(b_counts['ordinal_string_calls'], 3)
        self.assertEqual(b_counts['nonempty_string_replace'], 1)
        self.assertEqual(b_counts['nonnull_string_join'], 1)
        self.assertEqual(b_counts['nonneg_zero_pad_format'], 1)
        self.assertEqual(b_counts['safe_math_calls'], 4)
        self.assertEqual(b_counts['j2n_ordinal_string_compare'], 2)
        self.assertEqual(b_counts['local_stringbuilder_concat'], 1)
        self.assertIn('s.IndexOf("ab", System.StringComparison.Ordinal)', b_out)
        self.assertIn('s.StartsWith("pre", System.StringComparison.Ordinal)', b_out)
        self.assertIn('s.EndsWith("suf", System.StringComparison.Ordinal)', b_out)
        self.assertIn('s.Replace("old", "new")', b_out)
        self.assertIn('string.Join(",", new string[] { "a", "b" })', b_out)
        self.assertIn('(42).ToString("D5", System.Globalization.CultureInfo.InvariantCulture)', b_out)
        self.assertIn('System.Math.Abs(-12)', b_out)
        self.assertIn('System.Math.Ceiling(-2.5)', b_out)
        self.assertIn('System.Math.Floor(2.7)', b_out)
        self.assertIn('System.Math.Sqrt(9.0)', b_out)
        self.assertIn('string.CompareOrdinal(JRT.nonNull(s), "abc")', b_out)
        self.assertIn('JRT.nonNull(s).Equals("Hello", System.StringComparison.OrdinalIgnoreCase)', b_out)
        self.assertIn('string.Concat("foo", "-", "bar")', b_out)

        for unsafe_bounded in (
            'string r = JavaString.replace(s, "", "x");',
            'string p = JavaString.format(java.util.Locale.ROOT, "%05d", -42);',
            'int i = JavaString.indexOf(s, other);',
            'string j = JavaString.join(",", new string[] { "a", other });',
            'int m = JavaMath.abs(-2147483648);',
            'long ml = JavaMath.abs(-9223372036854775808L);',
            'double c0 = JavaMath.ceil(-0.5);',
            'double sn = JavaMath.sqrt(-1.0);',
            'bool eu = JavaString.equalsIgnoreCase(s, "straße");',
            'string sbx = new java.lang.StringBuilder().append("a").append(x).toString();',
        ):
            self.assertEqual(apply_rewrites(unsafe_bounded, include_bounded=True)[0], unsafe_bounded, unsafe_bounded)

        for unsafe in (
            'for (int i = 0; i < arr.Length; i++) { int item = arr[i]; sum += i; }',
            'for (int i = 0; i < arr.Length; i++) { int item = arr[i]; arr[i] = item + 1; }',
            'for (int i = 0; i < arr.Length; i++) { int item = arr[i]; item = 2; }',
            'switch (code) { case 1: return "one"; case 2: return "two"; }',
            'switch (code) { case 1: case 2: return "small"; default: return "other"; }',
        ):
            self.assertEqual(apply_rewrites(unsafe)[0], unsafe, f'must not rewrite: {unsafe}')

        src = self.write('Idiom.java', (
            'public class Idiom {\n'
            '  static int check(Object o, String s, boolean b) {\n'
            '    int n = Integer.valueOf(5).intValue();\n'
            '    String v = s == null ? "d" : s;\n'
            '    String w = s != null ? s : "e";\n'
            '    String dc = (String)(String)o;\n'
            '    if (o instanceof String) { String t = (String) o; n += t.length(); }\n'
            '    return (b ? 1 : 0) + n + v.length() + w.length() + (dc == null ? 0 : dc.length());\n'
            '  }\n'
            '  static int withElse(Object o) {\n'
            '    if (o instanceof String) { String s = (String) o; return s.length(); } else { String s = "x"; return s.length(); }\n'
            '  }\n'
            '  static boolean pos(int x) { if (x > 0) { return true; } else { return false; } }\n'
            '  static boolean neg(int x) { if (x < 0) { return true; } return false; }\n'
            '  static boolean inv(int x) { if (x == 0) return false; else return true; }\n'
            '  static Boolean boxedPos(int x) { if (x > 0) { return true; } else { return false; } }\n'
            '  static int sumArr(int[] arr) {\n'
            '    int s = 0;\n'
            '    for (int i = 0; i < arr.length; i++) { int item = arr[i]; s += item; }\n'
            '    return s;\n'
            '  }\n'
            '  static String label(int code) {\n'
            '    switch (code) { case 1: return "one"; case 2: return "two"; default: return "other"; }\n'
            '  }\n'
            '  static String tail(String x, String y) { return x == null ? "none" : x + y; }\n'
            '  static long square(int i) { return Long.valueOf(i).longValue() * i; }\n'
            '  public static void main(String[] a) {\n'
            '    System.out.println(tail(null, "z") + "," + tail("q", "z") + "," + square(100000));\n'
            '    System.out.println(check("hi", null, true) + "," + check("a", "abc", false) + "," + withElse("hey") + "," + withElse(1));\n'
            '    System.out.println(pos(2) + "," + pos(-1) + "," + neg(-3) + "," + inv(0) + "," + inv(1) + "," + boxedPos(2));\n'
            '    System.out.println(sumArr(new int[]{1, 2, 3, 4}) + "," + label(1) + "," + label(9));\n'
            '  }\n'
            '}\n'
        ))
        plain_out = self.root / 'plain-out'
        plain_migration = java_csharp.migrate([src], plain_out, main='Idiom', idiomatic=False)
        plain_cs = (plain_out / 'src' / 'Idiom.cs').read_text(encoding='utf-8')
        self.assertNotIn('idiomatic_rewrites', plain_migration.report)
        self.assertIn('Integer.valueOf(5).intValue()', plain_cs)
        self.assertNotIn('??', plain_cs)

        out = self.root / 'idiom-out'
        migration = java_csharp.migrate([src], out, main='Idiom', idiomatic=True)
        self.assertIn('idiomatic_rewrites', migration.report)
        info = migration.report['idiomatic_rewrites']
        self.assertTrue(info['enabled'])
        rw = info['rewrites']
        for name in AST_REWRITES:
            self.assertEqual(rw[name]['source'], 'ast')
            self.assertGreaterEqual(rw[name]['count'], 1, name)
        cs_text = (out / 'src' / 'Idiom.cs').read_text(encoding='utf-8')
        self.assertNotIn('Integer.valueOf(5).intValue()', cs_text)
        self.assertIn('if (o is string t)', cs_text)
        self.assertIn('(s ?? ("d"))', cs_text)
        self.assertIn('(s ?? ("e"))', cs_text)
        self.assertNotIn('(string)(string)', cs_text)
        self.assertIn('return x > 0;', cs_text)
        self.assertIn('return x < 0;', cs_text)
        self.assertIn('return !(x == 0);', cs_text)
        # Unsafe cases must stay unrewritten by Emitter.java.
        self.assertIn('Long.valueOf((long)i).longValue()', cs_text)
        self.assertIn('x == null ? "none" : JRT.str(x) + JRT.str(y)', cs_text)
        self.assertNotIn('Boolean.valueOf(x > 0)', cs_text)
        self.assertIn('if (o is string) {', cs_text)

        exe = java_csharp.build(migration)
        home, _, _ = java_csharp.toolchain()
        cls_dir = java_csharp._compile_java(home, self.root, [src], (), None, 60, folder='idiom-java')
        jvm = subprocess.run([str(home / 'bin' / 'java'), '-cp', str(cls_dir), 'Idiom'], capture_output=True, text=True, check=True, timeout=30)
        cs = subprocess.run(java_csharp.run_command(exe), capture_output=True, text=True, check=True, timeout=30)
        self.assertEqual(cs.stdout, jvm.stdout)
        self.assertEqual(cs.stderr, '')

    def test_cross_platform_roslyn_toolchain_helpers(self):
        from unittest import mock
        from compiler_pipeline.routes.contract import RouteError
        from compiler_pipeline.routes import roslyn_toolchain as rt

        with TemporaryDirectory() as tmp:
            root = Path(tmp) / 'dotnet'
            dotnet_exe = root / 'dotnet'
            dotnet_exe.parent.mkdir(parents=True)
            dotnet_exe.write_text('', encoding='utf-8')
            for ver, tfm in (('8.0.404', 'net8.0'), ('10.0.100', 'net10.0')):
                bincore = root / 'sdk' / ver / 'Roslyn' / 'bincore'
                bincore.mkdir(parents=True)
                for dll in ('csc.dll', 'Microsoft.CodeAnalysis.dll', 'Microsoft.CodeAnalysis.CSharp.dll'):
                    (bincore / dll).write_text('', encoding='utf-8')
                ref_dir = root / 'packs' / 'Microsoft.NETCore.App.Ref' / ver / 'ref' / tfm
                ref_dir.mkdir(parents=True)
                (ref_dir / 'System.Runtime.dll').write_text('', encoding='utf-8')
                (ref_dir / 'System.Console.dll').write_text('', encoding='utf-8')

            fake_out = f'8.0.404 [{root / "sdk"}]\n10.0.100 [{root / "sdk"}]\n'
            fake_run = subprocess.CompletedProcess([str(dotnet_exe), '--list-sdks'], 0, fake_out, '')
            with mock.patch.object(rt, 'find_dotnet', return_value=str(dotnet_exe)), \
                 mock.patch.object(rt.subprocess, 'run', return_value=fake_run), \
                 mock.patch.object(rt, 'find_framework_csc', return_value=['C:/VS/csc.exe']):
                sdks = rt.list_dotnet_sdks()
                self.assertEqual([v for v, _ in sdks], ['10.0.100', '8.0.404'])
                self.assertEqual(rt.highest_dotnet_tfm(), 'net10.0')
                self.assertEqual(rt.resolve_tfm('auto'), 'net10.0')
                self.assertEqual(rt.resolve_tfm('net8.0'), 'net8.0')
                self.assertEqual(rt.resolve_tfm('net48'), 'net48')
                dn = rt.find_dotnet_roslyn(preferred_tfm='net8.0')
                self.assertIsNotNone(dn)
                self.assertEqual(dn[2], 'net8.0')
                self.assertEqual([p.name for p in rt.dotnet_reference_dlls(dn[3])], ['System.Console.dll', 'System.Runtime.dll'])
                rc = rt.write_runtimeconfig(Path(tmp) / 'app.runtimeconfig.json', 'net8.0')
                data = json.loads(rc.read_text(encoding='utf-8'))
                self.assertEqual(data['runtimeOptions']['tfm'], 'net8.0')
                self.assertEqual(data['runtimeOptions']['framework']['version'], '8.0.0')
                self.assertEqual(rt.run_managed_cmd(Path(tmp) / 'app.dll'), [str(dotnet_exe), str(Path(tmp) / 'app.dll')])
                self.assertEqual(rt.run_managed_cmd(Path(tmp) / 'app.exe'), [str(Path(tmp) / 'app.exe')])

            with mock.patch.object(rt, 'find_dotnet_roslyn', return_value=None), \
                 mock.patch.object(rt, 'find_framework_csc', return_value=['C:/VS/csc.exe']):
                self.assertEqual(rt.resolve_tfm('auto'), 'net48')

            with self.assertRaises(RouteError):
                rt.resolve_tfm('net6.0')

    def test_long_rem_by_zero_and_idiomatic_bounded(self):
        src = self.write('LongAndBounded.java', (
            'public class LongAndBounded {\n'
            '  static long modLong(long a, long b) { return a % b; }\n'
            '  public static void main(String[] a) {\n'
            '    try {\n'
            '      System.out.println(modLong(10L, 0L));\n'
            '      System.out.println("NO_THROW");\n'
            '    } catch (ArithmeticException e) {\n'
            '      System.out.println("DIV_ZERO");\n'
            '    }\n'
            '    System.out.println(Math.abs(-12) + "," + Math.ceil(-2.5) + "," + Math.floor(2.7) + "," + Math.sqrt(9.0));\n'
            '    System.out.println("abc".compareTo("abd") + "," + "Hello".equalsIgnoreCase("hello"));\n'
            '    System.out.println(new StringBuilder().append("foo").append("-").append("bar").toString());\n'
            '  }\n'
            '}\n'
        ))
        out = self.root / 'lb-out'
        migration = java_csharp.migrate([src], out, main='LongAndBounded', idiomatic=True, idiomatic_bounded=True)
        self.assertTrue(migration.report['idiomatic_rewrites']['include_bounded'])
        exe = java_csharp.build(migration)
        home, _, _ = java_csharp.toolchain()
        cls_dir = java_csharp._compile_java(home, self.root, [src], (), None, 60, folder='lb-java')
        jvm = subprocess.run([str(home / 'bin' / 'java'), '-cp', str(cls_dir), 'LongAndBounded'], capture_output=True, text=True, check=True, timeout=30)
        cs = subprocess.run(java_csharp.run_command(exe), capture_output=True, text=True, check=True, timeout=30)
        self.assertEqual(cs.stdout, jvm.stdout)
        self.assertIn('DIV_ZERO', cs.stdout)
        self.assertEqual(cs.stderr, '')

    def test_conformance_programs_agree_idiomatic_0(self):
        self._check_conformance_shard(0, 4, idiomatic=True)

    def test_conformance_programs_agree_idiomatic_1(self):
        self._check_conformance_shard(1, 4, idiomatic=True)

    def test_conformance_programs_agree_idiomatic_2(self):
        self._check_conformance_shard(2, 4, idiomatic=True)

    def test_conformance_programs_agree_idiomatic_3(self):
        self._check_conformance_shard(3, 4, idiomatic=True)


if __name__ == '__main__':
    unittest.main()
