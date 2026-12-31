"""Tests for per-function ``--memory hybrid`` mode in ``umig c-rust`` (Ticket 8.2)."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from compiler_pipeline.c_rust import cli, migrate

pytest.importorskip("pycparser", minversion="3.0")

LIVE = pytest.mark.skipif(
    not (shutil.which("rustc") and (shutil.which("gcc") or shutil.which("clang"))),
    reason="requires rustc and gcc or clang",
)


def assert_typed_code_runs(rust: str, typed: list[str]) -> None:
    """Every function reported as typed is called by the flat program, and nothing else is in the module."""
    flat, module = rust.split("pub mod typed {")
    assert sorted(re.findall(r"^    typed::(\w+)\(", flat, re.M)) == typed
    assert sorted(re.findall(r"^    pub fn (\w+)\(", module, re.M)) == typed


def migrate_and_compare(tmp_path: Path, files: dict[str, str], driver: str) -> tuple[dict, str]:
    for name, text in {**files, "driver.c": driver}.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    report = migrate([tmp_path / n for n in files], tmp_path / "out", tests=[tmp_path / "driver.c"], memory="hybrid", compare=True, trusted=True)
    assert report["status"] == "tested-only"
    return report["hybrid_partition"], (tmp_path / "out/src/lib.rs").read_text(encoding="utf-8")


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
    assert part["typed"] == ["add_scaled"]
    assert part["flat"] == ["reint_u32", "sum_bytes"]

    lib_rs = (out / "src/lib.rs").read_text(encoding="utf-8")
    assert lib_rs.startswith("#![forbid(unsafe_code)]")
    assert "pub mod typed {" in lib_rs
    assert_typed_code_runs(lib_rs, part["typed"])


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


OPERATIONS = r"""
#include <stdint.h>
#include <stddef.h>
typedef union { uint32_t u; float f; } W;
typedef unsigned char byte;
typedef enum { RED = 3, BLUE = 7 } color;
static int g = 5;
int divm(int a, int b) { return a / b * 1000 + a % b; }
uint32_t rotl(uint32_t x, int r) { return (x << r) | (x >> (32 - r)); }
int shr(int a, int n) { return a >> n; }
byte narrow(int a) { return (byte)a; }
signed char sch(int a) { return a; }
uint8_t addb(uint8_t a, uint8_t b) { a += b; return a; }
short sh(short a) { a++; return a * 2; }
int cmp(int a, unsigned b) { return a < b; }
int col(color c) { return c == BLUE ? RED : c + BLUE; }
double mix(int a, float b, double d) { return a / 2 + b * d; }
int toint(double d) { return (int)d; }
int64_t big(int a, int64_t b) { return (int64_t)a * b - 1; }
size_t sz(int n) { return sizeof(int) * n + sizeof n; }
int fact(int n) { return n <= 1 ? 1 : n * fact(n - 1); }
int arr(int n) { int a[5] = {1, 2}; int i, s = 0; for (i = 0; i < 5; i++) a[i] += i * n; int *p = a; while (p < a + 5) s = s * 3 + *p++; return s; }
int sw(int n) { int r = 0; switch (n) { case 1: r = 10; case 2: r += 5; break; case RED: return -1; default: r = n; } return r; }
int dow(unsigned n) { int c = 0; do { c += n & 1; n >>= 1; } while (n); return c; }
int logic(int a, int b) { return !a + (a && b) * 2 + (a || b) * 4 + (~a & 8) + (a ^ b); }
int comma(int a) { int b; b = (a++, a * 2); return b - --a; }
int useg(int a) { return a + g++; }
int usesg(int a) { return useg(a) + 1; }
uint64_t mul64(uint64_t a) { return a * 0x9E3779B97F4A7C15ull ^ (a >> 31); }
int isdig(char c) { return c >= '0' && c <= '9'; }
uint32_t bits(float f) { W w; w.f = f; return w.u + isdig('3'); }
static int cnt(void) { static int n; return ++n; }
int twice(void) { cnt(); return cnt(); }
float fdiv(float a, float b) { return a / b; }
unsigned neg(unsigned a) { return -a; }
int collatz(int n) { int s = 0; while (n != 1) { n = n % 2 ? 3 * n + 1 : n / 2; if (++s > 500) break; } return s; }
"""

OPERATIONS_DRIVER = r"""
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
typedef enum { RED = 3, BLUE = 7 } color;
int divm(int,int); uint32_t rotl(uint32_t,int); int shr(int,int); unsigned char narrow(int); signed char sch(int); uint8_t addb(uint8_t,uint8_t); short sh(short); int cmp(int,unsigned); int col(color); double mix(int,float,double); int toint(double); int64_t big(int,int64_t); size_t sz(int); int fact(int); int arr(int); int sw(int); int dow(unsigned); int logic(int,int); int comma(int); int useg(int); int usesg(int); uint64_t mul64(uint64_t); int isdig(char); uint32_t bits(float); int twice(void); float fdiv(float,float); unsigned neg(unsigned); int collatz(int);
int main(void) {
  int v[] = {0, 1, -1, 2, 3, -7, 100, 255, 256, 32766, -32768, 65535, 100000};
  for (int i = 0; i < 13; i++) for (int j = 1; j < 12; j++) {
    int a = v[i], b = v[j];
    printf("%d %u %d %d %d %d %d %d %d %.17g %d ", divm(a, b), rotl((uint32_t)a, j), shr(a, j), narrow(a), sch(a), addb((uint8_t)a, (uint8_t)b), sh((short)(a / 2)), cmp(a, (unsigned)b), col(j % 2 ? RED : BLUE), mix(a, 0.1f * b, 0.3), toint(a * 1.7));
    printf("%lld %llu %d %d %d %d %d %d %llu %d %u %.9g %u %d\n", (long long)big(a, b), (unsigned long long)sz(j), fact(j), arr(a % 1000), sw(a), dow((unsigned)a), logic(a, b), comma(a), (unsigned long long)mul64((uint64_t)a), isdig((char)(a % 128)), bits(a * 0.5f), fdiv(a, b), neg((unsigned)a), collatz(i + 1));
    printf("%d ", useg(a)); printf("%d ", usesg(a)); printf("%d\n", twice());
  }
  return 0; }
"""


@LIVE
def test_typed_functions_compute_what_c_computes(tmp_path: Path) -> None:
    part, rust = migrate_and_compare(tmp_path, {"ops.c": OPERATIONS}, OPERATIONS_DRIVER)
    assert len(part["typed"]) >= 20
    assert not {"bits", "cnt", "col", "twice", "useg", "usesg"} & set(part["typed"])    # a union, variables and an enum
    assert_typed_code_runs(rust, part["typed"])


@LIVE
def test_files_keep_their_own_meaning_of_a_name(tmp_path: Path) -> None:
    first = r"""
enum { K = 1 };
typedef unsigned char num;
static int same(int a) { return a + K; }
int first(int a) { return same(a) + (num)a; }
int onea(int a) { return a * K; }
num cuta(int a) { num x = a; return x; }
union U { int i; float f; };
int un(float x) { union U u; u.f = x; return u.i; }
"""
    second = r"""
enum { K = 100 };
typedef unsigned short num;
static int same(int a) { return a - K; }
int second(int a) { return same(a) + (num)a; }
int oneb(int a) { return a * K; }
num cutb(int a) { num x = a; return x; }
"""
    part, rust = migrate_and_compare(tmp_path, {"first.c": first, "second.c": second}, r"""
#include <stdio.h>
int first(int); int second(int); int onea(int); int oneb(int); unsigned char cuta(int); unsigned short cutb(int); int un(float);
int main(void) { printf("%d %d %d %d %d %d %d\n", first(300), second(70000), onea(5), oneb(5), cuta(300), cutb(70000), un(1.5f)); return 0; }
""")
    assert part["typed"] == ["cuta", "cutb", "onea", "oneb"]
    assert_typed_code_runs(rust, part["typed"])


@LIVE
def test_type_names_that_a_file_defines_itself_stay_flat(tmp_path: Path) -> None:
    source = r"""
typedef long off_t;
typedef short pid_t;
typedef union { int a; float b; } Q;
int q(float x) { Q z; z.b = x; return z.a; }
long f(int a) { return a * 2L; }
int h(int a) { pid_t s = (pid_t)a; off_t o = s; return s + (int)sizeof(off_t) + (int)o; }
int casts(int a) { return (pid_t)a; }

static int half(int a) { return a / 2; }
int halves(int a) { return half(a) + half(a + 1); }
"""
    part, rust = migrate_and_compare(tmp_path, {"names.c": source}, r"""
#include <stdio.h>
long f(int); int h(int); int casts(int); int halves(int);
int main(void) { printf("%ld %d %d %d\n", f(3), h(70000), casts(70000), halves(9)); return 0; }
""")
    assert part["typed"] == ["half", "halves"]
    assert "pub fn half(" in rust.split("pub mod typed {")[1]
