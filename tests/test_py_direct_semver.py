"""Phase 7.6 verification: semver.Version using re.VERBOSE + named groups on py_direct (Rust 2021 & C++17)."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import pytest

from compiler_pipeline.native_tools import msvc_rust_env
from compiler_pipeline.py_direct import migrate

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "validation" / "corpus" / "python_semver" / "expected.json"

SEMVER_PY_DIRECT = r'''
import json
import re

_SEMVER_RE = re.compile(
    r"""
        ^
        (?P<major>0|[1-9]\d*)
        \.
        (?P<minor>0|[1-9]\d*)
        \.
        (?P<patch>0|[1-9]\d*)
        (?:-(?P<prerelease>(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?
        (?:\+(?P<build>[0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?
        $
    """,
    re.VERBOSE,
)

_SEMVER_OPT_RE = re.compile(
    r"""
        ^
        (?P<major>0|[1-9]\d*)
        (?:\.(?P<minor>0|[1-9]\d*))?
        (?:\.(?P<patch>0|[1-9]\d*))?
        (?:-(?P<prerelease>(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?
        (?:\+(?P<build>[0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?
        $
    """,
    re.VERBOSE,
)

def _all_digits(s: str) -> bool:
    if len(s) == 0:
        return False
    for ch in s:
        if ch < "0" or ch > "9":
            return False
    return True

def _cmp_int(a: int, b: int) -> int:
    if a < b:
        return -1
    if a > b:
        return 1
    return 0

def _cmp_str(a: str, b: str) -> int:
    if a < b:
        return -1
    if a > b:
        return 1
    return 0

def _cmp_pre_part(a: str, b: str) -> int:
    an = _all_digits(a)
    bn = _all_digits(b)
    if an and bn:
        return _cmp_int(int(a), int(b))
    if an:
        return -1
    if bn:
        return 1
    return _cmp_str(a, b)

def _bump_token(cur: str, has_cur: bool, token: str, pad_zero: bool) -> str:
    if not has_cur or cur == "":
        return token + ".1"
    parts = cur.split(".")
    last = parts[len(parts) - 1]
    if _all_digits(last):
        nxt = str(int(last) + 1)
        if pad_zero and len(last) > 1 and last[0] == "0":
            while len(nxt) < len(last):
                nxt = "0" + nxt
        parts[len(parts) - 1] = nxt
    else:
        parts.append("0")
    return ".".join(parts)

class Version:
    def __init__(self, major: int, minor: int = 0, patch: int = 0, has_pre: bool = False, pre: str = "", has_build: bool = False, build: str = "") -> None:
        if major < 0 or minor < 0 or patch < 0:
            raise ValueError("negative version part")
        self.major = major
        self.minor = minor
        self.patch = patch
        self.has_pre = has_pre
        self.pre = pre
        self.has_build = has_build
        self.build = build

    def __str__(self) -> str:
        out = str(self.major) + "." + str(self.minor) + "." + str(self.patch)
        if self.has_pre:
            out = out + "-" + self.pre
        if self.has_build:
            out = out + "+" + self.build
        return out

    def to_tuple_json(self) -> str:
        p = json.dumps(self.pre) if self.has_pre else "null"
        b = json.dumps(self.build) if self.has_build else "null"
        return "[" + str(self.major) + "," + str(self.minor) + "," + str(self.patch) + "," + p + "," + b + "]"

    def to_dict_json(self) -> str:
        p = json.dumps(self.pre) if self.has_pre else "null"
        b = json.dumps(self.build) if self.has_build else "null"
        return (
            '{"major":' + str(self.major)
            + ',"minor":' + str(self.minor)
            + ',"patch":' + str(self.patch)
            + ',"prerelease":' + p
            + ',"build":' + b + "}"
        )

    def compare(self, other: "Version") -> int:
        c = _cmp_int(self.major, other.major)
        if c != 0:
            return c
        c = _cmp_int(self.minor, other.minor)
        if c != 0:
            return c
        c = _cmp_int(self.patch, other.patch)
        if c != 0:
            return c
        if not self.has_pre and not other.has_pre:
            return 0
        if not self.has_pre:
            return 1
        if not other.has_pre:
            return -1
        xa = self.pre.split(".")
        xb = other.pre.split(".")
        lim = len(xa) if len(xa) < len(xb) else len(xb)
        for i in range(lim):
            pc = _cmp_pre_part(xa[i], xb[i])
            if pc != 0:
                return pc
        return _cmp_int(len(xa), len(xb))

    def bump_major(self) -> "Version":
        return Version(self.major + 1, 0, 0)

    def bump_minor(self) -> "Version":
        return Version(self.major, self.minor + 1, 0)

    def bump_patch(self) -> "Version":
        return Version(self.major, self.minor, self.patch + 1)

    def bump_prerelease(self, token: str = "rc") -> "Version":
        return Version(self.major, self.minor, self.patch, True, _bump_token(self.pre, self.has_pre, token, False))

    def bump_build(self, token: str = "build") -> "Version":
        return Version(self.major, self.minor, self.patch, self.has_pre, self.pre, True, _bump_token(self.build, self.has_build, token, True))

    def finalize_version(self) -> "Version":
        return Version(self.major, self.minor, self.patch)

    def next_version(self, part: str, prerelease_token: str = "rc") -> "Version":
        if part == "major":
            return self.bump_major()
        if part == "minor":
            return self.bump_minor()
        if part == "patch":
            if self.has_pre:
                return self.finalize_version()
            return self.bump_patch()
        if part == "prerelease":
            if self.has_pre and self.pre.split(".")[0] == prerelease_token:
                return self.bump_prerelease(prerelease_token)
            return self.bump_patch().bump_prerelease(prerelease_token)
        raise ValueError("invalid part")

    def matches(self, expr: str) -> bool:
        if expr.startswith(">="):
            return self.compare(parse_version(expr[2:], False)) >= 0
        if expr.startswith("<="):
            return self.compare(parse_version(expr[2:], False)) <= 0
        if expr.startswith("=="):
            return self.compare(parse_version(expr[2:], False)) == 0
        if expr.startswith("!="):
            return self.compare(parse_version(expr[2:], False)) != 0
        if expr.startswith(">"):
            return self.compare(parse_version(expr[1:], False)) > 0
        if expr.startswith("<"):
            return self.compare(parse_version(expr[1:], False)) < 0
        if expr.startswith("~="):
            raise ValueError("unsupported operator")
        return self.compare(parse_version(expr, False)) == 0

def parse_version(text: str, optional: bool) -> Version:
    pat = _SEMVER_OPT_RE if optional else _SEMVER_RE
    m = pat.match(text)
    if m is None:
        raise ValueError("not valid SemVer string")
    gd = m.groupdict("")
    maj = int(gd["major"])
    minor_s = gd["minor"]
    patch_s = gd["patch"]
    pre_s = gd["prerelease"]
    bld_s = gd["build"]
    minor = int(minor_s) if minor_s != "" else 0
    patch = int(patch_s) if patch_s != "" else 0
    return Version(maj, minor, patch, pre_s != "", pre_s, bld_s != "", bld_s)

def run_case(op: str, a: str, b: str) -> str:
    try:
        if op == "is_valid":
            try:
                _ = parse_version(a, False)
                return "true"
            except ValueError:
                return "false"
        if op == "parse":
            return parse_version(a, False).to_tuple_json()
        if op == "parse_str":
            return json.dumps(str(parse_version(a, False)))
        if op == "parse_dict":
            return parse_version(a, False).to_dict_json()
        if op == "parse_optional":
            return json.dumps(str(parse_version(a, True)))
        if op == "compare":
            return str(parse_version(a, False).compare(parse_version(b, False)))
        if op == "compare_rev":
            return str(parse_version(a, False).compare(parse_version(b, False)))
        if op == "eq":
            return "true" if parse_version(a, False).compare(parse_version(b, False)) == 0 else "false"
        if op == "lt":
            return "true" if parse_version(a, False).compare(parse_version(b, False)) < 0 else "false"
        if op == "bump_major":
            return json.dumps(str(parse_version(a, False).bump_major()))
        if op == "bump_minor":
            return json.dumps(str(parse_version(a, False).bump_minor()))
        if op == "bump_patch":
            return json.dumps(str(parse_version(a, False).bump_patch()))
        if op == "bump_prerelease":
            return json.dumps(str(parse_version(a, False).bump_prerelease()))
        if op == "bump_build":
            return json.dumps(str(parse_version(a, False).bump_build()))
        if op == "finalize_version":
            return json.dumps(str(parse_version(a, False).finalize_version()))
        if op == "bump_prerelease_token":
            return json.dumps(str(parse_version(a, False).bump_prerelease(b)))
        if op == "bump_build_token":
            return json.dumps(str(parse_version(a, False).bump_build(b)))
        if op == "next_version_major":
            return json.dumps(str(parse_version(a, False).next_version("major")))
        if op == "next_version_minor":
            return json.dumps(str(parse_version(a, False).next_version("minor")))
        if op == "next_version_patch":
            return json.dumps(str(parse_version(a, False).next_version("patch")))
        if op == "next_version_patch_final":
            return json.dumps(str(parse_version(a, False).next_version("patch")))
        if op == "next_version_pre":
            return json.dumps(str(parse_version(a, False).next_version("prerelease")))
        if op == "next_version_pre_custom":
            return json.dumps(str(parse_version(a, False).next_version("prerelease", b)))
        if op == "next_version_invalid":
            return json.dumps(str(parse_version(a, False).next_version(b)))
        if op == "match":
            return "true" if parse_version(a, False).matches(b) else "false"
        if op == "replace_minor":
            v = parse_version(a, False)
            return json.dumps(str(Version(v.major, 9, v.patch, v.has_pre, v.pre, v.has_build, v.build)))
        if op == "replace_clear_pre":
            v = parse_version(a, False)
            return json.dumps(str(Version(v.major, v.minor, v.patch, False, "", v.has_build, v.build)))
        if op == "replace_neg_major":
            return json.dumps(str(Version(-1, 0, 0)))
        if op == "ctor_neg_patch":
            return json.dumps(str(Version(1, 2, -1)))
        if op == "ctor_default":
            return json.dumps(str(Version(0)))
        return "ERR"
    except ValueError:
        return "ERR"

def main() -> None:
'''


def _build_driver(cases: list[dict]) -> str:
    lines = [SEMVER_PY_DIRECT]
    for case in cases:
        op = case["op"]
        inp = case["input"]
        if isinstance(inp, list):
            a = str(inp[0]) if len(inp) > 0 else ""
            b = str(inp[1]) if len(inp) > 1 else ""
        else:
            a, b = str(inp), ""
        lines.append(f"    print(run_case({op!r}, {a!r}, {b!r}))")
    lines.append("\nmain()\n")
    return "\n".join(lines)


def _expected_line(case: dict) -> str:
    if "error" in case:
        return "ERR"
    val = case["expected"]
    return json.dumps(val, separators=(",", ":"))


@pytest.mark.parametrize("target", ["rust", "cpp", "javascript"])
def test_py_direct_semver_255_cases(target: str) -> None:
    if target == "rust" and not shutil.which("rustc"):
        pytest.skip("rustc missing")
    if target == "cpp" and not shutil.which("g++"):
        pytest.skip("g++ missing")
    if target == "javascript" and not shutil.which("node"):
        pytest.skip("node missing")

    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    cases = fixture["cases"]
    assert len(cases) == 255
    driver = _build_driver(cases)

    with TemporaryDirectory(prefix=f"umig-semver-{target}-") as tmp:
        root = Path(tmp)
        src = root / "semver_driver.py"
        src.write_text(driver, encoding="utf-8")
        out = root / "out"
        report = migrate([src], out, target=target, build=True, compare=True, trusted=True)
        assert report["status"] == "tested-only"
        assert report["comparison"]["matched"] is True

        # Independently check every single one of the 255 lines against expected.json.
        if target == "javascript":
            cmd = [shutil.which("node"), str(out / "migrated.mjs")]
        else:
            exe = root / ("semver_bin.exe" if sys.platform == "win32" else "semver_bin")
            if target == "rust":
                build = subprocess.run(
                    [shutil.which("rustc"), "--edition=2021", "-F", "unsafe-code", "-C", "debuginfo=0", str(out / "src" / "main.rs"), "-o", str(exe)],
                    capture_output=True, text=True, encoding="utf-8", env=msvc_rust_env(), timeout=120, check=True,
                )
            else:
                build = subprocess.run(
                    [shutil.which("g++"), "-std=c++17", "-O0", str(out / "src" / "migrated.cpp"), "-o", str(exe)],
                    capture_output=True, text=True, encoding="utf-8", timeout=120, check=True,
                )
            assert build.returncode == 0
            cmd = [str(exe)]
        run_res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=60, check=True)
        got_lines = run_res.stdout.splitlines()
        exp_lines = [_expected_line(c) for c in cases]
        assert len(got_lines) == 255
        mismatches = [
            (i, cases[i]["op"], exp_lines[i], got_lines[i])
            for i in range(255)
            if got_lines[i] != exp_lines[i]
        ]
        assert not mismatches, f"{target} semver mismatches: {mismatches[:5]}"
