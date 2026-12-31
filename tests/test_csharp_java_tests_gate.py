"""Tests for `umig csharp-java --tests` (xUnit / NUnit -> JUnit 5)."""
from __future__ import annotations

from pathlib import Path
import shutil

import pytest

from compiler_pipeline.csharp_java import migrate, tests_gate
from compiler_pipeline.csharp_java.tests_gate import run_csharp_java_tests_gate, translate_csharp_test_to_junit
from compiler_pipeline.routes.contract import RouteError
from compiler_pipeline.routes.roslyn_toolchain import find_csc


def test_translate_xunit_and_nunit_to_junit() -> None:
    cs = """
using Xunit;
public class CalcTests {
    [Fact]
    public void Adds() {
        Assert.Equal(5, Calc.Add(2, 3));
    }
    [Theory]
    [InlineData(1, 2, 3)]
    [InlineData(4, 5, 9)]
    public void AddsMany(int a, int b, int exp) {
        Assert.Equal(exp, Calc.Add(a, b));
    }
}
"""
    java_src, methods = translate_csharp_test_to_junit(cs, class_name="CalcTests")
    assert "@org.junit.jupiter.api.Test" in java_src
    assert "@org.junit.jupiter.api.ParameterizedTest" in java_src
    assert len(methods) == 3


@pytest.mark.skipif(not (find_csc() and shutil.which("javac")), reason="requires csc and javac")
def test_csharp_java_tests_gate_matches_clr(tmp_path: Path) -> None:
    src = tmp_path / "Calc.cs"
    src.write_text("public class Calc { public static int Add(int a, int b) { return a + b; } }\n", encoding="utf-8")
    tf = tmp_path / "CalcTests.cs"
    tf.write_text(
        """
using Xunit;
public class CalcTests {
    [Fact]
    public void AddsBasic() {
        Assert.Equal(7, Calc.Add(3, 4));
    }
    [Theory]
    [InlineData(2, 3, 5)]
    [InlineData(-1, 1, 0)]
    public void AddsTheory(int a, int b, int exp) {
        Assert.Equal(exp, Calc.Add(a, b));
    }
}
""",
        encoding="utf-8",
    )
    out = tmp_path / "out"
    migrate([src], out, build=True)
    res = run_csharp_java_tests_gate([src], [tf], out)
    assert res["tests"] == 3
    assert res["same"] == 3
    assert res["different"] == {}


CALC = "public class Calc { public static int Add(int a, int b) { return a + b; } public static int Len(string s) { return s.Length; } }\n"


def gate(tmp_path: Path, body: str) -> dict[str, object]:
    src = tmp_path / "Calc.cs"
    src.write_text(CALC, encoding="utf-8")
    tf = tmp_path / "CalcTests.cs"
    tf.write_text("using Xunit;\npublic class CalcTests {\n" + body + "}\n", encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    (out / "Calc.java").write_text(
        "public class Calc { public static int Add(int a, int b) { return a + b; } public static int Len(String s) { return s.length(); } }\n",
        encoding="utf-8")
    return run_csharp_java_tests_gate([src], [tf], out)


def test_gate_refuses_tests_it_cannot_translate(tmp_path: Path) -> None:
    fact = "[Fact]\npublic void A() {\n Assert.Equal(3, Calc.Add(1, 2));\n}\n"
    later = "[Fact]\npublic async Task B() {\n Assert.Equal(4, Calc.Add(1, 2));\n}\n"
    with pytest.raises(RouteError, match="1 of the 2 tests"):
        gate(tmp_path, fact + later)


def test_gate_refuses_files_without_tests(tmp_path: Path) -> None:
    with pytest.raises(RouteError, match="no tests"):
        gate(tmp_path, "public void NotATest() { }\n")


def test_tests_without_any_result_are_different(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tests_gate, "_run_clr_tests", lambda *_: {})
    monkeypatch.setattr(tests_gate, "find_jdk17", lambda: None)
    res = gate(tmp_path, "[Fact]\npublic void A() {\n Assert.Equal(3, Calc.Add(1, 2));\n}\n")
    assert (res["tests"], res["same"]) == (1, 0)
    assert list(res["different"]) == ["CalcTests.cs::A"]


@pytest.mark.skipif(not (find_csc() and shutil.which("javac")), reason="requires csc and javac")
def test_gate_runs_text_arguments_and_a_program_with_its_own_main(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(globals(), "CALC", CALC + "class Program { static void Main() { } }\n")
    res = gate(tmp_path, '[Theory]\n[InlineData("ab", 2)]\n[InlineData("", 0)]\npublic void L(string s, int n) {\n Assert.Equal(n, Calc.Len(s));\n}\n')
    assert (res["tests"], res["same"], res["passed_on_clr"]) == (2, 2, 2)
