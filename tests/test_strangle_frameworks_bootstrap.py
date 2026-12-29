"""Tests for Phase 10.5 framework boundary bootstrap emission in `strangle-run`."""
from __future__ import annotations

from pathlib import Path
import shutil

import pytest

from compiler_pipeline.routes.frameworks_bridge import emit_framework_bootstrap
from universal_migrator.strangle_exec import execute_strangle_plan


@pytest.mark.parametrize(
    ("target_lang", "expected_fw", "expected_file"),
    [
        ("python", "fastapi", "app.py"),
        ("csharp", "aspnet", "Program.cs"),
        ("java", "spring", "Application.java"),
    ],
)
def test_emit_framework_bootstrap_all_targets(
    tmp_path: Path,
    target_lang: str,
    expected_fw: str,
    expected_file: str,
) -> None:
    bounds = {
        "detected_frameworks": [{"framework": "express", "category": "web"}],
        "summary": {"web_frameworks": ["express"], "has_framework_boundaries": True},
    }
    res = emit_framework_bootstrap(bounds, target_lang, tmp_path / target_lang)
    assert res["emitted"] is True
    assert res["framework"] == expected_fw
    assert expected_file in res["files"]
    assert (tmp_path / target_lang / expected_file).is_file()
    assert "web-api" in res["recommended_packs"]


def test_emit_framework_bootstrap_noop_without_web(tmp_path: Path) -> None:
    bounds = {
        "detected_frameworks": [],
        "summary": {"web_frameworks": [], "has_framework_boundaries": False},
    }
    res = emit_framework_bootstrap(bounds, "python", tmp_path / "noop")
    assert res["emitted"] is False
    assert res["files"] == []


@pytest.mark.skipif(not shutil.which("node"), reason="node missing")
def test_strangle_run_records_framework_bootstraps(tmp_path: Path) -> None:
    repo = tmp_path / "svc"
    repo.mkdir()
    (repo / "package.json").write_text(
        '{"name":"demo","version":"1.0.0","dependencies":{"express":"^4.18.0"}}\n',
        encoding="utf-8",
    )
    (repo / "index.js").write_text(
        "const express = require('express');\n"
        "function add(a, b) { return a + b; }\n"
        "module.exports = { add };\n",
        encoding="utf-8",
    )
    out = tmp_path / "out"
    doc = execute_strangle_plan(repo, out, target_language="python", adapter_packs=["web-api"])
    assert doc["schema"] == "strangle-execution-v1"
    assert doc["adapter_packs"] == ["web-api"]
    assert "framework_bootstraps" in doc
    if doc["framework_bootstraps"]:
        boot = doc["framework_bootstraps"][0]
        assert boot["emitted"] is True
        assert boot["framework"] == "fastapi"
        assert (out / "framework_bootstrap" / "app.py").is_file()
