"""Tests for Phase 10.4 `umig assess --heatmap report.html` across 5 multi-language repos."""
from __future__ import annotations

from pathlib import Path

from universal_migrator.assess import assess_repository, generate_heatmap_html, main


def _make_five_repos(base: Path) -> list[tuple[Path, str]]:
    repos: list[tuple[Path, str]] = []

    r1 = base / "c_repo"
    r1.mkdir()
    (r1 / "math.c").write_text("int add(int a, int b) { return a + b; }\n", encoding="utf-8")
    repos.append((r1, "rust"))

    r2 = base / "py_repo"
    r2.mkdir()
    (r2 / "app.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")
    (r2 / "bad.py").write_text("x = eval('1+1')\n", encoding="utf-8")
    repos.append((r2, "rust"))

    r3 = base / "java_repo"
    r3.mkdir()
    (r3 / "pom.xml").write_text("<project><modelVersion>4.0.0</modelVersion></project>\n", encoding="utf-8")
    src = r3 / "src" / "main" / "java"
    src.mkdir(parents=True)
    (src / "Svc.java").write_text("import org.springframework.web.bind.annotation.RestController;\npublic class Svc {}\n", encoding="utf-8")
    repos.append((r3, "csharp"))

    r4 = base / "ts_repo"
    r4.mkdir()
    (r4 / "package.json").write_text('{"name":"api","dependencies":{"express":"^4.18.0"}}\n', encoding="utf-8")
    (r4 / "server.ts").write_text("import express from 'express';\nexport const v: number = 1;\n", encoding="utf-8")
    repos.append((r4, "python"))

    r5 = base / "mixed_repo"
    r5.mkdir()
    (r5 / "lib.c").write_text("#include <stdint.h>\nint32_t f(int32_t x) { return x * 2; }\n", encoding="utf-8")
    (r5 / "helper.py").write_text("def inc(x: int) -> int:\n    return x + 1\n", encoding="utf-8")
    (r5 / "mod.rs").write_text("pub fn sq(x: i32) -> i32 { x * x }\n", encoding="utf-8")
    repos.append((r5, "rust"))

    return repos


def test_assess_heatmap_five_repos_offline_self_contained(tmp_path: Path) -> None:
    repos = _make_five_repos(tmp_path)
    for idx, (repo, target) in enumerate(repos):
        rep = assess_repository(repo, target_language=target)
        assert rep["schema"] == "assess-report-v1"
        assert "file_readiness" in rep
        assert "framework_boundaries" in rep
        assert len(rep["file_readiness"]) >= 1
        html = generate_heatmap_html(rep)
        assert "<!DOCTYPE html>" in html
        assert "http://" not in html and "https://" not in html
        assert "Migration Readiness Heatmap" in html

        out_html = tmp_path / f"heatmap_{idx}.html"
        rc = main([str(repo), "--to", target, "--heatmap", str(out_html)])
        assert rc == 0
        assert out_html.is_file()
        assert out_html.read_text(encoding="utf-8") == html
