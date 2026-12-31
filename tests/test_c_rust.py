"""C-to-Rust unit, differential and Cargo integration tests."""
import json
from pathlib import Path
import shutil
import subprocess
from unittest.mock import patch

import pytest

from compiler_pipeline.c_rust import CRustError, migrate
from compiler_pipeline.c_rust.cli import batch
from compiler_pipeline.native_tools import msvc_rust_env
from migrator import main
from universal_migrator.schemas import validate_against_schema

pytest.importorskip("pycparser", minversion="3.0")
ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/c_rust"
LIVE = pytest.mark.skipif(not (shutil.which("rustc") and (shutil.which("gcc") or shutil.which("clang"))),
                          reason="requires rustc and gcc or clang")


def source(root, code, name="unit.c"):
    path = root / name
    path.write_text(code, encoding="utf-8")
    return path


def test_source_only_is_deterministic_and_does_not_run_tools(tmp_path):
    out = tmp_path / "out"
    with patch("compiler_pipeline.c_rust.run") as run:
        a = migrate(EXAMPLE, out, build=False)
        b = migrate(EXAMPLE, tmp_path / "other", build=False)
    run.assert_not_called()
    assert a == b == json.loads((out / "report.json").read_text())
    assert a["status"] == "generated" and not a["proof"]
    assert a["functions"]["encode"]["writes"] == [2]
    assert a["functions"]["byte_sum"]["writes"] == []
    rust = (out / "src/lib.rs").read_text()
    assert "#![forbid(unsafe_code)]" in rust
    assert "&[u8]" in rust and "&mut [u8]" in rust
    assert all(p["sha256"] for p in a["inputs"])
    assert {p["file"] for p in a["inputs"]} == {"bytes.c", "bytes.h"}


def test_trust_and_publication_gates(tmp_path):
    path = source(tmp_path, "int main(void){return 0;}")
    out = tmp_path / "result"
    with patch("compiler_pipeline.c_rust.run") as run:
        with pytest.raises(CRustError, match="trusted"):
            migrate(path, out, compare=True)
        with pytest.raises(CRustError, match="trusted"):
            migrate(path, out, tests=[path])
        assert not out.exists()
        out.mkdir()
        marker = source(out, "preserve", "Cargo.toml")
        with pytest.raises(CRustError, match="new directory"):
            migrate(path, out)
        assert marker.read_text() == "preserve"
    run.assert_not_called()


@pytest.mark.parametrize("code, reason", [
    ("int f(int **p){return p[0][0];}", "multi-level pointers"),
    ("long f(long x){return x;}", "declarator or type"),
    ("int f(char *p){int *q=(int *)p;return *q;}", "incompatible pointer cast"),
    ("#include <stdlib.h>\nint f(void){char *p=malloc(8);free(p);free(p);return 0;}", "use after free"),
    ("#include <stdlib.h>\nint f(char *q){char *p=malloc(8);p=q;return *p;}", "heap-allocated"),
    ("int f(int i){return i++ + i++;}", "unsequenced"),
    ("int f(char *p,char *q){char *r=p;r=q;return *r;}", "unrelated buffers"),
    ("int f(const char *p){*p=1;return 0;}", "read-only"),
    ("int f(void){return external(42);}", "unsupported call"),
    ("int f(void){again: goto again;}", "forward jump"),
    ("int f(int n){switch(n){while(n>0){case 1: n--;}}}", "switch"),
    ("#include <no_such_header_anywhere.h>\nint f(void){return 1;}", "system header"),
    ("int f(int x){return x;} int f(int x){return 1;}", "duplicate function"),
    ("int f(int); unsigned f(int x){return 1;}", "incompatible declaration"),
    ("int f(void){char a[4000000];return 0;}", "stack budget"),
    ("int f(void){return ;}", "return type"),
])
def test_unsupported_input_fails_without_publishing(tmp_path, code, reason):
    out = tmp_path / "out"
    with pytest.raises(CRustError, match=reason):
        migrate(source(tmp_path, code), out, build=False)
    assert not out.exists()


def test_escaping_local_header_rejected(tmp_path):
    root = tmp_path / "src"
    root.mkdir()
    source(tmp_path, "int outside(void);", "external.h")
    path = source(root, '#include "../external.h"\nint f(void){return 1;}')
    with pytest.raises(CRustError, match="include"):
        migrate(path, tmp_path / "out", build=False)


@LIVE
def test_multifile_program_and_loop_control(tmp_path):
    source(tmp_path, "unsigned sum(int);", "sum.h")
    source(tmp_path, """#include "sum.h"
unsigned sum(int n) {
    unsigned total = 0xffffffffu;
    for (int i = 0; i < n; i++) {
        if (i == 2) continue;
        if (i > 8) break;
        total += i;
    }
    return total;
}""", "sum.c")
    source(tmp_path, """#include "sum.h"
#include <stdio.h>
int main(void) { printf("%u\\n", sum(20)); return 0; }""")
    out = tmp_path / "crate"
    assert main(["c-rust", str(tmp_path), "--compare", "--trusted", "--out", str(out)]) == 0
    assert (out / "src/main.rs").is_file()
    assert json.loads((out / "report.json").read_text())["comparison"]["exit"] == 0


@LIVE
def test_byte_tables_forward_jump_and_overlapping_copy(tmp_path):
    unit = source(tmp_path, r'''#include <string.h>
#include <stdio.h>
static char *words[2] = {"\377hello", "ab"};
int main(void) {
    char data[12] = "";
    char *word;
    int i = 0;
    do {
        switch (i) {
        case 0: word = words[0]; break;
        default: word = words[1]; break;
        }
        if ((unsigned char)word[0] == 255) {
            memcpy(data, word+1, strlen(word));
            goto found;
        }
        ++i;
    } while (i < 2);
    return 1;
found:
    memmove(data+1, data, 4);
    printf("%d %d\n", data[1], data[4]);
    return 0;
}''')
    assert migrate(unit, tmp_path / "out", compare=True, trusted=True)["status"] == "tested-only"


@LIVE
def test_original_test_driver_and_cargo(tmp_path):
    out = tmp_path / "out"
    report = migrate(EXAMPLE, out, tests=EXAMPLE / "tests/check.c", trusted=True)
    assert report["kind"] == "library" and report["status"] == "tested-only"
    assert (out / "tests/original.rs").is_file()
    if shutil.which("cargo"):
        subprocess.run(["cargo", "test", "--offline", "--quiet"], cwd=out, env=msvc_rust_env(), check=True, timeout=90)


@LIVE
def test_mismatches_and_equal_crashes_cannot_pass(tmp_path):
    unit = source(tmp_path, 'int main(void){return 0;}')
    out = tmp_path / "out"
    with patch("compiler_pipeline.c_rust.observe", side_effect=[(0, b"one", b""), (0, b"two", b"")]):
        with pytest.raises(CRustError, match="stdout"):
            migrate(unit, out, trusted=True, compare=True)
    assert not out.exists()
    with patch("compiler_pipeline.c_rust.observe", return_value=(0xC0000005, b"", b"")):
        with pytest.raises(CRustError, match="crashed"):
            migrate(unit, out, trusted=True, compare=True)
    assert not out.exists()
    report = migrate(source(tmp_path, "int main(void){return 3;}"), out, trusted=True, compare=True)
    assert report["comparison"]["exit"] == 3


@LIVE
def test_seeded_differential_batch(tmp_path):
    assert batch(20, 26) == batch(20, 26) != batch(21, 27)
    assert main(["c-rust", "--random", "20:26", "--trusted", "--out", str(tmp_path / "crate")]) == 0


def test_c_rust_report_schema_valid(tmp_path):
    report = migrate(EXAMPLE, tmp_path / "out", build=False)
    assert validate_against_schema(report, "c-rust-v1") == []
    assert report["c_abi"] is False
    assert all(f["verification"] == "unverified" for f in report["functions"].values())


@LIVE
def test_crc32_and_base64(tmp_path):
    unit = source(tmp_path, r'''#include <stdint.h>
#include <stdio.h>
#include <string.h>

static const uint8_t B64[64] = {
    'A','B','C','D','E','F','G','H','I','J','K','L','M','N','O','P',
    'Q','R','S','T','U','V','W','X','Y','Z','a','b','c','d','e','f',
    'g','h','i','j','k','l','m','n','o','p','q','r','s','t','u','v',
    'w','x','y','z','0','1','2','3','4','5','6','7','8','9','+','/'
};

static int b64_encode(const uint8_t *src, int len, char *dst, int cap) {
    int out = 0;
    for (int i = 0; i < len; i += 3) {
        uint32_t v = ((uint32_t)src[i]) << 16;
        if (i + 1 < len) v |= ((uint32_t)src[i + 1]) << 8;
        if (i + 2 < len) v |= (uint32_t)src[i + 2];
        if (out + 4 > cap) return -1;
        dst[out++] = (char)B64[(v >> 18) & 63u];
        dst[out++] = (char)B64[(v >> 12) & 63u];
        dst[out++] = (i + 1 < len) ? (char)B64[(v >> 6) & 63u] : '=';
        dst[out++] = (i + 2 < len) ? (char)B64[v & 63u] : '=';
    }
    return out;
}

static uint32_t crc32(const uint8_t *data, size_t n) {
    uint32_t crc = 0xffffffffu;
    for (size_t i = 0; i < n; i++) {
        crc ^= (uint32_t)data[i];
        for (int b = 0; b < 8; b++) {
            uint32_t mask = (crc & 1u) ? 0xedb88320u : 0u;
            crc = (crc >> 1) ^ mask;
        }
    }
    return ~crc;
}

int main(void) {
    const uint8_t msg[5] = {'h','e','l','l','o'};
    char enc[16] = {0};
    int n = b64_encode(msg, 5, enc, 16);
    printf("%d %s %08x\n", n, enc, crc32(msg, 5));
    return 0;
}''')
    report = migrate(unit, tmp_path / "out", compare=True, trusted=True)
    assert report["status"] == "tested-only"
    assert validate_against_schema(report, "c-rust-v1") == []


@LIVE
def test_structs_enums_ctype_and_string_scanner(tmp_path):
    unit = source(tmp_path, r'''#include <ctype.h>
#include <stdio.h>
#include <string.h>

typedef enum { TOK_ERR = 0, TOK_KV = 1, TOK_SEC = 2, TOK_SKIP = 3 } TokKind;
typedef struct { TokKind kind; char key[16]; char val[16]; } Entry;

static TokKind scan_line(const char *line, Entry *out) {
    memset(out, 0, sizeof(*out));
    const char *p = line;
    while (*p != 0 && isspace((unsigned char)*p)) p++;
    switch (*p) {
    case '\0':
    case ';':
    case '#':
        out->kind = TOK_SKIP;
        return TOK_SKIP;
    case '[': {
        int k = 0;
        p++;
        while (*p != 0 && *p != ']' && k < 15) out->key[k++] = *p++;
        out->kind = TOK_SEC;
        return TOK_SEC;
    }
    default: {
        int k = 0;
        while (*p != 0 && *p != '=' && k < 15) {
            out->key[k++] = (char)tolower((unsigned char)*p);
            p++;
        }
        if (*p != '=') return TOK_ERR;
        p++;
        int v = 0;
        while (*p != 0 && v < 15) out->val[v++] = *p++;
        out->kind = TOK_KV;
        return TOK_KV;
    }
    }
}

int main(void) {
    Entry e;
    TokKind k1 = scan_line("  [sec]", &e);
    printf("%d %s\n", (int)k1, e.key);
    TokKind k2 = scan_line("Host=Local", &e);
    printf("%d %s %s %d\n", (int)k2, e.key, e.val, strcmp(e.key, "host"));
    TokKind k3 = scan_line("  # comment", &e);
    printf("%d\n", (int)k3);
    return 0;
}''')
    report = migrate(unit, tmp_path / "out", compare=True, trusted=True)
    assert report["status"] == "tested-only"
    assert report["structs"] == ["Entry"]
    assert "TOK_KV" in report["enums"]


@LIVE
def test_floats_math_and_scoped_heap_vec(tmp_path):
    unit = source(tmp_path, r'''#include <math.h>
#include <stdio.h>
#include <stdlib.h>

typedef struct { double mean; double stdev; } Stats;

static Stats compute_stats(const double *xs, int n) {
    double *tmp = (double *)calloc((size_t)n, sizeof(double));
    double sum = 0.0;
    for (int i = 0; i < n; i++) {
        tmp[i] = xs[i];
        sum += tmp[i];
    }
    double mean = sum / (double)n;
    double var = 0.0;
    for (int i = 0; i < n; i++) {
        double d = tmp[i] - mean;
        var += d * d;
    }
    free(tmp);
    Stats s = { .mean = mean, .stdev = sqrt(var / (double)n) };
    return s;
}

int main(void) {
    double xs[4] = {2.0, 4.0, 4.0, 4.0};
    Stats s = compute_stats(xs, 4);
    printf("%.3f %.3f %.1f\n", s.mean, s.stdev, fabs(-3.5));
    return 0;
}''')
    report = migrate(unit, tmp_path / "out", compare=True, trusted=True)
    assert report["status"] == "tested-only"
    assert "HeapBuf<f64>" in (tmp_path / "out/src/lib.rs" if report["kind"] == "library" else tmp_path / "out/src/main.rs").read_text()


@LIVE
def test_recursive_quicksort_and_binary_search(tmp_path):
    unit = source(tmp_path, r'''#include <stdio.h>

static void qsort_int(int *a, int lo, int hi) {
    if (lo >= hi) return;
    int pivot = a[(lo + hi) / 2];
    int i = lo, j = hi;
    while (i <= j) {
        while (a[i] < pivot) i++;
        while (a[j] > pivot) j--;
        if (i <= j) {
            int t = a[i]; a[i] = a[j]; a[j] = t;
            i++; j--;
        }
    }
    if (lo < j) qsort_int(a, lo, j);
    if (i < hi) qsort_int(a, i, hi);
}

static int bsearch_int(const int *a, int lo, int hi, int target) {
    if (lo > hi) return -1;
    int mid = lo + (hi - lo) / 2;
    if (a[mid] == target) return mid;
    if (target < a[mid]) return bsearch_int(a, lo, mid - 1, target);
    return bsearch_int(a, mid + 1, hi, target);
}

int main(void) {
    int a[8] = {42, -5, 17, 0, 99, 17, 3, -100};
    qsort_int(a, 0, 7);
    for (int i = 0; i < 8; i++) printf("%d ", a[i]);
    printf("pos=%d miss=%d\n", bsearch_int(a, 0, 7, 42), bsearch_int(a, 0, 7, 8));
    return 0;
}''')
    report = migrate(unit, tmp_path / "out", compare=True, trusted=True)
    assert report["status"] == "tested-only"


@LIVE
def test_c_abi_strangler_bridge(tmp_path):
    out = tmp_path / "crate"
    report = migrate(EXAMPLE, out, c_abi=True, build=True)
    assert report["status"] == "compiled"
    assert report["c_abi"] is True
    assert "#![forbid(unsafe_code)]" in (out / "src/lib.rs").read_text()
    assert (out / "ffi/Cargo.toml").is_file()
    assert (out / "ffi/src/lib.rs").is_file()
    assert (out / "include/migrated.h").is_file()
    # End-to-end link with an unmigrated C caller using MSVC cl.exe (on Windows) or gcc/clang (on POSIX).
    caller = source(tmp_path, r'''#include "migrated.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
int main(void) {
    unsigned char src[4] = {0, 15, 128, 255};
    unsigned char dst[8] = {0};
    assert(encode(src, 4, dst, 8) == 8);
    assert(memcmp(dst, "000f80ff", 8) == 0);
    printf("bridge %u\n", byte_sum(src, 4));
    return 0;
}''', "caller.c")
    rustc = shutil.which("rustc")
    env = msvc_rust_env()
    subprocess.run([rustc, "--edition=2021", "--crate-type=rlib", "--crate-name=migrated",
                    str(out / "src/lib.rs"), "-o", str(tmp_path / "libmigrated.rlib")],
                   env=env, check=True, timeout=60)
    lib_path = tmp_path / ("migrated_ffi.lib" if env else "libmigrated_ffi.a")
    subprocess.run([rustc, "--edition=2021", "--crate-type=staticlib", "--crate-name=migrated_ffi",
                    str(out / "ffi/src/lib.rs"), "--extern", f"migrated={tmp_path / 'libmigrated.rlib'}",
                    "-o", str(lib_path)], env=env, check=True, timeout=60)
    exe = tmp_path / ("caller.exe" if env else "caller")
    if env:
        cl = Path(env["PATH"].split(";")[0]) / "cl.exe"
        if cl.is_file():
            subprocess.run([str(cl), "/nologo", f"/I{out / 'include'}", str(caller), str(lib_path),
                            f"/Fe:{exe}", "/link", "kernel32.lib", "ntdll.lib", "userenv.lib",
                            "ws2_32.lib", "dbghelp.lib", "bcrypt.lib", "advapi32.lib", "synchronization.lib"],
                           env=env, cwd=tmp_path, check=True, timeout=60)
            res = subprocess.run([str(exe)], capture_output=True, text=True, check=True, timeout=20)
            assert res.stdout.strip() == "bridge 398"
    else:
        cc = shutil.which("gcc") or shutil.which("clang")
        subprocess.run([cc, f"-I{out / 'include'}", str(caller), str(lib_path),
                        "-lpthread", "-ldl", "-lm", "-o", str(exe)],
                       check=True, timeout=60)
        res = subprocess.run([str(exe)], capture_output=True, text=True, check=True, timeout=20)
        assert res.stdout.strip() == "bridge 398"


@LIVE
@pytest.mark.upstream_checkout
@pytest.mark.skipif(not (ROOT / "benchmark-cache/smaz/smaz.c").is_file(), reason="pinned smaz not cached")
def test_pinned_smaz_93_vectors(tmp_path):
    from benchmarks.real_codebases.smaz_rust import replay
    count, report = replay(ROOT / "benchmark-cache/smaz/smaz.c", tmp_path / "smaz-crate", trusted=True)
    assert count == 93
    assert report["status"] == "tested-only"
    assert validate_against_schema(report, "c-rust-v1") == []
    assert "#![forbid(unsafe_code)]" in (tmp_path / "smaz-crate/src/lib.rs").read_text()


@LIVE
def test_c2rust_builtins_and_overflow_safe_rust(tmp_path):
    path = source(tmp_path, r'''#include <stdint.h>
#include <stdio.h>
int main(void) {
    unsigned int x = 0x00F01000u;
    int ov_out = 0;
    int ov1 = __builtin_add_overflow(2000000000, 2000000000, &ov_out);
    int sub_out = 0;
    int ov2 = __builtin_sub_overflow(10, 3, &sub_out);
    int mul_out = 0;
    int ov3 = __builtin_mul_overflow(100000, 100000, &mul_out);
    printf("%d %d %d %d %d %u %llu\n",
           __builtin_clz(x), __builtin_ctz(x), __builtin_popcount(x),
           __builtin_ffs(0), __builtin_ffs(8),
           __builtin_bswap32(0x12345678u),
           (unsigned long long)__builtin_bswap64(0x0102030405060708ULL));
    printf("%d %d %d %d %d %d\n",
           ov1, ov2, sub_out, ov3,
           __builtin_expect(42, 42),
           __builtin_signbit(-0.0));
    return 0;
}''', "builtins.c")
    out = tmp_path / "out"
    rep = migrate(path, out, compare=True, trusted=True)
    assert rep["status"] == "tested-only"
    assert rep["comparison"]["exit"] == 0
    assert "#![forbid(unsafe_code)]" in (out / "src/main.rs").read_text()


@LIVE
def test_structured_switch_fallthrough_and_conditional_break(tmp_path):
    path = source(tmp_path, r'''#include <stdio.h>
int tail_hash(int len) {
    int h = 0;
    switch (len) {
        case 3: h += 100;
        case 2: h += 10;
        case 1: h += 1;
            break;
        default: h = -1;
            break;
    }
    return h;
}
int cond_break_and_default_first(int x, int flag) {
    int r = 0;
    switch (x) {
        default: r += 1000; break;
        case 1:
            r += 1;
            if (flag) break;
            r += 2;
        case 2:
            r += 4;
            break;
    }
    return r;
}
int switch_in_loop(int n) {
    int total = 0;
    for (int i = 0; i < n; i++) {
        switch (i) {
            case 2: continue;
            case 4: break;
            default: total += i;
        }
        total += 100;
    }
    return total;
}
int main(void) {
    printf("%d %d %d %d\n", tail_hash(3), tail_hash(2), tail_hash(1), tail_hash(9));
    printf("%d %d %d %d\n",
           cond_break_and_default_first(1, 1),
           cond_break_and_default_first(1, 0),
           cond_break_and_default_first(2, 0),
           cond_break_and_default_first(9, 0));
    printf("%d\n", switch_in_loop(6));
    return 0;
}''', "switches.c")
    out = tmp_path / "out"
    rep = migrate(path, out, compare=True, trusted=True)
    assert rep["status"] == "tested-only"
    assert rep["comparison"]["exit"] == 0
    assert "#![forbid(unsafe_code)]" in (out / "src/main.rs").read_text()


@LIVE
def test_expanded_libc_string_stdlib_math_and_probe(tmp_path):
    path = source(tmp_path, r'''#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int main(void) {
    char buf[64];
    strcpy(buf, "hi");
    strcat(buf, "-");
    strncat(buf, "world!!", 5);
    puts(buf);
    const char *hit = strstr(buf, "wor");
    printf("%d %llu %llu %c\n",
           hit != NULL ? (int)(hit - buf) : -1,
           (unsigned long long)strspn("123abc", "0123456789"),
           (unsigned long long)strcspn("abc9xy", "0123456789"),
           *strpbrk("abc9xy", "0123456789"));
    printf("%d %lld %ld %llu\n",
           atoi("  -42x"), atoll("123456"), strtol("0x1a", NULL, 0),
           (unsigned long long)strtoul("255", NULL, 10));
    int *arr = (int *)calloc(2, sizeof(int));
    arr[0] = 7;
    arr[1] = 8;
    arr = (int *)realloc(arr, 4 * sizeof(int));
    arr[2] = 9;
    printf("%d %d %d %d\n", arr[0], arr[1], arr[2], arr[3]);
    free(arr);
    printf("%.3f %.3f %.3f %.3f %.3f\n",
           fmod(7.5, 2.0), hypot(3.0, 4.0), atan2(0.0, 1.0), copysign(2.0, -5.0), cbrt(27.0));
    char out_s[32];
    int wn = sprintf(out_s, "%s:%d", "ok", 99);
    printf("%d %s\n", wn, out_s);
    return 0;
}''', "libc_ext.c")
    out = tmp_path / "out"
    rep = migrate(path, out, compare=True, trusted=True)
    assert rep["status"] == "tested-only"
    assert rep["comparison"]["exit"] == 0

    probe = ROOT / "validation/probes/cases/c_float.c"
    p_out = tmp_path / "probe_out"
    p_rep = migrate(probe, p_out, compare=True, trusted=True)
    assert p_rep["status"] == "tested-only"
    assert p_rep["comparison"]["exit"] == 0


CASES = sorted([*(ROOT / "benchmarks/c_rust_new").glob("*.c"), *(ROOT / "tests/fixtures/c_rust").glob("*.c")])


@LIVE
@pytest.mark.parametrize("part", range(4))
def test_whole_programs_match_gcc(tmp_path, part):
    for path in CASES[part::4]:
        report = migrate(path, tmp_path / path.stem, compare=True, trusted=True, frontend="pycparser")
        assert report["status"] == "tested-only", path.name
        assert "#![forbid(unsafe_code)]" in (tmp_path / path.stem / "src/main.rs").read_text(encoding="utf-8")


NODE = "#include <stdlib.h>\nstruct n{int v;struct n *next;};\nstruct v{int *d;};\nint next(void);\n"


@pytest.mark.parametrize("code, reason", [
    ("int f(struct n **p){ struct n **q = p; q = &(*q)->next; return (*q)->v; }", "unrelated buffers"),
    ("int f(int **out){ *out = malloc(4); return 0; }", "block|buffer"),
    ("static void fill(struct v *s){ s->d = malloc(8); }\nint f(void){ struct v a = {0}; fill(&a); int *p = a.d; fill(&a); return p[0]; }",
     "may point into a block"),
    ("int f(void){ struct v a; a.d = malloc(8); struct v b = a; return b.d[0]; }", "two owners"),
    ("static int f(const void *p){ return *(const unsigned char *)p; }\nint g(void){ int a = 5; char b = 'x'; return f(&a) + f(&b); }",
     "used as char \\* and as i32 \\*"),
    ("#include <string.h>\nstatic void swap(void *a, void *b, size_t n){ unsigned char t[32]; memcpy(t, a, n); memcpy(a, b, n); memcpy(b, t, n); }\n"
     "int g(void){ int x = 1, y = 2; swap(&x, &y, sizeof x); return x; }", "incompatible element types"),
    ("static int asks(const int *p){ return p == NULL; }\nint g(void){ return asks(NULL); }", "compares with NULL"),
    ("#include <stdio.h>\nint f(FILE *in){ return fgetc(in); }", "files"),
    ("#include <errno.h>\n#include <math.h>\nint f(double x){ errno = 0; x = log(x); return errno; }", "errno after log"),
    ("static int *g(int *a, int *b){ return a[0] ? a : b; }", "incompatible origins"),
    ("struct w{int c;int a[2];};\nint f(struct w *p){ int *a = p->a; int *c = &p->c; a[0] = 1; a = c; return *a; }", "unrelated buffers"),
])
def test_pointers_without_a_known_owner_are_refused(tmp_path, code, reason):
    with pytest.raises(CRustError, match=reason):
        migrate(source(tmp_path, NODE + code), tmp_path / "out", build=False)


def test_file_scope_state_is_refused_across_the_c_abi(tmp_path):
    with pytest.raises(CRustError, match="--c-abi cannot expose bump"):
        migrate(source(tmp_path, "static int n;\nint bump(void){return ++n;}"), tmp_path / "out", build=False, c_abi=True)


def test_error_names_the_line_after_directives_and_headers(tmp_path):
    source(tmp_path, "#ifndef H\n#define H\nint g(int);\n\nint h(int);\n#endif\n", "h.h")
    path = source(tmp_path, '#include <stdio.h>\n#include "h.h"\n#define X(a) \\\n  (a)\n/* two\nlines */\nlong f(long x){return x;}\n')
    with pytest.raises(CRustError, match=r"unit\.c:7:"):
        migrate(path, tmp_path / "out", build=False, frontend="pycparser")


@LIVE
def test_a_freed_node_and_a_moved_block_stop_the_program(tmp_path):
    for i, body in enumerate(("struct n *a = calloc(1, sizeof *a); struct n *b = a; free(a); return b->v;",
                              "struct v a = {0}; a.d = calloc(2, 4); int *t = a.d; free(t); return a.d[0];")):
        head = NODE.replace("int next(void);\n", "")
        migrate(source(tmp_path, f"{head}int main(void){{ {body} }}"), tmp_path / f"out{i}", frontend="pycparser")
        run = subprocess.run(["cargo", "run", "-q"], cwd=tmp_path / f"out{i}", capture_output=True, text=True, env=msvc_rust_env())
        assert run.returncode == 101 and "panicked" in run.stderr


FLAT = sorted((ROOT / "tests/fixtures/c_rust_flat").glob("*.c"))


@LIVE
@pytest.mark.parametrize("part", range(4))
def test_flat_memory_programs_match_gcc(tmp_path, part):
    for path in [*FLAT, *CASES][part::4]:
        out = tmp_path / path.parent.name / path.stem
        report = migrate(path, out, compare=True, trusted=True, memory="flat")
        assert (report["status"], report["memory"]) == ("tested-only", "flat"), path.name
        assert validate_against_schema(report, "c-rust-v1") == []
        assert "#![forbid(unsafe_code)]" in (out / "src/main.rs").read_text(encoding="utf-8")


@LIVE
def test_flat_memory_library_with_a_driver(tmp_path):
    library = source(tmp_path, "#include <stdlib.h>\nint count; static char zeros[100]; const char *last = \"none\";\n"
                     "void *keep(void **slot, size_t n) { count++; *slot = malloc(n); return *slot; }\nchar *text(void) { return zeros; }\n", "lib.c")
    driver = source(tmp_path, "#include <stdio.h>\n#include <stdlib.h>\nextern int count; extern const char *last;\n"
                    "void *keep(void **slot, size_t n); char *text(void); static int own[5]; static const char *name = \"driver\";\n"
                    "int main(void) { void *p; int *q = keep(&p, 8); q[1] = 7; text()[3] = 'x'; own[4] = 9;\n"
                    'printf("%d %d %s %s %d %d\\n", count, ((int *)p)[1], last, name, own[4], text()[3]); free(p); return 0; }\n', "drv.c")
    assert migrate(library, tmp_path / "out", tests=driver, trusted=True, memory="flat")["status"] == "tested-only"


@pytest.mark.parametrize("code, reason", [
    ("struct __attribute__((packed)) P { char c; int i; };\nint f(void) { return sizeof(struct P); }", "unit.c:1: attribute packed"),
    ("int f(void) { long double x = 1; return x; }", "long double"),
    ("int nope(int);\nint f(void) { return nope(1); }", "nope is used but not defined"),
    ("struct s { char c; int b : 3; };\nint f(struct s *p) { return p->b; }", "compilers place it differently"),
    ("int f(void) { return drand48(); }", "unsupported call drand48"),
    ("#include <math.h>\nint f(int *p) { return *p + q; }", "q is not a constant|unknown"),
])
def test_flat_memory_refusals(tmp_path, code, reason):
    with pytest.raises(CRustError, match=reason):
        migrate(source(tmp_path, code), tmp_path / "out", build=False, memory="flat")


@LIVE
@pytest.mark.parametrize("code, reason", [
    ("int *p = malloc(4); free(p); free(p);", "not a live block"),
    ("int *p = 0; return *p;", "null pointer"),
    ("volatile int one = 1; int i = 2147483647; i += one; return i > 0;", "overflow"),
    ("int (*f)(int) = (int (*)(int))other; return f(1);", "pointer of another type"),
])
def test_flat_memory_stops_where_c_is_undefined(tmp_path, code, reason):
    from compiler_pipeline.c_rust import _rust
    path = source(tmp_path, "#include <stdlib.h>\nstatic double other(double x) { return x; }\nint main(void) { " + code + " return 0; }")
    migrate(path, tmp_path / "out", build=False, memory="flat")
    done = subprocess.run([str(_rust(tmp_path / "out", {"src/main.rs": ""}))], capture_output=True, text=True, timeout=60)
    assert done.returncode == 101 and reason in done.stderr


def test_stringify_and_line_of_a_macro_call_over_several_lines():
    from compiler_pipeline.c_rust.project import Preprocessor
    pre = Preprocessor()
    pre.keep_lines = True
    out = pre.process('#define S(x) #x __LINE__\nS(a   +\n  "b\\n" - c)\nend\n')
    assert out.split("\n")[1:4] == ['"a + \\"b\\\\n\\" - c" __LINE__', "", "end"]


@LIVE
def test_definite_assignment_compiles_with_zero_e0381_retries(tmp_path):
    """Conditional/loop/switch-assigned locals and borrowed pointers compile on the first rustc pass."""
    import compiler_pipeline.c_rust as c_rust_mod
    assert not hasattr(c_rust_mod, "_give_values")
    code = """
#include <stdio.h>
static int cond_init(int flag, int k, const int *arr, int n) {
    int x;
    if (flag) {
        x = 10;
    }
    int s;
    switch (k) {
        case 0: s = 1;
        case 1: s = 2; break;
        default: s = 3; break;
    }
    int found;
    const int *p;
    for (int i = 0; i < n; i++) {
        if (arr[i] == k) {
            found = i;
            p = &arr[i];
            break;
        }
    }
    int out = s;
    if (flag) out += x;
    if (k == 2 && n > 0) out += found + *p;
    return out;
}
int main(void) {
    int a[4] = {5, 9, 2, 7};
    printf("%d %d\\n", cond_init(1, 2, a, 4), cond_init(0, 0, a, 4));
    return 0;
}
"""
    report = migrate(source(tmp_path, code), tmp_path / "out", compare=True, trusted=True)
    assert report["status"] == "tested-only"
    assert report["rustc_e0381_retries"] == 0
    assert set(report["unset_variables"]) >= {"x", "s", "found", "p"}
    rs = (tmp_path / "out" / "src" / "main.rs").read_text(encoding="utf-8")
    assert "#![forbid(unsafe_code)]" in rs


@LIVE
def test_braced_string_array_init_and_readonly_field_slice_snapshot(tmp_path):
    code = """
#include <stdio.h>
#include <string.h>
#include <memory.h>
typedef struct {
    unsigned char data[8];
    unsigned int acc;
} Ctx;
static void fold(Ctx *ctx, const unsigned char block[]) {
    for (int i = 0; i < 4; i++) ctx->acc += block[i];
}
static void step(Ctx *ctx) {
    fold(ctx, ctx->data);
}
int main(void) {
    char msg[] = {"abc"};
    unsigned char table[2][8] = {{"Key"}, {"Wiki"}};
    Ctx ctx;
    memset(ctx.data, 0, sizeof(ctx.data));
    memcpy(ctx.data, msg, strlen(msg));
    ctx.acc = 0;
    step(&ctx);
    printf("%u %zu %zu\\n", ctx.acc, strlen((const char *)table[0]), strlen((const char *)table[1]));
    return 0;
}
"""
    report = migrate(source(tmp_path, code), tmp_path / "out", compare=True, trusted=True)
    assert report["status"] == "tested-only"
    assert "#![forbid(unsafe_code)]" in (tmp_path / "out" / "src" / "main.rs").read_text(encoding="utf-8")
