"""Tests for the offline `rustc + syn` frontend (`umig-rust-ast-tool`) in `umig rust-c` / `umig rust-cpp`."""
from __future__ import annotations

from pathlib import Path
import shutil

import pytest

from compiler_pipeline.rust_c import migrate
from compiler_pipeline.rust_c.parser import RustParseError
from compiler_pipeline.rust_c.syn_frontend import ensure_tool_binary, parse_rust_with_syn

HAS_TOOL = ensure_tool_binary() is not None
HAS_RUST_AND_CC = bool(shutil.which("rustc") and (shutil.which("gcc") or shutil.which("clang")))


@pytest.mark.skipif(not HAS_TOOL, reason="umig-rust-ast-tool binary not built")
def test_syn_frontend_expands_derive_and_strips_cfg_test() -> None:
    src = """
#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
struct Point {
    x: i32,
    y: i32,
}

#[cfg(test)]
fn only_for_tests() -> i32 {
    99
}

fn main() {
    let p = Point { x: 3, y: 4 };
    println!("{} {}", p.x, p.y);
}
"""
    crate, meta = parse_rust_with_syn(src, filename="sample.rs")
    assert meta["frontend"] == "rustc-syn"
    assert "Point" in meta["derives"]
    assert "Default" in meta["derives"]["Point"]
    assert "fn:only_for_tests" not in meta["items"]
    assert crate is not None


@pytest.mark.skipif(not HAS_TOOL, reason="umig-rust-ast-tool binary not built")
@pytest.mark.parametrize(
    "bad_src,expected",
    [
        ("fn f() { unsafe { let x = 1; let _ = x; } }", "unsafe"),
        ("async fn f() -> i32 { 1 }", "async"),
        ("fn f(x: &dyn Iterator<Item = i32>) { let _ = x; }", "dyn Trait"),
        ("macro_rules! foo { () => {} }", "macro_rules!"),
    ],
)
def test_syn_frontend_fails_closed_on_forbidden_constructs(bad_src: str, expected: str) -> None:
    with pytest.raises(RustParseError, match=expected):
        parse_rust_with_syn(bad_src, filename="bad.rs")


@pytest.mark.skipif(not (HAS_TOOL and HAS_RUST_AND_CC), reason="needs rust-ast-tool, rustc, and gcc")
def test_rust_c_with_syn_frontend_compares_against_rustc(tmp_path: Path) -> None:
    rs = tmp_path / "prog.rs"
    rs.write_text(
        """
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Pair {
    a: i32,
    b: i32,
}

fn main() {
    let p = Pair { a: 7, b: 11 };
    let v = vec![1, 2, 3, 4];
    let ok = matches!(p.a, 5..=9);
    println!("{} {} {} {}", p.a + p.b, v.len(), v[2], ok);
}
""",
        encoding="utf-8",
    )
    out = tmp_path / "out_c"
    report = migrate([rs], out, target="c", frontend="rustc-syn", build=True, compare=True, trusted=True)
    assert report["status"] == "tested-only"
    assert "syn" in str(report["frontend"])
    assert report["comparison"]["matched"] is True
