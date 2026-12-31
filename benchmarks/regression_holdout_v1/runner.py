"""Blind holdout benchmark runner across all 10 compiler-backed routes.

Compiles & runs each idiomatic holdout program in its source language, invokes
every applicable compiler-backed route, compiles & executes the emitted target,
and writes an honest JSON + Markdown scorecard.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from compiler_pipeline.oracle import available_toolchains, run_route_once  # noqa: E402

HOLDOUT_DIR = Path(__file__).resolve().parent
SCHEMA = "umig-holdout-scorecard-v1"

# Explicit mapping from source language -> list of (route_name, target_lang).
LANGUAGE_ROUTES: dict[str, list[tuple[str, str]]] = {
    "c": [("c-rust", "rust"), ("c-python", "python")],
    "cpp": [("cpp-csharp", "csharp")],
    "java": [("java-python", "python")],
    "csharp": [("csharp-java", "java")],
    "rust": [("rust-c", "c"), ("rust-cpp", "cpp"), ("rust-java", "java")],
    "python": [
        ("py-migrate", "c"),
        ("py-migrate", "cpp"),
        ("py-migrate", "java"),
        ("py-migrate", "rust"),
        ("py-migrate", "csharp"),
        ("py-migrate", "javascript"),
        ("py-migrate", "typescript"),
    ],
    "typescript": [("ts-python", "python")],
    "javascript": [("ts-python", "python")],
}

EXT_TO_LANG: dict[str, str] = {
    ".c": "c",
    ".cpp": "cpp",
    ".java": "java",
    ".cs": "csharp",
    ".rs": "rust",
    ".py": "python",
    ".ts": "typescript",
    ".mjs": "javascript",
    ".js": "javascript",
}

# Normalize internal oracle status names to the holdout scorecard taxonomy.
STATUS_MAP: dict[str, str] = {
    "matched": "matched",
    "clean_refusal": "clean_refusal",
    "rejected": "clean_refusal",
    "runtime_trap": "trap",
    "build_failed": "build_error",
    "silent_wrong_output": "silent_mismatch",
    "runtime_mismatch": "silent_mismatch",
    "migrator_crash": "migrator_crash",
    "timeout": "timeout",
    "baseline_failed": "source_error",
}

VALID_OUTCOMES = (
    "matched",
    "clean_refusal",
    "trap",
    "build_error",
    "silent_mismatch",
    "migrator_crash",
    "timeout",
    "source_error",
)


def classify_outcome(status: str) -> str:
    """Map an oracle/route status string to a canonical holdout outcome bucket."""
    return STATUS_MAP.get(status, "silent_mismatch")


def discover_holdout_programs(root: Path = HOLDOUT_DIR) -> list[dict[str, Any]]:
    """Discover all holdout source files under ``benchmarks/regression_holdout_v1/<lang>/``."""
    programs: list[dict[str, Any]] = []
    for lang_dir in sorted(p for p in root.iterdir() if p.is_dir() and p.name in LANGUAGE_ROUTES):
        for path in sorted(lang_dir.iterdir()):
            if not path.is_file() or path.suffix.lower() not in EXT_TO_LANG:
                continue
            lang = EXT_TO_LANG[path.suffix.lower()]
            programs.append({
                "id": f"{lang}/{path.name}",
                "lang": lang,
                "path": path,
                "filename": path.name,
                "routes": LANGUAGE_ROUTES[lang],
            })
    return programs


def _run_holdout_task(
    prog: dict[str, Any],
    source_text: str,
    route_name: str,
    target_lang: str,
    timeout: int,
) -> dict[str, Any]:
    r_t0 = time.monotonic()
    raw = run_route_once(
        source_text,
        prog["lang"],
        target_lang,
        route=route_name,
        filename=prog["filename"],
        timeout=timeout,
    )
    elapsed = round(time.monotonic() - r_t0, 3)
    outcome = classify_outcome(raw.get("status", "migrator_crash"))

    row: dict[str, Any] = {
        "program": prog["id"],
        "source_language": prog["lang"],
        "target_language": target_lang,
        "route": route_name,
        "outcome": outcome,
        "elapsed_s": elapsed,
        "detail": str(raw.get("detail", ""))[:800],
    }
    if "expected" in raw:
        exp = raw["expected"]
        row["expected_exit"] = exp[0]
        row["expected_stdout_preview"] = str(exp[1])[:240]
    if "actual" in raw:
        act = raw["actual"]
        row["actual_exit"] = act[0]
        row["actual_stdout_preview"] = str(act[1])[:240]
    return row


def run_holdout(
    *,
    root: Path = HOLDOUT_DIR,
    routes_filter: set[str] | None = None,
    langs_filter: set[str] | None = None,
    timeout: int = 20,
    jobs: int = 1,
) -> dict[str, Any]:
    """Execute the holdout suite and return a structured scorecard dictionary."""
    t0 = time.monotonic()
    toolchains = available_toolchains()
    programs = discover_holdout_programs(root)
    if langs_filter:
        programs = [p for p in programs if p["lang"] in langs_filter]

    tasks: list[tuple[dict[str, Any], str, str, str]] = []
    for prog in programs:
        source_text = prog["path"].read_text(encoding="utf-8")
        for route_name, target_lang in prog["routes"]:
            if routes_filter and route_name not in routes_filter:
                continue
            if not (toolchains.get(prog["lang"], False) and toolchains.get(target_lang, False)):
                continue
            tasks.append((prog, source_text, route_name, target_lang))

    effective_jobs = max(1, int(jobs))
    if effective_jobs <= 1 or len(tasks) <= 1:
        results = [
            _run_holdout_task(prog, source_text, route_name, target_lang, timeout)
            for prog, source_text, route_name, target_lang in tasks
        ]
    else:
        ordered: list[dict[str, Any] | None] = [None] * len(tasks)
        with ThreadPoolExecutor(max_workers=min(effective_jobs, len(tasks))) as pool:
            future_to_idx = {
                pool.submit(_run_holdout_task, prog, source_text, route_name, target_lang, timeout): idx
                for idx, (prog, source_text, route_name, target_lang) in enumerate(tasks)
            }
            for fut in as_completed(future_to_idx):
                idx = future_to_idx[fut]
                ordered[idx] = fut.result()
        results = [row for row in ordered if row is not None]

    counts: Counter[str] = Counter()
    by_route: dict[str, Counter[str]] = {}
    silent_mismatches: list[dict[str, Any]] = []
    for row in results:
        outcome = row["outcome"]
        counts[outcome] += 1
        by_route.setdefault(row["route"], Counter())[outcome] += 1
        if outcome == "silent_mismatch":
            silent_mismatches.append(row)

    total = len(results)
    accepted = total - counts["clean_refusal"] - counts["source_error"]
    scorecard: dict[str, Any] = {
        "schema": SCHEMA,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "toolchains": toolchains,
        "program_count": len(programs),
        "total_runs": total,
        "accepted_runs": accepted,
        "elapsed_s": round(time.monotonic() - t0, 3),
        "totals": {k: int(counts[k]) for k in VALID_OUTCOMES},
        "by_route": {
            route: {k: int(ctr[k]) for k in VALID_OUTCOMES}
            for route, ctr in sorted(by_route.items())
        },
        "silent_mismatches": silent_mismatches,
        "results": results,
    }
    return scorecard


def render_markdown(scorecard: dict[str, Any], *, title: str = "Blind Holdout Cold Baseline Scorecard") -> str:
    """Render a concise, honest Markdown scorecard."""
    tot = scorecard["totals"]
    total_runs = scorecard["total_runs"]
    accepted = scorecard["accepted_runs"]
    match_pct_all = (tot["matched"] / total_runs * 100) if total_runs else 0.0
    match_pct_acc = (tot["matched"] / accepted * 100) if accepted else 0.0

    lines = [
        f"# {title}",
        "",
        "> Cold first-pass metrics recorded **before** any compiler fix. "
        "Do NOT tune route code to individual holdout files.",
        "",
        f"- **Timestamp (UTC):** {scorecard['timestamp']}",
        f"- **Schema:** `{scorecard['schema']}`",
        f"- **Holdout Programs:** {scorecard['program_count']}",
        f"- **Total (program, route, target) Runs:** {total_runs}",
        f"- **Elapsed:** {scorecard['elapsed_s']}s",
        f"- **Toolchains:** {', '.join(f'{k}={v}' for k, v in scorecard['toolchains'].items())}",
        "",
        "## Aggregate Outcomes",
        "",
        "| Metric | Count | Share |",
        "| --- | ---: | ---: |",
        f"| `matched` | {tot['matched']} | {match_pct_all:.1f}% of all ({match_pct_acc:.1f}% of accepted) |",
        f"| `clean_refusal` | {tot['clean_refusal']} | {(tot['clean_refusal'] / total_runs * 100) if total_runs else 0.0:.1f}% |",
        f"| `trap` (exit 70) | {tot['trap']} | {(tot['trap'] / total_runs * 100) if total_runs else 0.0:.1f}% |",
        f"| `build_error` | {tot['build_error']} | {(tot['build_error'] / total_runs * 100) if total_runs else 0.0:.1f}% |",
        f"| **`silent_mismatch` (P0)** | **{tot['silent_mismatch']}** | {(tot['silent_mismatch'] / total_runs * 100) if total_runs else 0.0:.1f}% |",
        f"| `migrator_crash` | {tot['migrator_crash']} | {(tot['migrator_crash'] / total_runs * 100) if total_runs else 0.0:.1f}% |",
        f"| `timeout` | {tot['timeout']} | {(tot['timeout'] / total_runs * 100) if total_runs else 0.0:.1f}% |",
        f"| `source_error` | {tot['source_error']} | {(tot['source_error'] / total_runs * 100) if total_runs else 0.0:.1f}% |",
        "",
        "## Per-Route Breakdown",
        "",
        "| Route | matched | clean_refusal | trap | build_error | silent_mismatch | migrator_crash | timeout | source_error |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for route, ctr in scorecard["by_route"].items():
        lines.append(
            f"| `{route}` | {ctr['matched']} | {ctr['clean_refusal']} | {ctr['trap']} | "
            f"{ctr['build_error']} | {ctr['silent_mismatch']} | {ctr['migrator_crash']} | "
            f"{ctr['timeout']} | {ctr['source_error']} |"
        )

    lines.extend([
        "",
        "## Detailed Results",
        "",
        "| Program | Route | Target | Outcome | Time (s) | Notes |",
        "| --- | --- | --- | --- | ---: | --- |",
    ])
    for row in scorecard["results"]:
        note = row["detail"].replace("\n", " ").replace("|", "\\|")[:140]
        lines.append(
            f"| `{row['program']}` | `{row['route']}` | `{row['target_language']}` | "
            f"`{row['outcome']}` | {row['elapsed_s']:.2f} | {note} |"
        )

    if scorecard["silent_mismatches"]:
        lines.extend([
            "",
            "## Silent Mismatches (P0 — Action Required on Route Tracks)",
            "",
        ])
        for row in scorecard["silent_mismatches"]:
            lines.extend([
                f"### `{row['program']}` via `{row['route']}` -> `{row['target_language']}`",
                "",
                f"- **Detail:** `{row['detail']}`",
                f"- **Expected (exit {row.get('expected_exit')}):** `{row.get('expected_stdout_preview', '')!r}`",
                f"- **Actual (exit {row.get('actual_exit')}):** `{row.get('actual_stdout_preview', '')!r}`",
                "",
            ])
    else:
        lines.extend([
            "",
            "## Silent Mismatches (P0)",
            "",
            "None observed in this run.",
            "",
        ])

    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--routes", default=None, help="Comma-separated route filter")
    parser.add_argument("--langs", default=None, help="Comma-separated source language filter")
    parser.add_argument("--timeout", type=int, default=20)
    parser.add_argument("--jobs", "-j", type=int, default=1, help="Number of parallel worker threads for independent holdout runs")
    parser.add_argument("--json-out", type=Path, default=HOLDOUT_DIR / "baseline_scorecard.json")
    parser.add_argument("--md-out", type=Path, default=HOLDOUT_DIR / "BASELINE.md")
    parser.add_argument("--fail-on-silent", action="store_true")
    args = parser.parse_args(argv)

    routes_filter = {x.strip() for x in args.routes.split(",") if x.strip()} if args.routes else None
    langs_filter = {x.strip() for x in args.langs.split(",") if x.strip()} if args.langs else None
    scorecard = run_holdout(
        routes_filter=routes_filter,
        langs_filter=langs_filter,
        timeout=args.timeout,
        jobs=args.jobs,
    )

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(scorecard, indent=2) + "\n", encoding="utf-8")
    md = render_markdown(scorecard)
    if args.md_out:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(md, encoding="utf-8")
    print(md)
    if args.fail_on_silent and scorecard["totals"]["silent_mismatch"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
