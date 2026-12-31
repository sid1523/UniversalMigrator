"""Differential ``--tests`` gate for ``umig ts-python`` (Node assert / Jest / Vitest / tap -> pytest).

Translates JS/TS test suites into ``pytest`` modules importing the migrated
Python package, executes both Node.js (with a compact offline shim for
Jest/Vitest/tap when external runners are absent) and ``pytest`` side-by-side,
and compares every test case outcome honestly.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from compiler_pipeline.routes.conformance import utf8_env
from compiler_pipeline.routes.contract import RouteError
from compiler_pipeline.routes.node_toolchain import find_node


@dataclass(frozen=True)
class TranslatedTest:
    name: str
    framework: str  # "assert" | "jest" | "tap"
    python_source: str


_JS_NODE_SHIM = r"""
const assert = require('assert');
const _results = [];
const _pending = [];
function _record(name, fn) {
  _pending.push([name, fn]);
}
global.describe = (title, fn) => { fn(); };
global.test = (name, fn) => _record(name, fn);
global.it = (name, fn) => _record(name, fn);
global.expect = (actual) => ({
  toBe: (exp) => assert.strictEqual(actual, exp),
  toEqual: (exp) => assert.deepStrictEqual(actual, exp),
  toStrictEqual: (exp) => assert.deepStrictEqual(actual, exp),
  toBeTruthy: () => assert.ok(actual),
  toBeFalsy: () => assert.ok(!actual),
  toBeNull: () => assert.strictEqual(actual, null),
  toBeUndefined: () => assert.strictEqual(actual, undefined),
  toContain: (item) => assert.ok(actual && (actual.includes ? actual.includes(item) : false)),
  toHaveLength: (n) => assert.strictEqual(actual.length, n),
  toThrow: () => { assert.throws(actual); },
});
const _tap = {
  test: (name, fn) => _record(name, () => fn({
    equal: (a, b) => assert.strictEqual(a, b),
    strictEqual: (a, b) => assert.strictEqual(a, b),
    same: (a, b) => assert.deepStrictEqual(a, b),
    strictSame: (a, b) => assert.deepStrictEqual(a, b),
    ok: (a) => assert.ok(a),
    throws: (f) => assert.throws(f),
    end: () => {},
  })),
  equal: (a, b) => assert.strictEqual(a, b),
  same: (a, b) => assert.deepStrictEqual(a, b),
  ok: (a) => assert.ok(a),
  throws: (f) => assert.throws(f),
};
module.exports.__umig_run = async () => {
  for (const [name, fn] of _pending) {
    try { await fn(); _results.push({ name, passed: true }); }
    catch (e) { _results.push({ name, passed: false, error: String(e) }); }
  }
  return _results;
};
module.exports.__umig_tap = _tap;
"""

_ASSERT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"assert\.strictEqual\(([^,]+),\s*([^,\)]+)\)\s*;?"), "assert ({0}) == ({1})"),
    (re.compile(r"assert\.deepStrictEqual\(([^,]+),\s*([^,\)]+)\)\s*;?"), "assert ({0}) == ({1})"),
    (re.compile(r"assert\.equal\(([^,]+),\s*([^,\)]+)\)\s*;?"), "assert ({0}) == ({1})"),
    (re.compile(r"assert\.notEqual\(([^,]+),\s*([^,\)]+)\)\s*;?"), "assert ({0}) != ({1})"),
    (re.compile(r"assert\.ok\(([^,\)]+)\)\s*;?"), "assert bool({0})"),
    (re.compile(r"expect\(([^)]+)\)\.toBe\(([^)]+)\)\s*;?"), "assert ({0}) == ({1})"),
    (re.compile(r"expect\(([^)]+)\)\.toEqual\(([^)]+)\)\s*;?"), "assert ({0}) == ({1})"),
    (re.compile(r"expect\(([^)]+)\)\.toStrictEqual\(([^)]+)\)\s*;?"), "assert ({0}) == ({1})"),
    (re.compile(r"expect\(([^)]+)\)\.toBeTruthy\(\)\s*;?"), "assert bool({0})"),
    (re.compile(r"expect\(([^)]+)\)\.toBeFalsy\(\)\s*;?"), "assert not bool({0})"),
    (re.compile(r"expect\(([^)]+)\)\.toBeNull\(\)\s*;?"), "assert ({0}) is None"),
    (re.compile(r"expect\(([^)]+)\)\.toContain\(([^)]+)\)\s*;?"), "assert ({1}) in ({0})"),
    (re.compile(r"expect\(([^)]+)\)\.toHaveLength\(([^)]+)\)\s*;?"), "assert len({0}) == ({1})"),
    (re.compile(r"\bt\.equal\(([^,]+),\s*([^,\)]+)\)\s*;?"), "assert ({0}) == ({1})"),
    (re.compile(r"\bt\.same\(([^,]+),\s*([^,\)]+)\)\s*;?"), "assert ({0}) == ({1})"),
    (re.compile(r"\bt\.strictSame\(([^,]+),\s*([^,\)]+)\)\s*;?"), "assert ({0}) == ({1})"),
    (re.compile(r"\bt\.ok\(([^,\)]+)\)\s*;?"), "assert bool({0})"),
)


UNTRANSLATED = "not translated: "


def _js_expr_to_py(expr: str) -> str:
    s = expr.strip()
    s = re.sub(r"\btrue\b", "True", s)
    s = re.sub(r"\bfalse\b", "False", s)
    s = re.sub(r"\bnull\b", "None", s)
    s = re.sub(r"\bundefined\b", "None", s)
    s = s.replace("===", "==").replace("!==", "!=")
    return s


def _detect_framework(src: str) -> str:
    if re.search(r"\b(?:expect|describe|it)\s*\(", src) and "t.test(" not in src:
        return "jest"
    if re.search(r"\bt\.(?:test|equal|same|strictSame|ok)\s*\(", src) or "require('tap')" in src or 'require("tap")' in src:
        return "tap"
    return "assert"


def _slug(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_]+", "_", name).strip("_").lower()
    if not s or s[0].isdigit():
        s = "case_" + s
    return s


def _extract_balanced_call(line: str, prefix: str) -> tuple[list[str], int] | None:
    """Find ``prefix(...)`` in ``line`` and return ``(top_level_args, end_index)``."""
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
        elif ch in ("'", '"', "`"):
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


def _rewrite_assertion_line(line: str) -> str | None:
    """Convert a single JS/TS assert, Jest/Vitest expect, or tap assertion to Python."""
    for prefix in ("assert.strictEqual(", "assert.deepStrictEqual(", "assert.equal(", "t.equal(", "t.same(", "t.strictSame("):
        parsed = _extract_balanced_call(line, prefix)
        if parsed and len(parsed[0]) >= 2:
            a, b = _js_expr_to_py(parsed[0][0]), _js_expr_to_py(parsed[0][1])
            return f"assert ({a}) == ({b})"
    for prefix in ("assert.notEqual(", "assert.notStrictEqual(", "t.not(", "t.notEqual("):
        parsed = _extract_balanced_call(line, prefix)
        if parsed and len(parsed[0]) >= 2:
            a, b = _js_expr_to_py(parsed[0][0]), _js_expr_to_py(parsed[0][1])
            return f"assert ({a}) != ({b})"
    for prefix in ("assert.ok(", "t.ok("):
        parsed = _extract_balanced_call(line, prefix)
        if parsed and len(parsed[0]) >= 1:
            return f"assert bool({_js_expr_to_py(parsed[0][0])})"
    exp = _extract_balanced_call(line, "expect(")
    if exp and len(exp[0]) >= 1:
        actual = _js_expr_to_py(exp[0][0])
        rest = line[exp[1]:].strip()
        if rest.startswith("."):
            matcher_m = re.match(r"\.(\w+)\(", rest)
            if matcher_m:
                mname = matcher_m.group(1)
                mparsed = _extract_balanced_call(rest, f".{mname}(")
                margs = [_js_expr_to_py(a) for a in (mparsed[0] if mparsed else []) if a]
                if mname in ("toBe", "toEqual", "toStrictEqual") and margs:
                    return f"assert ({actual}) == ({margs[0]})"
                if mname == "toBeTruthy":
                    return f"assert bool({actual})"
                if mname == "toBeFalsy":
                    return f"assert not bool({actual})"
                if mname == "toBeNull":
                    return f"assert ({actual}) is None"
                if mname == "toBeUndefined":
                    return f"assert ({actual}) is None"
                if mname == "toContain" and margs:
                    return f"assert ({margs[0]}) in ({actual})"
                if mname == "toHaveLength" and margs:
                    return f"assert len({actual}) == ({margs[0]})"
    for pat, tmpl in _ASSERT_PATTERNS:
        m = pat.search(line)
        if m:
            args = [_js_expr_to_py(g) for g in m.groups()]
            return tmpl.format(*args)
    return None


_NOTHING_TO_RUN = re.compile(
    r"""(?:['"]use strict['"]|import\b.*|(?:const|let|var)\s+[^=]+=\s*require\([^()]*\)|t\.end\(\)|[{}()\];,\s]*)\s*;?"""
)
_TEST_WORDS = re.compile(r"\b(?:test|it|expect|assert(?:\.\w+)*|t\.\w+)\s*(?:\.\w+\s*)*\(")


def _without_comments(src: str) -> str:
    return re.sub(r"/\*.*?\*/|^\s*//[^\n]*", "", src, flags=re.S | re.M)


def _outside_tests(src: str, blocks: list[re.Match[str]]) -> list[str]:
    """Lines with tests or assertions that no translated block holds."""
    kept, end = [], 0
    for m in blocks:
        kept.append(src[end:m.start()])
        end = m.end()
    kept.append(src[end:])
    return [line.strip() for line in "".join(kept).splitlines() if _TEST_WORDS.search(line)]


def translate_js_test_to_pytest(src: str, module_import: str = "migrated") -> tuple[str, list[str]]:
    """Translate a JS/TS test file into a deterministic ``pytest`` module.

    What cannot be translated fails in the module, so that it never counts as a passed test.
    """
    src = _without_comments(src)
    test_names: list[str] = []
    py_lines = [
        "from __future__ import annotations",
        "import pytest",
        f"import {module_import} as _mod",
        "",
    ]

    # Collect test/it/t.test blocks.
    block_re = re.compile(r"""(?:test|it|t\.test)\(\s*['"]([^'"]+)['"]\s*,\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_]\w*)\s*=>\s*\{(.*?)\}\s*\)\s*;?""", re.S)
    blocks = list(block_re.finditer(src))
    if not blocks:
        # Treat top-level assertions as one test case.
        blocks_data = [("top_level", src)]
    else:
        blocks_data = [(m.group(1), m.group(2)) for m in blocks]

    for idx, (raw_name, body) in enumerate(blocks_data):
        fn_name = f"test_{idx}_{_slug(raw_name)}"
        test_names.append(raw_name)
        py_lines.append(f"def {fn_name}() -> None:")
        emitted = 0
        for raw_line in body.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("//") or line in ("t.end();", "t.end()"):
                continue
            matched_line = False
            if re.search(r"(?:assert\.throws|t\.throws|expect\([^)]+\)\.toThrow)", line):
                call_m = re.search(r"\(\s*\(\s*\)\s*=>\s*([^)]+\))\s*\)", line)
                if call_m:
                    expr = _js_expr_to_py(call_m.group(1))
                    py_lines.append("    with pytest.raises(Exception):")
                    py_lines.append(f"        _mod.{expr}" if not expr.startswith("_mod.") else f"        {expr}")
                    emitted += 1
                    matched_line = True
            if matched_line:
                continue
            rewritten = _rewrite_assertion_line(line)
            if rewritten is not None:
                py_lines.append(f"    {rewritten}")
                emitted += 1
                matched_line = True
            if not matched_line and line.startswith(("const ", "let ", "var ")) and not _NOTHING_TO_RUN.fullmatch(line):
                assign_m = re.match(r"(?:const|let|var)\s+([A-Za-z_]\w*)\s*=\s*(.+?)\s*;?$", line)
                if assign_m:
                    py_lines.append(f"    {assign_m.group(1)} = {_js_expr_to_py(assign_m.group(2))}")
                    emitted += 1
                    matched_line = True
            if not matched_line and not _NOTHING_TO_RUN.fullmatch(line):
                py_lines.append(f"    pytest.fail({UNTRANSLATED + line!r})")
                emitted += 1
        if emitted == 0:
            py_lines.append("    pass")
        py_lines.append("")
    for idx, line in enumerate(_outside_tests(src, blocks) if blocks else ()):
        test_names.append(f"outside_{idx}")
        py_lines.extend([f"def test_{len(test_names) - 1}_outside_{idx}() -> None:", f"    pytest.fail({UNTRANSLATED + line!r})", ""])

    # Inject module attributes (and CommonJS module_exports entries) into global scope.
    prelude = [
        "from __future__ import annotations",
        "import pytest",
        f"from {module_import} import *  # noqa: F403",
        "if 'module_exports' in globals() and hasattr(module_exports, 'items'):",
        "    globals().update({str(_k): _v for _k, _v in module_exports.items() if isinstance(_k, str)})",
        "elif 'module_exports' in globals() and hasattr(module_exports, '__dict__'):",
        "    globals().update({str(_k): _v for _k, _v in vars(module_exports).items() if not _k.startswith('_')})",
        "",
    ]
    return "\n".join(prelude + py_lines[4:]), test_names


def _run_node_suite(test_file: Path, source_dir: Path) -> dict[str, bool]:
    node = find_node()
    if node is None:
        raise RouteError("the test gate needs Node.js to run the original tests")
    with TemporaryDirectory(prefix="umig-ts-node-test-") as tmp:
        runner = Path(tmp) / "runner.cjs"
        raw = test_file.read_text(encoding="utf-8")
        # Rewrite relative requires pointing into source_dir.
        def _fix_req(m: re.Match[str]) -> str:
            rel = m.group(1)
            if rel in ("tap", "assert"):
                return m.group(0)
            cand = (test_file.parent / rel).resolve()
            if cand.exists() or cand.with_suffix(".js").exists():
                return f"require({json.dumps(str(cand))})"
            alt = (source_dir / rel.lstrip("./")).resolve()
            if alt.exists() or alt.with_suffix(".js").exists():
                return f"require({json.dumps(str(alt))})"
            return m.group(0)

        patched = re.sub(r"""require\(\s*['"]([^'"]+)['"]\s*\)""", _fix_req, raw)
        patched = patched.replace("require('tap')", "global.__umig_tap").replace('require("tap")', "global.__umig_tap")
        runner.write_text(
            _JS_NODE_SHIM
            + "\nglobal.__umig_tap = module.exports.__umig_tap;\n"
            + f"const _top = async () => {{\n{patched}\n}};\n"
            + "(async () => {\n"
            + "  let topErr = null;\n"
            + "  try { await _top(); } catch (e) { topErr = String(e); }\n"
            + "  const res = await module.exports.__umig_run();\n"
            + "  if (res.length === 0) res.push({ name: 'top_level', passed: topErr === null, error: topErr });\n"
            + "  console.log('UMIG_JSON:' + JSON.stringify(res));\n"
            + "})();\n",
            encoding="utf-8",
        )
        proc = subprocess.run([node, str(runner)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, check=False)
        for line in proc.stdout.splitlines():
            if line.startswith("UMIG_JSON:"):
                data = json.loads(line[len("UMIG_JSON:"):])
                return {row["name"]: bool(row["passed"]) for row in data}
        raise RouteError(f"Node.js did not run the tests of {test_file.name}", [(proc.stderr or proc.stdout)[-2000:]])


def run_ts_python_tests_gate(
    source_files: list[Path],
    test_files: list[Path],
    out_dir: Path,
    *,
    module_name: str = "migrated",
) -> dict[str, object]:
    """Translate JS/TS test files to pytest and compare outcomes against Node.js."""
    tests_out = out_dir / "migrated_tests"
    tests_out.mkdir(parents=True, exist_ok=True)
    source_dir = source_files[0].parent.resolve() if source_files else out_dir.resolve()

    all_cases: list[str] = []
    node_results: dict[str, bool] = {}
    py_results: dict[str, bool] = {}
    untranslated: list[str] = []
    generated_files: list[str] = []
    not_run: list[str] = []

    for tf in sorted(test_files):
        raw = tf.read_text(encoding="utf-8-sig")
        py_src, names = translate_js_test_to_pytest(raw, module_import=module_name)
        out_py = tests_out / f"test_{_slug(tf.stem)}.py"
        out_py.write_text(py_src, encoding="utf-8")
        generated_files.append(str(out_py.relative_to(out_dir).as_posix()))

        untranslated.extend(
            f"{tf.name}: {ast.literal_eval(m)[len(UNTRANSLATED):]}" for m in re.findall(r"^    pytest\.fail\((.+)\)$", py_src, re.M))
        nr = _run_node_suite(tf, source_dir)
        for n in names:
            if n in nr:
                node_results[f"{tf.name}::{n}"] = nr[n]
            all_cases.append(f"{tf.name}::{n}")

        # Run pytest on this translated test file.
        py_env = utf8_env()
        py_env["PYTHONPATH"] = str(out_dir.resolve())
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--tb=no", f"--rootdir={tests_out}", "-p", "no:cacheprovider", str(out_py)],   # else it looks through the folders above
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=py_env,
            timeout=60,
            check=False,
        )
        # Map pytest pass/fail per test name (all pass if rc == 0).
        if proc.returncode == 0:
            for n in names:
                py_results[f"{tf.name}::{n}"] = True
        elif proc.returncode == 1:   # another code: pytest could not run the module, so there are no results
            # Parse FAILED lines cleanly.
            failed_slugs = set(re.findall(r"FAILED\s+\S+::(test_\d+_[A-Za-z0-9_]+)", proc.stdout + proc.stderr))
            for idx, n in enumerate(names):
                slug = f"test_{idx}_{_slug(n)}"
                py_results[f"{tf.name}::{n}"] = slug not in failed_slugs if failed_slugs else False
        else:
            not_run.append(f"pytest ended with {proc.returncode} for {out_py.name}: {(proc.stdout + proc.stderr).strip()[-1500:]}")

    different = {
        k: {"node": node_results.get(k), "python": py_results.get(k)}
        for k in all_cases
        if k not in node_results or node_results[k] != py_results.get(k)
    }
    return {
        "tests": len(all_cases),
        "same": len(all_cases) - len(different),
        "passed_on_node": sum(1 for v in node_results.values() if v),
        "passed_on_python": sum(1 for v in py_results.values() if v),
        "generated_tests": generated_files,
        "different": different,
        "untranslated": untranslated,
        **({"not_run": not_run} if not_run else {}),
    }
