"""C-to-Rust unit, differential and Cargo integration tests."""
import json
from pathlib import Path
import shutil
import subprocess
from unittest.mock import patch

import pytest

from compiler_pipeline.c_rust import CRustError, migrate
from compiler_pipeline.c_rust.cli import batch
from migrator import main

pytest.importorskip("pycparser", minversion="3.0")
ROOT = Path(__file__).resolve().parent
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
    ("int f(int *p){return p[0];}", "byte pointers"),
    ("int f(char *p,char *q){char *r=p;r=q;return *r;}", "unrelated buffers"),
    ("int f(const char *p){*p=1;return 0;}", "read-only"),
    ("int f(void){return external(42);}", "unsupported call"),
    ("int f(void){again: goto again;}", "forward jump"),
    ("int f(int n){switch(n){case 1:n++;default:return n;}}", "fallthrough"),
    ("#include <unknown.h>\nint f(void){return 1;}", "system header"),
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
        subprocess.run(["cargo", "test", "--offline", "--quiet"], cwd=out, check=True, timeout=90)


@LIVE
def test_mismatch_and_equal_failures_cannot_pass(tmp_path):
    unit = source(tmp_path, 'int main(void){return 0;}')
    out = tmp_path / "out"
    with patch("compiler_pipeline.c_rust._observe", side_effect=[(0, b"one", b""), (0, b"two", b"")]):
        with pytest.raises(CRustError, match="stdout"):
            migrate(unit, out, trusted=True, compare=True)
    assert not out.exists()
    with pytest.raises(CRustError, match="expected success"):
        migrate(source(tmp_path, "int main(void){return 3;}"), out, trusted=True, compare=True)
    assert not out.exists()


@LIVE
def test_seeded_differential_batch(tmp_path):
    assert batch(20, 26) == batch(20, 26) != batch(21, 27)
    assert main(["c-rust", "--random", "20:26", "--trusted", "--out", str(tmp_path / "crate")]) == 0
