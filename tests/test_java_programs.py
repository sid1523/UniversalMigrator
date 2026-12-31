"""Whole Java programs through both routes from Java; output, exit and uncaught exception must be those of the JVM."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys

import pytest

from compiler_pipeline import java_csharp, java_python
from compiler_pipeline.routes.javac_toolchain import find_jdk17
from compiler_pipeline.routes.roslyn_toolchain import find_roslyn_dir

PROGRAMS = sorted((Path(__file__).parent / "data" / "java").glob("*.java"))


def _ready() -> bool:
    try:
        find_jdk17()
        find_roslyn_dir(require_analysis_dlls=True)
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _ready(), reason="needs JDK 17 and Roslyn")


def test_programs_match_in_python(tmp_path):
    assert len(PROGRAMS) > 15

    def differs(program):
        try:
            report = java_python.migrate([program], tmp_path / program.stem, main=program.stem, compare_runs=[{"stdin": b"line one\nline two\n"}], trusted=True)
            return None if report["status"] == "tested-only" else f"{program.name}: {report['status']}"
        except Exception as error:
            return f"{program.name}: {error}"

    with ThreadPoolExecutor(max_workers=3) as pool:
        problems = [problem for problem in pool.map(differs, PROGRAMS) if problem]
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("name", ["Library", "Events", "Vm"])
def test_programs_match_in_csharp(tmp_path, name):
    program = next(p for p in PROGRAMS if p.stem == name)
    assert java_csharp.compare([program], tmp_path / "out", main=name)["status"] == "match"


def test_programs_run_with_the_runtime_of_the_repository(tmp_path):
    """The copy in the output is what the programs above use; here the file itself runs, so that its lines are measured."""
    here = Path(java_python.__file__).parent / "runtime"
    start = "import sys, runpy; sys.path.insert(0, sys.argv[1]); import java_rt; sys.path.insert(0, sys.argv[2]); sys.argv = [sys.argv[3]]; runpy.run_path(sys.argv[0], run_name='__main__')"

    def differs(program):
        out = tmp_path / program.stem
        java_python.migrate([program], out, main=program.stem)
        main = out / "migrated.py"
        runs = [subprocess.run(argv, input=b"line one\nline two\n", capture_output=True, timeout=120, cwd=out, env=dict(os.environ, PYTHONUTF8="1", PYTHONPATH=str(out)))
                for argv in ([sys.executable, str(main)], [sys.executable, "-c", start, str(here), str(out), str(main)])]
        copy, own = ((r.returncode, r.stdout) for r in runs)
        return None if copy == own else f"{program.name}: {copy} became {own} {runs[1].stderr[-300:]!r}"

    with ThreadPoolExecutor(max_workers=3) as pool:
        problems = [problem for problem in pool.map(differs, PROGRAMS) if problem]
    assert not problems, "\n".join(problems)


def test_the_cube_root_is_that_of_java():
    from compiler_pipeline.dynamic.runtime import js_runtime
    from compiler_pipeline.java_python.runtime import java_rt

    java = next(v for v in vars(java_rt).values() if isinstance(v, type) and "cbrt" in vars(v)).cbrt
    for x, want in ((27.0, 3.0), (-27.0, -3.0), (1e-320, 2.1544266950262728e-107), (2.0, 1.2599210498948732), (0.0, 0.0), (float("inf"), float("inf"))):
        assert (java(x), js_runtime._cbrt(x)) == (want, want)
