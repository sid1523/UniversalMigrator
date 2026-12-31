"""Phase 7.4 tests: py_direct stdlib coverage across JavaScript, Rust 2021, and C++17."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from compiler_pipeline.native_tools import msvc_rust_env
from compiler_pipeline.py_direct import TARGETS, translate

NODE = shutil.which("node")
RUSTC = shutil.which("rustc")
GPP = shutil.which("g++")


def _run_target(source: str, target: str) -> subprocess.CompletedProcess[str]:
    code = translate(source, target)
    with tempfile.TemporaryDirectory(prefix=f"umig-py74-{target}-") as tmp:
        d = Path(tmp)
        if target == "javascript":
            p = d / "prog.js"
            p.write_text(code, encoding="utf-8")
            return subprocess.run([NODE, str(p)], capture_output=True, text=True, encoding="utf-8", timeout=20, check=False)
        if target == "rust":
            src = d / "prog.rs"
            exe = d / ("prog.exe" if sys.platform == "win32" else "prog")
            src.write_text(code, encoding="utf-8")
            build = subprocess.run(
                [RUSTC, "--edition=2021", "-C", "debuginfo=0", str(src), "-o", str(exe)],
                capture_output=True, text=True, encoding="utf-8", timeout=60, env=msvc_rust_env(), check=False,
            )
            if build.returncode != 0:
                raise AssertionError(f"rustc failed:\n{build.stderr}")
            return subprocess.run([str(exe)], capture_output=True, text=True, encoding="utf-8", timeout=20, check=False)
        if target == "cpp":
            src = d / "prog.cpp"
            exe = d / ("prog.exe" if sys.platform == "win32" else "prog")
            src.write_text(code, encoding="utf-8")
            build = subprocess.run(
                [GPP, "-std=c++17", "-O0", str(src), "-o", str(exe)],
                capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
            )
            if build.returncode != 0:
                raise AssertionError(f"g++ failed:\n{build.stderr}")
            return subprocess.run([str(exe)], capture_output=True, text=True, encoding="utf-8", timeout=20, check=False)
        raise AssertionError(f"unexpected target: {target}")


def _enabled_targets() -> tuple[str, ...]:
    out = []
    if NODE:
        out.append("javascript")
    if RUSTC:
        out.append("rust")
    if GPP:
        out.append("cpp")
    return tuple(out)


class TestPyDirectStdlib(unittest.TestCase):
    def assertAllTargetsMatch(self, source: str) -> None:  # noqa: N802
        targets = _enabled_targets()
        self.assertTrue(targets, "at least one target runtime is required")
        with ThreadPoolExecutor(max_workers=len(targets) + 1) as pool:
            py_fut = pool.submit(
                subprocess.run,
                [sys.executable, "-X", "utf8", "-c", source],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )
            tgt_futs = {t: pool.submit(_run_target, source, t) for t in targets}
            py = py_fut.result()
            self.assertEqual(py.returncode, 0, f"CPython failed:\n{py.stderr}")
            for target in targets:
                got = tgt_futs[target].result()
                with self.subTest(target=target):
                    self.assertEqual(
                        (got.returncode, got.stdout, got.stderr),
                        (py.returncode, py.stdout, py.stderr),
                        f"target={target} mismatch\nCPython: {py.stdout!r}\n{target}: rc={got.returncode} out={got.stdout!r} err={got.stderr!r}",
                    )

    def test_targets_registered(self) -> None:
        for t in ("javascript", "typescript", "rust", "cpp"):
            self.assertIn(t, TARGETS)

    def test_itertools_prelude_all_targets(self) -> None:
        self.assertAllTargetsMatch(
            """
import itertools
print(list(itertools.combinations([1, 2, 3, 4], 2)))
print(list(itertools.permutations([1, 2, 3], 2)))
print(list(itertools.pairwise([10, 20, 30, 40])))
print(list(itertools.product([1, 2], [3, 4])))
print(list(itertools.combinations_with_replacement([1, 2], 2)))
"""
        )

    def test_print_eval_order_all_targets(self) -> None:
        self.assertAllTargetsMatch(
            """
xs = [1, 2, 3]
print(xs, xs.pop(1))
print(xs)
"""
        )

    def test_total_ordering_and_intenum(self) -> None:
        self.assertAllTargetsMatch(
            """
from enum import IntEnum
from functools import total_ordering

class Priority(IntEnum):
    LOW = 1
    HIGH = 5

print(Priority.LOW.name, Priority.LOW.value, Priority.LOW < Priority.HIGH, str(Priority.HIGH))

@total_ordering
class Version:
    def __init__(self, n: int) -> None:
        self.n = n
    def __eq__(self, other: object) -> bool:
        return isinstance(other, Version) and self.n == other.n
    def __lt__(self, other: "Version") -> bool:
        return self.n < other.n

a = Version(1)
b = Version(2)
print(a < b, a <= b, a <= Version(1), b > a, b >= a, a >= Version(1))
"""
        )

    def test_base64_all_targets(self) -> None:
        self.assertAllTargetsMatch(
            """
import base64
for s in [b"", b"f", b"fo", b"foo", b"foob", b"fooba", b"foobar", b"hello world!\\n"]:
    enc = base64.b64encode(s)
    dec = base64.b64decode(enc)
    print(enc.decode("ascii"), dec == s)
raw = bytes([251, 255, 191, 239])
uenc = base64.urlsafe_b64encode(raw)
print(uenc.decode("ascii"), base64.urlsafe_b64decode(uenc) == raw)
"""
        )

    def test_hashlib_all_targets(self) -> None:
        self.assertAllTargetsMatch(
            """
import hashlib
for data in [b"", b"abc", b"The quick brown fox jumps over the lazy dog"]:
    print(hashlib.sha256(data).hexdigest())
    print(hashlib.sha1(data).hexdigest())
    print(hashlib.md5(data).hexdigest())
print(len(hashlib.sha256(b"x").digest()))
"""
        )

    def test_json_dumps_all_targets(self) -> None:
        self.assertAllTargetsMatch(
            """
import json
print(json.dumps("hello \\"world\\"\\n\\t\\\\"))
print(json.dumps(42), json.dumps(True), json.dumps(False), json.dumps(None))
print(json.dumps([1, 2, 3]))
print(json.dumps({"a": 1, "b": 2}))
print(json.dumps((1, "two", True)))
"""
        )

    def test_re_escape_all_targets(self) -> None:
        self.assertAllTargetsMatch(
            """
import re
print(re.escape("a.b+c*?(d)[e]{f}|g^h$i"))
print(re.escape("hello world"))
"""
        )


if __name__ == "__main__":
    unittest.main()
