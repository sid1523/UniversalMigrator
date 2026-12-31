"""Phase 7.6 holdout & expanded fuzzing checks for `compiler_pipeline.py_direct`."""
from __future__ import annotations

from pathlib import Path
import random
import shutil
import subprocess
import sys

import pytest

from test_py_direct_stdlib import _run_target

ROOT = Path(__file__).resolve().parents[1]
HOLDOUT_PY = sorted((ROOT / "benchmarks" / "regression_holdout_v1" / "python").glob("*.py"))


@pytest.mark.parametrize("target", ["javascript", "rust", "cpp"])
@pytest.mark.parametrize("path", HOLDOUT_PY, ids=lambda p: p.name)
def test_holdout_v1_python_matches_cpython(target: str, path: Path) -> None:
    if target == "rust" and not shutil.which("rustc"):
        pytest.skip("rustc missing")
    if target == "cpp" and not shutil.which("g++"):
        pytest.skip("g++ missing")
    if target == "javascript" and not shutil.which("node"):
        pytest.skip("node missing")

    src = path.read_text(encoding="utf-8")
    exp = subprocess.run(
        [sys.executable, "-X", "utf8", str(path)],
        capture_output=True, text=True, encoding="utf-8", timeout=20, check=True,
    )
    got = _run_target(src, target)
    assert got.returncode == 0, f"{target}/{path.name}: rc={got.returncode} stderr={got.stderr}"
    assert got.stdout == exp.stdout, (
        f"{target}/{path.name} mismatch:\n  exp={exp.stdout!r}\n  got={got.stdout!r}"
    )


def _gen_complex_program(seed: int) -> str:
    rng = random.Random(seed)
    n = rng.randint(4, 12)
    skip = rng.randint(1, 3)
    base = rng.randint(1, 20)
    mul = rng.randint(2, 5)
    vals = [rng.randint(-10, 20) for _ in range(rng.randint(3, 6))]
    return f"""
class Counter:
    step = {mul}
    def __init__(self, start: int) -> None:
        self.val = start
    def add(self, x: int) -> int:
        self.val += x * self.step
        return self.val

class DoublingCounter(Counter):
    def add(self, x: int) -> int:
        return super().add(x * 2)

def compute(limit: int, skip: int, vals: list[int]) -> int:
    acc = 0
    try:
        for i in range(limit):
            if i % skip == 0:
                continue
            acc += i
    finally:
        acc += 1
    it = iter(vals)
    for v in it:
        acc += v
        if v < 0:
            break
    rest = list(it)
    acc += sum(x for x in rest if x > 0)
    return acc

def main() -> None:
    c = DoublingCounter({base})
    print(c.add({skip}), c.val)
    print(compute({n}, {skip}, {vals!r}))

main()
"""


@pytest.mark.parametrize("target", ["javascript", "rust", "cpp"])
def test_expanded_fuzz_batch_matches_cpython(target: str) -> None:
    if target == "rust" and not shutil.which("rustc"):
        pytest.skip("rustc missing")
    if target == "cpp" and not shutil.which("g++"):
        pytest.skip("g++ missing")
    if target == "javascript" and not shutil.which("node"):
        pytest.skip("node missing")

    matched = 0
    for seed in range(1, 13):
        src = _gen_complex_program(seed)
        exp = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", src],
            capture_output=True, text=True, encoding="utf-8", timeout=20, check=True,
        )
        got = _run_target(src, target)
        assert got.returncode == 0, f"{target} seed={seed} stderr={got.stderr}"
        assert got.stdout == exp.stdout, (
            f"{target} seed={seed} mismatch:\n  exp={exp.stdout!r}\n  got={got.stdout!r}"
        )
        matched += 1
    assert matched == 12
