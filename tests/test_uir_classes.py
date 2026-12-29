"""Families of classes and typed errors: the targets print what the source prints, or say that they cannot."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from compiler_pipeline import oracle_tools as oracle
from universal_migrator.uir.pipeline import migrate_source
from pools import pool_size

MANAGED = ("python", "java", "csharp", "javascript", "typescript")
ALL = (*MANAGED, "cpp")


def java(body: str, rest: str = "") -> str:
    return f"import java.util.*;\n{rest}\npublic class Main {{ public static void main(String[] a) {{ {body} }} }}\n"


def csharp(body: str, rest: str = "") -> str:
    return f"using System; using System.Collections.Generic;\n{rest}\nclass Program {{ static void Main() {{ {body} }} }}\n"


SAME = {
    "java-order-of-handlers": ("java", ALL, java(
        'for (int i = 0; i < 5; i++) { try { f(i); System.out.println("ok " + i); } catch (B e) { System.out.println("B " + e.getMessage()); } catch (A e) { System.out.println("A " + e.getMessage()); }'
        ' catch (IllegalStateException | IllegalArgumentException e) { System.out.println("I " + e.getMessage()); } }',
        "class A extends RuntimeException { A(String m) { super(m); } } class B extends A { B(String m) { super(m); } }").replace(
        "public static void main", 'static void f(int i) { if (i == 0) throw new A("a"); if (i == 1) throw new B("b"); if (i == 2) throw new NumberFormatException("n"); if (i == 3) throw new IllegalStateException("s"); } public static void main')),
    "java-passes-through": ("java", ALL, java(
        'try { try { throw new IllegalStateException("x"); } catch (IllegalArgumentException e) { System.out.println("no"); } finally { System.out.println("inner end"); } } catch (RuntimeException e) { System.out.println("outer " + e.getMessage()); }'
        ' try { try { throw new IllegalStateException("y"); } catch (IllegalStateException e) { System.out.println("again"); throw e; } } catch (Exception e) { System.out.println(e.getMessage()); }')),
    "java-super": ("java", ALL, java(
        "A x = new C(4); System.out.println(x.f() + \" \" + x.g()); A y = new A(1); System.out.println(y.f() + \" \" + y.g()); System.out.println(new B(2).f());",
        "class A { int n = 5; A(int k) { n += k; } int f() { return n; } int g() { return f() * 2; } } class B extends A { int m = 3; B(int k) { super(k + 1); m += n; } int f() { return super.f() + m; } }"
        " class C extends B { C(int k) { super(k * 2); } int f() { return super.f() + 1000; } }")),
    "java-abstract": ("java", MANAGED, java(
        "List<S> l = new ArrayList<>(); l.add(new Q(2)); l.add(new R(3, 4)); for (S s : l) { s.grow(); System.out.println(s.show()); }",
        'abstract class S { abstract int area(); abstract void grow(); String show() { return "area " + area(); } } class Q extends S { int a; Q(int a) { this.a = a; } int area() { return a * a; } void grow() { a++; } }'
        " class R extends S { int w, h; R(int w, int h) { this.w = w; this.h = h; } int area() { return w * h; } void grow() { w += 2; } }")),
    "java-default-method": ("java", ALL, java("System.out.println(new P().hi()); System.out.println(new R().hi());",
        'interface I { default String hi() { return "hi " + who(); } String who(); } class P implements I { public String who() { return "p"; } } class R implements I { public String who() { return "r"; } public String hi() { return "yo"; } }')),
    "csharp-base": ("csharp", ALL, csharp(
        "A x = new B(9); Console.WriteLine(x.F()); Console.WriteLine(x.n); try { x.G(); } catch (E e) { Console.WriteLine(e.Message); }",
        'class E : Exception { public E(string m) : base(m) { } } class A { public int n = 1; public A(int k) { n = k; } public virtual int F() { return n; } public virtual void G() { throw new E("g"); } }'
        " class B : A { public int m = 2; public B(int k) : base(k + 1) { m += n; } public override int F() { return base.F() * 100 + m; } }")),
    "csharp-getter": ("csharp", ALL, csharp("var a = new A(); Console.WriteLine(a.X + a.Y); Console.WriteLine(a.Z);",
        "class A { int y = 3; public int X { get { return y * 2; } } public int Y => X + 1; public int Z { get; set; } = 8; }")),
    "cpp-virtual": ("cpp", MANAGED, '#include <iostream>\n#include <memory>\n#include <vector>\n#include <stdexcept>\nstruct A { int n; explicit A(int k) : n(k) {} virtual ~A() {} virtual int f() const { return n; } int twice() const { return 2 * f(); } };\n'
        "struct B : A { int m = 7; B(int k) : A(k + 1) {} int f() const override { return A_f() + m; } int A_f() const { return n * 10; } };\n"
        'int main() { std::vector<std::unique_ptr<A>> v; v.push_back(std::make_unique<A>(1)); v.push_back(std::make_unique<B>(2)); for (const auto& x : v) std::cout << x->twice() << "\\n";\n'
        'try { throw std::out_of_range("far"); } catch (const std::runtime_error& e) { std::cout << "no\\n"; } catch (const std::logic_error& e) { std::cout << e.what() << "\\n"; } }\n'),
    "python-family": ("python", ALL, 'class A:\n    def __init__(self, n: int) -> None:\n        self.n = n\n    def f(self) -> int:\n        return self.n\n    def g(self) -> int:\n        return self.f() + 1\n\n'
        "class B(A):\n    def __init__(self, n: int) -> None:\n        super().__init__(n * 2)\n        self.m = 5\n    def f(self) -> int:\n        return super().f() + self.m\n\n"
        "class C(B):\n    pass\n\ndef main() -> None:\n    print(A(1).g(), B(2).g(), C(3).g())\n\nmain()\n"),
    "python-errors": ("python", ALL, 'class Low(ValueError):\n    pass\n\nclass Lower(Low):\n    pass\n\ndef f(i: int) -> int:\n    if i == 0:\n        raise Low("low")\n    if i == 1:\n        raise Lower("lower")\n    if i == 2:\n        raise TypeError("type")\n    if i == 3:\n        raise KeyError\n    return i\n\n'
        'def main() -> None:\n    for i in range(5):\n        try:\n            print(f(i))\n        except Lower as e:\n            print("L", e)\n        except (ValueError, TypeError) as e:\n            print("V", e)\n        except LookupError:\n            print("K")\n\nmain()\n'),
    "js-errors": ("javascript", ALL, 'class Low extends Error { constructor(m) { super("low " + m); } }\nclass Mid extends Error { constructor(m) { super(m); this.name = "Mid"; } }\nfunction f(i) { if (i === 0) throw new Mid("m"); if (i === 1) throw new RangeError("r"); if (i === 2) throw new Error("e"); return i; }\n'
        'for (let i = 0; i < 4; i++) { try { console.log(f(i)); } catch (e) { if (e instanceof Mid) { console.log("M " + e.message); } else if (e instanceof RangeError) console.log("R"); else { console.log("other " + e.message); } } finally { console.log("end"); } }\n'.replace('class Low extends Error { constructor(m) { super("low " + m); } }\n', "")),
    "js-family": ("javascript", ALL, "class A { n = 1; constructor(k) { this.n = this.n + k; } f() { return this.n; } get half() { return this.f() * 2; } }\nclass B extends A { m = 10; f() { return super.f() + this.m; } }\nclass C extends B { constructor() { super(5); this.m = 20; } }\n"
        "console.log(new A(1).half, new B(2).half, new C().half);\n"),
}
# Every target refuses these, or stops before it prints something else.
REFUSED = {
    "java-hidden-field": ("java", java("B b = new B(); System.out.println(b.own() + b.get());", "class A { int v = 3; int get() { return v; } } class B extends A { int v = 4; int own() { return v; } }")),
    "java-virtual-call-while-made": ("java", java("System.out.println(new B().n);", "class A { int n; A() { n = f(); } int f() { return 1; } } class B extends A { int m = 7; int f() { return m; } }")),
    "java-the-error-itself": ("java", java('try { throw new IllegalStateException("x"); } catch (Exception e) { System.out.println(e); }')),
    "java-no-message": ("java", java("try { throw new IllegalStateException(); } catch (Exception e) { System.out.println(e.getMessage()); }")),
    "java-library-class": ("java", java("System.out.println(new T().size());", "class T extends ArrayList<Integer> { }")),
    "java-return-past-finally": ("java", java("System.out.println(f());").replace("public static void main", 'static int f() { try { return 1; } finally { System.out.println("end"); } } public static void main')),
    "csharp-new-hides": ("csharp", csharp("A x = new B(); Console.WriteLine(x.F());", "class A { public int F() { return 1; } } class B : A { public new int F() { return 2; } }")),
    "csharp-setter": ("csharp", csharp("var a = new A(); a.X = 4; Console.WriteLine(a.X);", "class A { int v; public int X { get { return v; } set { v = value * 10; } } }")),
    "csharp-argument": ("csharp", csharp('try { throw new ArgumentNullException("x"); } catch (Exception e) { Console.WriteLine(e.Message); }')),
    "csharp-this-constructor": ("csharp", csharp("Console.WriteLine(new A(1).n);", "class A { public int n; public A() { n = 5; } public A(int k) : this() { n += k; } }")),
    "csharp-equality": ("csharp", csharp("Console.WriteLine(new A() == new A());", "class A { public static bool operator ==(A a, A b) { return true; } public static bool operator !=(A a, A b) { return false; } }")),
    "cpp-cut-off": ("cpp", "#include <iostream>\nstruct A { virtual int f() const { return 1; } };\nstruct B : A { int f() const override { return 2; } };\nint g(A a) { return a.f(); }\nint main() { B b; std::cout << g(b) << \"\\n\"; }\n"),
    "cpp-not-virtual": ("cpp", "#include <iostream>\nstruct A { int f() const { return 1; } };\nstruct B : A { int f() const { return 2; } };\nint g(const A& a) { return a.f(); }\nint main() { B b; std::cout << g(b) << \"\\n\"; }\n"),
    "cpp-initializers-outside": ("cpp", "#include <iostream>\nclass A { int n; public: A(int k); int f() const { return n; } };\nA::A(int k) : n(k) {}\nint main() { A a(3); std::cout << a.f() << \"\\n\"; }\n"),
    "js-error-with-more": ("javascript", 'class E extends Error { constructor(m) { super("low " + m); } }\ntry { throw new E("x"); } catch (e) { console.log(e.message); }\n'),
}
# The target cannot know which error of the source its own one is, so it stops.
STOPS = {
    "js-missing-key": ("javascript", 'const t = new Map(); t.set("a", 1); console.log(t.get("b"));\n'),
    "java-one-kind": ("java", java('int z = 0; try { System.out.println(1 / z); } catch (NumberFormatException e) { System.out.println("c"); }')),
    "java-message": ("java", java("int z = 0; try { System.out.println(1 / z); } catch (Exception e) { System.out.println(e.getMessage()); }")),
}


@pytest.mark.parametrize("name", SAME)
def test_prints_the_same(name):
    lang, targets, source = SAME[name]
    ready = oracle.available_toolchains()
    if not ready[lang]:
        pytest.skip(f"cannot run {lang} here")
    want = oracle.observe_program(source, lang)
    assert want[0] == 0 and want[1], want
    targets = [t for t in targets if ready[t] and t != lang]
    with ThreadPoolExecutor(pool_size(4)) as pool:
        got = list(pool.map(lambda t: oracle.observe_program(migrate_source(source, lang, t, use_cache=False), t)[:2], targets))
    assert dict(zip(targets, got)) == dict.fromkeys(targets, want[:2])


@pytest.mark.parametrize("name", REFUSED)
def test_is_refused(name):
    lang, source = REFUSED[name]
    for target in ALL:
        if target != lang:
            with pytest.raises(ValueError):
                migrate_source(source, lang, target, use_cache=False)


@pytest.mark.parametrize("name", STOPS)
def test_stops_rather_than_guess(name):
    lang, source = STOPS[name]
    for target in ("python", "java", "csharp", "cpp") if lang == "javascript" else ("python", "javascript"):
        code, out, _ = oracle.observe_program(migrate_source(source, lang, target, use_cache=False), target)
        assert code != 0 and not out
