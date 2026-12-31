"""Tests for Phase 10.2 built-in ecosystem adapter packs."""
from __future__ import annotations

import json
from pathlib import Path
import shutil

import pytest

from compiler_pipeline.routes.frameworks_bridge import recommend_adapter_packs
from compiler_pipeline.routes.stdlib_bridge import (
    list_adapter_packs,
    load_adapter_pack,
    merge_adapter_rules,
)

EXPECTED_PACKS = ("http-client", "json", "logging", "testing", "web-api")


def test_all_five_packs_discover_and_validate() -> None:
    names = list_adapter_packs()
    for pack in EXPECTED_PACKS:
        assert pack in names
        rs = load_adapter_pack(pack)
        assert len(rs.rules) >= 1


def test_merge_adapter_rules_with_user_file(tmp_path: Path) -> None:
    user_file = tmp_path / "custom.json"
    user_file.write_text(
        json.dumps(
            {
                "rules": [
                    {
                        "id": "custom-log",
                        "source_lang": "javascript",
                        "target_lang": "python",
                        "source_symbol": "customLog",
                        "target_template": "print({0})",
                        "imports": [],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    merged = merge_adapter_rules(user_file, ["logging", "json"])
    ids = {r.rule_id for r in merged.rules}
    assert "custom-log" in ids
    assert any("log" in r.rule_id for r in merged.rules)
    assert any("json" in r.rule_id for r in merged.rules)


def test_recommend_adapter_packs_from_boundaries() -> None:
    fake = {
        "detected_frameworks": [
            {"category": "web", "framework": "express"},
            {"category": "http", "framework": "axios"},
            {"category": "test", "framework": "jest"},
        ]
    }
    assert recommend_adapter_packs(fake) == ["http-client", "testing", "web-api"]


@pytest.mark.skipif(not shutil.which("node"), reason="node missing")
def test_ts_python_accepts_adapter_pack(tmp_path: Path) -> None:
    from compiler_pipeline.ts_python import migrate

    src = tmp_path / "app.js"
    src.write_text("function greet(name) { console.log(name); return name; }\nmodule.exports = { greet };\n", encoding="utf-8")
    out = tmp_path / "out"
    rep = migrate([src], out, adapter_packs=["logging"])
    assert rep["adapter_packs"] == ["logging"]
    assert "adapters" in rep
