"""Run the JUnit tests of a Java project in Java and, translated by ``java-csharp`` together with it, in C#.

    python validation/project_tests/java_csharp.py CHECKOUT --src src --src test --work DIR

JUnit and Hamcrest are replaced by the few methods below, so that the tests need no library. A generated ``RunAll``
calls each test method and prints PASS or FAIL. Both runs have to print the same.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from compiler_pipeline import java_csharp  # noqa: E402
from compiler_pipeline.routes.javac_toolchain import find_jdk17, javac_binary  # noqa: E402

ASSERT = """package %s;
public class Assert {
    private static String m(String s) { return s == null ? "" : s; }
    public static void fail(String s) { throw new AssertionError(m(s)); }
    public static void fail() { fail(null); }
    public static void assertTrue(String s, boolean b) { if (!b) fail(s); }
    public static void assertTrue(boolean b) { assertTrue(null, b); }
    public static void assertFalse(String s, boolean b) { if (b) fail(s); }
    public static void assertFalse(boolean b) { assertFalse(null, b); }
    public static void assertNull(String s, Object o) { if (o != null) fail(s); }
    public static void assertNull(Object o) { assertNull(null, o); }
    public static void assertNotNull(Object o) { if (o == null) fail(null); }
    public static void assertEquals(String s, Object a, Object b) { if (!(a == null ? b == null : a.equals(b))) fail(m(s) + " expected " + a + " got " + b); }
    public static void assertEquals(Object a, Object b) { assertEquals(null, a, b); }
    public static void assertEquals(String s, long a, long b) { if (a != b) fail(m(s) + " expected " + a + " got " + b); }
    public static void assertEquals(long a, long b) { assertEquals(null, a, b); }
    public static void assertEquals(double a, double b, double d) { if (!(Math.abs(a - b) <= d) && Double.compare(a, b) != 0) fail("expected " + a + " got " + b); }
    public static void assertArrayEquals(int[] a, int[] b) { if (!java.util.Arrays.equals(a, b)) fail("arrays"); }
    public static void assertArrayEquals(long[] a, long[] b) { if (!java.util.Arrays.equals(a, b)) fail("arrays"); }
    public static void assertArrayEquals(Object[] a, Object[] b) { if (!java.util.Arrays.equals(a, b)) fail("arrays"); }
    public static <T> void assertThat(T a, org.hamcrest.Matcher<? super T> x) { if (!x.matches(a)) fail("expected " + x.text() + " got " + a); }
}
"""
MATCHER = "package org.hamcrest;\npublic interface Matcher<T> { boolean matches(Object o); String text(); }\n"
MATCHERS = """package org.hamcrest;
import java.util.*;
public class Matchers {
    static class Of<T> implements Matcher<T> {
        final java.util.function.Predicate<Object> test; final String text;
        Of(java.util.function.Predicate<Object> test, String text) { this.test = test; this.text = text; }
        public boolean matches(Object o) { return test.test(o); }
        public String text() { return text; }
    }
    public static <T> Matcher<T> equalTo(T x) { return new Of<T>(o -> Objects.deepEquals(o, x), "" + x); }
    public static <T> Matcher<T> is(T x) { return equalTo(x); }
    public static <T> Matcher<T> is(Matcher<T> x) { return x; }
    public static <E> Matcher<Collection<? extends E>> hasSize(int n) { return new Of<>(o -> ((Collection<?>) o).size() == n, "size " + n); }
    static List<Object> list(Object o) { List<Object> all = new ArrayList<>(); for (Object x : (Iterable<?>) o) all.add(x); return all; }
    @SafeVarargs public static <E> Matcher<Iterable<? extends E>> contains(E... x) { return new Of<>(o -> list(o).equals(Arrays.asList(x)), "" + Arrays.asList(x)); }
    @SafeVarargs public static <T> Matcher<Iterable<T>> hasItems(T... x) { return new Of<>(o -> list(o).containsAll(Arrays.asList(x)), "items " + Arrays.asList(x)); }
    @SafeVarargs public static <T> Matcher<Iterable<? extends T>> containsInAnyOrder(T... x) {
        return new Of<>(o -> { List<Object> left = list(o); for (Object e : x) if (!left.remove(e)) return false; return left.isEmpty(); }, "in any order " + Arrays.asList(x));
    }
}
"""
HAMCREST = ("CoreMatchers", "collection.IsCollectionWithSize", "collection.IsIterableContainingInOrder",
            "collection.IsIterableContainingInAnyOrder", "core.IsCollectionContaining", "core.Is", "core.IsEqual")
TEST = "package org.junit;\npublic @interface Test { Class<? extends Throwable> expected() default None.class; class None extends Throwable { } }\n"
_METHOD = re.compile(r"@Test\s*(?:\(\s*expected\s*=\s*(\w+)\.class\s*\))?\s*(?:@\w+(?:\([^)]*\))?\s*)*public (static )?void (\w+)\s*\(")
_LIFECYCLE = re.compile(r"@(Before|After|BeforeClass|AfterClass|Rule|Ignore|RunWith)\b")


def collect(checkout: Path, roots: list[str], out: Path, casts: list[str], skip: list[str]) -> int:
    """Copy the sources, add the stand-ins and write ``RunAll``; the number of tests."""
    calls = []
    for root in roots:
        for path in sorted((checkout / root).rglob("*.java")):
            text = path.read_text(encoding="utf-8")
            plain = re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.DOTALL)
            if path.name == "package-info.java" or "SuiteClasses" in plain or any(s in path.relative_to(checkout / root).parts for s in skip):
                continue
            for name in casts:   # assertEquals(list.get(i), long) fits two methods for javac 17
                text = text.replace(f"assertEquals({name}.get(", f"assertEquals((long) {name}.get(")
            target = out / path.relative_to(checkout / root)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            found = _METHOD.findall(plain)
            if found and _LIFECYCLE.search(plain):
                raise SystemExit(f"{path}: setup methods and rules are not supported by this runner")
            owner = re.search(r"package ([\w.]+)", plain)[1] + "." + path.stem if found else ""
            calls += [(f"{path.stem}.{m}", f"{owner}.{m}()" if static else f"new {owner}().{m}()", error) for error, static, m in found]
    files = {f"{p.replace('.', '/')}/Assert.java": ASSERT % p for p in ("org.junit", "junit.framework")}
    files |= {"org/junit/Test.java": TEST, "org/hamcrest/Matcher.java": MATCHER, "org/hamcrest/Matchers.java": MATCHERS}
    for name in HAMCREST:
        package, _, kind = ("org.hamcrest." + name).rpartition(".")
        files[f"{package.replace('.', '/')}/{kind}.java"] = f"package {package};\npublic class {kind} extends org.hamcrest.Matchers {{ }}\n"
    lines = ["import java.util.*;", "", "public class RunAll {", "    static int bad = 0;",
             '    static void r(String n, String e) { if (e != null) bad++; System.out.println("@@ " + n + (e == null ? " PASS" : " FAIL " + e)); }']
    for i, (name, call, error) in enumerate(calls):
        missing = '"no exception"' if error else "null"
        allowed = f"e instanceof {error} ? null : " if error else ""
        lines.append(f'    static void t{i}() {{ try {{ {call}; r("{name}", {missing}); }} catch (Throwable e) {{ r("{name}", {allowed}e.getClass().getSimpleName() + " " + e.getMessage()); }} }}')
    lines += ["    public static void main(String[] args) {", *(f"        t{i}();" for i in range(len(calls))),
              f'        System.out.println("@@ total {len(calls)} failed " + bad);', "    }", "}", ""]
    files["RunAll.java"] = "\n".join(lines)
    for name, text in files.items():
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_text(text, encoding="utf-8")
    return len(calls)


def _run(command: list[str], limit: int, cwd: Path | None = None) -> str:
    done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=limit, check=False, cwd=cwd)
    if done.returncode:
        raise SystemExit(f"{Path(command[0]).name} failed:\n{(done.stdout + done.stderr)[-3000:]}")
    return done.stdout


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--src", action="append", required=True, help="source root inside the checkout; repeatable")
    parser.add_argument("--work", type=Path, required=True, help="new directory for the results")
    parser.add_argument("--long-cast", action="append", default=[], help="list whose elements assertEquals compares as long")
    parser.add_argument("--cwd", default=".", help="directory inside the checkout that the tests run in")
    parser.add_argument("--skip", action="append", default=[], help="name of a directory to leave out, such as benchmarks")
    args = parser.parse_args()
    home_dir = args.checkout.resolve() / args.cwd
    work = args.work.resolve()
    work.mkdir(parents=True)
    count = collect(args.checkout.resolve(), args.src, work / "java", args.long_cast, args.skip)
    sources = sorted((work / "java").rglob("*.java"))
    home, _ = find_jdk17()
    names = work / "files.txt"
    names.write_text("\n".join(f'"{p.as_posix()}"' for p in sources), encoding="utf-8")
    _run([str(javac_binary(home)), "-encoding", "UTF-8", "-nowarn", "-d", str(work / "classes"), f"@{names}"], 120)
    java = _run([str(Path(home) / "bin" / "java"), "-Dfile.encoding=UTF-8", "-cp", str(work / "classes"), "RunAll"], 300, home_dir)
    started = time.time()
    java_csharp.migrate(sources, work / "csharp", main="RunAll", tfm="net8.0")
    print(f"translated {len(sources)} files in {time.time() - started:.0f} s")
    _run(["dotnet", "build", "--nologo", "-v", "q", "-c", "Release", "-o", str(work / "bin"), str(work / "csharp" / "Migrated.csproj")], 300)
    csharp = _run(["dotnet", str(work / "bin" / "Migrated.dll")], 300, home_dir)
    (work / "java.txt").write_text(java, encoding="utf-8")
    (work / "csharp.txt").write_text(csharp, encoding="utf-8")
    ours, theirs = ([line for line in text.splitlines() if line.startswith("@@")] for text in (java, csharp))
    print(f"tests {count}; Java: {ours[-1][3:]}; C#: {theirs[-1][3:]}; same result for each test: {ours == theirs}; other lines too: {java.splitlines() == csharp.splitlines()}")
    for a, b in zip(ours, theirs, strict=False):
        if a != b:
            print(f"  java  {a[:200]}\n  c#    {b[:200]}")
    return int(ours != theirs)


if __name__ == "__main__":
    sys.exit(main())
