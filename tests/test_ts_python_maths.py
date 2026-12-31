"""The functions of Math in ts-python output give the digits of Node, and nothing raises for overflow."""
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from compiler_pipeline.ts_python import migrate

FIXTURE = Path(__file__).parent / "fixtures" / "ts_maths.ts"
DIGITS = "79fcde13c6dbc09868be0c86e2d9b16495756d888e84ff21a5a1c46750f4b0a9"   # of the output of Node for x64


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_every_function_of_math_gives_the_digits_of_node(tmp_path):
    # Node for ARM is built with fused multiply-add, which changes last digits; the output follows the one for x64 everywhere.
    x64 = subprocess.run(["node", "-p", "process.arch"], capture_output=True, text=True, check=True).stdout.strip() == "x64"
    migrate([FIXTURE], tmp_path / "out", compare=x64, trusted=True)
    done = subprocess.run([sys.executable, str(tmp_path / "out" / "migrated.py")], capture_output=True, check=True)
    assert hashlib.sha256(done.stdout.replace(b"\r\n", b"\n")).hexdigest() == DIGITS
    assert (tmp_path / "out" / "js_math.py").is_file()


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_output_that_only_rounds_has_no_file_of_maths(tmp_path):
    source = tmp_path / "a.ts"
    source.write_text("console.log(Math.floor(2.5), Math.max(1, 2));\n", encoding="utf-8")
    migrate([source], tmp_path / "out")
    assert not (tmp_path / "out" / "js_math.py").exists()
