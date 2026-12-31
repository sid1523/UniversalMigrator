"""Programs that once produced a different result without an error, each run against the real source language."""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from compiler_pipeline import py_target
from compiler_pipeline.routes import node_toolchain
from compiler_pipeline.routes.contract import RouteError
from compiler_pipeline.routes.javac_toolchain import find_jdk17

RUST = r"""
use std::collections::HashMap;

#[derive(Clone)]
struct Bag { items: Vec<i64>, name: String }

fn half(x: i64) -> Option<i64> { if x % 2 == 0 { Some(x / 2) } else { None } }
fn quarter(x: i64) -> Option<i64> { Some(half(half(x)?)? + 1) }
fn parse_sum(a: &str, b: &str) -> Result<i64, String> { Ok(num(a)? + num(b)?) }
fn num(s: &str) -> Result<i64, String> { if s == "7" { Ok(7) } else { Err(String::from("bad")) } }
fn count_to(n: u64) -> u64 { let mut c: u64 = 0; for _i in (n - 2)..=n { c += 1; } c }

fn main() {
    let mut x: i64 = 10;
    { let r = &mut x; *r += 5; }
    println!("{}", x);
    let mut bag = Bag { items: vec![1, 2, 3], name: String::from("a") };
    { let items = &mut bag.items; items.push(4); }
    let mut other = bag.clone();
    for i in 0..20 { other.items.push(i); }
    other.name.push('z');
    println!("{} {} {} {}", bag.items.len(), other.items.len(), bag.name, other.name);
    let r = 1;
    println!("{}", r);
    println!("{}", count_to(u64::MAX));
    let mut n: i64 = 0;
    for i in 250u8..=255u8 { n += i as i64; }
    println!("{}", n);
    match quarter(12) { Some(v) => println!("{}", v), None => println!("none") }
    match quarter(6) { Some(v) => println!("{}", v), None => println!("none") }
    match parse_sum("7", "7") { Ok(v) => println!("{}", v), Err(m) => println!("{}", m) }
    match parse_sum("7", "x") { Ok(v) => println!("{}", v), Err(m) => println!("{}", m) }
    println!("{}", "h\u{e9}\u{1F600}".replace("", "-"));
    let third: f64 = 1.0 / 3.0;
    let small: f64 = 0.0000001;
    let large: f64 = 1e21;
    let single: f32 = 0.1;
    println!("{} {} {} {} {}", third, small, large, single, 0.1f64 + 0.2f64);
    let mut m: HashMap<String, i64> = HashMap::new();
    m.insert(String::from("k"), 5);
    println!("{}", m["k"]);
}
"""


@pytest.mark.skipif(not (shutil.which("rustc") and shutil.which("gcc") and shutil.which("g++")), reason="rustc and gcc required")
@pytest.mark.parametrize("target", ["c", "cpp"])
def test_rust_references_ranges_clones_and_floats(tmp_path, target):
    from compiler_pipeline.rust_c import migrate

    src = tmp_path / "main.rs"
    src.write_text(RUST, encoding="utf-8")
    report = migrate([src], tmp_path / "out", target=target, build=True, compare=True, trusted=True)
    assert report["status"] == "tested-only", report
    assert not report.get("traps"), report["traps"]


def test_rust_intervals_do_not_assume_a_32_bit_usize():
    from compiler_pipeline.rust_c import interval_opt

    assert interval_opt.rust_type_bounds("usize") == (0, 2**64 - 1)
    assert not interval_opt._fits("usize", 0, 2**32)


JS = """
function add(item, list = []) { list.push(item); return list.length; }
console.log(add(1), add(2), add(3, undefined));
class Path2 { constructor() { this.n = 0; } startsWith(x) { return 'mine:' + x; } trim() { return 'cut'; } }
const p = new Path2();
console.log(p.startsWith('a'), p.trim());
console.log('abcdef'.endsWith('cd', 4), 'abcdef'.endsWith('ef'));
console.log('5'.padStart(5, 'ab'), '5'.padEnd(4, 'xyz') + '|', '5'.padStart(3) + '|');
const m = new Map([[1, 'one'], [true, 'yes'], [NaN, 'nan'], ['1', 'text']]);
const key = { a: 1 };
m.set(key, 'object');
console.log(m.size, m.get(1), m.get(true), m.get(NaN), m.get('1'), m.get(key), m.get({ a: 1 }));
m.set('gone', undefined);
console.log(m.delete('gone'), m.delete('gone'), new Set([1, true, NaN, NaN, 0, -0]).size);
const arr = [10, 20, 30];
arr[-1] = 99;
console.log(arr[1.5], arr[2], arr.length, arr[-1], arr['1']);
"""
LOOP = """
function each(rows) {
  const out = [];
  for (let i = 0; i < rows.length; i++) {
    let last = null;
    rows[i].forEach((v) => { if (last === null || v > last) last = v; });
    out.push(last);
  }
  return out;
}
console.log(each([[1, 3, 2], [9, 4]]).join(','));
"""


@pytest.mark.skipif(not (node_toolchain.find_node() and node_toolchain.find_typescript()), reason="node and typescript required")
@pytest.mark.parametrize("source", [JS, LOOP], ids=["values", "untyped-callback-in-loop"])
def test_javascript_values(tmp_path, source):
    from compiler_pipeline.ts_python import migrate

    src = tmp_path / "app.js"
    src.write_text(source, encoding="utf-8")
    report = migrate([src], tmp_path / "out", compare=True, trusted=True)
    assert report["status"] == "tested-only", report


def test_java_hashes_and_utf16_positions():
    from compiler_pipeline.java_python.runtime import java_rt as rt

    assert [rt._jhash(v) for v in (-1, 7, 2**40)] == [-1, 7, 256]
    assert rt._jhash("\U0001F600") == 31 * 0xD83D + 0xDE00
    text = "\U0001F600a\U0001F600a"
    assert (rt._jstr_index_of(text, "a"), rt._jstr_index_of(text, "a", 3), rt._jstr_last_index_of(text, "a")) == (2, 5, 5)
    assert (rt._jstr_index_of(text, 0x1F600, 1), rt._jstr_last_index_of(text, "\U0001F600", 2)) == (3, 0)
    assert (rt._jstr_index_of("abc", "", 9), rt._jstr_index_of("abc", "c", -4), rt._jstr_last_index_of("abab", "ab", 1)) == (3, 2, 0)
    assert rt._f32(1e40) == float("inf") and rt._f32(-1e40) == float("-inf")


@pytest.mark.skipif(not shutil.which("javac"), reason="JDK required")
def test_csharp_number_formats(tmp_path):
    runtime = Path(__file__).resolve().parents[1] / "compiler_pipeline/csharp_java/runtime/CsRuntime.java"
    text = runtime.read_text(encoding="utf-8")
    package = next((ln.split()[1].rstrip(";") for ln in text.splitlines() if ln.startswith("package ")), "")
    folder = tmp_path / package.replace(".", "/")
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy(runtime, folder / "CsRuntime.java")
    (folder / "Check.java").write_text(
        (f"package {package};\n" if package else "") + """class Check { public static void main(String[] a) {
  System.out.println(CsRuntime.format("{0:D} {1:X} {2:X} {3:F2} {4:E3}", Long.MIN_VALUE, -1L, -1, Double.NaN, 1234.5));
  System.out.println(CsRuntime.CsMath.sign(-0.0) + " " + CsRuntime.CsMath.sign(-2.5));
  try { CsRuntime.CsMath.sign(Double.NaN); System.out.println("no error"); } catch (ArithmeticException e) { System.out.println("error"); }
} }""", encoding="utf-8")
    jdk = find_jdk17()[0] / "bin"
    subprocess.run([str(jdk / "javac"), "-encoding", "UTF-8", "-d", str(tmp_path / "bin"), str(folder / "CsRuntime.java"), str(folder / "Check.java")], check=True)
    run = subprocess.run([str(jdk / "java"), "-cp", str(tmp_path / "bin"), f"{package}.Check".lstrip(".")], capture_output=True, text=True, check=True)
    # The values .NET 8 prints for the same calls; .NET Framework rounds the tie in 1234.5 up.
    assert run.stdout.split("\n")[:3] == ["-9223372036854775808 FFFFFFFFFFFFFFFF FFFFFFFF NaN 1.234E+003", "0 -1", "error"]


def test_masked_python_expressions_keep_their_mask():
    from compiler_pipeline.routes.egraph_polish import polish_expressions

    source = (
        "def f(a, b):\n"
        "    p = (~(a & 0xFFFFFFFF)) & 0xFFFFFFFF\n"
        "    q = ((a & 0xFFFFFFFF) | ((b & 0xFFFFFFFF) + 1 + 0)) & 0xFFFFFFFF\n"
        "    r = ((a & 0xFFFFFFFF) ^ ((b & 0xFFFFFFFF) - 1 + 0)) & 0xFFFFFFFF\n"
        "    return p, q, r\n"
    )
    result = polish_expressions(source, "python")
    polished = result[0] if isinstance(result, tuple) else result
    before, after = {}, {}
    exec(source, before)
    exec(polished, after)
    for a in (0, 1, 2**31, 2**32 - 1):
        for b in (0, 5, 2**32 - 1):
            assert after["f"](a, b) == before["f"](a, b), polished


def test_pass_removal_keeps_code_on_the_same_line():
    from compiler_pipeline.routes.polish import _polish_python_source

    out, _ = _polish_python_source("def f(x):\n    x = x + 1; pass\n    pass\n    return x\n")
    scope: dict = {}
    exec(out, scope)
    assert scope["f"](1) == 2 and out.count("pass") == 1


@pytest.mark.parametrize("old", ["a\nb\n", "a\nb", "", "x"])
@pytest.mark.parametrize("new", ["a\nc\n", "a\nc", "a\nb", "a\nb\n", "a\n", "x\n"])
def test_patches_replay_exactly_at_the_end_of_a_file(old, new):
    from compiler_pipeline.routes.polish import apply_unified_patch, build_canonical_patch

    patch = build_canonical_patch({"m.py": old}, {"m.py": new})
    result, _ = apply_unified_patch({"m.py": old.encode()}, patch)
    assert result["m.py"] == new.encode()


def test_certificates_cover_every_rust_module(tmp_path):
    from compiler_pipeline.flagship_cert import manifest_from_c_rust_report

    (tmp_path / "src/deep").mkdir(parents=True)
    for name in ("Cargo.toml", "report.json", "src/lib.rs", "src/extra.rs", "src/deep/more.rs"):
        (tmp_path / name).write_text("{}", encoding="utf-8")
    manifest = manifest_from_c_rust_report({"name": "x", "status": "unverified"}, tmp_path, toolchains={"rustc": "1"})
    assert {"src/lib.rs", "src/extra.rs", "src/deep/more.rs"} <= set(manifest["artifacts"])


def test_clang_array_types_keep_their_order():
    pytest.importorskip("pycparser")
    from pycparser import c_ast as c
    from pycparser.c_parser import Coord

    from compiler_pipeline.c_rust.clang_frontend import _parse_type
    from compiler_pipeline.cpp_csharp.clang_frontend import _parse_type_str

    outer, _ = _parse_type("int [2][8]", "a", Coord("x.c", 2))
    assert (outer.dim.value, outer.type.dim.value) == ("2", "8")
    pointer, _ = _parse_type("int (*)[8]", "a", Coord("x.c", 2))
    assert isinstance(pointer, c.PtrDecl) and pointer.type.dim.value == "8"
    grid = _parse_type_str("int [2][8]", "x")
    assert (grid.args[1], grid.args[0].args[1]) == (2, 8)


def test_c_intervals_see_do_while_and_pointer_writes(tmp_path):
    pytest.importorskip("pycparser")
    from pycparser import c_ast, c_parser

    from compiler_pipeline.c_rust.analysis_bridge import _analyze_function_intervals

    def ops(body):
        tree = c_parser.CParser().parse(f"int f(int n) {{ {body} }}")
        found = _analyze_function_intervals(next(x for x in tree.ext if isinstance(x, c_ast.FuncDef)), {})
        return [op["overflow_free"] for op in found["arithmetic_ops"]]

    assert ops("int r = 0; do { r = n + 1; } while (n < 10); return r;") == [False]
    assert ops("int x = 1; int *p = &x; *p = n; return x + 1;") == [False]
    assert ops("int x = 1; return x + 1;") == [True]


@pytest.mark.skipif(not shutil.which("rustc"), reason="rustc required")
def test_ldexp_with_extreme_powers(tmp_path):
    source = (Path(__file__).resolve().parents[1] / "compiler_pipeline/c_rust/runtime/c_mem.rs").read_text(encoding="utf-8")
    start = source.index("    pub fn ldexp(")
    body = source[start:source.index("\n    }\n", start) + 7]
    cases = [(0.0, 2000), (1e300, -1500), (5e-324, 1), (1.5, -1074), (1.0, 1024), (3.0, -1076), (1.0, 2**31 - 1), (1.0, -(2**31))]
    prints = "".join(f'println!("{{:016x}}", ldexp({v!r}f64, {p}).to_bits());' for v, p in cases)
    (tmp_path / "t.rs").write_text(f"{body}\nfn main() {{ {prints} }}", encoding="utf-8")
    exe = tmp_path / ("t.exe" if sys.platform == "win32" else "t")
    subprocess.run(["rustc", "-A", "warnings", "-o", str(exe), str(tmp_path / "t.rs")], check=True)
    import math
    import struct

    def expect(v, p):
        try:
            return math.ldexp(v, p)
        except OverflowError:
            return math.inf

    out = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout.split()
    assert out == [struct.pack(">d", expect(v, p)).hex() for v, p in cases]


def test_a_variable_set_on_one_path_is_rejected_only_when_read():
    from universal_migrator.uir.pipeline import migrate_source

    out = migrate_source("def f(a: int, b: int) -> int:\n    q, r = divmod(a, b)\n    return q + r\nprint(f(17, 5))\n", "python", "rust")
    assert out


@pytest.mark.parametrize("source", [
    "def f(a: int) -> int:\n    return a + 1\nprint(f(5.5))\n",
    "def f(a: int) -> int:\n    return 1.5\nprint(f(5))\n",
    "x: int = 5.5\nprint(x)\n",
    "t = divmod(5.5, 2.0)\nprint(t[1])\n",
])
def test_python_float_under_an_int_annotation_is_refused(source, tmp_path):
    (tmp_path / "p.py").write_text(source, encoding="utf-8")
    with pytest.raises(RouteError, match="a float"):
        py_target.migrate([tmp_path / "p.py"], tmp_path / "out", target="c", build=False)


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js required")
@pytest.mark.parametrize(("source", "expected"), [
    ("def f(a: int) -> int:\n    return a + 1\nprint(f(5.5))\n", "6.5\n"),
    ("def f(a: int) -> int:\n    return 1.5\nprint(f(5))\n", "1.5\n"),
    ("x: int = 5.5\nprint(x)\n", "5.5\n"),
    ("t = divmod(5.5, 2.0)\nprint(t[1])\n", "1.5\n"),
])
def test_the_direct_compiler_keeps_a_float_under_an_int_annotation(source, expected, tmp_path):
    (tmp_path / "p.py").write_text(source, encoding="utf-8")
    py_target.migrate([tmp_path / "p.py"], tmp_path / "out", target="javascript", build=False)
    run = subprocess.run(["node", str(tmp_path / "out/migrated.mjs")], capture_output=True, text=True, check=True)
    assert run.stdout == expected


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js required")
def test_python_divmod_of_floats_keeps_the_fraction(tmp_path):
    (tmp_path / "p.py").write_text("a, b = divmod(5.5, 2.0)\nq, r = divmod(-7, 2)\nprint(a, b, q, r)\n", encoding="utf-8")
    py_target.migrate([tmp_path / "p.py"], tmp_path / "out", target="javascript", build=False)
    run = subprocess.run(["node", str(tmp_path / "out/migrated.mjs")], capture_output=True, text=True, check=True)
    assert run.stdout == "2.0 1.5 -4 1\n"


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js required")
def test_python_int_under_a_float_annotation_is_a_float(tmp_path):
    (tmp_path / "p.py").write_text("def f(a: float) -> float:\n    return a / 2\nx: float = 5\nprint(f(5), x / 2)\n", encoding="utf-8")
    py_target.migrate([tmp_path / "p.py"], tmp_path / "out", target="javascript", build=False)
    run = subprocess.run(["node", str(tmp_path / "out/migrated.mjs")], capture_output=True, text=True, check=True)
    assert run.stdout == "2.5 2.5\n"
