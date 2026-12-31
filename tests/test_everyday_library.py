"""The library calls that most programs use: each snippet of benchmarks/everyday as written and translated, and larger programs over the same areas."""
from __future__ import annotations

from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

from compiler_pipeline import dynamic
from compiler_pipeline.composed import migrate as composed
from compiler_pipeline.routes.conformance import utf8_env

ROOT = Path(__file__).resolve().parents[1]
PROGRAMS = ROOT / "tests" / "fixtures" / "everyday"

pytestmark = pytest.mark.skipif(not all(map(shutil.which, ("node", "javac"))), reason="needs node and a JDK")


@pytest.mark.parametrize(("language", "stops"), [("java", ["Math.fma", "SplittableRandom"]), ("python", ["zlib.compress"])])
def test_snippets_behave_the_same_or_stop(language, stops):
    """What has no counterpart stops with exit code 70; nothing gives another answer."""
    done = subprocess.run([sys.executable, str(ROOT / "benchmarks" / "everyday" / "run.py"), language, "javascript"], capture_output=True, text=True, encoding="utf-8",
                          env=utf8_env(), timeout=300, check=False)
    assert done.returncode == 0, done.stderr[-2000:]
    *left, last = done.stdout.strip().split("\n")
    good, total = map(int, re.search(r"(\d+) of (\d+) snippets", last).groups())
    assert total - good == len(left) <= len(stops), done.stdout
    assert all("/70" in line for line in left), done.stdout


@pytest.mark.parametrize("name", ["Dates.java", "Bytes.java", "Tasks.java", "threads.py"])
def test_programs_over_the_library_behave_the_same(tmp_path, name):
    assert dynamic.migrate([PROGRAMS / name], tmp_path / "out", target="javascript", compare=True, trusted=True)["comparison"]["matched"]


@pytest.mark.parametrize("name", ["inventory.cpp", "bank.cpp"])
def test_cpp_containers_and_classes_behave_the_same_in_java(tmp_path, name):
    if not all(map(shutil.which, ("g++", "dotnet"))):
        pytest.skip("needs g++ and dotnet")
    assert composed([PROGRAMS / name], tmp_path / "out", source="cpp", target="java", compare=True, trusted=True)["comparison"]["matched"]
