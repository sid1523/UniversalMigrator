"""Tests for CI determinism gate (1.7), java-csharp determinism (1.8), and no-AI/no-network guard (1.9)."""
from __future__ import annotations

import json
import importlib.util
from pathlib import Path
import sys
from unittest.mock import MagicMock, patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_ci_module(name: str, filename: str):
    path = REPO_ROOT / "ci" / filename
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


no_ai_guard = _load_ci_module("ci_no_ai_guard", "no_ai_guard.py")
determinism_check = _load_ci_module("ci_determinism_check", "determinism_check.py")


# ---------------------------------------------------------------------------
# Ticket 1.9: No-AI / No-Network Guard
# ---------------------------------------------------------------------------


def test_no_ai_guard_passes_on_repo(tmp_path) -> None:
    report = tmp_path / "guard.json"
    assert no_ai_guard.main(["--root", str(REPO_ROOT), "--json-out", str(report)]) == 0
    result = json.loads(report.read_text(encoding="utf-8"))
    assert result["files_scanned"] > 100
    assert result["violations"] == []


@pytest.mark.parametrize(
    ("code", "expected_rule"),
    [
        ("import openai\n", "openai"),
        ("import openai.types\n", "openai"),
        ("from anthropic import Anthropic\n", "anthropic"),
        ("from google import genai\n", "google.genai"),
        ("from google.generativeai import GenerativeModel\n", "google.generativeai"),
        ("import litellm\n", "litellm"),
        ("import langchain\n", "langchain"),
        ("import llama_index.core\n", "llama_index"),
        ("from azure import ai\n", "azure.ai"),
        ("import requests\n", "requests"),
        ("from urllib.request import urlopen\n", "urllib.request"),
        ("from urllib import request\n", "urllib.request"),
        ("import urllib3\n", "urllib3"),
        ("import httpx\n", "httpx"),
        ("import aiohttp\n", "aiohttp"),
        ("import socket\n", "socket"),
        ("from http import client\n", "http.client"),
        ("import websockets\n", "websockets"),
        ("import paramiko\n", "paramiko"),
        ("import ftplib\n", "ftplib"),
        ("import smtplib\n", "smtplib"),
        ("import ssl\n", "ssl"),
        ("import importlib\nimportlib.import_module('openai')\n", "openai"),
        ("import importlib as il\nil.import_module('boto3.session')\n", "boto3"),
        ("from importlib import import_module\nimport_module('httpx')\n", "httpx"),
        ("from importlib import import_module as im\nim('cohere')\n", "cohere"),
        ("__import__('requests')\n", "requests"),
        ("__import__('urllib.request')\n", "urllib.request"),
        ("__import__('urllib', fromlist=['request'])\n", "urllib.request"),
        ("__import__(name='groq')\n", "groq"),
    ],
)
def test_no_ai_guard_catches_planted_imports(code: str, expected_rule: str) -> None:
    violations = no_ai_guard.scan_source(code, "compiler_pipeline/fake_module.py")
    assert len(violations) == 1
    assert violations[0].rule == expected_rule


def test_no_ai_guard_allows_relative_imports_and_tight_allowlist() -> None:
    assert no_ai_guard.scan_source("from . import socket\nfrom .. import openai\n", "compiler_pipeline/pkg/a.py") == []
    # Allowlisted corpus fetcher may import urllib.request, NOT openai or requests.
    assert no_ai_guard.scan_source("from urllib.request import urlopen\n", "compiler_pipeline/collect.py") == []
    bad = no_ai_guard.scan_source("import openai\nimport requests\n", "compiler_pipeline/collect.py")
    assert {v.rule for v in bad} == {"openai", "requests"}


def test_no_ai_guard_cli_exits_nonzero_on_violation(tmp_path: Path) -> None:
    core = tmp_path / "compiler_pipeline"
    core.mkdir()
    (core / "bad.py").write_text("import importlib\nimportlib.import_module('anthropic')\n", encoding="utf-8")
    assert no_ai_guard.main(["--root", str(tmp_path)]) == 1


# ---------------------------------------------------------------------------
# Ticket 1.8: java-csharp determinism
# ---------------------------------------------------------------------------


def test_java_csharp_flags_and_csproj_are_deterministic() -> None:
    from compiler_pipeline import java_csharp

    assert "-deterministic" in java_csharp._CSC_FLAGS
    assert "-deterministic" in java_csharp._DOTNET_CSC_FLAGS
    assert "<Deterministic>true</Deterministic>" in java_csharp._PROJECT


def test_java_csharp_rsp_path_relative_and_fallback(tmp_path: Path) -> None:
    from compiler_pipeline import java_csharp

    base = tmp_path / "out"
    nested = base / "src" / "Main.cs"
    nested.parent.mkdir(parents=True)
    nested.write_text("", encoding="utf-8")
    outside = tmp_path / "other" / "Lib.cs"
    outside.parent.mkdir(parents=True)
    outside.write_text("", encoding="utf-8")

    assert java_csharp._rsp_path(nested, base) == "src/Main.cs"
    assert java_csharp._rsp_path(outside, base) == str(outside)


def test_java_csharp_build_rsp_uses_relative_paths(tmp_path: Path) -> None:
    from compiler_pipeline import java_csharp

    out_dir = tmp_path / "work"
    (out_dir / "src").mkdir(parents=True)
    (out_dir / "resources").mkdir(parents=True)
    jrt = out_dir / "JRT.cs"
    main_cs = out_dir / "src" / "Main.cs"
    res = out_dir / "resources" / "data.txt"
    for p in (jrt, main_cs, res):
        p.write_text("", encoding="utf-8")

    migration = java_csharp.Migration(
        directory=out_dir,
        report={"files": ["src/Main.cs"]},
        files=[jrt, main_cs],
        resources={"data.txt": res},
        data={},
        tfm="net48",
    )

    fake_proc = MagicMock(returncode=0, stdout="", stderr="")
    with (
        patch.object(java_csharp, "find_framework_csc", return_value=["csc.exe"]),
        patch.object(java_csharp.subprocess, "run", return_value=fake_proc) as mock_run,
    ):
        built = java_csharp.build(migration, tfm="net48")

    assert built == out_dir / "migrated.exe"
    rsp = (out_dir / "build.rsp").read_text(encoding="utf-8")
    assert "-deterministic" in rsp.splitlines()
    assert '-out:"migrated.exe"' in rsp.splitlines()
    assert '"JRT.cs"' in rsp.splitlines()
    assert '"src/Main.cs"' in rsp.splitlines()
    assert '-resource:"resources/data.txt","data.txt"' in rsp.splitlines()
    assert str(out_dir) not in rsp
    assert mock_run.call_args.kwargs["cwd"] == str(out_dir)
    assert mock_run.call_args.args[0][-1] == "@build.rsp"


def test_translator_java_writes_timings_to_sidecar_not_report() -> None:
    java_src = (REPO_ROOT / "compiler_pipeline" / "java_csharp" / "Translator.java").read_text(encoding="utf-8")
    assert 'dir.resolve("timings.json")' in java_src
    assert r'\"ms\":{\"scan\":' in java_src
    report_idx = java_src.index('dir.resolve("report.json")')
    timings_idx = java_src.index('dir.resolve("timings.json")')
    # Ensure report.json construction does not include the wall-clock "ms" block.
    between = java_src[max(0, report_idx - 700):report_idx]
    assert r'\"ms\"' not in between
    assert timings_idx > report_idx
    assert "new TreeMap<>()" in java_src
    assert "new TreeSet<>(w.errors)" in java_src
    assert "new TreeMap<>(w.traps)" in java_src
    assert "new TreeMap<>(e.idiomaticCounts)" in java_src


# ---------------------------------------------------------------------------
# Ticket 1.7: CI Determinism Gate
# ---------------------------------------------------------------------------


def test_determinism_compare_detects_drift_and_ignores_timings(tmp_path: Path) -> None:
    dir_a = tmp_path / "a"
    dir_b = tmp_path / "b"
    dir_a.mkdir()
    dir_b.mkdir()
    (dir_a / "out.py").write_text("x = 1\n", encoding="utf-8")
    (dir_b / "out.py").write_text("x = 1\n", encoding="utf-8")
    (dir_a / "timings.json").write_text('{"ms":{"total":10}}\n', encoding="utf-8")
    (dir_b / "timings.json").write_text('{"ms":{"total":99}}\n', encoding="utf-8")

    count, diffs = determinism_check.compare_directories(dir_a, dir_b)
    assert count == 1
    assert diffs == []

    # Plant content drift.
    (dir_b / "out.py").write_text("x = 2\n", encoding="utf-8")
    _, diffs = determinism_check.compare_directories(dir_a, dir_b)
    assert len(diffs) == 1
    assert diffs[0].kind == "content_mismatch"
    assert diffs[0].path == "out.py"
    assert diffs[0].first_diff_line == 1

    # Plant file-set drift.
    (dir_b / "out.py").write_text("x = 1\n", encoding="utf-8")
    (dir_a / "extra_a.py").write_text("a = 1\n", encoding="utf-8")
    (dir_b / "extra_b.py").write_text("b = 1\n", encoding="utf-8")
    _, diffs = determinism_check.compare_directories(dir_a, dir_b)
    assert {(d.path, d.kind) for d in diffs} == {
        ("extra_a.py", "only_in_a"),
        ("extra_b.py", "only_in_b"),
    }


def test_determinism_check_on_runnable_subset() -> None:
    candidates = ["c-rust", "rust-c", "ts-python", "java-python"]
    results, _ = determinism_check.run_checks(candidates, timeout=120)
    by_name = {r.route: r for r in results}
    non_skipped = [r for r in results if r.status != "skipped"]
    assert non_skipped, "expected at least one locally runnable route"
    for r in results:
        assert r.status in ("passed", "skipped"), f"{r.route} failed: {r.status}: {r.reason} {r.diffs}"
    assert by_name["c-rust"].status == "passed"


def test_compiler_errors_are_not_mistaken_for_missing_tools():
    from ci.determinism_check import _MISSING_TOOL_MARKERS

    def skipped(text):
        return any(marker.lower() in text.lower() for marker in _MISSING_TOOL_MARKERS)

    assert not skipped("Main.java:3: error: cannot find symbol")
    assert not skipped("RouteError: source file not found: a.c")
    assert skipped("RouteError: Node.js is required for ts-python (node is not on PATH)")
    assert skipped("JavaCSharpError: JDK 17 with lib/src.zip is required")


def test_response_file_paths_outside_the_output_are_absolute(tmp_path, monkeypatch):
    from compiler_pipeline.java_csharp import _rsp_path

    monkeypatch.chdir(tmp_path)
    assert _rsp_path(Path("gen/src/A.cs"), Path("gen")) == "src/A.cs"
    assert Path(_rsp_path(Path("bin/x.dll"), Path("gen"))) == (tmp_path / "bin/x.dll").resolve()


def test_js_runtime_numbers_match_node():
    from compiler_pipeline.ts_python.runtime import js_rt

    assert js_rt.js_num_str(2.0**63) == "9223372036854776000"
    assert js_rt.js_num_str(-12.0) == "-12"
    for fn in (js_rt.JSMath.trunc, js_rt.JSMath.floor, js_rt.JSMath.ceil):
        assert fn(float("inf")) == float("inf") and fn(float("nan")) != fn(float("nan"))
    assert (js_rt.JSMath.trunc(-1.5), js_rt.JSMath.floor(-1.5), js_rt.JSMath.ceil(1.2)) == (-1.0, -2.0, 2.0)
