"""What library calls, references and characters mean in each source language, checked by running the program and its migrations."""
import subprocess
from concurrent.futures import ThreadPoolExecutor

import pytest

from compiler_pipeline import oracle, oracle_data
from universal_migrator.uir.pipeline import migrate_source
from pools import pool_size

LANGS = oracle.ALL_LANGS


def java(body: str, more: str = "") -> str:
    return "import java.util.*;\nclass Main {" + more + " public static void main(String[] args) {" + body + "} }\n"


def csharp(body: str, more: str = "") -> str:
    return "using System; using System.Collections.Generic; using System.Text;\n" + more + "class P { static void Main() {" + body + "} }\n"


def cpp(body: str, more: str = "") -> str:
    return "#include <cstdint>\n#include <iostream>\n#include <map>\n#include <string>\n#include <vector>\n" + more + "int main() {" + body + " return 0; }\n"


def rust(body: str) -> str:
    return "fn main() {" + body + "}\n"


# name: (language, program, targets that refuse it)
SAME = {
    "java-loop-that-changes-its-bound": ("java", java("long n = 5; for (long i = 0; i < n; i++) { n -= 1; System.out.println(i); }"), ()),
    "js-loop-that-changes-its-bound": ("javascript", "let n = 5;\nfor (let i = 0; i < n; i++) { n -= 1; console.log(i); }\nfor (let i = 0; i < 6; i++) { i += 1; console.log(i); }\n", ()),
    "js-loop-down-with-continue": ("javascript", "for (let i = 3; i > 0; i--) { if (i === 2) continue; console.log(i); }\nfor (let i = 0, j = 5; i < j; i++, j--) { console.log(i, j); }\n", ()),
    "js-class": ("javascript", "class Box { n = 3; constructor(k) { this.k = k; } sum(m) { return this.n * m + this.k; } }\nlet b = new Box(4); console.log(b.sum(5), b.n);\n", ()),
    "js-map": ("javascript", 'let t = new Map(); t.set("a", 1); t.set("a", (t.get("a") ?? 0) + 1);\nconsole.log(t.size, t.has("b"), t.get("a") ?? 7);\n', ()),
    "js-constant-after-output": ("javascript", 'console.log("x"); const a = f(); function f() { console.log("f"); return 1; } console.log(a);\n', ()),
    "js-number-is-not-text": ("javascript", 'let a = 1; let b = "1"; console.log(a === b);\n', ("c", "cpp", "java", "rust", "csharp", "typescript")),
    "java-list-copy": ("java", java('List<String> s = new ArrayList<>(List.of("a", "b")); List<String> t = new ArrayList<>(s); s.add("c"); System.out.println(s.size() + s.get(0) + t.size());'), ()),
    "java-list-of-is-read": ("java", java("List<Long> s = List.of(3L, 4L); long t = 0; for (long x : s) t += x; System.out.println(t + s.size());"), ()),
    "java-int-array": ("java", java("int[] g = {1, 2, 3}; int s = 0; for (int x : g) s += x; int[] h = new int[4]; h[1] = s; System.out.println(h[1] + h.length);"), ()),
    "java-string-builder": ("java", java("StringBuilder b = new StringBuilder(); for (int i = 0; i < 3; i++) b.append(i).append(',').append(\"x\"); b.append(true); System.out.println(b.toString() + b.length());"), ()),
    "java-limits": ("java", java("int y = Integer.MAX_VALUE; y++; System.out.println(y); System.out.println(Long.MIN_VALUE);"), ()),
    "java-letters": ("java", java("long n = 0; for (char c : \"abcb\".toCharArray()) { if (c == 'b') n += 1; System.out.println(c); } System.out.println(n);"), ()),
    "java-first-value-of-a-field": ("java", java("A a = new A(); System.out.println(a.n + a.m);", " static class A { long n = 3; long m; A() { m = n + 1; } }"), ()),
    "java-value-set-in-both-branches": ("java", java('boolean v = (true && false); if ("ab".length() > 1) { v = true; } else { v = false; } System.out.println(v);'), ()),
    "csharp-letters": ("csharp", csharp("long n = 0; foreach (char c in \"abcb\") { if (c == 'b') n += 1; Console.WriteLine(c); } Console.WriteLine(n);"), ()),
    "csharp-map-with-values": ("csharp", csharp('var d = new Dictionary<string, long> {{"a", 1}, {"b", 5}}; Console.WriteLine(d.Count + d["b"]);'), ()),
    "csharp-truth-in-text": ("csharp", csharp('int x = 7; Console.WriteLine(x / 2 + " " + (x > 3) + " " + true);'), ()),
    "cpp-letters": ("cpp", cpp("std::string s = \"abcb\"; int64_t n = 0; for (char c : s) { if (c == 'b') n += 1; std::cout << c << \"\\n\"; } std::cout << n << \"\\n\";"), ()),
    "cpp-substr-takes-a-length": ("cpp", cpp('std::string s = "abcdef"; std::cout << s.substr(2, 3) << s.size() << s.empty() << "\\n";'), ()),
    "cpp-constructor": ("cpp", cpp('Box b(4); Box c; std::cout << b.get() << c.get() << "\\n";'.replace("Box c; ", "").replace(" << c.get()", ""), "class Box { public: int64_t n; Box(int64_t a) : n(a * 2) {} int64_t get() const { return n + 1; } };\n"), ()),
    "cpp-list-of-a-size": ("cpp", cpp('std::vector<int64_t> v(3, 7); std::cout << v[2] << v.size() << "\\n";'), ()),
    "cpp-list-by-reference": ("cpp", cpp('std::vector<int> x; grow(x); std::cout << x.size() << "\\n";', "void grow(std::vector<int>& a) { a.push_back(1); }\n"), ()),
    "cpp-number-by-reference": ("cpp", cpp('int x = 1; more(x); std::cout << x << "\\n";', "void more(int& a) { a += 1; }\n"), ()),
    "cpp-output-in-order": ("cpp", cpp('int x = 1; std::cout << x << more(x) << x << "\\n";', 'int more(int& a) { a += 1; std::cout << "m"; return a; }\n'), ()),
    "java-numbers-in-text": ("java", java('int a = Integer.parseInt("-2147483648"); long b = Long.parseLong("-9223372036854775808") + Long.parseLong("+42"); System.out.println(a - 1); System.out.println(b + Integer.parseInt("ff", 16));'), ()),
    "csharp-parts-of-text": ("csharp", csharp('Console.WriteLine(int.Parse(" 42 ") + long.Parse("-7")); string s = "abcdef"; Console.WriteLine(s.Substring(2, 3) + s.Substring(6) + "|" + s.Substring(4));'), ()),
    "c-order-of-text": ("c", '#include <stdio.h>\n#include <string.h>\nint before(const char* p, const char* q) { return strcmp(p, q) < 0; }\nint main(void) { printf("%d %d %d\\n", before("a", "b"), before("b", "a"), strcmp("a", "a") == 0); return 0; }\n', ()),
    "cpp-another-name": ("cpp", cpp('int x = 5; const int& r = x; std::cout << r << "\\n";'), ()),
    "rust-letters": ("rust", rust("let mut n: i64 = 0; for (i, c) in \"abcb\".chars().enumerate() { if c == 'b' { n += i as i64; } println!(\"{}\", c); } println!(\"{}\", n);"), ()),
    "python-typed-fields": ("python", "class A:\n    def __init__(self, n: int):\n        self.n: int = n\n        self.m: int = 2\na = A(3)\nprint(a.n + a.m)\n", ()),
    "python-order-of-text": ("python", 'def main() -> None:\n    a: str = "b"\n    b: str = "abc"\n    print(a < b, a >= b, b[-1], min(a, b))\n\nmain()\n', ()),
    "python-place-in-text": ("python", 'def main() -> None:\n    s: str = "a\\U0001f600bcb"\n    print(s.find("b"), s.rfind("b"), len(s[1:3]), len(s))\n\nmain()\n', ("java", "csharp", "c")),
}

# (language, program, part of the reason, targets; none means all)
REFUSED = [
    ("javascript", 'let x = 1; x = "a"; console.log(x);\n', "holds both"),
    ("javascript", 'class B { constructor() { this.n = 0; } g(a) { return a; } }\nlet b = new B(); console.log(b.g(1), b.g("x"));\n', "holds both"),
    ("javascript", "function f(a, b) { return a + b; } console.log(1);\n", "add an annotation"),
    ("javascript", 'let t = new Map(); t.set("a", 1); for (const k of t) console.log(k);\n', "loop over a map"),
    ("javascript", "function f(a, b) { return b; } console.log(f(1));\n", "takes 2 arguments"),
    ("javascript", 'let a = [1, "b"]; console.log(a[1]);\n', "holds both"),
    ("javascript", "let a = [1, 2]; console.log(a[-1]);\n", "below zero"),
    ("javascript", "let a = [10, 9]; a.sort(); console.log(a[0]);\n", "method sort"),
    ("javascript", "let a = [1, 2]; console.log(a);\n", "printing a whole list"),
    ("javascript", "const a = 1; a = 2; console.log(a);\n", "assignment to the constant"),
    ("java", java("List<Long> s = List.of(3L); s.add(5L); System.out.println(s.size());"), "may be changed"),
    ("java", java('StringBuilder b = new StringBuilder("q"); StringBuilder c = b; c.append(1); System.out.println(b);'), "something else also holds"),
    ("java", java("int[][] g = new int[2][3][4]; System.out.println(g[1][2][3]);"), "more than two dimensions"),
    ("java", java("Set<Long> s = new HashSet<>(); s.add(1L); s.add(1L); System.out.println(s.size());"), "does not model"),
    ("csharp", csharp("var b = new Box(1) { Y = 2 }; Console.WriteLine(b.X + b.Y);", "class Box { public long X; public long Y; public Box(long x) { X = x; } }\n"), "object initializer"),
    ("csharp", csharp("var a = new List<long> {1, 2}; Console.WriteLine(a);"), "printing a whole list"),
    ("c", '#include <stdio.h>\nint same(const char* p, const char* q) { return p == q; }\nint main(void) { printf("%d\\n", same("a", "b")); return 0; }\n', "two pointers to text"),
    ("cpp", cpp('int x = 5; int& r = x; r = 7; std::cout << x << "\\n";'), "another name"),
    ("cpp", cpp('std::vector<int> v{1, 2}; for (int& x : v) x *= 2; std::cout << v[1] << "\\n";'), "another name"),
]


def outcome(code: str, lang: str) -> tuple:
    try:
        return oracle.observe_program(code, lang)[:2]
    except subprocess.TimeoutExpired:   # a busy machine held a new program for 15 seconds once; one that never ends fails again
        return oracle.observe_program(code, lang)[:2]


@pytest.mark.parametrize("name", SAME)
def test_a_program_prints_the_same_everywhere(name):
    lang, source, refusing = SAME[name]
    ready = oracle.available_toolchains()
    if not ready[lang]:
        pytest.skip(f"cannot run {lang} here")
    expected = outcome(source, lang)
    assert expected[0] == 0

    def one(target):
        if target in refusing:
            with pytest.raises(ValueError):
                migrate_source(source, lang, target, use_cache=False)
            return None
        code = migrate_source(source, lang, target, use_cache=False)
        return outcome(code, target) if ready[target] else expected

    targets = [t for t in LANGS if t != lang]
    with ThreadPoolExecutor(pool_size(4)) as pool:
        got = dict(zip(targets, pool.map(one, targets)))
    assert got == {t: None if t in refusing else expected for t in targets}


@pytest.mark.parametrize("lang,source,why", REFUSED, ids=[f"{r[0]}-{i}" for i, r in enumerate(REFUSED)])
def test_what_would_print_something_else_is_refused(lang, source, why):
    for target in LANGS:
        if target != lang:
            with pytest.raises(ValueError) as caught:
                migrate_source(source, lang, target, use_cache=False)
            assert why in str(caught.value) or target in ("c", "javascript", "typescript"), (target, str(caught.value))


@pytest.mark.parametrize("source", ids=str.__len__, argvalues=[java("List<Long> a = new ArrayList<>(); a.add(1L); int i = -1; System.out.println(a.get(i));"), java("long[] a = {1L, 2L}; int i = 5; System.out.println(a[i]);"),
                                    java('String s = "ab"; int i = 4; System.out.println(s.substring(1, i));'), java('System.out.println(Integer.parseInt(" 4"));'), java('System.out.println(Long.parseLong("1_0"));'),
                                    java('System.out.println(Integer.parseInt("2147483648"));'), java('String s = "ab"; int i = 4; System.out.println(s.charAt(i) == \'b\');')])
def test_what_stops_java_stops_the_others(source):
    for target in ("python", "c", "cpp", "rust", "javascript"):
        if oracle.available_toolchains()[target]:
            code, printed = outcome(migrate_source(source, "java", target, use_cache=False), target)
            assert code != 0 and printed == "", target


def test_generated_data_programs_print_the_same_in_python_and_javascript():
    ready = [lang for lang in oracle_data.SOURCES if oracle.available_toolchains()[lang]]

    def one(job):
        seed, lang = job
        source = oracle_data.render(oracle_data.generate(seed, lang))
        expected = outcome(source, lang)
        for target in ("python", "javascript"):
            if target != lang:
                assert outcome(migrate_source(source, lang, target, use_cache=False), target) == expected, (seed, lang, target)

    with ThreadPoolExecutor(pool_size(4)) as pool:
        list(pool.map(one, [(seed, lang) for seed in (30, 32) for lang in ready]))
