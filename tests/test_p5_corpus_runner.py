"""Tests for Phase 11.1 P5 100-item stratified offline corpus & runner."""
from __future__ import annotations

import json
from pathlib import Path

from ci.p5_corpus_runner import run_corpus

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "validation" / "p5_corpus_manifest.json"


def test_p5_manifest_has_100_honest_stratified_items() -> None:
    assert MANIFEST.is_file()
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    items = data["items"]
    assert len(items) == 100
    langs: dict[str, int] = {}
    for item in items:
        assert item["source_kind"] in ("upstream-repo", "benchmark-module")
        assert item["license"]
        assert item["sha256"]
        assert len(item["sha256"]) == 64
        langs[item["source_lang"]] = langs.get(item["source_lang"], 0) + 1
        if item["source_kind"] == "upstream-repo":
            assert item["path"].startswith("build/upstream/")
    assert len(langs) == 8
    assert all(12 <= count <= 13 for count in langs.values())


def test_p5_runner_smoke_on_subset() -> None:
    payload = run_corpus(MANIFEST, jobs=1, offline=True, limit=3)
    assert payload["schema"] == "p5-corpus-matrix-v1"
    assert payload["summary"]["total"] == 3
    assert payload["summary"]["silent_mismatches"] == 0
    assert payload["proof"] is False
