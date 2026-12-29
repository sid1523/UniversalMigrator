"""Tests for per-function ``--memory hybrid`` mode in ``umig c-rust`` (Ticket 8.2)."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from compiler_pipeline.c_rust import cli, migrate

pytest.importorskip("pycparser", minversion="3.0")

LIVE = pytest.mark.skipif(
    not (shutil.which("rustc") and (shutil.which("gcc") or shutil.which("clang"))),
    reason="requires rustc and gcc or clang",
)


@LIVE
def test_hybrid_mixed_partition_compiles_and_matches_c(tmp_path: Path) -> None:
    lib_c = tmp_path / "mixed.c"
    lib_c.write_text(
        r"""
#include <stdint.h>

typedef union {
    uint32_t u;
    int32_t i;
} Word;

int32_t add_scaled(int32_t a, int32_t b) {
    return a + b * 3;
}

uint32_t sum_bytes(const uint8_t *p, int32_t n) {
    uint32_t s = 0;
    for (int32_t i = 0; i < n; i++) {
        s += p[i];
    }
    return s;
}

uint32_t reint_u32(int32_t x) {
    Word w;
    w.i = x;
    return w.u;
}
""",
        encoding="utf-8",
    )
    driver_c = tmp_path / "driver.c"
    driver_c.write_text(
        r"""
#include <stdint.h>
#include <stdio.h>

int32_t add_scaled(int32_t a, int32_t b);
uint32_t sum_bytes(const uint8_t *p, int32_t n);
uint32_t reint_u32(int32_t x);

int main(void) {
    uint8_t buf[4] = {10, 20, 30, 40};
    printf("%d %u %u\n", add_scaled(5, 7), sum_bytes(buf, 4), reint_u32(-1));
    return 0;
}
""",
        encoding="utf-8",
    )
    out = tmp_path / "hybrid_out"
    report = migrate(lib_c, out, tests=[driver_c], memory="hybrid", compare=True, trusted=True)
    assert report["status"] == "tested-only"
    assert report["memory"] == "hybrid"
    part = report["hybrid_partition"]
    assert part["mode"] == "mixed"
    assert "add_scaled" in part["typed"]
    assert "sum_bytes" in part["typed"]
    assert "reint_u32" in part["flat"]
    assert "typed::bridge_add_scaled" in part["bridge_wrappers"]

    lib_rs = (out / "src/lib.rs").read_text(encoding="utf-8")
    assert lib_rs.startswith("#![forbid(unsafe_code)]")
    assert "pub mod typed {" in lib_rs
    assert "pub fn add_scaled(" in lib_rs
    assert "pub fn sum_bytes(" in lib_rs


@LIVE
def test_hybrid_typed_only_and_cli_flag(tmp_path: Path) -> None:
    lib_c = tmp_path / "pure.c"
    lib_c.write_text(
        r"""
#include <stdint.h>

int32_t square(int32_t x) {
    return x * x;
}
""",
        encoding="utf-8",
    )
    driver_c = tmp_path / "driver.c"
    driver_c.write_text(
        r"""
#include <stdint.h>
#include <stdio.h>
int32_t square(int32_t x);
int main(void) {
    printf("%d\n", square(9));
    return 0;
}
""",
        encoding="utf-8",
    )
    out = tmp_path / "cli_out"
    rc = cli.main([str(lib_c), "--tests", str(driver_c), "--out", str(out), "--memory", "hybrid", "--compare", "--trusted"])
    assert rc == 0
    import json

    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["memory"] == "hybrid"
    assert report["hybrid_partition"]["mode"] == "typed-only"
    assert report["hybrid_partition"]["typed"] == ["square"]
    assert report["hybrid_partition"]["flat"] == []
