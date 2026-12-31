"""Tests for Phase 12.2 3-tier CLI help and `umig lab` dispatcher."""
from __future__ import annotations

import subprocess
import sys


def _run_umig(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "universal_migrator.cli", *args],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_top_level_help_shows_three_tiers() -> None:
    proc = _run_umig("--help")
    assert proc.returncode == 0
    out = proc.stdout
    assert "Tier 1 — Core:" in out
    assert "Tier 2 — Direct Routes:" in out
    assert "Tier 3 — Lab / Deprecated" in out
    assert "umig lab <cmd>" in out


def test_lab_help_and_alias_backward_compat() -> None:
    lab_help = _run_umig("lab", "--help")
    assert lab_help.returncode == 0
    assert "universal" in lab_help.stdout
    assert "fuzz" in lab_help.stdout

    # Existing top-level alias still works alongside `umig lab <cmd>`.
    top_alias = _run_umig("schema", "--help")
    lab_alias = _run_umig("lab", "schema", "--help")
    assert top_alias.returncode == 0
    assert lab_alias.returncode == 0

    bad = _run_umig("lab", "does-not-exist")
    assert bad.returncode == 2
