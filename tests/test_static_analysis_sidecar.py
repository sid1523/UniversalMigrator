"""Tests for Track 3 static analysis sidecar integration (`c_rust` + `rust_c`/`rust_cpp`)."""
from __future__ import annotations

import json
import re
import shutil

import pytest

from compiler_pipeline.c_rust import CRustError
from compiler_pipeline.c_rust import migrate as c_rust_migrate
from compiler_pipeline.c_rust.abi_layout import (
    extract_c_records,
    extract_rust_repr_c_records,
    verify_c_rust_abi_layout,
)
from compiler_pipeline.c_rust.analysis_bridge import analyze_c_sources
from compiler_pipeline.c_rust.cli import main as c_rust_cli
from compiler_pipeline.native.record_layout import Field, Record
from compiler_pipeline.rust_c import migrate as rust_c_migrate
from compiler_pipeline.rust_c.cli import main as rust_c_cli
from compiler_pipeline.rust_c.cli_cpp import main as rust_cpp_cli
from compiler_pipeline.rust_c.interval_opt import analyze_rust_intervals
from compiler_pipeline.rust_c.types import load_program
from universal_migrator.schemas import validate_against_schema

pytest.importorskip("pycparser", minversion="3.0")

HAS_C_AND_RUST = bool(shutil.which("rustc") and (shutil.which("gcc") or shutil.which("clang")))
HAS_CPP_AND_RUST = bool(shutil.which("rustc") and (shutil.which("g++") or shutil.which("clang++")))


# ---------------------------------------------------------------------------
# 1. ABI Layout Verification (`c_rust/abi_layout.py` + `record_layout.py`)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not HAS_C_AND_RUST, reason="requires rustc and gcc/clang")
def test_abi_layout_live_mixed_struct_exact_match():
    c_header = """
    #include <stdint.h>
    struct MixedPacket {
        signed char tag;
        int32_t count;
        int64_t timestamp;
        unsigned char payload[13];
        uint16_t checksum;
    };
    """
    rust_ffi = """
    #[repr(C)]
    #[derive(Clone, Copy)]
    pub struct C_MixedPacket {
        pub tag: i8,
        pub count: i32,
        pub timestamp: i64,
        pub payload: [u8; 13],
        pub checksum: u16,
    }
    """
    report = verify_c_rust_abi_layout(
        c_header=c_header,
        rust_ffi=rust_ffi,
        trusted=True,
        fail_on_mismatch=True,
    )
    assert report["status"] == "verified"
    assert report["mismatches"] == []
    assert len(report["records"]) == 1
    rec = report["records"][0]
    assert rec["name"] == "MixedPacket"
    assert rec["rust_name"] == "C_MixedPacket"
    assert rec["status"] == "LAYOUT_MATCH"
    assert rec["c"]["size"] == rec["rust"]["size"]
    assert rec["c"]["alignment"] == rec["rust"]["alignment"]
    assert rec["c"]["offsets"] == rec["rust"]["offsets"]
    assert rec["c"]["offsets"]["tag"] == 0
    assert rec["c"]["offsets"]["count"] == 4
    assert rec["c"]["offsets"]["timestamp"] == 8
    assert rec["c"]["offsets"]["payload"] == 16
    assert rec["c"]["offsets"]["checksum"] == 30


@pytest.mark.skipif(not HAS_C_AND_RUST, reason="requires rustc and gcc/clang")
def test_abi_layout_live_detects_real_struct_mismatch():
    c_header = """
    struct Wire {
        signed char tag;
        int value;
        long long ts;
    };
    """
    # Deliberately mismatched Rust field type (i16 instead of i32) changes offsets & size.
    rust_ffi = """
    #[repr(C)]
    pub struct C_Wire {
        pub tag: i8,
        pub value: i16,
        pub ts: i64,
    }
    """
    with pytest.raises(CRustError, match="ABI layout mismatch"):
        verify_c_rust_abi_layout(
            c_header=c_header,
            rust_ffi=rust_ffi,
            trusted=True,
            fail_on_mismatch=True,
        )
    report = verify_c_rust_abi_layout(
        c_header=c_header,
        rust_ffi=rust_ffi,
        trusted=True,
        fail_on_mismatch=False,
    )
    assert report["status"] == "mismatch"
    assert len(report["mismatches"]) == 1
    assert any("offset[value]" in d or "size" in d for d in report["mismatches"][0]["diffs"])


def test_abi_layout_mock_mismatch_detection_and_trust_gate():
    rec = Record(
        "Sample",
        (
            Field("a", "i8"),
            Field("b", "i32"),
            Field("c", "i64"),
            Field("arr", "u8", count=4),
        ),
    )

    def mock_c(_r, _p, *, trusted=False):
        return {"language": "c", "size": 24, "alignment": 8, "offsets": {"a": 0, "b": 4, "c": 8, "arr": 16}}

    def mock_rust_bad(_r, _p, *, trusted=False):
        return {"language": "rust", "size": 24, "alignment": 8, "offsets": {"a": 0, "b": 4, "c": 12, "arr": 20}}

    with pytest.raises(CRustError, match="ABI layout mismatch"):
        verify_c_rust_abi_layout(
            records=[rec],
            trusted=False,
            fail_on_mismatch=True,
            probe_c=mock_c,
            probe_rust=mock_rust_bad,
        )

    rep = verify_c_rust_abi_layout(
        records=[rec],
        trusted=False,
        fail_on_mismatch=False,
        probe_c=mock_c,
        probe_rust=mock_rust_bad,
    )
    assert rep["status"] == "mismatch"
    assert rep["mismatches"][0]["name"] == "Sample"
    assert any("offset[c]" in d for d in rep["mismatches"][0]["diffs"])

    # Real probing without trusted=True must fail closed.
    with pytest.raises(CRustError, match="trusted"):
        verify_c_rust_abi_layout(records=[rec], trusted=False)


def test_extract_c_and_rust_records_helpers():
    c_recs, c_skip = extract_c_records(
        """
        typedef struct Pair { int x; long long y; unsigned char buf[8]; } Pair;
        struct WithPtr { int *p; };
        """
    )
    assert [r.name for r in c_recs] == ["Pair"]
    assert [(f.name, f.type, f.count) for f in c_recs[0].fields] == [
        ("x", "i32", None),
        ("y", "i64", None),
        ("buf", "u8", 8),
    ]
    assert c_skip and c_skip[0]["name"] == "WithPtr"

    r_recs, r_skip = extract_rust_repr_c_records(
        """
        #[repr(C)]
        #[derive(Clone, Copy)]
        pub struct C_Pair { pub x: i32, pub y: i64, pub buf: [u8; 8], }
        """
    )
    assert [r.name for r in r_recs] == ["C_Pair"]
    assert r_skip == []


@pytest.mark.skipif(not HAS_C_AND_RUST, reason="requires rustc and gcc/clang")
def test_c_rust_migrate_with_verify_abi_layout_and_analysis(tmp_path):
    src = tmp_path / "packet.c"
    src.write_text(
        """
        #include <stdint.h>
        struct Packet {
            int8_t tag;
            int32_t count;
            int64_t total;
            uint8_t bytes[8];
        };
        int64_t packet_score(const struct Packet *p) {
            int64_t acc = p->total;
            for (int i = 0; i < 8; i++) {
                acc += (int64_t)p->bytes[i];
            }
            return acc + (int64_t)p->count + (int64_t)p->tag;
        }
        """,
        encoding="utf-8",
    )
    out = tmp_path / "crate"
    rep = c_rust_migrate(
        [src],
        out,
        build=True,
        c_abi=True,
        trusted=True,
        verify_abi_layout=True,
        analysis=True,
    )
    assert validate_against_schema(rep, "c-rust-v1") == []
    assert rep["abi_layout"]["status"] == "verified"
    assert rep["abi_layout"]["mismatches"] == []
    assert rep["abi_layout"]["records"][0]["name"] == "Packet"
    assert rep["static_analysis"]["memory_recommendation"] == "typed"
    saved = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert saved["abi_layout"]["status"] == "verified"
    assert saved["static_analysis"]["functions"]["packet_score"]["memory_recommendation"] == "typed"

    # Also verify CLI accepts --verify-abi-layout and --analysis.
    out_cli = tmp_path / "crate_cli"
    rc = c_rust_cli([str(src), "--out", str(out_cli), "--c-abi", "--trusted", "--verify-abi-layout", "--analysis"])
    assert rc == 0
    cli_rep = json.loads((out_cli / "report.json").read_text(encoding="utf-8"))
    assert cli_rep["abi_layout"]["status"] == "verified"
    assert cli_rep["static_analysis"]["memory_recommendation"] == "typed"


# ---------------------------------------------------------------------------
# 2. C Static Analysis Bridge (`c_rust/analysis_bridge.py`)
# ---------------------------------------------------------------------------


def test_analysis_bridge_typed_safe_and_bounded_intervals(tmp_path):
    src = tmp_path / "safe.c"
    src.write_text(
        """
        int bounded_sum(const int *arr, int x) {
            int acc = 0;
            for (int i = 0; i < 16; i++) {
                int step = i * 2 + 1;
                acc = step + arr[i];
            }
            if (x > -1000 && x < 1000) {
                int sq = x * x;
                return sq + x;
            }
            return acc;
        }
        """,
        encoding="utf-8",
    )
    rep1 = analyze_c_sources([src], frontend="pycparser")
    rep2 = analyze_c_sources([src], frontend="pycparser")
    # Deterministic and JSON-serializable.
    assert json.dumps(rep1, sort_keys=True) == json.dumps(rep2, sort_keys=True)
    assert rep1["memory_recommendation"] == "typed"
    assert rep1["flat_reasons"] == []
    fn = rep1["functions"]["bounded_sum"]
    assert fn["memory_recommendation"] == "typed"
    assert fn["reasons"] == []
    assert fn["points_to"]["status"] == "FIXPOINT"
    # `i * 2`, `+ 1`, `x * x`, `sq + x` are provably overflow-free in i32.
    assert fn["intervals"]["overflow_free_count"] >= 4
    assert rep1["summary"]["typed_functions"] == 1
    assert rep1["summary"]["flat_functions"] == 0


def test_analysis_bridge_detects_aliasing_union_casts_and_escapes(tmp_path):
    src = tmp_path / "flat_needed.c"
    src.write_text(
        """
        union Word { int i; float f; };

        int aliased_pick(int *p, int *q, int cond) {
            int *r = p;
            if (cond) {
                r = q;
            }
            *r = 7;
            return *p + *q;
        }

        int use_union_and_cast(char *buf) {
            union Word w;
            int *ip = (int *)buf;
            w.i = *ip;
            return w.i;
        }

        int *escape_stack(void) {
            int local = 42;
            int *p = &local;
            return p;
        }

        int multi_ptr(int **pp) {
            return **pp;
        }
        """,
        encoding="utf-8",
    )
    rep = analyze_c_sources([src], frontend="pycparser")
    assert rep["memory_recommendation"] == "flat"
    assert rep["summary"]["flat_functions"] == 4

    f_alias = rep["functions"]["aliased_pick"]
    assert f_alias["memory_recommendation"] == "flat"
    assert any("pointer_aliasing" in r for r in f_alias["reasons"])
    assert sorted(f_alias["points_to"]["points_to"]["r"]) == ["param:p", "param:q"]

    f_union = rep["functions"]["use_union_and_cast"]
    assert f_union["memory_recommendation"] == "flat"
    assert any("union_type" in r for r in f_union["reasons"])
    assert any("incompatible_pointer_cast" in r for r in f_union["reasons"])

    f_esc = rep["functions"]["escape_stack"]
    assert f_esc["memory_recommendation"] == "flat"
    assert any("pointer_escape" in r for r in f_esc["reasons"])
    assert "local:local" in f_esc["points_to"]["escaping_sites"]

    f_multi = rep["functions"]["multi_ptr"]
    assert f_multi["memory_recommendation"] == "flat"
    assert any("multi_level_pointer" in r for r in f_multi["reasons"])


# ---------------------------------------------------------------------------
# 3. Rust->C / Rust->C++ Interval Overflow-Check Elision (`rust_c/interval_opt.py`)
# ---------------------------------------------------------------------------

_RUST_INTERVAL_PROGRAM = """
fn guarded_poly(x: i32) -> i32 {
    if x < 1000 && x > -1000 {
        let sq = x * x;
        sq + x - 5
    } else {
        x.wrapping_add(1)
    }
}

fn unchecked_params(a: i32, b: i32) -> i32 {
    a + b * 2
}

fn unbounded_while(mut k: i32, limit: i32) -> i32 {
    let mut acc: i32 = 0;
    while k < limit {
        acc += k;
        k += 1;
    }
    acc
}

fn main() {
    let mut total: i64 = 0;
    for i in 0..50 {
        let term = i * 2 + 1;
        total += term;
    }
    let a: i32 = 120;
    let b: i32 = 35;
    let c: i32 = (a + b) * 4 - 10;
    let mut doubled: i32 = 1;
    for _j in 0..10 {
        doubled = doubled * 2;
    }
    println!(
        "{} {} {} {} {} {}",
        total,
        c,
        doubled,
        guarded_poly(123),
        unchecked_params(7, 9),
        unbounded_while(0, 5)
    );
}
"""


def _count_checked_calls(code: str, target: str) -> int:
    if target == "c":
        return len(re.findall(r"\bumig_(?:add|sub|mul)_(?:i|u|isize|usize)[0-9]*\s*\(", code))
    return len(re.findall(r"\bumig_rs::(?:add|sub|mul)_checked<", code))


def test_interval_opt_soundness_unit(tmp_path):
    rs = tmp_path / "soundness.rs"
    rs.write_text(
        """
        fn nested_overflow_risk() -> i32 {
            let mut sum: i32 = 0;
            for _i in 0..10 {
                for _j in 0..100000 {
                    sum += 100000;
                }
            }
            sum
        }
        fn wrap_methods(x: u8, y: u8) -> u8 {
            x.wrapping_add(y).saturating_sub(1)
        }
        fn safe_literals() -> i32 {
            let a: i32 = 10;
            let b: i32 = 20;
            a + b
        }
        """,
        encoding="utf-8",
    )
    prog = load_program([rs])
    proved = analyze_rust_intervals(prog)
    # Nested loop accumulator MUST NOT be elided.
    assert proved["nested_overflow_risk"] == set()
    # Wrapping/saturating methods are never in the proved binop set.
    assert proved["wrap_methods"] == set()
    # Literal addition `a + b` IS proven non-overflowing.
    assert len(proved["safe_literals"]) == 1


@pytest.mark.skipif(not (HAS_C_AND_RUST and HAS_CPP_AND_RUST), reason="requires rustc, gcc, and g++")
@pytest.mark.parametrize("target", ["c", "cpp"])
def test_rust_c_and_cpp_elide_proved_checks_live(tmp_path, target):
    rs = tmp_path / "opt_demo.rs"
    rs.write_text(_RUST_INTERVAL_PROGRAM, encoding="utf-8")

    out_base = tmp_path / f"out_{target}_base"
    out_opt = tmp_path / f"out_{target}_opt"

    rep_base = rust_c_migrate(
        [rs],
        out_base,
        target=target,
        build=True,
        compare=True,
        trusted=True,
        elide_proved_checks=False,
    )
    rep_opt = rust_c_migrate(
        [rs],
        out_opt,
        target=target,
        build=True,
        compare=True,
        trusted=True,
        elide_proved_checks=True,
    )

    schema = "rust-c-v1" if target == "c" else "rust-cpp-v1"
    assert validate_against_schema(rep_base, schema) == []
    assert validate_against_schema(rep_opt, schema) == []
    assert rep_base["status"] == "tested-only"
    assert rep_opt["status"] == "tested-only"
    assert rep_opt["comparison"]["matched"] is True
    assert rep_opt["comparison"]["stdout_sha256"] == rep_base["comparison"]["stdout_sha256"]

    assert rep_base["counts"]["elided_overflow_checks"] == 0
    assert rep_opt["counts"]["elided_overflow_checks"] > 0

    src_file = out_base / ("src/migrated.c" if target == "c" else "src/migrated.cpp")
    opt_file = out_opt / ("src/migrated.c" if target == "c" else "src/migrated.cpp")
    base_code = src_file.read_text(encoding="utf-8")
    opt_code = opt_file.read_text(encoding="utf-8")

    base_checked = _count_checked_calls(base_code, target)
    opt_checked = _count_checked_calls(opt_code, target)
    # (a) Checked helper calls strictly decrease on bounded loops/arithmetic.
    assert opt_checked < base_checked
    assert base_checked - opt_checked == rep_opt["counts"]["elided_overflow_checks"]

    # (b) Potentially overflowing expressions MUST STILL retain checked runtime helpers:
    # `unchecked_params` (`a + b * 2`), `unbounded_while` (`acc += k`, `k += 1`), and `doubled = doubled * 2`.
    assert opt_checked >= 5
    fn_unchecked = opt_code.split("unchecked_params", 1)[1].split("}", 1)[0]
    assert _count_checked_calls(fn_unchecked, target) == 2
    fn_while = opt_code.split("unbounded_while", 1)[1].split("}", 1)[0]
    assert _count_checked_calls(fn_while, target) == 2

    # (c) CLI `--elide-proved-checks --compare --trusted` works for both rust-c and rust-cpp.
    out_cli = tmp_path / f"out_{target}_cli"
    cli_fn = rust_c_cli if target == "c" else rust_cpp_cli
    rc = cli_fn([str(rs), "--out", str(out_cli), "--compare", "--trusted", "--elide-proved-checks"])
    assert rc == 0
    cli_rep = json.loads((out_cli / "report.json").read_text(encoding="utf-8"))
    assert cli_rep["status"] == "tested-only"
    assert cli_rep["comparison"]["matched"] is True
    assert cli_rep["counts"]["elided_overflow_checks"] == rep_opt["counts"]["elided_overflow_checks"]
