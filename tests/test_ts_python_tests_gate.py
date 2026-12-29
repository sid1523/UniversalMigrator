"""Tests for `umig ts-python --tests` (Node assert / Jest / Vitest / tap -> pytest)."""
from __future__ import annotations

from pathlib import Path
import shutil

import pytest

from compiler_pipeline.ts_python import migrate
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
