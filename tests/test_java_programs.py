"""Whole Java programs through both routes from Java; output, exit and uncaught exception must be those of the JVM."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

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
