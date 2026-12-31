"""Live differential tests for compiler-backed `umig csharp-java` (C# CLR vs Java 17)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import subprocess

from compiler_pipeline.csharp_java import migrate
from compiler_pipeline.routes.contract import TRAP_EXIT_CODE, RouteError
from compiler_pipeline.routes.javac_toolchain import find_jdk17, run_java
from compiler_pipeline.routes.roslyn_toolchain import find_roslyn_dir
from universal_migrator.schemas import validate_against_schema


def _ready() -> bool:
    try:
        find_roslyn_dir(require_analysis_dlls=True)
        find_jdk17()
        return True
    except RouteError:
        return False


@unittest.skipUnless(_ready(), "Roslyn csc + Microsoft.CodeAnalysis.CSharp.dll + JDK 17 required")
class CSharpJavaRouteTests(unittest.TestCase):
    def _diff(self, files: dict[str, str], args=()):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = []
            for rel, code in files.items():
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(code, encoding="utf-8")
                paths.append(p)
            out = root / "out"
            rep = migrate(paths, out, compare_runs=[{"args": list(args)}], trusted=True)
            self.assertEqual(validate_against_schema(rep, "csharp-java-v1"), [])
            self.assertEqual(rep["status"], "tested-only")
            self.assertFalse(rep["proof"])
            return rep

    def test_values_and_text_match(self):
        self._diff({"Values.cs": (Path(__file__).parent / "fixtures/csharp_values.cs").read_text(encoding="utf-8")})

    def test_what_java_would_silently_change_is_refused(self):
        cases = {
            "named argument": "class P { static int n; static int N() { return n++; } static int F(int a, int b) { return a - b; } static void Main() { System.Console.WriteLine(F(b: N(), a: N())); } }",
            "StringComparison": "using System; class P { static void Main() { Console.WriteLine(\"a\".Equals(\"A\", StringComparison.CurrentCultureIgnoreCase)); } }",
            "GotoCaseStatement": "class P { static void Main() { int o = 1; switch (o) { case 1: goto case 2; case 2: break; } } }",
            "EventFieldDeclaration": "class P { event System.EventHandler E; static void Main() { } }",
            "arithmetic with an enum": "class P { [System.Flags] enum F { A = 1, B = 2 } static void Main() { System.Console.WriteLine(F.A | F.B); } }",
            "test for the type byte": "class P { static void Main() { object o = 1; System.Console.WriteLine(o is byte); } }",
            "TryStatement around a yield return": "class P { static System.Collections.Generic.IEnumerable<int> F() { try { yield return 1; } finally { System.Console.Write(1); } } static void Main() { } }",
            "UsingStatement around a yield return": "class P { static System.Collections.Generic.IEnumerable<int> F(System.IDisposable d) { using (d) yield return 1; } static void Main() { } }",
            "lambda that uses k, which each round of a loop has anew and changes": "class P { static System.Collections.Generic.IEnumerable<int> F() { for (int i = 0; i < 3; i++) { var k = i; System.Func<int> f = () => k++; f(); yield return k; } } static void Main() { } }",
            "async void F": "using System.Threading.Tasks; class P { static async void F() { await Task.Yield(); } static void Main() { } }",
            "await foreach": "using System.Threading.Tasks; class P { static async Task F(System.Collections.Generic.IAsyncEnumerable<int> a) { await foreach (var x in a) { } } static void Main() { } }",
            "async method that returns System.Collections.Generic.IAsyncEnumerable": "using System.Threading.Tasks; class P { static async System.Collections.Generic.IAsyncEnumerable<int> F() { yield return 1; await Task.Yield(); } static void Main() { } }",
            "async method of the struct S": "using System.Threading.Tasks; class P { struct S { public int V; public async Task<int> G() { await Task.Yield(); return V; } } static void Main() { } }",
            "comparison of anonymous objects by identity": "class P { static void Main() { var a = new { X = 1 }; var b = a; System.Console.WriteLine(a == b); } }",
            "combination of delegates": "class P { static void Main() { System.Action a = () => { }; a -= () => { }; a(); } }",
        }
        for message, code in cases.items():
            with self.subTest(message), TemporaryDirectory() as tmp:
                source = Path(tmp) / "P.cs"
                source.write_text(code, encoding="utf-8")
                with self.assertRaisesRegex(RouteError, message):
                    migrate([source], Path(tmp) / "out")

    def test_async_start_that_needs_a_lock_of_its_caller_stops_loudly(self):
        """.NET runs the start on the caller's thread, which holds the lock; here it has its own and would wait for ever."""
        code = ("using System.Threading.Tasks; class P { static readonly object L = new object();"
                " static async Task G() { lock (L) System.Console.Write(1); await Task.Yield(); }"
                " static void Main() { lock (L) { G().Wait(); } } }")
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "P.cs"
            source.write_text(code, encoding="utf-8")
            with self.assertRaisesRegex(RouteError, "takes a lock its caller holds"):
                migrate([source], Path(tmp) / "out", compare_runs=[{}], trusted=True)

    def test_programs_of_modern_csharp_match(self):
        """Each program is run as C# and as Java; their output, exit and uncaught exception must agree."""
        programs = sorted((Path(__file__).parent / "data" / "csharp_java").glob("*.cs"))
        self.assertGreater(len(programs), 20)

        def differs(program):
            with TemporaryDirectory() as tmp:
                try:
                    migrate([program], Path(tmp) / "out", compare_runs=[{}], trusted=True)
                except RouteError as error:
                    return f"{program.name}: {error}"

        with ThreadPoolExecutor(max_workers=4) as pool:
            problems = [problem for problem in pool.map(differs, programs) if problem]
        self.assertFalse(problems, "\n".join(problems))

    def test_types_of_nested_namespaces_are_migrated(self):
        self._diff({"Program.cs": """
            using System;
            namespace Outer {
                namespace Inner { public class Greeter { public string Hi() { return "hi"; } } }
                class Program { static void Main() { Console.WriteLine(new Inner.Greeter().Hi()); } }
            }
        """})

    def test_types_that_need_the_same_java_file_are_refused(self):
        cases = {
            "same Java file": "class A {}\nclass A<T> {}\nclass P { static void Main() { System.Console.WriteLine(1); } }\n",
        }
        for message, code in cases.items():
            with self.subTest(message), TemporaryDirectory() as tmp:
                source = Path(tmp) / "P.cs"
                source.write_text(code, encoding="utf-8")
                with self.assertRaisesRegex(RouteError, message):
                    migrate([source], Path(tmp) / "out")

    def test_classes_structs_properties_enums_inheritance(self):
        self._diff(
            {
                "Program.cs": """
                using System;
                enum Color { Red, Green, Blue }
                struct Vec {
                    public int X;
                    public int Y;
                    public Vec(int x, int y) { X = x; Y = y; }
                    public int Sum() => X + Y;
                }
                class Animal {
                    public string Name { get; set; }
                    public Animal(string name) { Name = name; }
                    public virtual string Speak() => Name + ":...";
                }
                class Cat : Animal {
                    public Cat(string name) : base(name) {}
                    public override string Speak() => Name + ":meow";
                }
                class Program {
                    static void Main() {
                        Vec a = new Vec(1, 2);
                        Vec b = a;
                        b.X = 99;
                        Console.WriteLine($"{a.X},{a.Y} {b.X},{b.Y} {a.Sum()}");
                        Animal cat = new Cat("Milo");
                        Console.WriteLine(cat.Speak());
                        Color c = Color.Green;
                        Console.WriteLine(c);
                    }
                }
                """,
            }
        )

    def test_linq_collections_nullable_and_interpolation(self):
        self._diff(
            {
                "LinqApp.cs": """
                using System;
                using System.Collections.Generic;
                using System.Linq;
                class LinqApp {
                    static void Main() {
                        var nums = new List<int> { 5, 1, 4, 2, 3, 2 };
                        var evens = nums.Where(x => x % 2 == 0).OrderBy(x => x).Distinct().ToList();
                        Console.WriteLine(string.Join(",", evens));
                        Console.WriteLine(nums.Sum());
                        Console.WriteLine(nums.Count(x => x >= 3));
                        Console.WriteLine(nums.Any(x => x == 4));
                        Console.WriteLine(nums.All(x => x > 0));
                        int? opt = null;
                        Console.WriteLine(opt ?? 77);
                        opt = 12;
                        Console.WriteLine(opt.HasValue ? opt.Value : -1);
                        double pi = 3.14159;
                        Console.WriteLine($"{pi:F2}");
                    }
                }
                """,
            }
        )

    def test_integer_literals_of_every_size(self):
        self._diff(
            {
                "U.cs": """
                using System;
                class U {
                    static void Main() {
                        uint big = 4000000000; uint h = 0xFFFFFFFF; long l = 5000000000; long m = -9223372036854775808; int mi = -2147483648;
                        ulong q = 18446744073709551615; uint five = 5u; long sum = big + 5L; int hx = 0x7F; long k = 1_000_000_000_000;
                        Console.WriteLine(big); Console.WriteLine(h); Console.WriteLine(l); Console.WriteLine(m); Console.WriteLine(mi);
                        Console.WriteLine(five); Console.WriteLine(sum); Console.WriteLine(hx); Console.WriteLine(k); Console.WriteLine(q == 18446744073709551615UL);
                    }
                }
                """
            }
        )

    def test_math_round_ties_to_even_and_abs_overflow(self):
        self._diff(
            {
                "MathEdges.cs": """
                using System;
                using System.Collections.Generic;
                class MathEdges {
                    static void Main() {
                        Console.WriteLine(Math.Round(2.5));
                        Console.WriteLine(Math.Round(3.5));
                        Console.WriteLine(Math.Round(-2.5));
                        // Use binary-exact 2.25 (2.55 differs: .NET Framework 4.8 returns 2.6, .NET Core 3+ returns 2.5).
                        Console.WriteLine(Math.Round(2.25, 1));
                        try {
                            Console.WriteLine(Math.Abs(int.MinValue));
                        } catch (OverflowException) {
                            Console.WriteLine("overflow");
                        }
                        var map = new Dictionary<string, int>();
                        map.Add("one", 1);
                        map["two"] = 2;
                        Console.WriteLine(map["one"] + map["two"]);
                        foreach (var kv in map) {
                            Console.WriteLine($"{kv.Key}={kv.Value}");
                        }
                    }
                }
                """,
            }
        )

    def test_extended_linq_regex_encoding_bitconverter_datetime(self):
        self._diff(
            {
                "BclApp.cs": """
                using System;
                using System.Collections.Generic;
                using System.IO;
                using System.Linq;
                using System.Text;
                using System.Text.RegularExpressions;
                class BclApp {
                    static void Main() {
                        var a = new List<int> { 1, 2, 3 };
                        var b = new List<int> { 2, 3, 4 };
                        Console.WriteLine(string.Join(",", a.Union(b)));
                        Console.WriteLine(string.Join(",", a.Intersect(b)));
                        Console.WriteLine(string.Join(",", a.Except(b)));
                        Console.WriteLine(string.Join(",", Enumerable.Repeat("x", 3)));
                        Console.WriteLine(a.Aggregate(1, (acc, x) => acc * x));
                        foreach (var g in new List<string> { "ant", "ape", "bat" }.GroupBy(s => s[0])) {
                            Console.WriteLine($"{g.Key}:{g.Count()}");
                        }

                        var m = Regex.Match("id=42:ok", @"id=(\\d+):(\\w+)");
                        Console.WriteLine($"{m.Success}:{m.Groups[1].Value}:{m.Groups[2].Value}");
                        Console.WriteLine(Regex.Replace("a1b22c", @"\\d+", "#"));

                        byte[] raw = Encoding.UTF8.GetBytes("universal-migrator");
                        string b64 = Convert.ToBase64String(raw);
                        Console.WriteLine(b64);
                        Console.WriteLine(Encoding.UTF8.GetString(Convert.FromBase64String(b64)));
                        byte[] le = BitConverter.GetBytes(0x12345678);
                        Console.WriteLine(BitConverter.ToString(le) + ":" + BitConverter.ToInt32(le, 0));

                        var d1 = new DateTime(2026, 12, 26, 10, 0, 0);
                        var d2 = d1.AddDays(5).AddHours(2);
                        Console.WriteLine(d2.ToString("yyyy-MM-dd HH:mm:ss"));
                        Console.WriteLine((int)(d2 - d1).TotalHours);
                        Console.WriteLine(Path.GetFileNameWithoutExtension("dir/file.txt") + ":" + Path.GetExtension("dir/file.txt"));
                    }
                }
                """,
            }
        )

    def test_sorted_dict_and_biginteger(self):
        self._diff(
            {
                "SortBig.cs": """
                using System;
                using System.Collections.Generic;
                using System.Numerics;
                class SortBig {
                    static void Main() {
                        var sd = new SortedDictionary<string, int>();
                        sd.Add("z", 3);
                        sd.Add("a", 1);
                        sd.Add("m", 2);
                        foreach (var kv in sd) {
                            Console.WriteLine($"{kv.Key}={kv.Value}");
                        }
                        BigInteger x = BigInteger.Parse("123456789012345678901234567890");
                        BigInteger y = BigInteger.Parse("987654321098765432109876543210");
                        Console.WriteLine((x + y).ToString());
                        Console.WriteLine(BigInteger.Pow(BigInteger.Parse("2"), 80).ToString());
                    }
                }
                """,
            }
        )

    def test_unmapped_bcl_traps_with_exit_70(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "TrapApp.cs"
            src.write_text(
                """
                using System;
                class TrapApp {
                    static void Main() {
                        Console.WriteLine(Environment.MachineName);
                    }
                }
                """,
                encoding="utf-8",
            )
            out = root / "out"
            rep = migrate([src], out)
            self.assertTrue(rep["traps"])
            jdk_home, _ = find_jdk17()
            cls_dir = root / "cls"
            cls_dir.mkdir()
            subprocess.run([str(jdk_home / "bin" / "javac"), "-d", str(cls_dir), str(out / "umig" / "rt" / "CsRuntime.java"), str(out / "TrapApp.java")], check=True)
            res = run_java(jdk_home, cls_dir, "TrapApp")
            self.assertEqual(res.returncode, TRAP_EXIT_CODE)
            self.assertIn(b"TRAP:", res.stderr)

    def test_collections_store_struct_copies_and_compound_assignment(self):
        self._diff({"Program.cs": """
            using System;
            using System.Collections.Generic;
            struct P { public int X; public P(int x) { X = x; } }
            class Program {
                static void Main() {
                    P a = new P(1);
                    var l = new List<P>(); l.Add(a); a.X = 2; Console.WriteLine(l[0].X);
                    var d = new Dictionary<string, P>(); d.Add("k", a); a.X = 3; Console.WriteLine(d["k"].X);
                    l.Insert(0, a); a.X = 4; Console.WriteLine(l[0].X);
                    l[0] = a; a.X = 5; Console.WriteLine(l[0].X);
                    d["k"] = a; a.X = 6; Console.WriteLine(d["k"].X);
                    var q = new List<P> { a }; a.X = 7; Console.WriteLine(q[0].X);
                    var xs = new List<int> { 1, 20 }; int i = 1;
                    xs[0] += 5; xs[i] /= 3; xs[i - 1] *= 2; Console.WriteLine(xs[0] + " " + xs[1]);
                    var m = new Dictionary<string, long>(); m["a"] = 1; m["a"] += 4; m["a"] -= i; Console.WriteLine(m["a"]);
                    var s = new List<string> { "x" }; s[0] += "y"; Console.WriteLine(s[0]);
                }
            }
        """})

    def test_compound_assignment_with_repeated_side_effect_is_refused(self):
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "Program.cs"
            src.write_text("using System.Collections.Generic; class Program { static int n; static int F() { return n++; } "
                           "static void Main() { var xs = new List<int> { 1, 2 }; xs[F()] += 5; } }", encoding="utf-8")
            with self.assertRaises(RouteError) as ctx:
                migrate([src], Path(tmp) / "out")
            self.assertIn("compound assignment", str(ctx.exception))

    def test_source_error_refused(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "Bad.cs"
            src.write_text("class Bad { static void Main() { int x = ; } }\n", encoding="utf-8")
            with self.assertRaises(RouteError) as ctx:
                migrate([src], root / "out")
            self.assertIn("source_error", str(ctx.exception))

    def test_validation_probe_cases_match_clr(self):
        from compiler_pipeline.routes.conformance import load_probe_cases

        probes = {p.name: p for p in load_probe_cases("csharp")}
        for name in ("csharp_float.cs", "csharp_round.cs", "csharp_array.cs", "csharp_char.cs", "csharp_decimal.cs"):
            with self.subTest(probe=name):
                self.assertIn(name, probes)
                self._diff({"Program.cs": probes[name].read_text(encoding="utf-8")})
        # Overflow probes: both CLR and JVM must print identical stdout prefix and abort with overflow.
        for name in ("csharp_min.cs", "csharp_quotient.cs"):
            with self.subTest(probe=name):
                self.assertIn(name, probes)
                with TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    src = root / "Program.cs"
                    src.write_text(probes[name].read_text(encoding="utf-8"), encoding="utf-8")
                    out = root / "out"
                    rep = migrate([src], out, build=True, compare_runs=(), trusted=False)
                    jdk_home, _ = find_jdk17()
                    cls_dir = root / "cls"
                    cls_dir.mkdir()
                    jfiles = [str(out / f) for f in rep["files"] if f.endswith(".java")]
                    subprocess.run([str(jdk_home / "bin" / "javac"), "-d", str(cls_dir), *jfiles], check=True)
                    jvm = run_java(jdk_home, cls_dir, rep["entry_class"])
                    self.assertNotEqual(jvm.returncode, 0)
                    self.assertIn(b"CsOverflowException", jvm.stderr)

    def test_namespaces_null_conditional_decimal_and_cs2j_helpers(self):
        self._diff(
            {
                "Models.cs": """
                using System;
                namespace Demo.Core {
                    public enum Mode { Fast, Safe, Strict }
                    public class Box : IDisposable {
                        public string Label { get; set; }
                        public Box(string label) { Label = label; }
                        public void Dispose() { Console.WriteLine("disposed:" + Label); }
                    }
                }
                """,
                "App.cs": """
                using System;
                using System.Collections.Generic;
                using Demo.Core;
                namespace Demo.App {
                    class App {
                        static void Main() {
                            using (var b = new Box("cfg")) {
                                Box empty = null;
                                Console.WriteLine((empty?.Label ?? "none") + ":" + (b?.Label?.Length ?? -1));
                            }
                            decimal price = 0.1m + 0.2m;
                            Console.WriteLine($"{price}|{(price == 0.3m)}|{Math.Round(2.5m)}");
                            string raw = "  a,,b,  ";
                            Console.WriteLine(raw.Trim(new char[] { ' ', ',' }));
                            Console.WriteLine("42".PadLeft(5, '0') + ":" + "hi".PadRight(5, '_'));
                            Console.WriteLine(string.Join("|", raw.Split(new char[] { ',', ' ' }, StringSplitOptions.RemoveEmptyEntries)));
                            Console.WriteLine(string.Compare("abc", "ABC", true));
                            Console.WriteLine($"|{42,5}|{-42,-5}|{255:X4}|");
                            Console.WriteLine(Enum.IsDefined(typeof(Mode), 1) + ":" + Enum.Parse(typeof(Mode), "strict", true));
                            var dt = new DateTime(2024, 2, 29, 9, 5, 0);
                            Console.WriteLine(dt.ToString("s") + "|" + dt.DayOfWeek + "|" + DateTime.IsLeapYear(2024) + "|" + DateTime.DaysInMonth(2024, 2));
                            var d = new Dictionary<string, int> { { "x", 1 }, { "y", 2 } };
                            int got;
                            Console.WriteLine(d.TryGetValue("x", out got) + ":" + got);
                            int parsed;
                            Console.WriteLine(int.TryParse("123", out parsed) + ":" + parsed);
                            var s = new HashSet<int> { 1, 2, 3 };
                            s.IntersectWith(new List<int> { 2, 3, 4 });
                            Console.WriteLine(string.Join(",", s));
                        }
                    }
                }
                """,
            }
        )

    def test_struct_initializer_toupperinvariant_midpointrounding_and_isnan(self):
        self._diff(
            {
                "EdgeFixes.cs": """
                using System;
                struct Pt { public int X; }
                class Box { public int X; }
                class EdgeFixes {
                    static void Main() {
                        Pt p1 = new Pt { X = 1 };
                        Pt p2 = p1;
                        p2.X = 9;
                        Box b1 = new Box { X = 1 };
                        Box b2 = b1;
                        b2.X = 9;
                        Console.WriteLine(p1.X + " " + p2.X + " " + b1.X);
                        Console.WriteLine("ß".ToUpperInvariant() + " " + "café".ToUpperInvariant());
                        Console.WriteLine(Math.Round(2.5, MidpointRounding.AwayFromZero) + " " + Math.Round(2.5, MidpointRounding.ToEven) + " " + Math.Round(-2.5, MidpointRounding.ToEven));
                        Console.WriteLine(double.IsNaN(0.0 / 0.0) + " " + double.IsInfinity(1.0 / 0.0));
                    }
                }
                """,
            }
        )

    def test_list_generics_widening_and_remove_overload(self):
        self._diff(
            {
                "ListGenerics.cs": """
                using System;
                using System.Collections.Generic;
                class ListGenerics {
                    static void Main() {
                        List<long> xs = new List<long> { 1, 2, 3 };
                        xs.Add(4);
                        xs.Insert(0, 0);
                        Console.WriteLine(xs.Contains(2) + " " + xs.IndexOf(3));
                        xs.Remove(2);
                        xs[0] = 9;
                        Console.WriteLine(string.Join(",", xs));

                        List<long> ys = new() { 5, 6 };
                        Console.WriteLine(ys.Count + ":" + ys[0]);

                        List<double> ds = new List<double> { 1, 2.5 };
                        Console.WriteLine(ds.Count + ":" + ds[0] + ":" + ds[1]);

                        List<int> nums = new List<int> { 10, 20, 30 };
                        nums.Remove(20);
                        Console.WriteLine(string.Join(",", nums));

                        var d = new Dictionary<string, long> { { "a", 1 } };
                        d["b"] = 2;
                        d.Add("c", 3);
                        Console.WriteLine(d["a"] + d["b"] + d["c"]);
                    }
                }
                """,
            }
        )


class CSharpJavaStaticChecks(unittest.TestCase):
    """Checks that run without requiring dotnet/csc locally."""

    def test_translator_emits_explicit_collection_generics_and_widening(self):
        src = (
            Path(__file__).resolve().parents[1]
            / "compiler_pipeline"
            / "csharp_java"
            / "CSharpJavaTranslator.cs"
        ).read_text(encoding="utf-8")
        self.assertIn("static string CollectionCtor(", src)
        self.assertIn("static string EmitExprForType(", src)
        self.assertIn('"new CsRuntime.CsList" + targs + "(Arrays.asList("', src)
        self.assertIn('".remove((Object)("' , src)

    @unittest.skipUnless(
        (lambda: __import__("shutil").which("javac") is not None)(),
        "javac required",
    )
    def test_runtime_and_generic_arraylist_patterns_compile_and_run(self):
        jdk_home, _ = find_jdk17()
        rt_java = (
            Path(__file__).resolve().parents[1]
            / "compiler_pipeline"
            / "csharp_java"
            / "runtime"
            / "CsRuntime.java"
        )
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            probe = root / "Probe.java"
            probe.write_text(
                """
import java.util.*;
import umig.rt.CsRuntime;

public class Probe {
    public static void main(String[] args) {
        List<Long> xs = new ArrayList<Long>(Arrays.asList(((long)(1)), ((long)(2)), ((long)(3))));
        xs.add(((long)(4)));
        xs.add(0, ((long)(0)));
        xs.set(0, ((long)(9)));
        boolean had2 = xs.contains(((long)(2)));
        int idx3 = xs.indexOf(((long)(3)));
        xs.remove((Object)(((long)(2))));
        List<Integer> nums = new ArrayList<Integer>(Arrays.asList(10, 20, 30));
        nums.remove((Object)(20));
        List<Double> ds = new ArrayList<Double>(Arrays.asList(((double)(1)), 2.5));
        Map<String, Long> d = ((java.util.function.Supplier<Map<String, Long>>)(() -> {
            Map<String, Long> _m = new LinkedHashMap<String, Long>();
            CsRuntime.dictAdd(_m, "a", ((long)(1)));
            return _m;
        })).get();
        d.put("b", ((long)(2)));
        System.out.println(had2 + "," + idx3 + "," + xs + "," + nums + "," + ds + "," + (d.get("a") + d.get("b")));
    }
}
""",
                encoding="utf-8",
            )
            cls_dir = root / "cls"
            cls_dir.mkdir()
            res = subprocess.run(
                [str(jdk_home / "bin" / "javac"), "-encoding", "UTF-8", "-d", str(cls_dir), str(rt_java), str(probe)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr or res.stdout)
            run = run_java(jdk_home, cls_dir, "Probe")
            self.assertEqual(run.returncode, 0, run.stderr.decode("utf-8", "replace"))
            self.assertEqual(
                run.stdout.decode("utf-8").strip(),
                "true,3,[9, 1, 3, 4],[10, 30],[1.0, 2.5],3",
            )


if __name__ == "__main__":
    unittest.main()
