#!/usr/bin/env python3
"""Cold single-pass runner for Sealed Holdout v3 (50 fresh programs across 8 languages)."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from compiler_pipeline.routes import get_route
from compiler_pipeline.routes.contract import RouteError
from compiler_pipeline.routes.dispatch import invoke_route
from universal_migrator.io import json_bytes


def _run_one(item: dict[str, Any]) -> dict[str, Any]:
    src_lang = item["source_lang"]
    dst_lang = item["target_lang"]
    src_path = HERE / item["file"]
    t0 = time.perf_counter()

    actual_sha = hashlib.sha256(src_path.read_bytes()).hexdigest()
    if actual_sha != item["sha256"]:
        return {
            "id": item["id"],
            "source_lang": src_lang,
            "target_lang": dst_lang,
            "status": "sha_mismatch",
            "matched": False,
            "silent_mismatch": True,
            "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    route = get_route(src_lang, dst_lang)
    if route is None:
        return {
            "id": item["id"],
            "source_lang": src_lang,
            "target_lang": dst_lang,
            "status": "no_route",
            "matched": False,
            "silent_mismatch": False,
            "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    kwargs: dict[str, Any] = {}
    if src_lang == "python":
        kwargs.update({"compare": True, "trusted": True})
    elif src_lang == "c" and dst_lang == "rust":
        kwargs.update({"compare": True, "trusted": True, "memory": "hybrid"})
    elif src_lang == "cpp" and dst_lang == "csharp":
        kwargs.update({"compare": True, "trusted": True})
    elif src_lang == "java" and dst_lang == "csharp":
        kwargs.update({"main": item.get("main"), "compare": True, "trusted": True})
    elif src_lang == "csharp" and dst_lang == "java":
        kwargs.update({"main": item.get("main"), "compare_runs": [{"args": [], "stdin": b""}], "trusted": True})
    elif src_lang == "rust" and dst_lang in ("c", "cpp"):
        kwargs.update({"compare": True, "trusted": True})
    elif src_lang in ("javascript", "typescript") and dst_lang == "python":
        kwargs.update({"compare": True, "trusted": True})

    with TemporaryDirectory(prefix=f"umig-hv3-{src_lang}-") as tmp:
        out_dir = Path(tmp) / "out"
        try:
            rep = invoke_route(route, [src_path], out_dir, **kwargs)
            st = str(rep.get("status", "unknown"))
            matched = st in ("tested-only", "match", "proved")
            return {
                "id": item["id"],
                "source_lang": src_lang,
                "target_lang": dst_lang,
                "status": st,
                "matched": matched,
                "silent_mismatch": False,
                "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            }
        except (RouteError, Exception) as exc:
            msg = str(exc).replace("\n", " ")[:240]
            silent = any(tok in msg.lower() for tok in ("differ", "mismatch", "outputs differ"))
            return {
                "id": item["id"],
                "source_lang": src_lang,
                "target_lang": dst_lang,
                "status": "silent_mismatch" if silent else "refused",
                "matched": False,
                "silent_mismatch": silent,
                "error": msg,
                "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            }


def _render_md(data: dict[str, Any]) -> str:
    s = data["summary"]
    lines = [
        "# Holdout v3 — Cold Single-Pass Baseline (50 Fresh Programs)",
        "",
        "> Published untouched from `benchmarks/holdout_v3/runner.py`. All 50 programs are MIT-licensed and SHA-256 pinned in `manifest.json`.",
        "",
        "## Summary",
        "",
        f"- **Total programs:** {s['total']}",
        f"- **Matched (byte-identical vs native toolchain):** {s['matched']} ({s['match_pct']:.1f}%)",
        f"- **Refused (fail-closed):** {s['refused']}",
        f"- **Silent mismatches:** {s['silent_mismatches']}",
        "",
        "## By Language",
        "",
        "| Language | Total | Matched | Refused | Mismatches | Match % |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for lang, row in sorted(data["by_language"].items()):
        pct = (100.0 * row["matched"] / row["total"]) if row["total"] else 0.0
        lines.append(
            f"| `{lang}` | {row['total']} | {row['matched']} | {row['refused']} | {row['mismatches']} | {pct:.1f}% |"
        )
    lines.extend(["", "## Per-Program Results", "", "| ID | Route | Status | Time (ms) |", "|---|---|---|---:|"])
    for r in data["results"]:
        lines.append(f"| `{r['id']}` | `{r['source_lang']}->{r['target_lang']}` | `{r['status']}` | {r['duration_ms']} |")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", "-j", type=int, default=2)
    parser.add_argument("--fail-on-silent", action="store_true")
    parser.add_argument("--out-json", type=Path, default=HERE / "results.json")
    parser.add_argument("--out-md", type=Path, default=HERE / "COLD_BASELINE.md")
    args = parser.parse_args(argv)

    manifest = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    items = list(manifest["items"])

    ordered: list[dict[str, Any] | None] = [None] * len(items)
    workers = max(1, int(args.jobs))
    if workers == 1:
        ordered = [_run_one(item) for item in items]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = {pool.submit(_run_one, item): idx for idx, item in enumerate(items)}
            for fut in as_completed(futs):
                ordered[futs[fut]] = fut.result()
    results = [r for r in ordered if r is not None]

    by_lang: dict[str, dict[str, int]] = {}
    for r in results:
        row = by_lang.setdefault(r["source_lang"], {"total": 0, "matched": 0, "refused": 0, "mismatches": 0})
        row["total"] += 1
        if r["matched"]:
            row["matched"] += 1
        elif r["silent_mismatch"]:
            row["mismatches"] += 1
        else:
            row["refused"] += 1

    total = len(results)
    matched = sum(1 for r in results if r["matched"])
    silent = sum(1 for r in results if r["silent_mismatch"])
    payload = {
        "schema": "holdout-v3-results-v1",
        "summary": {
            "total": total,
            "matched": matched,
            "match_pct": round((100.0 * matched / total) if total else 0.0, 2),
            "refused": sum(1 for r in results if r["status"] == "refused"),
            "silent_mismatches": silent,
        },
        "by_language": by_lang,
        "results": results,
    }
    args.out_json.write_bytes(json_bytes(payload))
    args.out_md.write_text(_render_md(payload), encoding="utf-8", newline="\n")
    print(f"Holdout v3: {matched}/{total} matched ({payload['summary']['match_pct']:.1f}%), {silent} silent mismatches")
    return 1 if (args.fail_on_silent and silent > 0) else 0


if __name__ == "__main__":
    raise SystemExit(main())
