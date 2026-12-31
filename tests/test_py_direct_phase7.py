"""Differential tests for Phase 7 py_direct additions: re, json.loads, pathlib.Path, SyntaxError, tuple concat, pyright hook."""
from __future__ import annotations

import subprocess
import sys

import pytest

from compiler_pipeline.py_direct.pyright_hook import extract_pyright_hints
from test_py_direct_stdlib import _enabled_targets, _run_target

TARGETS = _enabled_targets()

CASES = {
    "re_basic_and_verbose": '''\
import re

def main() -> None:
    pat = re.compile(r"""
        ^
        (?P<major>0|[1-9]\\d*)
        \\.
        (?P<minor>0|[1-9]\\d*)
        \\.
        (?P<patch>0|[1-9]\\d*)
        $
    """, re.VERBOSE)
    m = pat.match("1.23.4")
    if m is not None:
        print(m.group(0), m.group("major"), m.group("minor"), m.group("patch"))
        print(m.start(2), m.end(2))
        gd = m.groupdict()
        print(gd["major"], gd["minor"], gd["patch"])
    print(pat.match("01.2.3") is None)
    print(re.search(r"abc", "xxABCyy", re.IGNORECASE) is not None)
    print(re.fullmatch(r"\\d+", "12345") is not None)
    print(re.fullmatch(r"\\d+", "123a") is None)
    print(re.findall(r"\\d+", "a1b22c333"))
    print(re.sub(r"\\s+", "-", "a  b\\tc"))
    print(re.split(r"[,;]+", "x,y;;z"))

main()
''',
    "json_loads_typed": '''\
import json

def main() -> None:
    s: str = json.loads('"hello\\\\nworld"')
    print(s)
    xs: list[int] = json.loads("[1, -2, 30]")
    print(xs)
    ys: list[str] = json.loads('["a", "b"]')
    print(ys)
    d: dict[str, int] = json.loads('{"k": 7, "m": 9}')
    print(d["k"], d["m"])
    ds: dict[str, str] = json.loads('{"a": "one"}')
    print(ds["a"])
    try:
        bad: list[int] = json.loads("[not json")
        print(len(bad))
    except ValueError:
        print("bad-json-ok")

main()
''',
    "pathlib_path": '''\
from pathlib import PurePosixPath as Path

def main() -> None:
    p = Path("/usr/local") / "bin" / "tool.py"
    print(str(p), p.name, p.stem, p.suffix, p.is_absolute())
    print(str(p.parent), list(p.parts))
    print(str(p.with_name("other.txt")))
    print(str(p.with_suffix(".rs")))
    print(str(p.joinpath("sub")))
    q = Path("rel/a.txt")
    print(q.is_absolute(), str(q.parent), q.as_posix())

main()
''',
    "syntax_error_and_tuple_cat": '''\
def main() -> None:
    t = (1, 2)
    u = t + (3,)
    print(u[0], u[1], u[2])
    try:
        raise SyntaxError("bad syntax")
    except SyntaxError as e:
        print("caught", str(e))

main()
''',
}


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("name", sorted(CASES))
def test_phase7_feature_matches_cpython(target: str, name: str) -> None:
    src = CASES[name]
    expected = subprocess.run(
        [sys.executable, "-c", src],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        env={"PYTHONUTF8": "1", "PATH": __import__("os").environ.get("PATH", "")},
    )
    got = _run_target(src, target)
    assert got.returncode == 0, f"{target}/{name} rc={got.returncode} stderr={got.stderr!r}"
    assert got.stdout == expected.stdout, (
        f"{target}/{name} mismatch:\n  expected={expected.stdout!r}\n  got={got.stdout!r}"
    )


def test_pyright_hook_offline_and_graceful() -> None:
    hints = extract_pyright_hints("def add(x: int, y: int) -> int:\n    return x + y\n")
    assert isinstance(hints, dict)
