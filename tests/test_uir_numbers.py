"""Numbers at the width their language gives them, and arrays with two dimensions."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from compiler_pipeline import oracle
from universal_migrator.uir.pipeline import migrate_source
from pools import pool_size


def java(body, rest=""):
    return "java", "import java.util.*;\npublic class Main { " + rest + " public static void main(String[] args) { " + body + " } }\n"


def csharp(body, rest=""):
    return "csharp", "using System; using System.Collections.Generic;\nclass P { " + rest + " static void Main() { " + body + " } }\n"


def cpp(body, rest=""):
    return "cpp", "#include <iostream>\n#include <vector>\n#include <string>\n" + rest + "\nint main() { " + body + " }\n"


SAME = {
    "unch2": csharp('int h = 2147483647; int k = unchecked(h + 1); unchecked { h = h * 3; } Console.WriteLine(k); Console.WriteLine(h); uint u = 4000000000; Console.WriteLine(unchecked(u * 2)); long l = 9223372036854775807; Console.WriteLine(unchecked(l + 1));'),
    "lits": csharp('int a = 2000000000; long b = a + 2000000000L; Console.WriteLine(b); long c = a * 2; Console.WriteLine(c); Console.WriteLine(a + 3000000000); uint u = 7; Console.WriteLine(u - 8); Console.WriteLine(0xFFFFFFFF); Console.WriteLine(-2147483648); Console.WriteLine(10UL * 3); Console.WriteLine(1 << 31); Console.WriteLine(1L << 33); ulong q = 5; Console.WriteLine(q * 3); long m = -9223372036854775808; Console.WriteLine(m); Console.WriteLine(a - 2147483648);'),
    "small4": csharp('byte a = 200, b = 100; int c = a + b; Console.WriteLine(c); a += 100; Console.WriteLine(a); int d = a << 25; Console.WriteLine(d); double f = 1; f += 2; Console.WriteLine(f * 2 == 6); ushort s = 65535; s++; Console.WriteLine(s); Console.WriteLine(s - 1);'),
    "len": csharp('int[] a = new int[3]; int b = a.Length * 1000000000; Console.WriteLine(b); string s = "abc"; Console.WriteLine(s.Length * 1000000000); long l = a.Length * 1000000000; Console.WriteLine(l); var x = new List<int> { 1, 2, 3 }; Console.WriteLine(x.Count * 1000000000); var n = s.Length; Console.WriteLine(n * 1000000000 + 5 - x.Count); Console.WriteLine(s.IndexOf("c") * 2000000000); Console.WriteLine(s.Length * 3000000000L);'),
    "jlen": java('int[] a = new int[3]; int b = a.length * 1000000000; System.out.println(b); String s = "abc"; System.out.println(s.length() * 1000000000); long l = a.length * 1000000000; System.out.println(l); var n = s.length(); System.out.println(n * 1000000000 + s.length()); System.out.println(s.charAt(0) * 100000000); System.out.println(s.length() * 3000000000L); System.out.println((s.length() - 1) * 1500000000 / 2); int h = 0; for (int i = 0; i < s.length(); i++) h = 31 * h + s.charAt(i); System.out.println(h * 1000); System.out.println("" + s.length() * 1000000000);'),
    "cchar": csharp('string s = "abc"; Console.WriteLine(s[0] * 100000000); int h = 0; foreach (char c in s) h = 31 * h + c; Console.WriteLine(h * 1000); Console.WriteLine($"{s.Length * 1000000000}");'),
    "join": csharp('var l = new List<int> { 1, 2 }; Console.WriteLine(string.Join(", ", l)); var t = new List<string> { "a", "b" }; Console.WriteLine(string.Join("-", t)); Console.WriteLine(string.Join(" ", new long[] { 5, 6 }));'),
    "small11": csharp('byte a = 200, b = 100; int c = a + b; Console.WriteLine(c); a += 100; Console.WriteLine(a); int d = a << 25; Console.WriteLine(d); ushort s = 65535; s++; Console.WriteLine(s); Console.WriteLine(s - 1); byte z = 0; Console.WriteLine(z - 1); Console.WriteLine(z - b); Console.WriteLine(~z);'),
    "cflt": csharp('double f = 1; f += 2; Console.WriteLine(f * 2 == 6); Console.WriteLine(G(3) > 1); double[] q = { 1, 2 }; Console.WriteLine(q[0] / 2 < q[1]); int i = 7; f = i; Console.WriteLine(f / 2 == 3.5); f = i / 2; Console.WriteLine(f == 3); Console.WriteLine(i > 2.5 ? 1 : 0); Console.WriteLine((int)(f * i)); var p = new K(4); Console.WriteLine(p.v / 8 == 0.5); p.S(3); Console.WriteLine(p.v == 3);','static double G(double x) { return 2; } class K { public double v; public K(double x) { v = x; } public void S(double y) { v = y; } }'),
    "jflt": java('double f = 1; f += 2; System.out.println(f * 2 == 6); System.out.println(g(3) > 1); double[] q = {1, 2}; System.out.println(q[0] / 2 < q[1]); int i = 7; f = i; System.out.println(f / 2 == 3.5); f = i / 2; System.out.println(f == 3); System.out.println(i > 2.5 ? 1 : 0); System.out.println((int) (f * i)); K p = new K(4); System.out.println(p.v / 8 == 0.5); p.s(3); System.out.println(p.v == 3); f = "abcdefg".length() / 2; System.out.println(f == 3);','static double g(double x) { return 2; } static class K { double v; K(double x) { v = x; } void s(double y) { v = y; } }'),
    "grid_java": java('int[][] a = new int[2][3]; a[1][2] = 5; a[0][0] += 2147483647; a[0][0] += 7; long[][] l = {{1, 2}, {3}}; System.out.println(l[1].length + l[0][1]); boolean[][] b = new boolean[2][2]; b[0][1] = true; System.out.println(b[0][1] && !b[1][1]); System.out.println(a[0][0] + " " + a[1][2] + " " + a.length + " " + a[0].length);'),
    "grid_csharp": csharp('int[,] a = new int[2, 3]; a[1, 2] = 5; a[0, 0] += 7; for (int i = 0; i < a.GetLength(0); i++) { for (int j = 0; j < a.GetLength(1); j++) Console.Write(a[i, j] + " "); Console.WriteLine(); } double[,] d = { { 1, 2.5 }, { 3, 4 } }; Console.WriteLine(d[0, 1] * d[1, 1] == 10);'),
    "grid_cpp": cpp('std::vector<std::vector<int>> a(2, std::vector<int>(3, 4)); a[1][2] = 5; a[0][0] = 1; std::cout << a[0][0] << a[1][0] << a[1][2] << a.size() << a[0].size() << "\\n";'),
}
REFUSED = {
    "clen": csharp('int[,] a = new int[2, 3]; Console.WriteLine(a.Length);'),
    "cvarlen": csharp('var a = new int[2, 3]; Console.WriteLine(a.Length);'),
    "ceach": csharp('var a = new int[2, 2]; foreach (var v in a) Console.WriteLine(v);'),
    "c3": csharp('var a = new int[2, 2, 2]; a[1, 1, 1] = 4; Console.WriteLine(a[1, 1, 1]);'),
}


@pytest.mark.parametrize("name", SAME)
def test_prints_the_same(name):
    lang, source = SAME[name]
    ready = oracle.available_toolchains()
    if not ready[lang]:
        pytest.skip(f"cannot run {lang} here")
    want = oracle.observe_program(source, lang)
    assert want[0] == 0 and want[1], want
    targets = [t for t in oracle.ALL_LANGS if ready[t] and t != lang and not (t == "c" and "grid" in name)]
    with ThreadPoolExecutor(pool_size(4)) as pool:
        got = list(pool.map(lambda t: oracle.observe_program(migrate_source(source, lang, t, use_cache=False), t)[:2], targets))
    assert dict(zip(targets, got)) == dict.fromkeys(targets, want[:2])


@pytest.mark.parametrize("name", REFUSED)
def test_is_refused(name):
    lang, source = REFUSED[name]
    for target in oracle.ALL_LANGS:
        if target != lang:
            with pytest.raises(ValueError):
                migrate_source(source, lang, target, use_cache=False)
