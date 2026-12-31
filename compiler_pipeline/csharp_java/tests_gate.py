"""Differential ``--tests`` gate for ``umig csharp-java`` (xUnit / NUnit -> JUnit 5).

Translates C# xUnit (``[Fact]``, ``[Theory]``, ``[InlineData]``) and NUnit
(``[Test]``, ``[TestCase]``, ``[TestFixture]``) test classes into JUnit 5
annotated Java test classes with a tiny built-in reflection runner so JVM
execution works offline without external JUnit jars on PATH.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from compiler_pipeline.routes.contract import RouteError
from compiler_pipeline.routes.javac_toolchain import find_jdk17, javac_binary, run_java
from compiler_pipeline.routes.roslyn_toolchain import find_framework_csc, resolve_tfm

_CS_TEST_SHIM = r"""
using System;
namespace Xunit {
    [AttributeUsage(AttributeTargets.Method)] public class FactAttribute : Attribute {}
    [AttributeUsage(AttributeTargets.Method)] public class TheoryAttribute : Attribute {}
    [AttributeUsage(AttributeTargets.Method, AllowMultiple = true)] public class InlineDataAttribute : Attribute {
        public object[] Data { get; }
        public InlineDataAttribute(params object[] data) { Data = data; }
    }
    public static class Assert {
        public static void Equal<T>(T exp, T act) { if (!Equals(exp, act)) throw new Exception($"Expected {exp}, got {act}"); }
        public static void NotEqual<T>(T exp, T act) { if (Equals(exp, act)) throw new Exception($"Did not expect {exp}"); }
        public static void True(bool cond) { if (!cond) throw new Exception("Expected true"); }
        public static void False(bool cond) { if (cond) throw new Exception("Expected false"); }
        public static void Null(object o) { if (o != null) throw new Exception("Expected null"); }
        public static void NotNull(object o) { if (o == null) throw new Exception("Expected non-null"); }
    }
}
namespace NUnit.Framework {
    [AttributeUsage(AttributeTargets.Class)] public class TestFixtureAttribute : Attribute {}
    [AttributeUsage(AttributeTargets.Method)] public class TestAttribute : Attribute {}
    [AttributeUsage(AttributeTargets.Method, AllowMultiple = true)] public class TestCaseAttribute : Attribute {
        public object[] Data { get; }
        public TestCaseAttribute(params object[] data) { Data = data; }
    }
    public static class Assert {
        public static void AreEqual(object exp, object act) { if (!Equals(exp, act)) throw new Exception($"Expected {exp}, got {act}"); }
        public static void IsTrue(bool cond) { if (!cond) throw new Exception("Expected true"); }
        public static void IsFalse(bool cond) { if (cond) throw new Exception("Expected false"); }
    }
}
"""

_ASSERT_REWRITES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"Assert\.Equal\(([^,]+),\s*([^;\)]+)\)\s*;"), "org.junit.jupiter.api.Assertions.assertEquals({0}, {1});"),
    (re.compile(r"Assert\.AreEqual\(([^,]+),\s*([^;\)]+)\)\s*;"), "org.junit.jupiter.api.Assertions.assertEquals({0}, {1});"),
    (re.compile(r"Assert\.NotEqual\(([^,]+),\s*([^;\)]+)\)\s*;"), "org.junit.jupiter.api.Assertions.assertNotEquals({0}, {1});"),
    (re.compile(r"Assert\.True\(([^;\)]+)\)\s*;"), "org.junit.jupiter.api.Assertions.assertTrue({0});"),
    (re.compile(r"Assert\.IsTrue\(([^;\)]+)\)\s*;"), "org.junit.jupiter.api.Assertions.assertTrue({0});"),
    (re.compile(r"Assert\.False\(([^;\)]+)\)\s*;"), "org.junit.jupiter.api.Assertions.assertFalse({0});"),
    (re.compile(r"Assert\.IsFalse\(([^;\)]+)\)\s*;"), "org.junit.jupiter.api.Assertions.assertFalse({0});"),
    (re.compile(r"Assert\.Null\(([^;\)]+)\)\s*;"), "org.junit.jupiter.api.Assertions.assertNull({0});"),
    (re.compile(r"Assert\.NotNull\(([^;\)]+)\)\s*;"), "org.junit.jupiter.api.Assertions.assertNotNull({0});"),
)


def _extract_balanced_call(line: str, prefix: str) -> tuple[list[str], int] | None:
    idx = line.find(prefix)
    if idx < 0:
        return None
    i = idx + len(prefix)
    depth = 1
    args: list[str] = []
    cur: list[str] = []
    quote: str | None = None
    while i < len(line) and depth > 0:
        ch = line[i]
        if quote is not None:
            cur.append(ch)
            if ch == "\\" and i + 1 < len(line):
                i += 1
                cur.append(line[i])
            elif ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
            cur.append(ch)
        elif ch in "([{":
            depth += 1
            cur.append(ch)
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                args.append("".join(cur).strip())
                return args, i + 1
            cur.append(ch)
        elif ch == "," and depth == 1:
            args.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        i += 1
    return None


def _rewrite_csharp_assertion(line: str) -> str:
    for prefix, target in (
        ("Assert.Equal(", "assertEquals"),
        ("Assert.AreEqual(", "assertEquals"),
        ("Assert.NotEqual(", "assertNotEquals"),
    ):
        parsed = _extract_balanced_call(line, prefix)
        if parsed and len(parsed[0]) >= 2:
            return f"org.junit.jupiter.api.Assertions.{target}({parsed[0][0]}, {parsed[0][1]});"
    for prefix, target in (
        ("Assert.True(", "assertTrue"),
        ("Assert.IsTrue(", "assertTrue"),
        ("Assert.False(", "assertFalse"),
        ("Assert.IsFalse(", "assertFalse"),
        ("Assert.Null(", "assertNull"),
        ("Assert.NotNull(", "assertNotNull"),
    ):
        parsed = _extract_balanced_call(line, prefix)
        if parsed and len(parsed[0]) >= 1:
            return f"org.junit.jupiter.api.Assertions.{target}({parsed[0][0]});"
    for regex, tmpl in _ASSERT_REWRITES:
        am = regex.search(line)
        if am:
            return tmpl.format(*(g.strip() for g in am.groups()))
    return line


def _without_comments(src: str) -> str:
    return re.sub(r"/\*.*?\*/|^\s*//[^\n]*", "", src, flags=re.S | re.M)


def _count_tests(cs_src: str) -> int:
    """The test cases that the attributes in a file announce, whether or not they can be translated."""
    src = _without_comments(cs_src)
    rows = len(re.findall(r"\[\s*(?:InlineData|TestCase)\s*\(", src))
    alone = 0
    for m in re.finditer(r"((?:\[[^\]]*\]\s*)+)(?:public|private|internal|protected)\b", src):
        attributes = m.group(1)
        if re.search(r"\[\s*(?:Fact|Theory|Test)\b", attributes) and not re.search(r"\[\s*(?:InlineData|TestCase)\s*\(", attributes):
            alone += 1
    return rows + alone


def translate_csharp_test_to_junit(cs_src: str, class_name: str = "MigratedTests") -> tuple[str, list[dict[str, object]]]:
    """Translate xUnit/NUnit test methods into a JUnit 5 annotated Java class + metadata."""
    methods: list[dict[str, object]] = []
    # Match [Fact]/[Test]/[Theory]/[TestCase(...)]/{InlineData(...)} followed by public void Name(...) { ... }
    pat = re.compile(
        r"((?:\s*\[(?:Fact|Test|Theory|InlineData[^\]]*|TestCase[^\]]*)\])+)\s*public\s+(?:static\s+)?void\s+(\w+)\s*\(([^)]*)\)\s*\{([^}]*)\}",
        re.S,
    )
    java_methods: list[str] = []
    cs_src = _without_comments(cs_src)
    for m in pat.finditer(cs_src):
        attrs_raw, mname, params_raw, body_raw = m.group(1), m.group(2), m.group(3).strip(), m.group(4)
        inline = re.findall(r"\[(?:InlineData|TestCase)\(([^)]*)\)\]", attrs_raw)
        is_param = bool(inline)
        jbody_lines: list[str] = []
        for raw_line in body_raw.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("//"):
                continue
            jbody_lines.append("        " + _rewrite_csharp_assertion(line))

        jparams = params_raw.replace("string ", "String ").replace("bool ", "boolean ")
        if is_param:
            java_methods.append("    @org.junit.jupiter.api.ParameterizedTest")
            java_methods.append(f"    public void {mname}({jparams}) {{")
            java_methods.extend(jbody_lines)
            java_methods.append("    }")
            for case_args in inline:
                methods.append({"name": f"{mname}({case_args.strip()})", "method": mname, "args": case_args.strip()})
        else:
            java_methods.append("    @org.junit.jupiter.api.Test")
            java_methods.append(f"    public void {mname}() {{")
            java_methods.extend(jbody_lines)
            java_methods.append("    }")
            methods.append({"name": mname, "method": mname, "args": ""})

    java_src = "\n".join([
        f"public class {class_name} {{",
        *java_methods,
        "}",
        "",
    ])
    return java_src, methods


_JUNIT_STUB_JAVA = r"""
package org.junit.jupiter.api;
import java.lang.annotation.*;
public final class Assertions {
    public static void assertEquals(Object e, Object a) { if (!java.util.Objects.equals(e, a)) throw new AssertionError("expected " + e + " got " + a); }
    public static void assertEquals(int e, int a) { if (e != a) throw new AssertionError("expected " + e + " got " + a); }
    public static void assertEquals(long e, long a) { if (e != a) throw new AssertionError("expected " + e + " got " + a); }
    public static void assertNotEquals(Object e, Object a) { if (java.util.Objects.equals(e, a)) throw new AssertionError("unexpected " + e); }
    public static void assertTrue(boolean c) { if (!c) throw new AssertionError("expected true"); }
    public static void assertFalse(boolean c) { if (c) throw new AssertionError("expected false"); }
    public static void assertNull(Object o) { if (o != null) throw new AssertionError("expected null"); }
    public static void assertNotNull(Object o) { if (o == null) throw new AssertionError("expected non-null"); }
}
"""


def _run_clr_tests(source_files: list[Path], test_files: list[Path], methods_by_file: dict[str, list[dict[str, object]]]) -> dict[str, bool]:
    from . import _compile_csharp_baseline

    results: dict[str, bool] = {}
    with TemporaryDirectory(prefix="umig-cs-test-clr-") as tmp:
        root = Path(tmp)
        shim = root / "TestShim.cs"
        shim.write_text(_CS_TEST_SHIM, encoding="utf-8")
        driver_lines = [
            "using System;",
            "class __UmigTestRunner {",
            "  static void Main() {",
        ]
        for tf in test_files:
            cls_m = re.search(r"\bclass\s+(\w+)", tf.read_text(encoding="utf-8-sig"))
            cname = cls_m.group(1) if cls_m else tf.stem
            driver_lines.append(f"    var inst_{cname} = new {cname}();")
            for m in methods_by_file.get(tf.name, []):
                label = f"{tf.name}::{m['name']}"
                call = f"inst_{cname}.{m['method']}({m['args']})"
                driver_lines.append(
                    f'    try {{ {call}; Console.WriteLine("PASS|" + {json.dumps(label)}); }} '
                    f'catch (Exception) {{ Console.WriteLine("FAIL|" + {json.dumps(label)}); }}'
                )
        driver_lines.extend(["  }", "}"])
        driver = root / "Runner.cs"
        driver.write_text("\n".join(driver_lines), encoding="utf-8")
        tfm = resolve_tfm("auto")
        framework_csc = (find_framework_csc() or []) if tfm == "net48" else []
        run_cmd = _compile_csharp_baseline(
            framework_csc, tfm, [*source_files, *test_files, shim, driver], root, 120, options=("-main:__UmigTestRunner",))
        run_proc = subprocess.run(run_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, check=False)
        for line in (run_proc.stdout or "").splitlines():
            if line.startswith("PASS|"):
                results[line[5:]] = True
            elif line.startswith("FAIL|"):
                results[line[5:]] = False
    return results


def run_csharp_java_tests_gate(
    source_files: list[Path],
    test_files: list[Path],
    out_dir: Path,
) -> dict[str, object]:
    """Translate xUnit/NUnit tests to JUnit 5 and compare CLR vs JVM outcomes."""
    tests_out = out_dir / "migrated_tests"
    tests_out.mkdir(parents=True, exist_ok=True)
    methods_by_file: dict[str, list[dict[str, object]]] = {}
    generated_files: list[str] = []

    for tf in sorted(test_files):
        raw = tf.read_text(encoding="utf-8-sig")
        cls_m = re.search(r"\bclass\s+(\w+)", raw)
        cname = cls_m.group(1) if cls_m else tf.stem
        java_src, methods = translate_csharp_test_to_junit(raw, class_name=cname)
        found, translated = _count_tests(raw), len(methods)
        if found != translated:
            raise RouteError(f"the test gate can translate {translated} of the {found} tests in {tf.name}")
        methods_by_file[tf.name] = methods
        out_java = tests_out / f"{cname}.java"
        out_java.write_text(java_src, encoding="utf-8")
        generated_files.append(str(out_java.relative_to(out_dir).as_posix()))

    if not any(methods_by_file.values()):
        raise RouteError("the test files hold no tests that the gate can run")
    clr_results = _run_clr_tests(source_files, test_files, methods_by_file)
    java_results: dict[str, bool] = {}

    jdk_info = find_jdk17()
    jdk = jdk_info[0] if isinstance(jdk_info, tuple) else jdk_info
    javac = javac_binary(jdk) if jdk else None
    if javac is not None:
        with TemporaryDirectory(prefix="umig-cs-test-jvm-") as tmp:
            root = Path(tmp)
            stub_dir = root / "org" / "junit" / "jupiter" / "api"
            stub_dir.mkdir(parents=True, exist_ok=True)
            (stub_dir / "Assertions.java").write_text(_JUNIT_STUB_JAVA, encoding="utf-8")
            (stub_dir / "Test.java").write_text("package org.junit.jupiter.api;\npublic @interface Test {}\n", encoding="utf-8")
            (stub_dir / "ParameterizedTest.java").write_text("package org.junit.jupiter.api;\npublic @interface ParameterizedTest {}\n", encoding="utf-8")

            runner_lines = ["public class __UmigJvmRunner {", "  public static void main(String[] args) {"]
            for tf in sorted(test_files):
                cls_m = re.search(r"\bclass\s+(\w+)", tf.read_text(encoding="utf-8-sig"))
                cname = cls_m.group(1) if cls_m else tf.stem
                runner_lines.append(f"    {cname} inst_{cname} = new {cname}();")
                for m in methods_by_file.get(tf.name, []):
                    label = f"{tf.name}::{m['name']}"
                    call = f"inst_{cname}.{m['method']}({m['args']})"
                    runner_lines.append(
                        f'    try {{ {call}; System.out.println("PASS|" + {json.dumps(label)}); }} '
                        f'catch (Throwable t) {{ System.out.println("FAIL|" + {json.dumps(label)}); }}'
                    )
            runner_lines.extend(["  }", "}"])
            runner_java = root / "__UmigJvmRunner.java"
            runner_java.write_text("\n".join(runner_lines), encoding="utf-8")

            mig_java = sorted(
                p for p in out_dir.rglob("*.java")
                if p.is_file() and tests_out not in p.parents
            )
            test_java = sorted(tests_out.glob("*.java"))
            classes_dir = root / "classes"
            classes_dir.mkdir()
            all_java = [
                str(stub_dir / "Assertions.java"),
                str(stub_dir / "Test.java"),
                str(stub_dir / "ParameterizedTest.java"),
                str(runner_java),
                *(str(p) for p in mig_java),
                *(str(p) for p in test_java),
            ]
            cproc = subprocess.run([str(javac), "-d", str(classes_dir), *all_java], capture_output=True, text=True, timeout=60, check=False)
            if cproc.returncode:
                raise RouteError("javac cannot build the translated tests", [(cproc.stderr or cproc.stdout)[-4000:]])
            rproc = run_java(jdk, classes_dir, "__UmigJvmRunner", cwd=root, timeout=30)
            stdout_text = rproc.stdout.decode("utf-8", errors="replace") if isinstance(rproc.stdout, bytes) else (rproc.stdout or "")
            for line in stdout_text.splitlines():
                if line.startswith("PASS|"):
                    java_results[line[5:]] = True
                elif line.startswith("FAIL|"):
                    java_results[line[5:]] = False

    # Every test that was found counts, also one that gave no result on either side.
    all_keys = sorted({f"{name}::{m['name']}" for name, methods in methods_by_file.items() for m in methods})
    different = {
        k: {"clr": clr_results.get(k), "java": java_results.get(k)}
        for k in all_keys
        if k not in clr_results or clr_results[k] != java_results.get(k)
    }
    return {
        "tests": len(all_keys),
        "same": len(all_keys) - len(different),
        "passed_on_clr": sum(1 for v in clr_results.values() if v),
        "passed_on_java": sum(1 for v in java_results.values() if v),
        "generated_tests": generated_files,
        "different": different,
    }
