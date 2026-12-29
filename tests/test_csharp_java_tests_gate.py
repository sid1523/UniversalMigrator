"""Tests for `umig csharp-java --tests` (xUnit / NUnit -> JUnit 5)."""
from __future__ import annotations

from pathlib import Path
import shutil

import pytest

from compiler_pipeline.csharp_java import migrate
from compiler_pipeline.csharp_java.tests_gate import run_csharp_java_tests_gate, translate_csharp_test_to_junit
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
