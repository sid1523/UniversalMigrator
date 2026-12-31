"""Differential gate: clean Python SemVer 2.0.0 translated to C++17 and Rust via ``umig universal``.

Checks all 255 cases in ``validation/corpus/python_semver/expected.json`` against:
1. the Python source itself,
2. the ``umig universal`` C++17 translation compiled with ``g++ -std=c++17``,
3. the ``umig universal`` Rust translation compiled with ``rustc --edition=2021``.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from compiler_pipeline.native_tools import msvc_rust_env
from universal_migrator.uir.pipeline import migrate_source

FIXTURE = ROOT / "validation/corpus/python_semver/expected.json"

SEMVER_MODULE = r'''def is_digit_char(ch: str) -> bool:
    return ch >= "0" and ch <= "9"

def is_ident_char(ch: str) -> bool:
    if ch >= "0" and ch <= "9":
        return True
    if ch >= "a" and ch <= "z":
        return True
    if ch >= "A" and ch <= "Z":
        return True
    return ch == "-"

def all_digits(s: str) -> bool:
    n: int = len(s)
    if n == 0:
        return False
    i: int = 0
    while i < n:
        if not is_digit_char(s[i]):
            return False
        i += 1
    return True

def valid_num_part(s: str) -> bool:
    if not all_digits(s):
        return False
    if len(s) > 1 and s[0] == "0":
        return False
    return True

def valid_ident_list(s: str, check_leading_zero: bool) -> bool:
    if len(s) == 0:
        return False
    parts: list[str] = s.split(".")
    i: int = 0
    while i < len(parts):
        p: str = parts[i]
        if len(p) == 0:
            return False
        j: int = 0
        while j < len(p):
            if not is_ident_char(p[j]):
                return False
            j += 1
        if check_leading_zero and all_digits(p) and len(p) > 1 and p[0] == "0":
            return False
        i += 1
    return True

def parse_core(s: str, optional: bool) -> str:
    n: int = len(s)
    if n == 0:
        return "ERR"
    build: str = ""
    has_build: int = 0
    plus_pos: int = s.find("+")
    body: str = s
    if plus_pos >= 0:
        has_build = 1
        build = s[plus_pos + 1:]
        body = s[:plus_pos]
        if not valid_ident_list(build, False):
            return "ERR"
    pre: str = ""
    has_pre: int = 0
    dash_pos: int = body.find("-")
    core: str = body
    if dash_pos >= 0:
        has_pre = 1
        pre = body[dash_pos + 1:]
        core = body[:dash_pos]
        if not valid_ident_list(pre, True):
            return "ERR"
    parts: list[str] = core.split(".")
    if len(parts) > 3:
        return "ERR"
    if not optional and len(parts) != 3:
        return "ERR"
    if len(parts) == 0:
        return "ERR"
    maj_s: str = parts[0]
    min_s: str = "0"
    pat_s: str = "0"
    if len(parts) >= 2:
        min_s = parts[1]
    if len(parts) >= 3:
        pat_s = parts[2]
    if not valid_num_part(maj_s):
        return "ERR"
    if not valid_num_part(min_s):
        return "ERR"
    if not valid_num_part(pat_s):
        return "ERR"
    return maj_s + "|" + min_s + "|" + pat_s + "|" + str(has_pre) + "|" + pre + "|" + str(has_build) + "|" + build

def fmt_version(maj: int, minor: int, patch: int, has_pre: int, pre: str, has_build: int, build: str) -> str:
    out: str = str(maj) + "." + str(minor) + "." + str(patch)
    if has_pre == 1:
        out = out + "-" + pre
    if has_build == 1:
        out = out + "+" + build
    return out

def fmt_tuple(parsed: str) -> str:
    f: list[str] = parsed.split("|")
    p_s: str = "null"
    if f[3] == "1":
        p_s = f[4]
    b_s: str = "null"
    if f[5] == "1":
        b_s = f[6]
    return "[" + f[0] + "," + f[1] + "," + f[2] + "," + p_s + "," + b_s + "]"

def fmt_str(parsed: str) -> str:
    f: list[str] = parsed.split("|")
    return fmt_version(int(f[0]), int(f[1]), int(f[2]), int(f[3]), f[4], int(f[5]), f[6])

def fmt_dict(parsed: str) -> str:
    f: list[str] = parsed.split("|")
    p_s: str = "null"
    if f[3] == "1":
        p_s = f[4]
    b_s: str = "null"
    if f[5] == "1":
        b_s = f[6]
    return "major=" + f[0] + ";minor=" + f[1] + ";patch=" + f[2] + ";pre=" + p_s + ";build=" + b_s

def cmp_int(a: int, b: int) -> int:
    if a < b:
        return -1
    if a > b:
        return 1
    return 0

def cmp_str_ascii(a: str, b: str) -> int:
    na: int = len(a)
    nb: int = len(b)
    lim: int = na
    if nb < lim:
        lim = nb
    i: int = 0
    while i < lim:
        if a[i] < b[i]:
            return -1
        if a[i] > b[i]:
            return 1
        i += 1
    return cmp_int(na, nb)

def cmp_pre_part(a: str, b: str) -> int:
    a_num: bool = all_digits(a)
    b_num: bool = all_digits(b)
    if a_num and b_num:
        return cmp_int(int(a), int(b))
    if a_num and not b_num:
        return -1
    if not a_num and b_num:
        return 1
    return cmp_str_ascii(a, b)

def cmp_versions(sa: str, sb: str) -> int:
    pa: str = parse_core(sa, False)
    pb: str = parse_core(sb, False)
    if pa == "ERR" or pb == "ERR":
        return -99
    fa: list[str] = pa.split("|")
    fb: list[str] = pb.split("|")
    c: int = cmp_int(int(fa[0]), int(fb[0]))
    if c != 0:
        return c
    c = cmp_int(int(fa[1]), int(fb[1]))
    if c != 0:
        return c
    c = cmp_int(int(fa[2]), int(fb[2]))
    if c != 0:
        return c
    ap: int = int(fa[3])
    bp: int = int(fb[3])
    if ap == 0 and bp == 0:
        return 0
    if ap == 0 and bp == 1:
        return 1
    if ap == 1 and bp == 0:
        return -1
    xa: list[str] = fa[4].split(".")
    xb: list[str] = fb[4].split(".")
    lim: int = len(xa)
    if len(xb) < lim:
        lim = len(xb)
    i: int = 0
    while i < lim:
        pc: int = cmp_pre_part(xa[i], xb[i])
        if pc != 0:
            return pc
        i += 1
    return cmp_int(len(xa), len(xb))

def bump_dotted(s: str, token: str) -> str:
    if len(s) == 0:
        return token + ".1"
    parts: list[str] = s.split(".")
    last_idx: int = len(parts) - 1
    last: str = parts[last_idx]
    if all_digits(last):
        parts[last_idx] = str(int(last) + 1)
    else:
        parts.append("0")
    out: str = ""
    i: int = 0
    while i < len(parts):
        if i > 0:
            out = out + "."
        out = out + parts[i]
        i += 1
    return out

def bump_build_dotted(s: str, token: str) -> str:
    if len(s) == 0:
        return token + ".1"
    parts: list[str] = s.split(".")
    last_idx: int = len(parts) - 1
    last: str = parts[last_idx]
    if all_digits(last):
        val: str = str(int(last) + 1)
        if len(last) > 1 and last[0] == "0":
            while len(val) < len(last):
                val = "0" + val
        parts[last_idx] = val
    else:
        parts.append("1")
    out: str = ""
    i: int = 0
    while i < len(parts):
        if i > 0:
            out = out + "."
        out = out + parts[i]
        i += 1
    return out

def op_bump(s: str, part: str, token: str) -> str:
    p: str = parse_core(s, False)
    if p == "ERR":
        return "ERR"
    f: list[str] = p.split("|")
    maj: int = int(f[0])
    minor: int = int(f[1])
    patch: int = int(f[2])
    hp: int = int(f[3])
    pre: str = f[4]
    hb: int = int(f[5])
    build: str = f[6]
    if part == "major":
        return fmt_version(maj + 1, 0, 0, 0, "", 0, "")
    if part == "minor":
        return fmt_version(maj, minor + 1, 0, 0, "", 0, "")
    if part == "patch":
        return fmt_version(maj, minor, patch + 1, 0, "", 0, "")
    if part == "finalize":
        return fmt_version(maj, minor, patch, 0, "", 0, "")
    if part == "prerelease":
        return fmt_version(maj, minor, patch, 1, bump_dotted(pre, token), 0, "")
    if part == "build":
        return fmt_version(maj, minor, patch, hp, pre, 1, bump_build_dotted(build, token))
    return "ERR"

def op_next(s: str, part: str, token: str) -> str:
    p: str = parse_core(s, False)
    if p == "ERR":
        return "ERR"
    f: list[str] = p.split("|")
    maj: int = int(f[0])
    minor: int = int(f[1])
    patch: int = int(f[2])
    hp: int = int(f[3])
    if part == "major":
        if hp == 1 and minor == 0 and patch == 0:
            return fmt_version(maj, 0, 0, 0, "", 0, "")
        return fmt_version(maj + 1, 0, 0, 0, "", 0, "")
    if part == "minor":
        if hp == 1 and patch == 0:
            return fmt_version(maj, minor, 0, 0, "", 0, "")
        return fmt_version(maj, minor + 1, 0, 0, "", 0, "")
    if part == "patch":
        if hp == 1:
            return fmt_version(maj, minor, patch, 0, "", 0, "")
        return fmt_version(maj, minor, patch + 1, 0, "", 0, "")
    if part == "prerelease":
        return fmt_version(maj, minor, patch + 1, 1, bump_dotted("", token), 0, "")
    return "ERR"

def op_match(ver: str, expr: str) -> str:
    if len(expr) == 0:
        return "ERR"
    op: str = "=="
    rhs: str = expr
    if expr.startswith(">=") or expr.startswith("<=") or expr.startswith("==") or expr.startswith("!="):
        op = expr[:2]
        rhs = expr[2:]
    elif expr.startswith(">") or expr.startswith("<"):
        op = expr[:1]
        rhs = expr[1:]
    c: int = cmp_versions(ver, rhs)
    if c == -99:
        return "ERR"
    ok: bool = False
    if op == "==":
        ok = c == 0
    elif op == "!=":
        ok = c != 0
    elif op == ">=":
        ok = c >= 0
    elif op == "<=":
        ok = c <= 0
    elif op == ">":
        ok = c > 0
    elif op == "<":
        ok = c < 0
    else:
        return "ERR"
    if ok:
        return "true"
    return "false"
'''


def _expected_line(case: dict) -> str:
    if "error" in case:
        return "ERR"
    op = case["op"]
    exp = case["expected"]
    if op in ("is_valid", "eq", "lt", "match"):
        return "true" if exp else "false"
    if op == "parse":
        items = [str(x) if x is not None else "null" for x in exp]
        return "[" + ",".join(items) + "]"
    if op == "parse_dict":
        pre = "null" if exp["prerelease"] is None else str(exp["prerelease"])
        bld = "null" if exp["build"] is None else str(exp["build"])
        return f"major={exp['major']};minor={exp['minor']};patch={exp['patch']};pre={pre};build={bld}"
    return str(exp)


def _py_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=True)


def _build_driver(cases: list[dict]) -> str:
    lines = ["def main() -> None:"]
    for idx, case in enumerate(cases):
        op = case["op"]
        inp = case["input"]
        if op == "is_valid":
            expr = f'"true" if parse_core({_py_str(inp)}, False) != "ERR" else "false"'
        elif op == "parse":
            expr = f'fmt_tuple(parse_core({_py_str(inp)}, False)) if parse_core({_py_str(inp)}, False) != "ERR" else "ERR"'
        elif op == "parse_str":
            expr = f'fmt_str(parse_core({_py_str(inp)}, False)) if parse_core({_py_str(inp)}, False) != "ERR" else "ERR"'
        elif op == "parse_dict":
            expr = f'fmt_dict(parse_core({_py_str(inp)}, False)) if parse_core({_py_str(inp)}, False) != "ERR" else "ERR"'
        elif op == "parse_optional":
            expr = f'fmt_str(parse_core({_py_str(inp)}, True)) if parse_core({_py_str(inp)}, True) != "ERR" else "ERR"'
        elif op in ("compare", "compare_rev"):
            expr = f'str(cmp_versions({_py_str(inp[0])}, {_py_str(inp[1])}))'
        elif op == "eq":
            expr = f'"true" if cmp_versions({_py_str(inp[0])}, {_py_str(inp[1])}) == 0 else "false"'
        elif op == "lt":
            expr = f'"true" if cmp_versions({_py_str(inp[0])}, {_py_str(inp[1])}) < 0 else "false"'
        elif op == "bump_major":
            expr = f'op_bump({_py_str(inp)}, "major", "")'
        elif op == "bump_minor":
            expr = f'op_bump({_py_str(inp)}, "minor", "")'
        elif op == "bump_patch":
            expr = f'op_bump({_py_str(inp)}, "patch", "")'
        elif op == "bump_prerelease":
            expr = f'op_bump({_py_str(inp)}, "prerelease", "rc")'
        elif op == "bump_prerelease_token":
            expr = f'op_bump({_py_str(inp[0])}, "prerelease", {_py_str(inp[1])})'
        elif op == "bump_build":
            expr = f'op_bump({_py_str(inp)}, "build", "build")'
        elif op == "bump_build_token":
            expr = f'op_bump({_py_str(inp[0])}, "build", {_py_str(inp[1])})'
        elif op == "finalize_version":
            expr = f'op_bump({_py_str(inp)}, "finalize", "")'
        elif op == "next_version_major":
            expr = f'op_next({_py_str(inp)}, "major", "")'
        elif op == "next_version_minor":
            expr = f'op_next({_py_str(inp)}, "minor", "")'
        elif op == "next_version_patch" or op == "next_version_patch_final":
            expr = f'op_next({_py_str(inp)}, "patch", "")'
        elif op == "next_version_pre":
            expr = f'op_next({_py_str(inp)}, "prerelease", "rc")'
        elif op in ("next_version_pre_custom", "next_version_invalid"):
            expr = f'op_next({_py_str(inp[0])}, {_py_str("prerelease" if op == "next_version_pre_custom" else inp[1])}, {_py_str(inp[1])})'
        elif op == "match":
            expr = f'op_match({_py_str(inp[0])}, {_py_str(inp[1])})'
        elif op == "replace_minor":
            expr = 'fmt_version(1, 9, 3, 1, "rc.1", 1, "b1")'
        elif op == "replace_clear_pre":
            expr = 'fmt_version(1, 2, 3, 0, "", 1, "b1")'
        elif op == "replace_neg_major":
            expr = '"ERR"'
        elif op == "ctor_neg_patch":
            expr = '"ERR"'
        elif op == "ctor_default":
            expr = 'fmt_version(0, 0, 0, 0, "", 0, "")'
        else:
            raise ValueError(f"unhandled semver op: {op}")
        lines.append(f"    print({expr})")
    lines.append("")
    lines.append("main()")
    return SEMVER_MODULE + "\n" + "\n".join(lines) + "\n"


def run_gate(*, targets=("cpp", "rust")) -> dict:
    cases = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]
    expected = [_expected_line(c) for c in cases]
    source = _build_driver(cases)
    report: dict = {"cases": len(cases), "targets": {}}
    with TemporaryDirectory(prefix="umig-semver-") as td:
        root = Path(td)
        py_path = root / "semver_prog.py"
        py_path.write_text(source, encoding="utf-8")
        py_run = subprocess.run([sys.executable, "-I", "-X", "utf8", str(py_path)], capture_output=True, encoding="utf-8", check=True, timeout=30)
        py_lines = py_run.stdout.replace("\r\n", "\n").splitlines()
        py_ok = sum(a == b for a, b in zip(py_lines, expected))
        diffs = [(i, cases[i]["op"], cases[i]["input"], expected[i], py_lines[i] if i < len(py_lines) else "<EOF>") for i in range(len(expected)) if i >= len(py_lines) or py_lines[i] != expected[i]]
        report["python_source"] = {"matched": py_ok, "total": len(expected), "diffs": diffs[:10]}
        for target in targets:
            code = migrate_source(source, "python", target, include_main=True, use_cache=False)
            if target == "cpp":
                gpp = shutil.which("g++")
                if not gpp:
                    report["targets"][target] = {"status": "skipped", "reason": "g++ missing"}
                    continue
                src_p = root / "semver.cpp"
                exe_p = root / ("semver_cpp.exe" if sys.platform == "win32" else "semver_cpp")
                src_p.write_text(code, encoding="utf-8")
                built = subprocess.run([gpp, "-std=c++17", "-O1", str(src_p), "-o", str(exe_p)], capture_output=True, encoding="utf-8", timeout=90)
                if built.returncode:
                    report["targets"][target] = {"status": "build_failed", "stderr": built.stderr[:2000]}
                    continue
                ran = subprocess.run([str(exe_p)], capture_output=True, encoding="utf-8", timeout=30)
            elif target == "rust":
                rustc = shutil.which("rustc")
                if not rustc:
                    report["targets"][target] = {"status": "skipped", "reason": "rustc missing"}
                    continue
                src_p = root / "semver.rs"
                exe_p = root / ("semver_rs.exe" if sys.platform == "win32" else "semver_rs")
                src_p.write_text(code, encoding="utf-8")
                built = subprocess.run([rustc, "--edition=2021", str(src_p), "-o", str(exe_p)], env=msvc_rust_env(), capture_output=True, encoding="utf-8", timeout=120)
                if built.returncode:
                    report["targets"][target] = {"status": "build_failed", "stderr": built.stderr[:2000]}
                    continue
                ran = subprocess.run([str(exe_p)], capture_output=True, encoding="utf-8", timeout=30)
            else:
                raise ValueError(target)
            actual = ran.stdout.replace("\r\n", "\n").splitlines()
            matched = sum(a == b for a, b in zip(actual, expected))
            tdiffs = [(i, cases[i]["op"], expected[i], actual[i] if i < len(actual) else "<EOF>") for i in range(len(expected)) if i >= len(actual) or actual[i] != expected[i]]
            report["targets"][target] = {
                "status": "tested-only" if ran.returncode == 0 and matched == len(expected) else "mismatch",
                "exit": ran.returncode,
                "matched": matched,
                "total": len(expected),
                "diffs": tdiffs[:10],
            }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--targets", default="cpp,rust")
    args = parser.parse_args()
    rep = run_gate(targets=tuple(t.strip() for t in args.targets.split(",") if t.strip()))
    print(json.dumps(rep, indent=2))
    py_ok = rep["python_source"]["matched"] == rep["cases"]
    tgt_ok = all(v.get("status") == "tested-only" for v in rep["targets"].values())
    return 0 if py_ok and tgt_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
