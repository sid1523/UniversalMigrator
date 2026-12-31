"""Tests for `umig ts-python --tests` (Node assert / Jest / Vitest / tap -> pytest)."""
from __future__ import annotations

from pathlib import Path
import shutil

import pytest

from compiler_pipeline.routes.contract import RouteError
from compiler_pipeline.ts_python import migrate, tests_gate
from compiler_pipeline.ts_python.tests_gate import run_ts_python_tests_gate, translate_js_test_to_pytest


def test_translate_js_test_assert_jest_tap() -> None:
    src = """
const assert = require('assert');
test('adds numbers', () => {
  assert.strictEqual(add(2, 3), 5);
  expect(add(0, 1)).toBe(1);
});
"""
    py_src, names = translate_js_test_to_pytest(src, module_import="migrated")
    assert names == ["adds numbers"]
    assert "def test_0_adds_numbers" in py_src
    assert "assert (add(2, 3)) == (5)" in py_src
    assert "assert (add(0, 1)) == (1)" in py_src


@pytest.mark.skipif(not shutil.which("node"), reason="node missing")
def test_ts_python_tests_gate_matches_node(tmp_path: Path) -> None:
    src = tmp_path / "mathlib.js"
    src.write_text(
        "function add(a, b) { return a + b; }\nmodule.exports = { add };\n",
        encoding="utf-8",
    )
    tf = tmp_path / "mathlib.test.js"
    tf.write_text(
        """
const assert = require('assert');
const { add } = require('./mathlib.js');
test('add positive', () => {
  assert.strictEqual(add(2, 3), 5);
});
test('add negative', () => {
  assert.strictEqual(add(-2, 5), 3);
});
""",
        encoding="utf-8",
    )
    out = tmp_path / "out"
    migrate([src], out)
    res = run_ts_python_tests_gate([src], [tf], out)
    assert res["tests"] == 2
    assert res["same"] == 2
    assert res["passed_on_node"] == 2
    assert res["passed_on_python"] == 2
    assert res["different"] == {}


def gate(tmp_path: Path, tests: str) -> dict[str, object]:
    src = tmp_path / "lib.js"
    src.write_text("function add(a, b) { return a + b; }\nmodule.exports = { add };\n", encoding="utf-8")
    tf = tmp_path / "lib.test.js"
    tf.write_text("const assert = require('assert');\nconst { add } = require('./lib.js');\n" + tests, encoding="utf-8")
    return migrate([src], tmp_path / "out", tests=[tf], trusted=True)


@pytest.mark.skipif(not shutil.which("node"), reason="node missing")
@pytest.mark.parametrize("tests", [
    "test('a', () => {\n  assert.match('abc', /b/);\n});\n",
    "test('a', () => {\n  assert.strictEqual(add(1, 2), 3);\n  expect(add(1, 2)).not.toBe(4);\n});\n",
    "test('a', () => {\n  assert.strictEqual(add(1, 2), 3);\n});\ntest('b', function () { assert.ok(add(1, 1)); });\n",
])
def test_assertion_that_is_not_translated_refuses_the_gate(tmp_path: Path, tests: str) -> None:
    with pytest.raises(RouteError, match="cannot translate every line"):
        gate(tmp_path, tests)


@pytest.mark.skipif(not shutil.which("node"), reason="node missing")
def test_gate_accepts_comments_and_setup_lines(tmp_path: Path) -> None:
    report = gate(tmp_path, "'use strict';\n/* add */\ntest('a', () => {\n  // sum\n  const s = add(1, 2);\n  assert.strictEqual(s, 3);\n});\n")
    assert report["status"] == "tested-only"
    assert report["tests_gate"]["same"] == 1


def test_gate_needs_node(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tests_gate, "find_node", lambda: None)
    tf = tmp_path / "x.test.js"
    tf.write_text("test('a', () => {\n  assert.ok(1);\n});\n", encoding="utf-8")
    with pytest.raises(RouteError, match=r"needs Node\.js"):
        run_ts_python_tests_gate([], [tf], tmp_path)
