"""The functions of Math in ts-python output give the digits of Node, and nothing raises for overflow."""
import shutil
from pathlib import Path

import pytest

from compiler_pipeline.ts_python import migrate

FIXTURE = Path(__file__).parent / "fixtures" / "ts_maths.ts"


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_every_function_of_math_gives_the_digits_of_node(tmp_path):
    report = migrate([FIXTURE], tmp_path / "out", compare=True, trusted=True)
    assert report["comparison"]["matched"]
    assert (tmp_path / "out" / "js_math.py").is_file()


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_output_that_only_rounds_has_no_file_of_maths(tmp_path):
    source = tmp_path / "a.ts"
    source.write_text("console.log(Math.floor(2.5), Math.max(1, 2));\n", encoding="utf-8")
    migrate([source], tmp_path / "out")
    assert not (tmp_path / "out" / "js_math.py").exists()
