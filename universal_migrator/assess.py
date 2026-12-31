"""Read-only migration-readiness assessment (`umig assess`)."""
from __future__ import annotations

import argparse
import html as _html
import json
import re
import sys
from collections import Counter
from importlib import resources
from pathlib import Path

from repository_engine.engine import analyze
from repository_engine.engine import report as build_repo_report
from repository_engine.inventory import Limits
from repository_engine.suite import discover_suite_commands
from universal_migrator.io import json_bytes, write_new_file

_EXT_TO_LANG: dict[str, str] = {
    ".py": "python",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".java": "java",
    ".cs": "csharp",
    ".rs": "rust",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
}
_SKIP_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "target", "bin", "obj", "build", "dist", "__pycache__"})
_BLOCKER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("dynamic_eval_exec", re.compile(r"\b(?:eval|exec)\s*\(")),
    ("unsafe_rust", re.compile(r"\bunsafe\s*\{")),
    ("inline_asm", re.compile(r"\b(?:__asm__|asm!)\s*\(")),
    ("reflection_call", re.compile(r"\b(?:Class\.forName|getattr|setattr|delattr)\s*\(")),
)
_ADAPTER_HINTS: tuple[tuple[str, str], ...] = (
    (r"\b(?:slf4j|logging|ILogger|console\.log)\b", "logging"),
    (r"\b(?:jackson|Newtonsoft\.Json|serde_json|JSON\.parse|json\.loads)\b", "json"),
    (r"\b(?:axios|reqwest|HttpClient|requests\.get)\b", "http-client"),
    (r"\b(?:fastapi|flask|express|RestController|AspNetCore|axum)\b", "web-api"),
    (r"\b(?:junit|pytest|jest|vitest|Xunit|NUnit)\b", "testing"),
)

_DIAGNOSTIC_TO_GAP: dict[str, tuple[str, str]] = {
    "LOCK_EDGE_UNRESOLVED": (
        "managed_dependency_resolution",
        "Supply evaluated lock/dependency evidence or isolate pure-source modules.",
    ),
    "REQUIREMENT_UNRESOLVED": (
        "production_target_selection",
        "Pin local wheel/source dependencies or separate third-party adapters.",
    ),
    "PYTHON_BINDINGS_UNRESOLVED": (
        "python_static_module_metadata",
        "Check Python package roots/imports or pass explicit entry metadata.",
    ),
    "COMPILE_ITEM_UNEVALUATED": (
        "managed_dependency_resolution",
        "Export MSBuild evaluated items via `--msbuild-items`.",
    ),
    "FILE_NOT_FOUND": (
        "production_target_selection",
        "Verify declared relative source paths exist inside the repository root.",
    ),
    "SYMLINK_SKIPPED": (
        "source_link_scope",
        "Replace symbolic links with regular files inside the repository root.",
    ),
    "PARSE_ERROR": (
        "production_target_selection",
        "Exclude non-production scripts/docs or narrow the target with `--unit` / `--entry`.",
    ),
}

def _load_gap_descriptions() -> dict[str, str]:
    try:
        pkg_file = resources.files("universal_migrator") / "data" / "portable-capability-gaps.json"
        if pkg_file.is_file():
            data = json.loads(pkg_file.read_text(encoding="utf-8"))
            caps = data.get("capabilities")
            if isinstance(caps, dict):
                return {str(k): str(v) for k, v in caps.items()}
    except (OSError, ValueError, ModuleNotFoundError):
        pass
    return {}


def assess_repository(root: Path, *, target_language: str | None = None) -> dict[str, object]:
    """Run read-only repository discovery and produce a ranked migration-readiness report."""
    root_path = Path(root).resolve()
    graph = analyze(root_path, limits=Limits())
    repo_rep = build_repo_report(graph, target_language)
    suite_rep = discover_suite_commands(root_path)
    gap_descriptions = _load_gap_descriptions()

    diag_counts: Counter[str] = Counter()
    diag_examples: dict[str, list[str]] = {}
    for d in graph.diagnostics:
        diag_counts[d.code] += 1
        examples = diag_examples.setdefault(d.code, [])
        if len(examples) < 3:
            examples.append(f"{d.owner}: {d.detail}")

    ranked_blockers = []
    for code, count in sorted(diag_counts.items(), key=lambda kv: (-kv[1], kv[0])):
        gap_id, adaptation = _DIAGNOSTIC_TO_GAP.get(
            code,
            ("production_target_selection", f"Inspect diagnostic `{code}` with `umig explain {code}`."),
        )
        ranked_blockers.append({
            "code": code,
            "count": count,
            "capability_gap": gap_id,
            "capability_description": gap_descriptions.get(gap_id, ""),
            "suggested_adaptation": adaptation,
            "examples": diag_examples.get(code, []),
        })

    plans = repo_rep.get("plans", [])
    recommendations: list[str] = []
    if not plans:
        recommendations.append("No formal build targets detected; use single-file strict or `--discover` on a module entry.")
    else:
        recommendations.append(
            f"Detected {len(plans)} build target(s); run `umig repository` to inspect full closure and `framework_candidates`."
        )
    if suite_rep["candidates"]:
        ids = ", ".join(c["id"] for c in suite_rep["candidates"])
        recommendations.append(f"Found candidate upstream test manifests ({ids}); wire them into `umig repository verify-suite`.")
    else:
        recommendations.append("No recognized upstream test manifests detected; declare `repository-suite-v1` cases manually.")
    if ranked_blockers:
        top = ranked_blockers[0]["code"]
        recommendations.append(f"Resolve top blocker `{top}` first (run `umig explain {top}`).")

    file_readiness, detected_langs, c_files = _scan_file_readiness(root_path)
    fw_boundaries: list[dict[str, object]] = []
    if target_language:
        try:
            from compiler_pipeline.routes.frameworks_bridge import detect_framework_boundaries
            for src_lang in sorted(detected_langs):
                if src_lang == target_language:
                    continue
                try:
                    b = detect_framework_boundaries(root_path, src_lang, target_language)
                    if b.get("detected_frameworks"):
                        fw_boundaries.append(b)
                except (OSError, ValueError):
                    continue
        except ImportError:
            pass
    c_analysis: dict[str, object] | None = None
    if c_files:
        try:
            from compiler_pipeline.c_rust.analysis_bridge import analyze_c_sources
            c_analysis = analyze_c_sources(c_files[:25], frontend="builtin", trusted=False)
        except Exception:
            c_analysis = {"analyzed_files": len(c_files), "status": "unavailable"}

    return {
        "schema": "assess-report-v1",
        "root": str(root_path),
        "target_language": target_language,
        "summary": {
            **repo_rep.get("summary", {}),
            "target_count": len(plans),
            "blocker_kinds": len(ranked_blockers),
            "total_diagnostics": sum(diag_counts.values()),
            "suite_candidate_count": len(suite_rep["candidates"]),
            "source_file_count": len(file_readiness),
            "green_files": sum(1 for r in file_readiness if r["status"] == "green"),
            "yellow_files": sum(1 for r in file_readiness if r["status"] == "yellow"),
            "red_files": sum(1 for r in file_readiness if r["status"] == "red"),
        },
        "ranked_blockers": ranked_blockers,
        "suite_candidates": suite_rep["candidates"],
        "file_readiness": file_readiness,
        "framework_boundaries": fw_boundaries,
        "c_analysis": c_analysis,
        "recommendations": recommendations,
    }


def _scan_file_readiness(root_path: Path) -> tuple[list[dict[str, object]], set[str], list[Path]]:
    rows: list[dict[str, object]] = []
    langs: set[str] = set()
    c_files: list[Path] = []
    for path in sorted(root_path.rglob("*")):
        if not path.is_file():
            continue
        if any(part in _SKIP_DIRS for part in path.relative_to(root_path).parts):
            continue
        lang = _EXT_TO_LANG.get(path.suffix.lower())
        if not lang:
            continue
        langs.add(lang)
        if path.suffix.lower() == ".c":
            c_files.append(path)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        loc = len(text.splitlines())
        blockers: list[str] = []
        for name, pat in _BLOCKER_PATTERNS:
            hits = len(pat.findall(text))
            if hits:
                blockers.append(f"{name} ({hits})")
        packs = sorted({pack for pat, pack in _ADAPTER_HINTS if re.search(pat, text)})
        if blockers:
            status = "red"
            roi = round(max(1.0, loc / (10.0 * len(blockers))), 1)
        elif packs:
            status = "yellow"
            roi = round(max(1.0, loc / 5.0), 1)
        else:
            status = "green"
            roi = round(max(1.0, loc / 2.0), 1)
        rows.append({
            "path": path.relative_to(root_path).as_posix(),
            "language": lang,
            "loc": loc,
            "status": status,
            "blockers": blockers,
            "recommended_packs": packs,
            "roi_score": roi,
        })
    rows.sort(key=lambda r: ({"red": 0, "yellow": 1, "green": 2}[str(r["status"])], -float(r["roi_score"]), str(r["path"])))
    return rows, langs, c_files


def generate_heatmap_html(rep: dict[str, object]) -> str:
    """Render a self-contained offline HTML migration-readiness heatmap (zero external assets)."""
    summary = rep.get("summary") or {}
    rows = rep.get("file_readiness") or []
    blockers = (rep.get("ranked_blockers") or [])[:5]
    esc = _html.escape

    row_html = []
    for r in rows:
        st = str(r.get("status", "green"))
        badge = {"green": "bg-green", "yellow": "bg-yellow", "red": "bg-red"}.get(st, "bg-green")
        btxt = esc(", ".join(r.get("blockers") or []) or "-")
        ptxt = esc(", ".join(r.get("recommended_packs") or []) or "-")
        row_html.append(
            f"<tr class='{badge}'>"
            f"<td>{esc(str(r.get('path', '')))}</td>"
            f"<td>{esc(str(r.get('language', '')))}</td>"
            f"<td class='num'>{int(r.get('loc', 0))}</td>"
            f"<td><span class='pill {badge}'>{esc(st.upper())}</span></td>"
            f"<td>{btxt}</td>"
            f"<td>{ptxt}</td>"
            f"<td class='num'>{r.get('roi_score', 0)}</td>"
            "</tr>"
        )
    blocker_html = "".join(
        f"<li><strong>{esc(str(b.get('code', '')))}</strong> (x{int(b.get('count', 0))}): {esc(str(b.get('suggested_adaptation', '')))}</li>"
        for b in blockers
    ) or "<li>No repository-level blockers detected.</li>"
    fw_count = len(rep.get("framework_boundaries") or [])
    return (
        "<!DOCTYPE html>\n<html lang='en'><head><meta charset='utf-8'>"
        "<title>Migration Readiness Heatmap</title>"
        "<style>"
        "body{font-family:system-ui,sans-serif;margin:24px;color:#1b1f24;background:#f6f8fa}"
        "h1{margin:0 0 8px 0}.meta{color:#57606a;margin-bottom:16px}"
        ".cards{display:flex;gap:12px;margin-bottom:16px;flex-wrap:wrap}"
        ".card{background:#fff;border:1px solid #d0d7de;border-radius:8px;padding:12px 16px;min-width:120px}"
        ".card .val{font-size:24px;font-weight:700}"
        "table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #d0d7de}"
        "th,td{padding:8px 10px;border-bottom:1px solid #d8dee4;text-align:left;font-size:13px}"
        "th{background:#f0f3f6}.num{text-align:right}"
        "tr.bg-green td:first-child{border-left:4px solid #2da44e}"
        "tr.bg-yellow td:first-child{border-left:4px solid #bf8700}"
        "tr.bg-red td:first-child{border-left:4px solid #cf222e}"
        ".pill{padding:2px 8px;border-radius:10px;font-size:11px;font-weight:600}"
        ".pill.bg-green{background:#dafbe1;color:#1a7f37}"
        ".pill.bg-yellow{background:#fff8c5;color:#9a6700}"
        ".pill.bg-red{background:#ffebe9;color:#cf222e}"
        "</style></head><body>"
        f"<h1>Migration Readiness Heatmap</h1>"
        f"<div class='meta'>Root: {esc(str(rep.get('root', '')))} | Target: {esc(str(rep.get('target_language') or 'unspecified'))} | Framework boundaries: {fw_count}</div>"
        "<div class='cards'>"
        f"<div class='card'><div>Green</div><div class='val'>{int(summary.get('green_files', 0))}</div></div>"
        f"<div class='card'><div>Yellow</div><div class='val'>{int(summary.get('yellow_files', 0))}</div></div>"
        f"<div class='card'><div>Red</div><div class='val'>{int(summary.get('red_files', 0))}</div></div>"
        f"<div class='card'><div>Diagnostics</div><div class='val'>{int(summary.get('total_diagnostics', 0))}</div></div>"
        "</div>"
        "<h2>Top Ranked Blockers</h2><ul>" + blocker_html + "</ul>"
        "<h2>File Readiness</h2>"
        "<table><thead><tr><th>File</th><th>Language</th><th class='num'>LOC</th><th>Status</th><th>Blockers</th><th>Adapter Packs</th><th class='num'>ROI</th></tr></thead>"
        "<tbody>" + "".join(row_html) + "</tbody></table>"
        "</body></html>\n"
    )


def format_text(rep: dict[str, object]) -> str:
    """Format an assess report for terminal display."""
    summary = rep["summary"]
    lines = [
        f"Migration Readiness Assessment: {rep['root']}",
        f"Targets: {summary.get('target_count', 0)} | Diagnostics: {summary.get('total_diagnostics', 0)} | Suite candidates: {summary.get('suite_candidate_count', 0)}",
    ]
    if rep["ranked_blockers"]:
        lines.extend(["", "Ranked Blockers:"])
        for b in rep["ranked_blockers"]:
            lines.append(f"  - {b['code']} (x{b['count']}) -> gap `{b['capability_gap']}`: {b['suggested_adaptation']}")
    if rep["suite_candidates"]:
        lines.extend(["", "Candidate Upstream Tests:"])
        for c in rep["suite_candidates"]:
            lines.append(f"  - {c['id']} ({c['manifest']}): {' '.join(c['command'])}")
    lines.extend(["", "Recommendations:"])
    for r in rep["recommendations"]:
        lines.append(f"  * {r}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="umig assess", description=__doc__)
    parser.add_argument("root", type=Path, help="Repository directory to assess")
    parser.add_argument("--to", choices=("python", "c", "cpp", "java", "rust", "csharp"), help="Optional target language")
    parser.add_argument("-o", "--output", type=Path, help="Write JSON assessment to a new file")
    parser.add_argument("--heatmap", type=Path, help="Write self-contained HTML migration-readiness heatmap")
    parser.add_argument("--json", action="store_true", help="Emit JSON output to stdout")
    args = parser.parse_args(argv)
    try:
        rep = assess_repository(args.root, target_language=args.to)
        if args.output is not None:
            write_new_file(args.output, json_bytes(rep))
        if args.heatmap is not None:
            write_new_file(args.heatmap, generate_heatmap_html(rep).encode("utf-8"))
        if args.json or (args.output is None and args.heatmap is None):
            if args.json:
                sys.stdout.write(json_bytes(rep).decode("utf-8"))
            else:
                print(format_text(rep))
        return 0
    except (OSError, ValueError) as exc:
        print(f"assessment rejected: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
