"""Whole numbers and names: every target computes at the width the source language has, stops where it stops, and keeps apart what it keeps apart.

Each of these programs once printed something else in at least one target."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from compiler_pipeline import oracle
from universal_migrator.uir.pipeline import migrate_source

SAME = {
    "shadow": ("c", r"""#include <stdio.h>
int main(void) { int x = 1; { int x = 2; printf("%d\n", x); x++; } printf("%d\n", x); for (int i = 0; i < 2; i++) { int x = i * 5; { long x = 9; printf("%ld\n", x); } printf("%d\n", x); } int i = 7; for (int i = 3; i > 0; i -= 2) printf("%d\n", i); printf("%d %d\n", x, i); return 0; }
"""),
    "shadowp": ("c", r"""#include <stdio.h>
int f(int n) { if (n > 0) { int n = 5; return n; } else { int k = n; { int n = k - 1; k = n; } return k + n; } }
int main(void) { printf("%d %d\n", f(3), f(-3)); return 0; }
"""),
    "rustshadow": ("rust", r"""fn main() { let x = 5; let x = x * 2; { let x = 1; println!("{}", x); } println!("{}", x); let s = "12"; let s: i64 = s.len() as i64; println!("{}", s); for x in 0..2 { let x = x + 10; println!("{}", x); } println!("{}", x); let y = if x > 3 { 1 } else { 2 }; println!("{}", y); }
"""),
    "rustarr": ("rust", r"""fn f(n: i32) -> i32 { let n = n + 1; if n > 3 { let n = 0; return n; } n }
fn main() { println!("{} {}", f(1), f(5)); let mut k = 1; { let k2 = k; k += k2; let k = 9; println!("{}", k); } println!("{}", k); let s = String::from("a"); let s = s + "b"; println!("{}", s); }
"""),
    "javaok": ("java", r"""class Main { public static void main(String[] a) { String s = "ab"; String t = "a"; t += "b"; System.out.println(s.equals(t)); { int k = 1; System.out.println(k); } { String k = "z"; System.out.println(k); } } }
"""),
    "javafields": ("java", r"""class Box { int x = 5; Box(int x) { this.x = x; } int f() { { int x = 3; System.out.println(x); } return x; } int g(int k) { int r = 0; if (k > 0) { int x = 9; r = x; } x += r; return x; } } class Main { public static void main(String[] a) { Box m = new Box(8); System.out.println(m.f() + " " + m.g(1)); } }
"""),
    "javactor": ("java", r"""class B { int x; B(int k) { { int x = 3; k += x; } x = k; } } class Main { public static void main(String[] a) { System.out.println(new B(4).x); } }
"""),
    "c-static-constant": ("c", r"""#include <stdio.h>
static int g(int k) { static const int t[3] = {4, 5, 6}; return t[k]; }
int main(void) { printf("%d\n", g(1)); return 0; }
"""),
    "cpp-default-argument": ("cpp", r"""#include <iostream>
#include <vector>
int f(int a, int b = 3) { return a * b; }
int main() { std::cout << f(2) << " " << f(2, 5) << "\n"; }
"""),
    "csdef": ("csharp", r"""using System; class P { static int F(int a, int b = 2, int c = 3) { return a * 100 + b * 10 + c; } static void Main() { Console.WriteLine(F(1)); { int k = 2; Console.WriteLine(k); } { int k = 3; Console.WriteLine(k); } } }
"""),
    "c-comparison": ("c", r"""#include <stdio.h>
int main(void) { unsigned int u = 1; int i = -2; long long l = -3; unsigned long long w = 2; printf("%d%d%d%d%d%d\n", i < u, l < u, i < w, l < w, u == -1, i > 0u); if (u - 2 > 0) printf("big\n"); if (w - 3 > 10) printf("big\n"); return 0; }
"""),
    "arith": ("c", r"""#include <stdio.h>
int main(void) { unsigned int u = 4294967295u; unsigned int z = u + 1; printf("%u %d %u\n", z, u + 1 == 0, u * 3); int i = -7; unsigned int d = 2; printf("%u %u\n", i / d, i % d); printf("%u %u\n", -d, ~d); printf("%u\n", (u + 2) / 2); printf("%u %u\n", u << 4, u >> 4); u += 3; printf("%u\n", u); u -= 5; printf("%u\n", u); u /= 3; printf("%u\n", u); return 0; }
"""),
    "arith64": ("c", r"""#include <stdio.h>
int main(void) { unsigned long long u = 18446744073709551615ull; printf("%llu %d %llu\n", u + 1, u + 1 == 0, u * 3); long long i = -7; unsigned long long d = 2; printf("%llu %llu\n", i / d, i % d); printf("%llu %llu\n", -d, ~d); printf("%llu %llu\n", u << 4, u >> 4); u += 3; printf("%llu\n", u); u -= 5; printf("%llu\n", u); u /= 3; printf("%llu\n", u); return 0; }
"""),
    "c-argument-and-result": ("c", r"""#include <stdio.h>
unsigned int f(unsigned int a) { return a / 2; }
int g(unsigned char c) { return c; }
unsigned char k(int c) { return c; }
int main(void) { int i = -1; printf("%u %d %d\n", f(i), g(300), k(-1)); unsigned int q = i; unsigned char b = 200; b += 100; printf("%u %d\n", q, b); return 0; }
"""),
    "c-conditional": ("c", r"""#include <stdio.h>
int main(void) { unsigned u = 5; int i = -1; long long r = (u > 9) ? u : i; printf("%lld\n", r); int s = -8 >> 1; printf("%d\n", s); return 0; }
"""),
    "vsize": ("cpp", r"""#include <iostream>
#include <vector>
int main() { std::vector<int> v; int i = -1; if (i < v.size()) std::cout << "a\n"; else std::cout << "b\n"; if (v.size() - 1 > 3) std::cout << "big\n"; v.push_back(4); v.push_back(5); for (size_t k = 0; k < v.size() - 1; k++) std::cout << v[k] << "\n"; int n = 0; while (n < v.size()) n++; std::cout << n << "\n"; for (int k = v.size() - 1; k >= 0; k--) std::cout << v[k] << "\n"; }
"""),
    "cret": ("c", r"""#include <stdio.h>
unsigned int neg(int a) { return -a; }
unsigned long long w(int a) { return a; }
int main(void) { printf("%u %llu\n", neg(3), w(-1)); return 0; }
"""),
    "strlen": ("c", r"""#include <string.h>
#include <stdio.h>
int main(void) { const char* s = "ab"; int k = -1; if (strlen(s) > k) printf("yes\n"); else printf("no\n"); if (strlen(s) - 3 > 0) printf("yes\n"); int d = strlen(s) - 3; printf("%d\n", d); return 0; }
"""),
    "preinc": ("c", r"""#include <stdio.h>
int main(void) { unsigned int u = 0; u--; printf("%u\n", u); ++u; printf("%u\n", u); unsigned int v = u-- ; printf("%u %u\n", u, v); return 0; }
"""),
    "cmpassign": ("c", r"""#include <stdio.h>
int main(void) { int i = 7; unsigned int u = 2; i -= u * 4; printf("%d\n", i); i /= u; printf("%d\n", i); long long l = -9; l /= u; printf("%lld\n", l); i = -9; i %= 4; printf("%d\n", i); u <<= 31; printf("%u\n", u); u = 0xF0u; u |= -1; printf("%u\n", u); u ^= 5; printf("%u\n", u); u >>= 3; printf("%u\n", u); return 0; }
"""),
    "ushort": ("c", r"""#include <stdio.h>
int main(void) { unsigned short a = 65535; a++; short s = 32767; int m = a - 1; printf("%d %d %d\n", a, m, s + 1); unsigned char b = 255; b++; printf("%d\n", b); return 0; }
"""),
    "narrow": ("c", r"""#include <stdio.h>
short half(int a) { return a / 2; }
int take(signed char c) { return c; }
int main(void) { short s = 32767; s++; printf("%d\n", s); s -= 1; printf("%d\n", s); signed char c = 200; printf("%d %d\n", c, take(300)); short k = s * 2; printf("%d %d\n", k, half(200000)); int i = 100000; s = i; printf("%d\n", s); s >>= 1; printf("%d\n", s); for (short q = 0; q < 3; q++) printf("%d\n", q); unsigned short w = 70000; w *= w; printf("%d\n", w); return 0; }
"""),
    "wide": ("c", r"""#include <stdio.h>
int main(void) { int i = 7; long long l = 10; i += l; printf("%d\n", i); int a[2] = {1, 2}; a[1] += l; printf("%d\n", a[1]); i <<= 2; printf("%d\n", i); l -= i; printf("%lld\n", l); int m = l; printf("%d\n", m); return 0; }
"""),
    "fmul": ("c", r"""#include <stdio.h>
int main(void) { int i = 7; i *= 1.5; printf("%d\n", i); i = 2.9; printf("%d\n", i); int j = -7; j /= 2.0; printf("%d\n", j); return 0; }
"""),
    "cshift": ("c", r"""#include <stdio.h>
int main(void) { int x = -16; printf("%d %d %d\n", x >> 2, x / 4, x % 5); long long y = 1LL << 40; printf("%lld\n", y); int t = (int)3000000000LL; printf("%d\n", t); printf("%d\n", (unsigned char)300); printf("%d %d\n", !5, !!5); printf("%d\n", (2 > 1) + (3 > 1)); return 0; }
"""),
    "csarith": ("csharp", r"""using System; class P { static void Main() { int i = int.MaxValue; i++; Console.WriteLine(i); uint u = 0; u--; Console.WriteLine(u); int k = -1; Console.WriteLine(k < u); Console.WriteLine(u + k); byte b = 250; b += 10; Console.WriteLine(b); ulong w = 0; w -= 1; Console.WriteLine(w); Console.WriteLine(-7 / 2 + " " + -7 % 2); long l = u * 2; Console.WriteLine(l); } }
"""),
    "jover": ("java", r"""class Main { public static void main(String[] a) { int i = 2147483647; i++; System.out.println(i); i = i - 1; System.out.println(i); long l = i * 2; System.out.println(l); l = i + 1L; System.out.println(l); int h = 0; for (char c : "hello world".toCharArray()) h = 31 * h + c; System.out.println(h); System.out.println(Math.abs(-5) + Integer.MAX_VALUE); int z = -1; System.out.println(-2147483648 / z); } }
"""),
    "jdiv": ("java", r"""class Main { public static void main(String[] a) { System.out.println(-7 / 2 + " " + -7 % 2 + " " + 7 / -2 + " " + 7 % -2); System.out.println(1 / 2.0 > 0.4); System.out.println((int) 3.99 + " " + (int) -3.99 + " " + (long) 1e10); System.out.println((int) 1e10); } }
"""),
    "jnan": ("java", r"""class Main { public static void main(String[] a) { double d = 0.0; System.out.println((int) (d / d)); System.out.println((long) 1e30); } }
"""),
    "jcomp": ("java", r"""class Main { public static void main(String[] a) { int i = 7; i *= 1.5; System.out.println(i); long l = 3000000000L; i += l; System.out.println(i); i = 7; i /= 2.0; System.out.println(i); i <<= 33; System.out.println(i); i >>>= 1; System.out.println(i); i = -8; i >>>= 28; System.out.println(i); l = -1; l >>>= 60; System.out.println(l); } }
"""),
    "jushr": ("java", r"""class Main { public static void main(String[] a) { long l = -1; System.out.println(l >>> 0); System.out.println(l >>> 60); int i = -1; System.out.println(i >>> 0); System.out.println(i >>> 31); i = 1; int n = 33; System.out.println(i << n); long m = 1; System.out.println(m << 65); l >>>= 60; System.out.println(l); System.out.println((-5 >>> 1) + 1); } }
"""),
    "csshift": ("csharp", r"""using System; class P { static void Main() { int i = 1; int n = 33; Console.WriteLine(i << n); long m = 1; Console.WriteLine(m << 65); i <<= n; Console.WriteLine(i); int k = -8; Console.WriteLine(k >> n); uint u = 8; Console.WriteLine(u >> n); ulong w = 8; Console.WriteLine(w >> (n + 32)); } }
"""),
    "jshift": ("java", r"""class Main { public static void main(String[] a) { int n = 33, k = -8; long c = 34; System.out.println(k >>> n); k >>>= n; System.out.println(k); System.out.println(k >> c); long m = -1; System.out.println(m >>> 65); m >>= n; System.out.println(m); m >>>= 70; System.out.println(m); } }
"""),
    "jstr2": ("java", r"""class Main { public static void main(String[] a) { System.out.println("a" + 1 + 2 + 'c' + true); System.out.println(1 + 2 + "a"); char c = 'b'; int n = c - 'a'; System.out.println(n); System.out.println("" + (char) (c + 1)); System.out.println("h\u00e9".length()); } }
"""),
    "rsarith": ("rust", r"""fn main() { let u: u32 = 0; println!("{}", u.wrapping_sub(1)); let i: i32 = i32::MAX; println!("{}", i.wrapping_add(1)); println!("{} {}", -7 / 2, -7 % 2); let x = 300i32 as u8; println!("{}", x); println!("{}", -1i32 as u32); println!("{}", -1i64 as u64); println!("{}", 3.99f64 as i32); println!("{}", 1e10 as i32); }
"""),
    "rsnum0": ("rust", r"""fn g(n: u64) -> u64 { let mut a = 0; let mut b = 1; for _ in 0..n { let t = a + b; a = b; b = t; } a }
fn main() { println!("{}", g(90)); let mut t = 0; for i in 0..70000 { t += i as i64; } println!("{}", t * 1000000); let mut h: u32 = 5381; for i in 0..5 { h = h.wrapping_mul(33).wrapping_add(i as u32); } println!("{}", h); let x: i32 = 5; println!("{}", 1 << 31); println!("{} {}", i32::MAX, i64::MIN); assert!(x > 3, "no"); assert_eq!(x + 1, 6); println!("{}", -x); let mut c = 0; let v: Vec<i32> = vec![1, 2, 3]; for y in &v { c += y; } println!("{}", c); }
"""),
    "u64": ("rust", r"""fn main() { let v = vec![7usize, 2]; let k = v[0] - v[1]; println!("{} {} {}", k, v[0] * v[1], v[1] + 1); let mut n = v.len(); while n > 0 { n -= 1; println!("{}", n); } let big: u64 = 18446744073709551615; println!("{}", big - 1); println!("{}", (v[1] as i64) - 5); }
"""),
    "pyarith": ("python", r"""a = -7
print(a // 2, a % 3, 2 ** 10, 7 >> 1, ~5, a // -2, a % -3)
"""),
    "pyidx": ("python", r"""def f(xs: list[int], i: int) -> int:
    return xs[i - 1] + xs[i + 1]
print(f([1, 2, 3], 1))
print(len("abc") - 5, (7 % 3) * 2)
class C:
    def __init__(self, n: int) -> None:
        self.n = n
    def up(self) -> None:
        self.n += 1
        self.n *= 9223372036854775807
c = C(0)
c.up()
print(c.n)
"""),
}
# Rust stops these programs, some of them after a first line.
STOPS = {
    "rsstruct": ("rust", r"""struct P { x: i32, n: u64 }
impl P { fn go(&mut self) { self.x += 1; self.n *= 2; } fn d(&self) -> i32 { self.x * 2 } }
fn main() { let mut p = P { x: 3, n: 4 }; p.go(); println!("{} {} {}", p.x, p.n, p.d()); let mut q = P { x: 2147483647, n: 1 }; q.go(); println!("{}", q.x); }
"""),
    "rspanic": ("rust", r"""fn main() { let mut b: u8 = 250; for _ in 0..10 { b += 1; } println!("{}", b); }
"""),
    "rspanic2": ("rust", r"""fn main() { let v = vec![1usize, 2]; let k = v[0] - v[1]; println!("{}", k); }
"""),
    "rspanic3": ("rust", r"""fn f(a: i32) -> i32 { a + 1 }
fn main() { println!("{}", f(2147483647)); }
"""),
    "rspanic4": ("rust", r"""fn f(a: i32) -> i32 { let mut a = a; a *= 2; a }
fn main() { println!("{}", f(2147483647)); }
"""),
    "rspanic5": ("rust", r"""fn main() { let mut t = 1; for _ in 0..40 { t *= 2; } println!("{}", t); }
"""),
    "rspanic6": ("rust", r"""fn f(x: i32) -> i32 { -x }
fn main() { println!("a"); println!("{}", f(-2147483648)); }
"""),
    "rspanic7": ("rust", r"""fn f(x: i32) -> i32 { if x > 2 { panic!("too big: {}", x); } x }
fn main() { println!("{}", f(1)); println!("{}", f(3)); }
"""),
    "rspanic8": ("rust", r"""fn main() { let v = vec![1, 2]; let k = v[1] * 2000000000; println!("{}", k); }
"""),
    "rsu2": ("rust", r"""fn f(a: u64) -> u64 { a * 3 }
fn main() { println!("{}", f(5)); println!("{}", f(9223372036854775808)); }
"""),
    "rsu3": ("rust", r"""fn f(a: u32) -> u32 { a + 1 }
fn main() { println!("{}", f(5)); println!("{}", f(4294967295)); }
"""),
}
# Python counts on; a target of 64 bits must stop rather than wrap.
OUTGROWS = {
    "samename": ("python", "def f(i: int) -> int:\n    y: int = i * i\n    for i in range(3):\n        y = y + i\n    return y\n\ndef main() -> None:\n    print(f(3))\n    print(f(4000000000))\n\nmain()\n"),
    "pybig": ("python", r"""def f(n: int) -> int:
    r = 1
    for i in range(1, n + 1):
        r *= i
    return r
print(f(20))
print(f(25))
"""),
    "pyo1": ("python", r"""def f(a: int, b: int) -> int:
    return a * b
print(f(-4611686018427387905, 2))
"""),
    "pyo2": ("python", r"""def f(a: int) -> int:
    return 1 << a
print(f(63))
"""),
    "pyo3": ("python", r"""print(sum([9223372036854775807, 1]))
"""),
    "pyo4": ("python", r"""def f(a: int) -> int:
    return -a
print(f(-9223372036854775807 - 1))
"""),
}
REFUSED = {
    "javaid": ("java", r"""class Main { public static void main(String[] a) { String s = "ab"; String t = "a"; t += "b"; System.out.println(s == t); } }
""", r"use equals"),
    "static": ("c", r"""#include <stdio.h>
int next(void) { static int n = 0; n++; return n; }
int main(void) { next(); printf("%d\n", next()); return 0; }
""", r"static variable"),
    "named": ("csharp", r"""using System; class P { static int F(int a, int b = 2, int c = 3) { return a * 100 + b * 10 + c; } static void Main() { Console.WriteLine(F(1, c: 5)); } }
""", r"named argument"),
    "cpplam": ("cpp", r"""#include <iostream>
int g = 4;
int main() { int g = 2; { int g = 3; std::cout << g << "\n"; } std::cout << g << " " << ::g << "\n"; }
""", r"::g"),
    "cglob": ("c", r"""#include <stdio.h>
int g = 4;
int f(void) { g++; return g; }
int main(void) { int g = 2; f(); printf("%d\n", g); { extern int g; } return 0; }
""", r"changes the global variable g"),
    "javaglob": ("java", r"""class Main { static int n = 1; static int f() { n = 5; n++; return n; } public static void main(String[] a) { f(); System.out.println(n); } }
""", r"changes the global variable n"),
    "pyread": ("python", r"""n = 1
def f() -> int:
    return n
n = 5
print(f())
""", r"changes the global variable n"),
    "csnull": ("csharp", r"""using System; class N { public int V = 1; } class P { static void Main() { N a = null; Console.WriteLine(a?.V ?? 0); } }
""", r"\?\."),
    "rusttup": ("rust", r"""fn main() { let (a, b) = (1, 2); println!("{} {}", a, b); }
""", r"let with a pattern"),
    "pydef": ("python", r"""def f(a: int, b: list[int] = []) -> int:
    b.append(a)
    return len(b)
print(f(1), f(2))
""", r"without all its arguments"),
}


def observe(lang: str, source: str, targets) -> tuple:
    ready = oracle.available_toolchains()
    if not ready[lang]:
        pytest.skip(f"cannot run {lang} here")
    expected = oracle.observe_program(source, lang)[:2]
    targets = [t for t in targets if ready[t]]
    with ThreadPoolExecutor(4) as pool:
        return expected, dict(zip(targets, pool.map(lambda t: oracle.observe_program(migrate_source(source, lang, t, use_cache=False), t)[:2], targets)))


@pytest.mark.parametrize("name", SAME)
def test_every_target_prints_the_same(name):
    expected, got = observe(*SAME[name], oracle.ALL_LANGS)
    assert expected[0] == 0 and got == dict.fromkeys(got, expected)


@pytest.mark.parametrize("name", STOPS)
def test_every_target_stops_where_rust_does(name):
    expected, got = observe(*STOPS[name], oracle.ALL_LANGS)
    assert expected[0] != 0
    assert {t: (code != 0, out) for t, (code, out) in got.items()} == dict.fromkeys(got, (True, expected[1]))


@pytest.mark.parametrize("name", OUTGROWS)
def test_a_python_number_that_outgrows_64_bits(name):
    expected, got = observe(*OUTGROWS[name], oracle.ALL_LANGS)
    before = expected[1][:expected[1].rstrip("\n").rfind("\n") + 1]
    assert expected[0] == 0
    for target, (code, out) in got.items():
        if target in ("python", "javascript", "typescript"):
            assert (code, out) == expected, target
        else:
            assert code != 0 and out == before, target


@pytest.mark.parametrize("name", REFUSED)
def test_what_cannot_be_kept_is_refused(name):
    lang, source, why = REFUSED[name]
    for target in ("python", "cpp", "java"):
        if target != lang:
            with pytest.raises(ValueError, match=why):
                migrate_source(source, lang, target, use_cache=False)


CHANGED_BY_NAME = r"""#include <iostream>
void drop(int &x) { x -= 5; }
int main() { unsigned int u = 3; int i = 0; drop(i); if (u > i) std::cout << "greater\n"; else std::cout << "less\n"; std::cout << (u + i) << "\n"; return 0; }
"""   # i starts at 0 and only drop() makes it negative
LITERALS = r"""#include <iostream>
#include <string>
int main() { int n = 3; if (std::string("x") == (n > 5 ? std::string("y") : std::string("z"))) std::cout << "same\n"; else std::cout << "other\n"; return 0; }
"""   # tsc sees that no two of these texts are equal


LEAST_TEXT = r"""#include <algorithm>
#include <iostream>
#include <string>
long long f(std::string p) { std::string v = std::min(p, std::string("Z")) + std::max(std::string("x"), p); return (long long)v.size(); }
int main() { std::cout << f("abc") << " " << f("") << "\n"; return 0; }
"""   # the self-check tries numbers for p


@pytest.mark.parametrize("source,target", [(LEAST_TEXT, "python"), (LEAST_TEXT, "java"), (LEAST_TEXT, "typescript"), (CHANGED_BY_NAME, "c"), (CHANGED_BY_NAME, "rust"), (LITERALS, "typescript"), (LITERALS, "rust")])
def test_comparisons_keep_their_meaning(source, target):
    expected, got = observe("cpp", source, [target])
    assert expected[0] == 0 and got == {target: expected}
