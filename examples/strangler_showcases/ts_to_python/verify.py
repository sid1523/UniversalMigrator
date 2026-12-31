"""Offline verification for Enterprise Strangler Showcase 3 (TS/Node -> Python)."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.routes.frameworks_bridge import emit_framework_bootstrap
from compiler_pipeline.ts_python import migrate

HERE = Path(__file__).resolve().parent


def verify() -> dict[str, object]:
    with TemporaryDirectory(prefix="umig-showcase-tp-") as tmp:
        out = Path(tmp) / "out"
        rep = migrate(
            [HERE / "src" / "pricing.js"],
            out,
            tests=[HERE / "tests" / "pricing.test.js"],
            adapter_packs=["web-api"],
            clean=True,
            trusted=True,
        )
        assert rep["status"] == "tested-only"
        tg = rep["tests_gate"]
        assert tg["tests"] == 2
        assert tg["same"] == 2
        assert tg["different"] == {}

        boot = emit_framework_bootstrap(
            {
                "detected_frameworks": [{"framework": "express", "category": "web"}],
                "summary": {"web_frameworks": ["express"], "has_framework_boundaries": True},
            },
            "python",
            out / "framework_bootstrap",
        )
        assert boot["emitted"] is True
        assert (out / "framework_bootstrap" / "app.py").is_file()
        return {"showcase": "ts_to_python", "status": rep["status"], "tests_matched": tg["same"]}


if __name__ == "__main__":
    print(verify())
