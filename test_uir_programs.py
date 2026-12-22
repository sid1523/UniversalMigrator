"""Small Python programs, migrated to every language, print what Python prints.

A combination the engine does not cover is listed with the reason it gives; anything else that differs is a bug.
"""
from pathlib import Path
import subprocess
import sys

import pytest

from test_uir_projects import run
from universal_migrator.uir.pipeline import LANGS, migrate_source


PROGRAMS = {
    "slices": """
def main() -> None:
    s: str = "abcdefg"
    xs: list[int] = [1, 2, 3, 4, 5, 6]
    print(s[::-1], s[::2], s[1:6:2], s[::-3])
    print(xs[::-1][0], xs[1:5:3][1], len(xs[::4]), len(s[5:2]))
    e: str = ""
    print(e[::-1] == "", e.count("a"), "aaaa".count("aa"), "abc".count(""))

main()
""",
    "letters": """
def main() -> None:
    word: str = "banana"
    seen: str = ""
    for c in word:
        if c == "b":
            continue
        word = word + "!"
        for d in "xy":
            if d == "y":
                break
            seen = seen + c + d
    print(seen, len(word))
    for c in "":
        print("never")
    print(2 ** 62, 3 ** 39, (-2) ** 3, 0 ** 0, pow(2, 10))

main()
""",
    "returned": """
def make(n: int) -> list[int]:
    out: list[int] = []
    for i in range(n):
        out.append(i * i)
    return out

def main() -> None:
    xs: list[int] = make(4)
    xs[1] = 50
    xs.append(7)
    ys: list[int] = make(2)
    print(xs[1], xs[-1], len(xs), ys[1], len(ys))
    zs: list[str] = ["a", "b"] * 2
    print(zs[3], len(zs), len([1] * 0))

main()
""",
    "numbers": """
def gcd(a: int, b: int) -> int:
    while b != 0:
        a, b = b, a % b
    return a

def collatz(n: int) -> int:
    steps: int = 0
    while n != 1:
        if n % 2 == 0:
            n = n // 2
        else:
            n = 3 * n + 1
        steps += 1
    return steps

def signs(n: int) -> int:
    return -1 if n < 0 else (0 if n == 0 else 1)

def main() -> None:
    print(gcd(48, 36), collatz(27))
    print(signs(-5), signs(0), signs(9))
    print(-7 // 2, -7 % 3, 7 // -2, 7 % -3)
    print(5 & 3, 5 | 3, 5 ^ 3, 1 << 6, 200 >> 3, ~5)
    print(abs(-4), min(3, 9), max(3, 9))

main()
""",
    "loops": """
def main() -> None:
    total: int = 0
    for i in range(10):
        if i == 3:
            continue
        if i == 8:
            break
        total += i
    print(total)
    for i in range(10, 0, -3):
        total -= i
    print(total)
    for i in range(3):
        for j in range(i, 3):
            total += i * j
    print(total)

main()
""",
    "lists": """
def total(xs: list[int]) -> int:
    s: int = 0
    for x in xs:
        s += x
    return s

def main() -> None:
    xs: list[int] = [5, 3, 8, 1]
    xs.append(7)
    xs[0] = 6
    print(len(xs), total(xs), xs[-1])
    ys: list[int] = []
    for i in range(len(xs)):
        ys.append(xs[i] * 2)
    print(total(ys))
    print(3 in xs, 4 in xs)
    xs.pop()
    print(len(xs))

main()
""",
    "strings": """
def shout(s: str) -> str:
    return s.upper() + "!"

def main() -> None:
    name: str = "world"
    print("hello " + name)
    print(shout(name), len(name))
    print(name == "world", name != "x", name < "z")
    n: int = 5
    print(f"n is {n} and {name}")
    print(str(n) + "px")
    words: list[str] = "a b c".split(" ")
    print(len(words), words[1])
    print("-".join(words))
    print(name.replace("o", "0"), name.startswith("wo"), name.endswith("x"))
    print("  pad ".strip())

main()
""",
    "dicts": """
def main() -> None:
    d: dict[str, int] = {"a": 1, "b": 2}
    d["c"] = 3
    d["a"] += 10
    print(len(d), d["a"], "b" in d, "z" in d)
    s: int = 0
    for k in d:
        s += d[k]
    print(s)
    print(d.get("q", 9))

main()
""",
    "classes": """
class Point:
    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

    def norm(self) -> int:
        return self.x * self.x + self.y * self.y

    def move(self, dx: int) -> None:
        self.x += dx

def main() -> None:
    p: Point = Point(3, 4)
    print(p.norm(), p.x)
    p.move(2)
    print(p.norm(), p.y)

main()
""",
    "floats": """
def mean(a: float, b: float) -> float:
    return (a + b) / 2.0

def main() -> None:
    x: float = 1.5
    print(mean(x, 2.5))
    print(x * 2.0 > 2.5, 7 / 2)
    print(int(3.9), float(2) + 0.25)
    for v in [0.1, 1e16, 1.5e-5, 123456789.125, 1e15, -0.0001, 2.5e300, 1 / 3]:
        print(v, 'is ' + str(v), f'{v}')

main()
""",
    "optional": """
def find(xs: list[int], t: int) -> int:
    for i in range(len(xs)):
        if xs[i] == t:
            return i
    return -1

def ok(a: bool, b: bool) -> bool:
    return a and not b or b and not a

def main() -> None:
    print(find([4, 5, 6], 6), find([4], 9))
    print(ok(True, False), ok(True, True))
    assert find([1], 1) == 0
    if ok(False, True):
        print("yes")
    elif ok(True, True):
        print("no")
    else:
        print("never")

main()
""",
    "textwork": """
def is_palindrome(s: str) -> bool:
    return s == s[::-1]

def vowels(s: str) -> int:
    n: int = 0
    for c in s:
        if c in "aeiou":
            n += 1
    return n

def main() -> None:
    s: str = "level up"
    print(is_palindrome("level"), is_palindrome(s))
    print(vowels(s), s[0], s[2:5], s[-2:], s[:3])
    print(s.find("up"), s.count("e"))
    print("ab" * 3, int("42") + 1, ord("a"), chr(66))
    print(s.lower() < "m")

main()
""",
    "listwork": """
def biggest(xs: list[int]) -> int:
    best: int = xs[0]
    for x in xs:
        if x > best:
            best = x
    return best

def main() -> None:
    xs: list[int] = [3, 1, 2]
    xs.extend([9, 4])
    xs.reverse()
    print(xs[0], xs[1], biggest(xs))
    xs.sort()
    print(xs[0], xs[-1], len(xs[1:3]), xs[1:3][0])
    ys: list[int] = xs + [100]
    print(len(ys), ys[5])
    zs: list[int] = [0] * 4
    zs[2] = 7
    zs[2] += 1
    print(zs[2], len(zs))
    names: list[str] = ["b", "a"]
    names.append("c")
    for i, n in enumerate(names):
        print(i, n)

main()
""",
    "mathwork": """
import math

def main() -> None:
    print(math.sqrt(16.0), math.floor(2.7), math.ceil(2.1))
    print(2 ** 10, pow(3, 4), 17 % 5, 17 // 5)
    print(abs(-2.5))
    a: int = 6
    a <<= 2
    a ^= 5
    a |= 64
    a &= 125
    a >>= 1
    a -= 3
    a *= 2
    a //= 3
    a %= 11
    print(a)
    print(math.pi > 3.14, 1.0 / 4.0, 7.5 // 2.0, -7.5 % 2.0)

main()
""",
    "errors": """
def half(n: int) -> int:
    if n % 2 != 0:
        raise ValueError("odd")
    return n // 2

def main() -> None:
    print(half(10))
    try:
        print(half(7))
    except ValueError:
        print("caught")
    n: int = 3
    while True:
        n -= 1
        if n == 0:
            break
    else:
        print("no break")
    print(n)

main()
""",
    "tuples": """
def swap(a: int, b: int) -> tuple[int, int]:
    return b, a

def main() -> None:
    x, y = swap(1, 2)
    print(x, y)
    a, b, c = 1, 2, 3
    a, b = b, a + c
    print(a, b, c)
    q, r = divmod(17, 5)
    print(q, r)

main()
""",
}

# What the engine refuses, and what it says.
REFUSED = {
    "slices": {"c": "memory-model verification"},
    "returned": {"c": "memory-model verification"},
    "lists": {"c": "memory-model verification"},
    "dicts": {"c": "memory-model verification", "rust": "intrinsic: dict_keys"},
    "classes": {"c": "memory-model verification", "cpp": "memory-model verification", "javascript": "classes or structs", "typescript": "classes or structs"},
    "floats": {"c": "memory-model verification"},
    "optional": {"c": "memory-model verification"},
    "textwork": {"javascript": "intrinsic: chr", "typescript": "intrinsic: chr"},
    "listwork": {"c": "memory-model verification", "javascript": "intrinsic: list_extend", "typescript": "intrinsic: list_extend"},
    "mathwork": {"c": "floating floor division", "java": "floating floor division", "rust": "floating floor division", "csharp": "floating floor division"},
    "errors": {"c": "exception handling", "rust": "exception handling", "java": "typed exception handler", "csharp": "typed exception handler", "javascript": "typed exception handler", "typescript": "typed exception handler"},
    "tuples": {"c": "TupleLit", "java": "TupleLit", "csharp": "TupleLit"},
}


# Programs of the other languages with what they print, and what the engine refuses of them.
OTHERS = {
    ("c", "words"): ("""#include <stdio.h>
#include <stdint.h>
static uint32_t rotate(uint32_t v, int by) { return (v << by) | (v >> (32 - by)); }
static int gcd(int a, int b) { while (b != 0) { int t = a % b; a = b; b = t; } return a; }
static uint8_t low(uint32_t v) { return (uint8_t)(v & 0xffu); }
int main(void) {
    uint32_t h = 2166136261u; int i;
    for (i = 0; i < 6; i++) { h ^= (uint32_t)i; h *= 16777619u; h = rotate(h, 5); }
    printf("%u\\n", h); printf("%d %d\\n", gcd(84, 36), low(h));
    int n = 27, steps = 0; do { n = (n % 2 == 0) ? n / 2 : 3 * n + 1; steps++; } while (n != 1); printf("%d\\n", steps);
    switch (steps % 3) { case 0: printf("zero\\n"); break; case 1: printf("one\\n"); break; default: printf("two\\n"); }
    int64_t big = 1; for (i = 1; i <= 15; ++i) big *= i; printf("%lld\\n", (long long)big);
    return 0;
}
""", "3806929354\n12 202\n111\nzero\n1307674368000\n",
        {}),
    ("cpp", "words"): ("""#include <iostream>
#include <string>
#include <vector>
int total(const std::vector<int>& v) { int t = 0; for (int x : v) t += x; return t; }
bool even(int n) { return n % 2 == 0; }
int main() {
    std::vector<int> v; for (int i = 1; i <= 6; ++i) { if (even(i)) v.push_back(i * i); }
    std::cout << v.size() << " " << total(v) << " " << v[1] << "\\n";
    std::string s = "ab"; s += "cd"; std::cout << s << " " << s.size() << "\\n";
    int n = 10; while (n > 0) { n -= 3; if (n == 4) continue; if (n < 2) break; } std::cout << n << std::endl;
    return 0;
}
""", "3 56 16\nabcd 4\n1\n",
        {}),
    ("rust", "words"): ("""fn mix(a: u32, b: u32) -> u32 { (a ^ b).wrapping_mul(2654435761) }
fn fib(n: u32) -> u64 { let mut a: u64 = 0; let mut b: u64 = 1; for _ in 0..n { let t = a + b; a = b; b = t; } a }
fn sign(n: i32) -> i32 { if n < 0 { -1 } else if n == 0 { 0 } else { 1 } }
fn main() {
    let mut h: u32 = 7;
    for i in 1..=4 { h = mix(h, i); }
    println!("{}", h);
    println!("{} {}", fib(50), sign(-9) + sign(4) * 3);
    let v: Vec<i32> = vec![4, 8, 15]; let mut t = 0; for x in v.iter() { t += x; }
    println!("{} {}", t, v.len());
    let mut n = 100; while n > 5 { n /= 3; } println!("{}", n);
}
""", "2878773955\n12586269025 2\n27 3\n3\n",
        {"c": "memory-model verification", "cpp": "memory-model verification", "javascript": "intrinsic: wrap_mul64", "typescript": "intrinsic: wrap_mul64"}),
    ("csharp", "words"): ("""using System;
class Program {
    static int Clamp(int v, int lo, int hi) { return v < lo ? lo : v > hi ? hi : v; }
    static uint Hash(uint h, uint v) { unchecked { h ^= v; h *= 16777619; } return h; }
    static string Kind(int n) { switch (n % 3) { case 0: return "fizz"; case 1: return "one"; default: return "two"; } }
    static void Main() {
        uint h = 2166136261; for (uint i = 0; i < 4; i++) h = Hash(h, i);
        Console.WriteLine(h); Console.WriteLine(Clamp(12, 0, 9) + Clamp(-4, 0, 9));
        for (int i = 0; i < 3; i++) Console.WriteLine(Kind(i) + i);
        long p = 1; int n = 12; do { p *= 7; n--; } while (n > 0); Console.WriteLine(p);
        string s = "a" + 1 + "b"; Console.WriteLine(s.Length); Console.WriteLine(-17 / 5 + -17 % 5);
    }
}
""", "3282719153\n9\nfizz0\none1\ntwo2\n13841287201\n3\n-5\n",
        {}),
    ("java", "bits"): ("""public class Main {
    static final int SIZE = 6;
    static long wide(int a, int b) { return (long) a * b; }
    static int digits(int n) { int k = 0; do { n /= 10; k++; } while (n != 0); return k; }
    static String name(int d) {
        switch (d) { case 0: return "zero"; case 1: case 2: return "few"; default: return "many"; }
    }
    static boolean prime(int n) { if (n < 2) return false; for (int i = 2; i * i <= n; i++) { if (n % i == 0) return false; } return true; }
    public static void main(String[] args) {
        int h = 7;
        for (int i = 0; i < SIZE; i++) { h = h * 31 + i; h ^= i << 3; }
        System.out.println(h);
        System.out.println(wide(100000, 100000));
        System.out.println(digits(12345) + " " + digits(0));
        System.out.println(name(0) + name(2) + name(7));
        System.out.println(-7 / 2 + " " + -7 % 2 + " " + (-7 >> 1));
        int count = 0; for (int i = 0; i < 30; i++) { if (!prime(i)) continue; count++; if (count == 8) break; }
        System.out.println(count);
        String t = ""; for (int i = 3; i > 0; i--) t += i; System.out.println(t + t.length());
        long f = 1; int n = 20; while (n > 1) { f *= n; n--; } System.out.println(f);
        boolean ok = h < 0 || count > 0; System.out.println(ok && !false);
    }
}
""", "1911624418\n10000000000\n5 1\nzerofewmany\n-3 -1 -4\n8\n3213\n2432902008176640000\ntrue\n",
        {}),
    ("java", "classes"): ("""public class Main {
    static class Counter {
        private int value; private final int step;
        Counter(int step) { this.step = step; this.value = 0; }
        void tick() { value += step; }
        int get() { return value; }
    }
    enum Level { LOW, HIGH }
    static int cost(Level l) { return l == Level.HIGH ? 9 : 1; }
    public static void main(String[] args) {
        Counter c = new Counter(3); for (int i = 0; i < 4; i++) c.tick();
        System.out.println(c.get());
        System.out.println(cost(Level.HIGH) + cost(Level.LOW));
    }
}
""", "12\n10\n",
        {"c": "memory-model verification", "cpp": "memory-model verification", "javascript": "classes or structs", "typescript": "classes or structs"}),
    ("csharp", "classes"): ("""using System;
class Counter {
    private int value; private int step;
    public Counter(int step) { this.step = step; this.value = 0; }
    public void Tick() { value += step; }
    public int Get() { return value; }
}
class Program {
    static void Main() {
        Counter c = new Counter(3); for (int i = 0; i < 4; i++) c.Tick();
        Console.WriteLine(c.Get());
    }
}
""", "12\n",
        {"c": "memory-model verification", "cpp": "memory-model verification", "javascript": "classes or structs", "typescript": "classes or structs"}),
    ("c", "structs"): ("""#include <stdio.h>
struct point { int x; int y; };
static int sum(struct point p) { return p.x + p.y; }
int main(void) {
    struct point p; p.x = 3; p.y = 4; p.x += 2; printf("%d\\n", sum(p));
    int a[4]; int i; for (i = 0; i < 4; i++) a[i] = i * 10; printf("%d %d\\n", a[3], a[1] + a[2]);
    unsigned int u = 0; u -= 1; printf("%u\\n", u); printf("%s\\n", "text");
    return 0;
}
""", "9\n30 30\n4294967295\ntext\n",
        {"javascript": "classes or structs", "typescript": "classes or structs"}),
    ("typescript", "words"): ("""function clamp(v: number, lo: number, hi: number): number { return v < lo ? lo : v > hi ? hi : v; }
function join(xs: string[]): string { let out: string = ""; for (const x of xs) { out += x; } return out; }
const parts: string[] = ["a", "b"]; parts.push("c");
console.log(join(parts), parts.length, clamp(12, 0, 9));
let n: number = 5; let f: number = 1; while (n > 1) { f *= n; n--; } console.log(f);
console.log("abc".length);
""", "abc 3 9\n120\n3\n",
        {"c": "memory-model verification"}),
}


def run_csharp(code: str, directory: Path) -> str:
    from compiler_pipeline import java_csharp

    (directory / "a.cs").write_text(code, encoding="utf-8-sig")
    subprocess.run([*java_csharp.csc(), "-nologo", "-langversion:latest", f"-out:{directory / 'a.exe'}", str(directory / "a.cs")], check=True, capture_output=True)
    return subprocess.run([str(directory / "a.exe")], check=True, capture_output=True, text=True, encoding="utf-8").stdout


def check(source, language, expected, refused, directory):
    for target in LANGS:
        if target in refused:
            with pytest.raises(ValueError, match=refused[target]):
                migrate_source(source, language, target, use_cache=False)
            continue
        code = migrate_source(source, language, target, use_cache=False)
        root = directory / target
        root.mkdir()
        if target != "csharp":
            result = run(code, target, root)
            printed = result if isinstance(result, str) else result.stdout
        elif sys.platform == "win32":
            printed = run_csharp(code, root)
        else:
            continue   # the C# compiler of the Windows job checks this one
        assert printed == expected, target


@pytest.mark.parametrize("name", PROGRAMS)
def test_program_prints_the_same_in_every_language(name, tmp_path):
    source = PROGRAMS[name]
    expected = subprocess.run([sys.executable, "-c", source], check=True, capture_output=True, text=True).stdout
    check(source, "python", expected, REFUSED.get(name, {}), tmp_path)


@pytest.mark.parametrize("key", OTHERS, ids="-".join)
def test_program_of_another_language_prints_the_same(key, tmp_path):
    source, expected, refused = OTHERS[key]
    check(source, key[0], expected, refused, tmp_path)


@pytest.mark.parametrize("target", ("python", "java", "csharp"))
@pytest.mark.parametrize("language,source", (
    ("c", "struct p { int x; };\nstatic int bump(struct p v) { v.x = 9; return v.x; }\nint main(void) { struct p a; a.x = 1; return bump(a) + a.x; }\n"),
    ("c", "struct p { int x; };\nint main(void) { struct p a; a.x = 1; struct p b; b = a; b.x = 5; return a.x; }\n"),
    ("csharp", "using System;\nstruct P { public int X; }\nclass M { static void Main() { P a = new P(); a.X = 1; P b = a; b.X = 5; Console.WriteLine(a.X); } }\n"),
))
def test_a_copy_of_a_struct_is_not_turned_into_a_shared_one(language, source, target):
    with pytest.raises(ValueError, match="a copy of a struct"):
        migrate_source(source, language, target, use_cache=False)


@pytest.mark.parametrize("target", ("c", "cpp", "rust"))
def test_a_loop_that_depends_on_the_order_of_a_map_is_refused(target):
    source = "def main() -> None:\n    d: dict[str, int] = {'b': 1, 'a': 2}\n    for k, v in d.items():\n        print(k, v)\n\nmain()\n"
    with pytest.raises(ValueError, match="the order of a map's keys"):
        migrate_source(source, "python", target, use_cache=False)


@pytest.mark.parametrize("target", ("c", "cpp", "rust"))
def test_a_function_that_returns_its_own_argument_still_counts_as_an_alias(target):
    source = "def same(xs: list[int]) -> list[int]:\n    return xs\n\ndef main() -> None:\n    a: list[int] = [1]\n    b: list[int] = same(a)\n    b.append(2)\n    print(len(a))\n\nmain()\n"
    with pytest.raises(ValueError, match="mutable alias|memory-model"):
        migrate_source(source, "python", target, use_cache=False)


def test_numbers_of_javascript_print_the_same_in_python():
    source = ("function part(x, y) { return x / y; }\nconsole.log(part(8, 2), part(3, 2), part(1, 10000000), part(1, 2000), part(-1, 4), part(3, 4000000000), part(246913, 4), 7 / 2);\n"
              "let t = \"v=\" + part(9, 2);\nconsole.log(t);\n")
    code = migrate_source(source, "javascript", "python", use_cache=False)
    printed = subprocess.run([sys.executable, "-c", code], check=True, capture_output=True, text=True).stdout
    assert printed == "4 1.5 1e-7 0.0005 -0.25 7.5e-10 61728.25 3.5\nv=4.5\n"
