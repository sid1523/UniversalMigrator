"""Options that run the user's program need --trusted."""
from unittest.mock import patch

import pytest

from compiler_pipeline.java_csharp import cli


@pytest.mark.parametrize("option", [["--tests", "."], ["--main", "A", "--compare", ""]])
def test_java_csharp_runs_nothing_without_trusted(tmp_path, capsys, option):
    source = tmp_path / "A.java"
    source.write_text("class A { public static void main(String[] a) { } }", encoding="utf-8")
    with patch.object(cli, "run_suite") as suite, patch.object(cli, "compare") as compare:
        assert cli.main([str(source), "--out", str(tmp_path / "out"), *option]) == 1
    assert not suite.called
    assert not compare.called
    assert "--trusted" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
