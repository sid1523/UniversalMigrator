"""Lists and objects that two names share, for the targets that copy them: the same output, or a refusal that says why."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from compiler_pipeline import oracle
from universal_migrator.uir.pipeline import migrate_source
from pools import pool_size

COPYING = ("c", "cpp", "rust")
A = " static class A { long n; A(long n) { this.n = n; } void up() { n += 1; } }"
B = " static class B { List<Long> v; B(List<Long> v) { this.v = v; } long size() { return v.size(); } void add(long x) { v.add(x); } List<Long> get() { return v; } }"
L = "List<Long> a = new ArrayList<>(); a.add(1L); "


def java(body: str, more: str = "") -> str:
    return "import java.util.*;\nclass Main {" + more + " public static void main(String[] args) {" + body + "} }\n"


SAME = {
    "list-changed-by-a-function": java(L + "grow(a); mid(a); System.out.println(a.size());", " static void grow(List<Long> x) { x.add(2L); } static void mid(List<Long> x) { grow(x); }"),
    "array-changed-by-a-function": java("long[] a = {1L, 2L}; f(a); System.out.println(a[0]);", " static void f(long[] x) { x[0] = 7; }"),
    "object-changed-by-a-function": java("A a = new A(1); f(a); g(a); System.out.println(a.n);", A + " static void f(A x) { x.n = 7; } static void g(A x) { x.up(); }"),
    "map-changed-by-a-function": java('Map<String, Long> d = new HashMap<>(); f(d); System.out.println(d.size());', ' static void f(Map<String, Long> d) { d.put("q", 1L); }'),
    "two-names-change-places": java('A a = new A(1); A b = new A(2); A t = a; a = b; b = t; b.up(); System.out.println(a.n + "," + b.n);', A),
    "a-name-for-something-new": java(L + "List<Long> b = a; a = new ArrayList<>(); a.add(1L); a.add(2L); System.out.println(b.size() + a.size() * 10);"),
}

# Each of these printed something else once.
REFUSED = {
    "two names": (java("A a = new A(1); A b = a; b.up(); System.out.println(a.n);", A), "another name for"),
    "kept, then changed": (java(L + "B b = new B(a); a.add(5L); System.out.println(b.size());", B), "kept in a second place"),
    "changed where it is kept": (java(L + "B b = new B(a); b.add(5L); System.out.println(a.size());", B), "kept in a second place"),
    "returned": (java(L + "List<Long> b = same(a); b.add(5L); System.out.println(a.size());", " static List<Long> same(List<Long> x) { return x; }"), "another name for"),
    "in a list": (java("A a = new A(1); List<A> v = new ArrayList<>(); v.add(a); a.up(); System.out.println(v.get(0).n);", A), "kept in a second place"),
    "out of a list": (java("List<A> v = new ArrayList<>(); v.add(new A(1)); A a = v.get(0); a.up(); System.out.println(v.get(0).n);", A), "another name for"),
    "in a loop": (java("List<A> v = new ArrayList<>(); v.add(new A(1)); for (A a : v) a.up(); System.out.println(v.get(0).n);", A), "another name for"),
    "a getter": (java("B b = new B(new ArrayList<>()); b.get().add(5L); System.out.println(b.size());", B), "result of a call is changed"),
    "a parameter set anew": (java(L + "f(a); System.out.println(a.size());", " static void f(List<Long> x) { x.add(2L); x = new ArrayList<>(); x.add(3L); }"), "also set to something else"),
    "given twice": (java(L + "f(a, a); System.out.println(a.size());", " static void f(List<Long> x, List<Long> y) { x.add(2L); y.add((long) x.size()); }"), "twice and changed"),
}


@pytest.mark.parametrize("name", SAME)
def test_a_change_is_seen_by_every_name(name):
    ready = oracle.available_toolchains()
    if not ready["java"]:
        pytest.skip("cannot run java here")
    expected = oracle.observe_program(SAME[name], "java")[:2]
    targets = [t for t in (*COPYING, "python") if ready[t]]
    with ThreadPoolExecutor(pool_size(4)) as pool:
        got = list(pool.map(lambda t: oracle.observe_program(migrate_source(SAME[name], "java", t, use_cache=False), t)[:2], targets))
    assert got == [expected] * len(targets)


@pytest.mark.parametrize("name", REFUSED)
def test_what_a_copy_would_change_is_refused(name):
    source, why = REFUSED[name]
    for target in COPYING:
        if name == "in a loop" and target != "rust":   # translated with a place in the list
            if oracle.available_toolchains()[target]:
                assert oracle.observe_program(migrate_source(source, "java", target, use_cache=False), target)[:2] == (0, "2\n")
            continue
        with pytest.raises(ValueError, match=why):
            migrate_source(source, "java", target, use_cache=False)
    migrate_source(source, "java", "csharp", use_cache=False)   # which shares as Java does


def test_an_object_that_nothing_changes_may_be_copied():
    source = java("A a = new A(4); List<A> v = new ArrayList<>(); v.add(a); A b = v.get(0); System.out.println(b.n + a.n);", A.replace(" void up() { n += 1; }", ""))
    if oracle.available_toolchains()["cpp"]:
        assert oracle.observe_program(migrate_source(source, "java", "cpp", use_cache=False), "cpp")[:2] == (0, "8\n")
