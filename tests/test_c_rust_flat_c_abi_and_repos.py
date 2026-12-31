"""Tests for flat-memory C-ABI bridge + ABI layout verification and unmodified upstream C repos."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from compiler_pipeline.c_rust import CRustError, _compile_c, _rust, migrate
from compiler_pipeline.flagship_cert import (
    manifest_from_c_rust_report,
    sign_manifest,
    verify_certificate,
)
from compiler_pipeline.native_tools import msvc_rust_env
from compiler_pipeline.routes.conformance import observe
from universal_migrator.schemas import validate_against_schema

pytest.importorskip("pycparser", minversion="3.0")

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/c_rust"
INIH_DIR = ROOT / "build/upstream/benhoyt__inih/inih-r58"
TINY_AES_DIR = ROOT / "build/upstream/kokke__tiny-AES-c/tiny-AES-c-master"

LIVE = pytest.mark.skipif(
    not (shutil.which("rustc") and (shutil.which("gcc") or shutil.which("clang"))),
    reason="requires rustc and gcc or clang",
)


def _write(root: Path, code: str, name: str = "unit.c") -> Path:
    path = root / name
    path.write_text(code, encoding="utf-8")
    return path


def _link_and_run_c_caller(out: Path, caller: Path, tmp_path: Path) -> str:
    rustc = shutil.which("rustc")
    env = msvc_rust_env()
    rlib = tmp_path / "libmigrated.rlib"
    subprocess.run(
        [rustc, "--edition=2021", "-F", "unsafe-code", "--crate-type=rlib",
         "--crate-name=migrated", str(out / "src/lib.rs"), "-o", str(rlib)],
        env=env, check=True, timeout=60,
    )
    lib_path = tmp_path / ("migrated_ffi.lib" if env else "libmigrated_ffi.a")
    subprocess.run(
        [rustc, "--edition=2021", "--crate-type=staticlib", "--crate-name=migrated_ffi",
         str(out / "ffi/src/lib.rs"), "--extern", f"migrated={rlib}", "-o", str(lib_path)],
        env=env, check=True, timeout=60,
    )
    exe = tmp_path / ("caller.exe" if env else "caller")
    if env:
        cl = Path(env["PATH"].split(";")[0]) / "cl.exe"
        assert cl.is_file(), "MSVC cl.exe expected when msvc_rust_env() succeeds"
        subprocess.run(
            [str(cl), "/nologo", f"/I{out / 'include'}", str(caller), str(lib_path),
             f"/Fe:{exe}", "/link", "kernel32.lib", "ntdll.lib", "userenv.lib",
             "ws2_32.lib", "dbghelp.lib", "bcrypt.lib", "advapi32.lib", "synchronization.lib"],
            env=env, cwd=tmp_path, check=True, timeout=60,
        )
    else:
        cc = shutil.which("gcc") or shutil.which("clang")
        subprocess.run(
            [cc, f"-I{out / 'include'}", str(caller), str(lib_path),
             "-lpthread", "-ldl", "-lm", "-o", str(exe)],
            check=True, timeout=60,
        )
    res = subprocess.run([str(exe)], capture_output=True, text=True, check=True, timeout=20)
    return res.stdout


@LIVE
def test_flat_memory_c_abi_and_verify_abi_layout_end_to_end(tmp_path):
    """Flat-memory C library using union/goto/static/malloc internally exposes a verified C ABI."""
    src = _write(
        tmp_path,
        r"""
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    int32_t a;
    int32_t b;
} Pair;

typedef struct {
    int32_t count;
    double sum;
    uint32_t hash;
    uint8_t tag[4];
} Stats;

typedef union {
    uint32_t u;
    uint8_t b[4];
} WordBytes;

static int32_t g_calls = 0;

int32_t next_call_id(void) {
    g_calls += 1;
    return g_calls;
}

Pair make_pair(int32_t x, int32_t y) {
    Pair p;
    p.a = x;
    p.b = y;
    return p;
}

int32_t sum_pair(Pair p) {
    return p.a + p.b;
}

void update_stats(Stats *st, const int32_t *vals, int32_t n) {
    uint32_t *tmp = (uint32_t *)malloc(sizeof(uint32_t));
    if (!tmp) goto done;
    *tmp = st->hash;
    for (int32_t i = 0; i < n; i++) {
        st->count += 1;
        st->sum += (double)vals[i];
        *tmp = *tmp * 31u + (uint32_t)vals[i];
    }
    WordBytes wb;
    wb.u = *tmp;
    for (int i = 0; i < 4; i++) st->tag[i] = wb.b[i];
    st->hash = *tmp;
    free(tmp);
done:
    return;
}

void shift_pairs(Pair *items, int32_t n, int32_t delta) {
    for (int32_t i = 0; i < n; i++) {
        items[i].a += delta;
        items[i].b -= delta;
    }
}

void xor_bytes(void *buf, size_t n, uint8_t key) {
    uint8_t *p = (uint8_t *)buf;
    for (size_t i = 0; i < n; i++) p[i] ^= key;
}

int32_t str_len_plus(const char *s, int32_t bonus) {
    return (int32_t)strlen(s) + bonus;
}

bool is_even_val(int32_t x) {
    return (x & 1) == 0;
}
""",
        "flatlib.c",
    )
    out = tmp_path / "crate"
    report = migrate(
        src,
        out,
        memory="flat",
        c_abi=True,
        verify_abi_layout=True,
        trusted=True,
        build=True,
    )
    assert report["status"] == "compiled"
    assert report["memory"] == "flat"
    assert report["c_abi"] is True
    assert validate_against_schema(report, "c-rust-v1") == []
    assert "#![forbid(unsafe_code)]" in (out / "src/lib.rs").read_text(encoding="utf-8")
    assert (out / "ffi/Cargo.toml").is_file()
    assert (out / "ffi/src/lib.rs").is_file()
    assert (out / "include/migrated.h").is_file()

    abi = report["abi_layout"]
    assert abi["status"] == "verified"
    checked_names = {r["name"] for r in abi["records"]}
    assert checked_names == {"Pair", "Stats"}
    assert all(r["status"] == "LAYOUT_MATCH" for r in abi["records"])
    assert abi["mismatches"] == []

    # Link an unmigrated C caller against the flat-memory staticlib and verify behavior.
    caller = _write(
        tmp_path,
        r"""
#include "migrated.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

int main(void) {
    assert(next_call_id() == 1);
    assert(next_call_id() == 2);

    struct Pair p = make_pair(10, 32);
    assert(p.a == 10 && p.b == 32);
    assert(sum_pair(p) == 42);

    struct Stats st;
    memset(&st, 0, sizeof(st));
    int vals[4] = {1, 2, 3, 4};
    update_stats(&st, vals, 4);
    assert(st.count == 4);
    assert(st.sum == 10.0);
    unsigned int expected_hash = (((1u * 31u + 2u) * 31u + 3u) * 31u + 4u);
    assert(st.hash == expected_hash);
    assert(st.tag[0] == (unsigned char)(expected_hash & 0xffu));

    struct Pair arr[2] = {{5, 10}, {20, 30}};
    shift_pairs(arr, 2, 3);
    assert(arr[0].a == 8 && arr[0].b == 7);
    assert(arr[1].a == 23 && arr[1].b == 27);

    unsigned char buf[3] = {0x11, 0x22, 0x33};
    xor_bytes(buf, 3, 0xff);
    assert(buf[0] == 0xee && buf[1] == 0xdd && buf[2] == 0xcc);

    assert(str_len_plus("hello", 7) == 12);
    assert(is_even_val(4) == true);
    assert(is_even_val(5) == false);

    printf("flat-c-abi-ok calls=%d hash=%u\n", next_call_id(), st.hash);
    return 0;
}
""",
        "caller.c",
    )
    stdout = _link_and_run_c_caller(out, caller, tmp_path)
    assert stdout.strip() == "flat-c-abi-ok calls=3 hash=31810"


@pytest.mark.parametrize(
    "code, match",
    [
        ("int main(void) { return 0; }", "library crates"),
        ("void f(unsigned char *buf) { buf[0] = 1; }", "unbounded pointer"),
        ("union U { int a; float b; }; int f(union U u) { return u.a; }", "union"),
        ("int f(int n, ...) { return n; }", "variadic"),
        ("int *f(void) { return 0; }", "unsupported return type"),
        ("int f(int (*cb)(int)) { return cb(1); }", "function pointer"),
    ],
)
def test_flat_memory_c_abi_refusals(tmp_path, code, match):
    out = tmp_path / "out"
    with pytest.raises(CRustError, match=match):
        migrate(_write(tmp_path, code), out, memory="flat", c_abi=True, build=False)
    assert not out.exists()


@LIVE
def test_flat_memory_verify_abi_layout_without_c_abi(tmp_path):
    src = _write(
        tmp_path,
        """
struct Vec3 { float x; float y; float z; };
int f(struct Vec3 *v) { return (int)v->x; }
""",
    )
    out = tmp_path / "out"
    report = migrate(src, out, memory="flat", verify_abi_layout=True, trusted=True, build=False)
    assert report["memory"] == "flat"
    assert report["c_abi"] is False
    assert report["abi_layout"]["status"] == "verified"
    assert report["abi_layout"]["records"][0]["name"] == "Vec3"


@LIVE
def test_typed_mode_c_abi_and_verify_abi_layout_intact(tmp_path):
    out = tmp_path / "typed"
    report = migrate(EXAMPLE, out, memory="typed", c_abi=True, verify_abi_layout=True, trusted=True, build=True)
    assert report["status"] == "compiled"
    assert report["c_abi"] is True
    assert "#![forbid(unsafe_code)]" in (out / "src/lib.rs").read_text(encoding="utf-8")
    assert report["abi_layout"]["status"] in ("verified", "skipped")


@LIVE
@pytest.mark.upstream_checkout
@pytest.mark.skipif(not (INIH_DIR / "ini.c").is_file(), reason="upstream inih not cached")
def test_upstream_inih_drivers_and_ed25519_cert(tmp_path):
    """Unmodified upstream benhoyt/inih r58 matches gcc and upstream baselines with Ed25519 cert."""
    ini_c = (INIH_DIR / "ini.c").resolve()
    tests_dir = (INIH_DIR / "tests").resolve()

    # 1. unittest.c with real .ini fixtures (FILE* + ini_handler callbacks)
    out_file = tmp_path / "inih_crate"
    report = migrate(
        ini_c,
        out_file,
        tests=[tests_dir / "unittest.c"],
        compare=True,
        trusted=True,
        memory="flat",
    )
    assert report["status"] == "tested-only"
    assert report["memory"] == "flat"
    assert validate_against_schema(report, "c-rust-v1") == []
    assert "#![forbid(unsafe_code)]" in (out_file / "src/lib.rs").read_text(encoding="utf-8")

    # Run both native binaries inside copies of upstream tests/ containing real .ini files.
    work_c = tmp_path / "work_c"
    work_rs = tmp_path / "work_rs"
    shutil.copytree(tests_dir, work_c)
    shutil.copytree(tests_dir, work_rs)
    orig, _ = _compile_c(tmp_path, [ini_c], [tests_dir / "unittest.c"])
    outputs = {
        p.relative_to(out_file).as_posix(): p.read_text(encoding="utf-8")
        for p in out_file.rglob("*")
        if p.is_file() and p.name != "report.json"
    }
    rs_bin = _rust(out_file, outputs, "-O")
    exp = observe([str(orig)], work_c)
    act = observe([str(rs_bin)], work_rs)
    assert act == exp
    assert exp[0] == 0
    baseline = (tests_dir / "baseline_multi.txt").read_bytes().replace(b"\r\n", b"\n")
    assert exp[1].replace(b"\r\n", b"\n") == baseline

    # 2. unittest_string.c with -DINI_MAX_LINE=20 matches upstream baseline_string.txt
    cc_path = tmp_path / "compile_commands.json"
    str_c = tests_dir / "unittest_string.c"
    cc_path.write_text(
        json.dumps([
            {"directory": str(INIH_DIR.resolve()), "arguments": ["gcc", "-DINI_MAX_LINE=20", "-c", str(ini_c)], "file": str(ini_c)},
            {"directory": str(tests_dir), "arguments": ["gcc", "-DINI_MAX_LINE=20", "-c", str(str_c)], "file": str(str_c)},
        ]),
        encoding="utf-8",
    )
    out_str = tmp_path / "inih_string_crate"
    r_str = migrate(
        ini_c,
        out_str,
        tests=[str_c],
        compare=True,
        trusted=True,
        memory="flat",
        compile_commands=cc_path,
    )
    assert r_str["status"] == "tested-only"
    assert "#![forbid(unsafe_code)]" in (out_str / "src/lib.rs").read_text(encoding="utf-8")
    str_outputs = {
        p.relative_to(out_str).as_posix(): p.read_text(encoding="utf-8")
        for p in out_str.rglob("*")
        if p.is_file() and p.name != "report.json"
    }
    str_bin = _rust(out_str, str_outputs, "-O")
    str_act = observe([str(str_bin)], tmp_path)
    assert str_act[0] == 0
    baseline_str = (tests_dir / "baseline_string.txt").read_bytes().replace(b"\r\n", b"\n")
    assert str_act[1].replace(b"\r\n", b"\n") == baseline_str

    # 3. Ed25519 upstream-repo certificate via flagship_cert
    key = Ed25519PrivateKey.generate()
    manifest = manifest_from_c_rust_report(report, out_file, source_kind="upstream-repo")
    assert manifest["source_kind"] == "upstream-repo"
    cert = sign_manifest(manifest, out_file, key)
    verified = verify_certificate(cert, out_file, key.public_key())
    assert verified["evidence"]["semantic_digest"] == manifest["evidence"]["semantic_digest"]
    assert set(verified["artifacts"]) == set(manifest["artifacts"])
    assert all(v["status"] == "tested-only" for v in verified["evidence"]["functions"].values())

    # 4. --c-abi is honestly refused for callback/FILE* API
    with pytest.raises(CRustError, match="--c-abi cannot expose"):
        migrate(ini_c, tmp_path / "inih_c_abi", memory="flat", c_abi=True, build=False)


@LIVE
@pytest.mark.upstream_checkout
@pytest.mark.skipif(not (TINY_AES_DIR / "aes.c").is_file(), reason="upstream tiny-AES-c not cached")
def test_upstream_tiny_aes_c_and_ed25519_cert(tmp_path):
    """Unmodified upstream kokke/tiny-AES-c matches gcc driver with 0 mismatches and Ed25519 cert."""
    aes_c = (TINY_AES_DIR / "aes.c").resolve()
    test_c = (TINY_AES_DIR / "test.c").resolve()

    out = tmp_path / "tiny_aes_crate"
    report = migrate(
        aes_c,
        out,
        tests=[test_c],
        compare=True,
        trusted=True,
        memory="flat",
    )
    assert report["status"] == "tested-only"
    assert report["memory"] == "flat"
    assert report["comparison"]["exit"] == 0
    assert validate_against_schema(report, "c-rust-v1") == []
    assert "#![forbid(unsafe_code)]" in (out / "src/lib.rs").read_text(encoding="utf-8")

    # Ed25519 upstream-repo certificate via flagship_cert
    key = Ed25519PrivateKey.generate()
    manifest = manifest_from_c_rust_report(report, out, source_kind="upstream-repo")
    assert manifest["source_kind"] == "upstream-repo"
    cert = sign_manifest(manifest, out, key)
    verified = verify_certificate(cert, out, key.public_key())
    assert verified["evidence"]["semantic_digest"] == manifest["evidence"]["semantic_digest"]
    assert set(verified["artifacts"]) == set(manifest["artifacts"])
    assert all(v["status"] == "tested-only" for v in verified["evidence"]["functions"].values())

    # --c-abi is honestly refused because key/iv/buf pointers have no length parameter
    with pytest.raises(CRustError, match="unbounded pointer"):
        migrate(aes_c, tmp_path / "tiny_aes_c_abi", memory="flat", c_abi=True, build=False)


@pytest.mark.parametrize("memory", ["typed", "flat"])
@pytest.mark.parametrize(
    "code",
    [
        "void fill(int *p, int value, int n) { for (int i = 0; i < n; i++) p[i] = value; }",
        "typedef struct { int x; int y; } P;\nint third(P *p) { P *q = p; return q[2].x + q->y; }",
        "#include <string.h>\ntypedef struct { int x; int y; } P;\nvoid cp(P *d, const P *s, int n) { memcpy(d, s, (size_t)n * sizeof(P)); }",
    ],
    ids=["value-before-length", "one-struct-alias", "struct-array-copy"],
)
def test_c_abi_refuses_a_pointer_whose_length_is_unknown(tmp_path, code, memory):
    src = _write(tmp_path, code + "\n", "lib.c")
    with pytest.raises(CRustError):
        migrate(src, tmp_path / "crate", memory=memory, c_abi=True, build=False)
