"""Tests for Phase 2 Tickets 2.1 (`ci/readability_score.py`) and 2.6 (`ts-python` & `c-rust` cleanup)."""
from __future__ import annotations

from pathlib import Path
import shutil
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ci.readability_score import _split_c_rust_runtime, score_output_dir, score_snippet  # noqa: E402
from compiler_pipeline.ts_python.cleanup import (  # noqa: E402
    prune_unused_imports,
    strip_redundant_parens_and_wrappers,
    tree_shake_js_rt,
)
from compiler_pipeline.c_rust.project import _simplify_rust_code, _tree_shake_c_rt  # noqa: E402

JS_RT_SRC = (REPO_ROOT / "compiler_pipeline" / "ts_python" / "runtime" / "js_rt.py").read_text(encoding="utf-8")
C_RT_SRC = (REPO_ROOT / "compiler_pipeline" / "c_rust" / "runtime" / "c_rt.rs").read_text(encoding="utf-8")


def _has_node_ts() -> bool:
    if not shutil.which("node"):
        return False
    try:
        from compiler_pipeline.routes.node_toolchain import find_node_and_typescript
        find_node_and_typescript()
        return True
    except Exception:
        return False


def _has_c_rust() -> bool:
    if not (shutil.which("rustc") and (shutil.which("gcc") or shutil.which("clang"))):
        return False
    try:
        import pycparser  # noqa: F401
        return True
    except ImportError:
        return False


# ---------------------------------------------------------------------------
# Ticket 2.1: readability_score.py metrics
# ---------------------------------------------------------------------------

def test_readability_score_python_metrics():
    code = (
        "import math\n"
        "import os\n"
        "from js_rt import js_str, js_num\n"
        "# _i32(fake) in comment\n"
        "def f(x):\n"
        "    if ((x > 0)):\n"
        "        return ((int(_i32(x))))\n"
        "    return int(js_num(math.floor(x)))\n"
        's = "js_str(not_a_call) ((not_parens))"\n'
    )
    m = score_snippet(code, "python", runtime_code="def js_num(x):\n    return x\n")
    assert m["helper_calls"] == 2  # _i32( and js_num( (comment, string, unused import ignored)
    assert m["casts"] == 2  # two int( calls
    assert m["redundant_parens"] == 2  # ((x > 0)) and ((int(...)))
    assert m["unused_imports"] == 2  # os, js_str
    assert m["user_loc"] == 9
    assert m["runtime_loc"] == 2
    assert m["total_loc"] == 11


def test_readability_score_rust_and_c_rt_split():
    rust = (
        "#![forbid(unsafe_code)]\n"
        "use std::collections::HashMap;\n"
        "use std::io::Write;\n"
        "fn f(x: i32) -> usize {\n"
        "    let y = ((x as u32) as usize);\n"
        "    c_rt::print(b\"ok\");\n"
        "    y\n"
        "}\n"
        "pub mod c_rt {\n"
        "    pub fn print(_b: &[u8]) {}\n"
        "}\n"
    )
    user, rt = _split_c_rust_runtime(rust)
    m = score_snippet(user, "rust", runtime_code=rt)
    assert m["helper_calls"] == 1
    assert m["casts"] == 2
    assert m["redundant_parens"] == 0
    assert m["unused_imports"] == 2
    assert m["runtime_loc"] == 3
    assert m["user_loc"] == 8
    assert m["total_loc"] == 11


def test_readability_score_java_and_csharp_casts():
    java = (
        "import java.util.List;\n"
        "import java.util.Map;\n"
        "class A {\n"
        "    int f(Object o) {\n"
        "        List xs = (List)o;\n"
        "        if (xs != null) return (int)1;\n"
        "        return ((0));\n"
        "    }\n"
        "}\n"
    )
    mj = score_snippet(java, "java")
    assert mj["casts"] == 2  # (List)o and (int)1
    assert mj["redundant_parens"] == 1  # ((0))
    assert mj["unused_imports"] == 1  # Map

    cs = (
        "using MyList = System.Collections.ArrayList;\n"
        "using UnusedAlias = System.Text.StringBuilder;\n"
        "class B {\n"
        "    object f(object o) {\n"
        "        return CsRuntime.Wrap((IntervalMerger.Interval)o);\n"
        "    }\n"
        "}\n"
    )
    mc = score_snippet(cs, "csharp")
    assert mc["helper_calls"] == 1
    assert mc["casts"] == 1
    assert mc["unused_imports"] == 2  # MyList and UnusedAlias


# ---------------------------------------------------------------------------
# Ticket 2.6: ts-python cleanup & tree-shaking
# ---------------------------------------------------------------------------

def test_ts_python_cleanup_helpers():
    raw = (
        "import asyncio\n"
        "import math\n"
        "from js_rt import UNDEFINED, js_str, js_truthy, JSDate, JSURL\n"
        "\n"
        "def greet(x=UNDEFINED):\n"
        '    tag = js_str("hello")\n'
        "    name = js_str(js_str(x))\n"
        "    if js_truthy((len(name) > 0)):\n"
        "        return ((tag + name))\n"
        "    return (tag)\n"
    )
    cleaned = prune_unused_imports(strip_redundant_parens_and_wrappers(raw))
    assert "import asyncio" not in cleaned
    assert "import math" not in cleaned
    assert "JSDate" not in cleaned
    assert "JSURL" not in cleaned
    assert 'js_str("hello")' not in cleaned
    assert "js_str(js_str(" not in cleaned
    assert "js_truthy((len(name) > 0))" not in cleaned
    assert "((tag + name))" not in cleaned
    compile(cleaned, "cleaned.py", "exec")


def test_ts_python_cleanup_preserves_tuples_and_precedence():
    src = (
        "def f(a, b):\n"
        "    t = ((a, b))\n"
        "    g = sum((x * 2 for x in (a, b)))\n"
        "    return (a + b) * 2 + g + t[0]\n"
    )
    out = strip_redundant_parens_and_wrappers(src)
    compile(out, "tup.py", "exec")
    ns: dict[str, object] = {}
    exec(out, ns)
    assert ns["f"](3, 4) == (3 + 4) * 2 + 14 + 3


def test_tree_shake_js_rt_transitive_closure():
    user = "from js_rt import UNDEFINED, JSTypeError\nprint(UNDEFINED, JSTypeError('bad'))\n"
    shaken = tree_shake_js_rt(JS_RT_SRC, [user])
    compile(shaken, "js_rt.py", "exec")
    assert "class _UndefinedType:" in shaken
    assert "class JSError(" in shaken
    assert "class JSTypeError(" in shaken
    assert "class JSURL:" not in shaken
    assert "class JSDate:" not in shaken
    assert "class JSNodeCrypto:" not in shaken
    assert len(shaken.splitlines()) < len(JS_RT_SRC.splitlines()) * 0.25


@pytest.mark.skipif(not _has_node_ts(), reason="Node.js + TypeScript required")
def test_ts_python_live_tree_shaking_and_layer2_clean(tmp_path):
    from compiler_pipeline.ts_python import migrate

    full_rt_loc = sum(1 for ln in JS_RT_SRC.splitlines() if ln.strip())
    for name in ("roman_numerals.ts", "event_scheduler.ts"):
        src = REPO_ROOT / "benchmarks" / "regression_holdout_v1" / "typescript" / name
        out = tmp_path / name.replace(".ts", "")
        rep = migrate([src], out, compare=True, trusted=True, use_daemon=False)
        assert rep["status"] == "tested-only"
        m = score_output_dir(out, route="ts-python", target_lang="python")
        assert m["unused_imports"] == 0
        assert m["runtime_loc"] < full_rt_loc * 0.6

    # Verify Layer-2 clean=True (with egraph_polish) preserves Node vs Python equivalence.
    ts_file = tmp_path / "l2_math.ts"
    ts_file.write_text(
        "function mix(a: number): number {\n"
        "  const x = a | 0;\n"
        "  return (x + 0) ^ 0;\n"
        "}\n"
        "console.log(mix(42), mix(-7));\n",
        encoding="utf-8",
    )
    out_clean = tmp_path / "out_clean"
    rep_clean = migrate([ts_file], out_clean, compare=True, trusted=True, clean=True, use_daemon=False)
    assert rep_clean["status"] == "tested-only"
    assert score_output_dir(out_clean, route="ts-python", target_lang="python")["unused_imports"] == 0


# ---------------------------------------------------------------------------
# Ticket 2.6: c-rust cleanup & tree-shaking
# ---------------------------------------------------------------------------

def test_c_rust_simplify_code():
    src = (
        'fn f(mut v_i: u32) -> u32 {\n'
        '    let _s = "(0i32 as u32) (v_i).wrapping_add(1)";\n'
        '    let _arg = c_rt::Arg::I(42i32 as i64);\n'
        '    let _call = foo(v_i).wrapping_add(1u32);\n'
        '    let mut a: u32 = (0i32 as u32);\n'
        '    let b: u32 = ((a as u32) as u32);\n'
        '    let c: u8 = (300i32 as u8);\n'
        '    let d: i32 = -(1i32 as i32);\n'
        '    v_i = (v_i).wrapping_add((1i32 as u32));\n'
        '    a + b + (c as u32) + (d as u32) + v_i\n'
        '}\n'
    )
    out = _simplify_rust_code(src)
    assert 'c_rt::Arg::I(42i32 as i64)' in out
    assert 'foo(v_i).wrapping_add(1u32)' in out
    assert 'let mut a: u32 = 0u32;' in out
    assert 'let b: u32 = (a as u32);' in out
    assert '(300i32 as u8)' in out  # out of range for u8 -> untouched
    assert '-(1i32 as i32)' in out  # preceded by unary minus -> untouched
    assert 'v_i = v_i.wrapping_add(1u32);' in out
    assert '"(0i32 as u32) (v_i).wrapping_add(1)"' in out  # string literal untouched


def test_c_rust_tree_shake_c_rt():
    shaken = _tree_shake_c_rt(C_RT_SRC, ["c_rt::print(&c_rt::format(b\"%d\\n\", &[c_rt::Arg::I(1)]));"])
    assert "use std::io::Write;" in shaken
    assert "pub fn print(" in shaken
    assert "pub fn format(" in shaken
    assert "pub enum Arg" in shaken
    assert "fn float(" in shaken
    assert "pub fn cut(" in shaken
    assert "pub struct HeapBuf" not in shaken
    assert "pub struct Heap<" not in shaken
    assert "pub fn sort" not in shaken
    assert "pub fn integer(" not in shaken
    assert "pub fn clock(" not in shaken
    assert len(shaken.splitlines()) < len(C_RT_SRC.splitlines()) * 0.5


@pytest.mark.skipif(not _has_c_rust(), reason="rustc, gcc/clang, and pycparser required")
def test_c_rust_live_tree_shaking_preserves_behavior(tmp_path):
    from compiler_pipeline.c_rust import migrate

    full_rt_loc = sum(1 for ln in C_RT_SRC.splitlines() if ln.strip())

    # 1. printf-only program (pulls format/print/Arg/cut, drops HeapBuf/Heap/sort/integer/now/clock)
    printf_c = tmp_path / "pf.c"
    printf_c.write_text(
        "#include <stdio.h>\n"
        "int main(void) {\n"
        '    printf("v=%d s=%s f=%.2f\\n", 42, "hi", 3.5);\n'
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    out_pf = tmp_path / "out_pf"
    rep_pf = migrate([printf_c], out_pf, compare=True, trusted=True)
    assert rep_pf["status"] == "tested-only"
    main_rs = (out_pf / "src/main.rs").read_text(encoding="utf-8")
    assert "#![forbid(unsafe_code)]" in main_rs
    m_pf = score_output_dir(out_pf, route="c-rust", target_lang="rust")
    assert 0 < m_pf["runtime_loc"] < full_rt_loc * 0.5

    # 2. HeapBuf + qsort + strtol + errno program
    combo_c = tmp_path / "combo.c"
    combo_c.write_text(
        "#define _POSIX_C_SOURCE 200809L\n"
        "#include <errno.h>\n"
        "#include <stdio.h>\n"
        "#include <stdlib.h>\n"
        "#include <string.h>\n"
        "static int cmp_int(const void *a, const void *b) {\n"
        "    int x = *(const int *)a, y = *(const int *)b;\n"
        "    return (x > y) - (x < y);\n"
        "}\n"
        "int main(void) {\n"
        "    int *arr = (int *)malloc(4 * sizeof(int));\n"
        "    arr[0] = 30; arr[1] = 10; arr[2] = 40; arr[3] = 20;\n"
        "    qsort(arr, 4, sizeof(int), cmp_int);\n"
        '    char *end = NULL; errno = 0;\n'
        '    long long v = strtoll("123", &end, 10);\n'
        '    char *dup = strdup("ok");\n'
        '    printf("%d,%d,%lld,%d,%s\\n", arr[0], arr[3], v, errno, dup);\n'
        "    free(dup);\n"
        "    free(arr);\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    out_combo = tmp_path / "out_combo"
    rep_combo = migrate([combo_c], out_combo, compare=True, trusted=True)
    assert rep_combo["status"] == "tested-only"
    combo_rs = (out_combo / "src/main.rs").read_text(encoding="utf-8")
    assert "#![forbid(unsafe_code)]" in combo_rs
    assert "pub fn clock(" not in combo_rs
    assert "pub fn now(" not in combo_rs
