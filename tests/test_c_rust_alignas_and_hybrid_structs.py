"""Self-contained regression tests for C11 _Alignas and hybrid forward-struct/union handling."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from compiler_pipeline.c_rust import migrate

pytest.importorskip("pycparser", minversion="3.0")

LIVE = pytest.mark.skipif(
    not (shutil.which("rustc") and (shutil.which("gcc") or shutil.which("clang"))),
    reason="requires rustc and gcc or clang",
)


@LIVE
def test_flat_alignas_offsets_and_sizeof_match_c(tmp_path: Path) -> None:
    lib_c = tmp_path / "aligned.c"
    lib_c.write_text(
        r"""
#include <stddef.h>
#include <stdint.h>

struct AlignedState {
    uint8_t tag;
    _Alignas(64) uint64_t acc[8];
    _Alignas(16) uint8_t buf[32];
    uint32_t tail;
};

struct TypeAligned {
    uint8_t a;
    _Alignas(double) uint8_t b;
};

size_t get_acc_off(void) { return offsetof(struct AlignedState, acc); }
size_t get_buf_off(void) { return offsetof(struct AlignedState, buf); }
size_t get_tail_off(void) { return offsetof(struct AlignedState, tail); }
size_t get_state_size(void) { return sizeof(struct AlignedState); }
size_t get_type_off(void) { return offsetof(struct TypeAligned, b); }
size_t get_type_size(void) { return sizeof(struct TypeAligned); }
""",
        encoding="utf-8",
    )
    driver_c = tmp_path / "driver.c"
    driver_c.write_text(
        r"""
#include <stddef.h>
#include <stdio.h>
size_t get_acc_off(void);
size_t get_buf_off(void);
size_t get_tail_off(void);
size_t get_state_size(void);
size_t get_type_off(void);
size_t get_type_size(void);
int main(void) {
    printf("%lu %lu %lu %lu %lu %lu\n",
           (unsigned long)get_acc_off(),
           (unsigned long)get_buf_off(),
           (unsigned long)get_tail_off(),
           (unsigned long)get_state_size(),
           (unsigned long)get_type_off(),
           (unsigned long)get_type_size());
    return 0;
}
""",
        encoding="utf-8",
    )
    out = tmp_path / "out_aligned"
    report = migrate(lib_c, out, tests=[driver_c], memory="flat", compare=True, trusted=True)
    assert report["status"] == "tested-only"
    assert (out / "src/lib.rs").read_text(encoding="utf-8").startswith("#![forbid(unsafe_code)]")


def test_flat_alignas_rejects_non_power_of_two(tmp_path: Path) -> None:
    lib_c = tmp_path / "bad_align.c"
    lib_c.write_text(
        r"""
struct Bad {
    _Alignas(3) int x;
};
int f(void) { return sizeof(struct Bad); }
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="invalid _Alignas alignment"):
        migrate(lib_c, tmp_path / "out_bad", memory="flat", build=False)


@LIVE
def test_hybrid_handles_forward_self_ref_struct_and_unions(tmp_path: Path) -> None:
    lib_c = tmp_path / "nodes.c"
    lib_c.write_text(
        r"""
#include <stdint.h>

typedef struct Node Node;
struct Node {
    Node *next;
    int32_t value;
    union {
        uint32_t u;
        int32_t i;
    } extra;
};

int32_t clamp_nonneg(int32_t x) {
    return x < 0 ? 0 : x;
}

uint32_t read_union_bits(Node *n) {
    return n ? n->extra.u : 0u;
}
""",
        encoding="utf-8",
    )
    driver_c = tmp_path / "driver.c"
    driver_c.write_text(
        r"""
#include <stdint.h>
#include <stdio.h>
typedef struct Node Node;
struct Node {
    Node *next;
    int32_t value;
    union {
        uint32_t u;
        int32_t i;
    } extra;
};
int32_t clamp_nonneg(int32_t x);
uint32_t read_union_bits(Node *n);
int main(void) {
    Node n = {0, 5, {.i = -2}};
    printf("%d %d %u\n", clamp_nonneg(-3), clamp_nonneg(7), read_union_bits(&n));
    return 0;
}
""",
        encoding="utf-8",
    )
    out = tmp_path / "out_nodes"
    report = migrate(lib_c, out, tests=[driver_c], memory="hybrid", compare=True, trusted=True)
    assert report["status"] == "tested-only"
    assert report["memory"] == "hybrid"
    assert report["hybrid_partition"]["mode"] == "mixed"
    assert "clamp_nonneg" in report["hybrid_partition"]["typed"]
    assert "read_union_bits" in report["hybrid_partition"]["flat"]


@LIVE
def test_hybrid_ctype_helper_stays_typed(tmp_path: Path) -> None:
    lib_c = tmp_path / "ctype_hyb.c"
    lib_c.write_text(
        r"""
#include <ctype.h>
#include <stdint.h>

typedef union {
    uint32_t u;
    int32_t i;
} Bits;

int32_t is_ident_char(int32_t ch) {
    return (isdigit(ch) || isalpha(ch) || ch == '_') ? 1 : 0;
}

uint32_t bits_u32(int32_t v) {
    Bits b;
    b.i = v;
    return b.u;
}
""",
        encoding="utf-8",
    )
    driver_c = tmp_path / "driver.c"
    driver_c.write_text(
        r"""
#include <stdint.h>
#include <stdio.h>
int32_t is_ident_char(int32_t ch);
uint32_t bits_u32(int32_t v);
int main(void) {
    printf("%d %d %d %u\n", is_ident_char('A'), is_ident_char('7'), is_ident_char('-'), bits_u32(-1));
    return 0;
}
""",
        encoding="utf-8",
    )
    out = tmp_path / "out_ctype"
    report = migrate(lib_c, out, tests=[driver_c], memory="hybrid", compare=True, trusted=True)
    assert report["status"] == "tested-only"
    assert "is_ident_char" in report["hybrid_partition"]["typed"]
    assert "bits_u32" in report["hybrid_partition"]["flat"]


@LIVE
def test_flat_variable_level_alignas_matches_c(tmp_path: Path) -> None:
    lib_c = tmp_path / "var_align.c"
    lib_c.write_text(
        r"""
#include <stdint.h>

_Alignas(16) static uint8_t g_buf[32];

int32_t check_align(void) {
    _Alignas(16) uint8_t local_buf[16];
    for (int i = 0; i < 16; i++) {
        local_buf[i] = (uint8_t)(i + 1);
        g_buf[i] = (uint8_t)(i * 2);
    }
    int32_t local_ok = (((uintptr_t)local_buf) % 16u) == 0u;
    int32_t global_ok = (((uintptr_t)g_buf) % 16u) == 0u;
    int32_t sum = 0;
    for (int i = 0; i < 16; i++) sum += local_buf[i] + g_buf[i];
    return local_ok * 10000 + global_ok * 1000 + sum;
}
""",
        encoding="utf-8",
    )
    driver_c = tmp_path / "driver.c"
    driver_c.write_text(
        r"""
#include <stdint.h>
#include <stdio.h>
int32_t check_align(void);
int main(void) {
    printf("%d\n", check_align());
    return 0;
}
""",
        encoding="utf-8",
    )
    out = tmp_path / "out_var_align"
    report = migrate(lib_c, out, tests=[driver_c], memory="flat", compare=True, trusted=True)
    assert report["status"] == "tested-only"
    assert (out / "src/lib.rs").read_text(encoding="utf-8").startswith("#![forbid(unsafe_code)]")
