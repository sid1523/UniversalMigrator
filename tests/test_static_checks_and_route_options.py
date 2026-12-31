"""Faults a type checker finds: options a route takes and then loses, or passes on under a wrong name."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ci import pyright_ratchet
from compiler_pipeline.java_python import _resolve_adapters as java_python_adapters
from compiler_pipeline.py_direct.route import _resolve_adapters as py_direct_adapters
from compiler_pipeline.py_target.cli import main as py_migrate
from compiler_pipeline.routes.stdlib_bridge import AdapterRuleSet, load_adapter_pack
from compiler_pipeline.ts_python import _resolve_adapter_set as ts_python_adapters


@pytest.fixture
def program(tmp_path: Path) -> Path:
    path = tmp_path / "one.py"
    path.write_text("def f(a: int) -> int:\n    return a + 1\n\n\nprint(f(2))\n", encoding="utf-8")
    return path


def test_direct_python_output_can_be_signed(program: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert py_migrate([str(program), "--to", "javascript", "--out", str(out), "--no-build", "--sign-cert"]) == 0
    assert (out / "certificate.json").is_file()
    assert not list(out.rglob("*private*"))


def test_options_that_would_be_ignored_are_refused(program: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "out"
    with pytest.raises(SystemExit) as stopped:
        py_migrate([str(program), "--to", "java", "--out", str(out), "--no-build", "--sign-cert"])
    assert stopped.value.code == 2
    assert "--sign-cert" in capsys.readouterr().err
    assert not out.exists()


@pytest.mark.parametrize("resolve", [java_python_adapters, ts_python_adapters, py_direct_adapters])
def test_rules_and_packs_can_be_used_together(resolve) -> None:
    pack = load_adapter_pack("logging")
    own = AdapterRuleSet(load_adapter_pack("json").rules[:1])
    both = resolve(own, ("logging",))
    assert set(both.rule_ids) == {*own.rule_ids, *pack.rule_ids}
    # A rule of the user's own wins over the pack's rule of the same id.
    assert sorted(resolve(AdapterRuleSet(pack.rules[:1]), ("logging",)).rule_ids) == sorted(pack.rule_ids)


def test_pyright_ratchet_fails_only_on_new_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def report(*rules: str) -> str:
        items = [{"file": str(pyright_ratchet.ROOT / "a" / "b.py"), "severity": "error", "rule": r} for r in rules]
        path = tmp_path / "report.json"
        path.write_text(json.dumps({"generalDiagnostics": items}), encoding="utf-8")
        return str(path)

    base = tmp_path / "base.json"
    assert pyright_ratchet.main([str(base), "--update", "--from-json", report("x", "x", "reportMissingImports")]) == 0
    assert json.loads(base.read_text(encoding="utf-8")) == {"a/b.py:x": 2}
    assert pyright_ratchet.main([str(base), "--from-json", report("x")]) == 0
    assert pyright_ratchet.main([str(base), "--from-json", report("x", "y")]) == 1
    assert "a/b.py:y: 0 -> 1" in capsys.readouterr().err
