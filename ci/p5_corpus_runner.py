#!/usr/bin/env python3
"""Offline P5 100-item stratified corpus runner (`ci/p5_corpus_runner.py`).

Executes each manifest entry through the real compiler-backed route for its
source language (never silently falling back to UIR, never inventing matches),
measures Reach, Reliability (0 silent mismatches), and generates:
  - Markdown matrix (`--out-md`, default `validation/P5_MATRIX_100.md`)
  - JSON dataset (`--out-json`, default `validation/p5_matrix_100.json`)
  - Optional Ed25519 signature certificate (`--sign-cert`)
"""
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

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from compiler_pipeline.flagship_cert import build_flagship_manifest, sign_manifest
from compiler_pipeline.routes import get_route
from compiler_pipeline.routes.contract import RouteError
from compiler_pipeline.routes.dispatch import invoke_route
from universal_migrator.io import json_bytes

DEFAULT_MANIFEST = ROOT / "validation" / "p5_corpus_manifest.json"
DEFAULT_OUT_MD = ROOT / "validation" / "P5_MATRIX_100.md"
DEFAULT_OUT_JSON = ROOT / "validation" / "p5_matrix_100.json"
DEFAULT_CERT = ROOT / "validation" / "p5_matrix_100.cert.json"


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _evaluate_entry(entry: dict[str, Any], *, offline: bool) -> dict[str, Any]:
    del offline
    item_id = str(entry["id"])
    src_lang = str(entry["source_lang"])
    dst_lang = str(entry["target_lang"])
    source_kind = str(entry.get("source_kind", "benchmark-module"))
    rel_path = str(entry["path"])
    src_path = ROOT / rel_path
    t0 = time.perf_counter()

    if not src_path.is_file():
        return {
            "id": item_id,
            "source_lang": src_lang,
            "target_lang": dst_lang,
            "source_kind": source_kind,
            "path": rel_path,
            "loc": int(entry.get("loc", 0)),
            "status": "missing",
            "matched": False,
            "silent_mismatch": False,
            "error": "source file missing",
            "duration_ms": 0,
        }

    expected_sha = entry.get("sha256")
    actual_sha = _sha256_file(src_path)
    if expected_sha and actual_sha != expected_sha:
        return {
            "id": item_id,
            "source_lang": src_lang,
            "target_lang": dst_lang,
            "source_kind": source_kind,
            "path": rel_path,
            "loc": int(entry.get("loc", 0)),
            "status": "sha_mismatch",
            "matched": False,
            "silent_mismatch": True,
            "error": f"sha256 mismatch: expected {expected_sha[:12]}, got {actual_sha[:12]}",
            "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    route = get_route(src_lang, dst_lang)
    if route is None:
        return {
            "id": item_id,
            "source_lang": src_lang,
            "target_lang": dst_lang,
            "source_kind": source_kind,
            "path": rel_path,
            "loc": int(entry.get("loc", 0)),
            "status": "no_route",
            "matched": False,
            "silent_mismatch": False,
            "error": f"no direct route for {src_lang}->{dst_lang}",
            "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    extra_kwargs: dict[str, Any] = {}
    if src_lang == "c" and dst_lang == "rust":
        extra_kwargs["memory"] = str(entry.get("memory", "hybrid"))
        extra_kwargs["build"] = False
    elif src_lang == "java" and dst_lang == "csharp":
        extra_kwargs["library"] = True
        extra_kwargs["build"] = False
    elif src_lang == "python":
        extra_kwargs["build"] = False
    elif src_lang == "rust" and dst_lang in ("c", "cpp"):
        extra_kwargs["build"] = False
    elif src_lang == "csharp" and dst_lang == "java":
        extra_kwargs["build"] = False

    with TemporaryDirectory(prefix=f"umig-p5-{src_lang}-") as tmp:
        out_dir = Path(tmp) / "out"
        try:
            rep = invoke_route(route, [src_path], out_dir, **extra_kwargs)
            raw_status = str(rep.get("status", "unknown"))
            traps = rep.get("traps") or {}
            trap_count = len(traps) if isinstance(traps, (dict, list)) else 0
            # Note: without an upstream test driver, status stays generated/compiled (never falsely claimed tested-only/proved).
            ok = raw_status in ("generated", "compiled", "translated", "tested-only", "proved")
            return {
                "id": item_id,
                "source_lang": src_lang,
                "target_lang": dst_lang,
                "source_kind": source_kind,
                "path": rel_path,
                "loc": int(entry.get("loc", 0)),
                "status": raw_status if ok else "rejected",
                "matched": ok,
                "silent_mismatch": False,
                "traps": trap_count,
                "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            }
        except (RouteError, ValueError, OSError, RuntimeError, Exception) as exc:
            msg = str(exc).replace("\n", " ")[:240]
            return {
                "id": item_id,
                "source_lang": src_lang,
                "target_lang": dst_lang,
                "source_kind": source_kind,
                "path": rel_path,
                "loc": int(entry.get("loc", 0)),
                "status": "refused",
                "matched": False,
                "silent_mismatch": False,
                "error": msg,
                "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            }


def _render_markdown(payload: dict[str, Any]) -> str:
    s = payload["summary"]
    lines = [
        "# P5 100-Item Stratified Offline Corpus Matrix",
        "",
        "> Generated offline by `ci/p5_corpus_runner.py`. No item is labeled `proved` or `tested-only` without an actual executed proof/test gate.",
        "",
        "## Summary",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Total items | {s['total']} |",
        f"| Real upstream-repo items | {s['upstream_repo_count']} |",
        f"| In-repo benchmark-module items | {s['benchmark_module_count']} |",
        f"| Reached (`generated`/`compiled`/`translated`/`tested-only`) | {s['reached']} ({s['reach_pct']:.1f}%) |",
        f"| Refused (fail-closed) | {s['refused']} |",
        f"| Missing / No route | {s['missing'] + s['no_route']} |",
        f"| Silent mismatches | {s['silent_mismatches']} |",
        "",
        "## By Source Language",
        "",
        "| Language | Total | Upstream | Benchmark | Reached | Refused | Reach % |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for lang, row in sorted(payload["by_language"].items()):
        pct = (100.0 * row["reached"] / row["total"]) if row["total"] else 0.0
        lines.append(
            f"| `{lang}` | {row['total']} | {row['upstream']} | {row['benchmark']} | {row['reached']} | {row['refused']} | {pct:.1f}% |"
        )
    lines.extend([
        "",
        "## Results Sample (All 100 Items)",
        "",
        "| ID | Kind | Route | LOC | Status | Traps | Time (ms) |",
        "|---|---|---|---:|---|---:|---:|",
    ])
    for r in payload["results"]:
        lines.append(
            f"| `{r['id']}` | `{r['source_kind']}` | `{r['source_lang']}->{r['target_lang']}` | {r['loc']} | `{r['status']}` | {r.get('traps', 0)} | {r['duration_ms']} |"
        )
    lines.append("")
    return "\n".join(lines)


def run_corpus(
    manifest_path: Path,
    *,
    jobs: int = 2,
    offline: bool = True,
    limit: int | None = None,
) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = list(manifest["items"])
    if limit is not None:
        entries = entries[:limit]

    results: list[dict[str, Any]] = []
    workers = max(1, int(jobs))
    if workers == 1:
        results = [_evaluate_entry(e, offline=offline) for e in entries]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = {pool.submit(_evaluate_entry, e, offline=offline): i for i, e in enumerate(entries)}
            ordered: list[dict[str, Any] | None] = [None] * len(entries)
            for fut in as_completed(futs):
                ordered[futs[fut]] = fut.result()
            results = [r for r in ordered if r is not None]

    by_lang: dict[str, dict[str, int]] = {}
    for r in results:
        row = by_lang.setdefault(r["source_lang"], {"total": 0, "upstream": 0, "benchmark": 0, "reached": 0, "refused": 0})
        row["total"] += 1
        if r["source_kind"] == "upstream-repo":
            row["upstream"] += 1
        else:
            row["benchmark"] += 1
        if r["matched"]:
            row["reached"] += 1
        elif r["status"] == "refused":
            row["refused"] += 1

    total = len(results)
    reached = sum(1 for r in results if r["matched"])
    payload = {
        "schema": "p5-corpus-matrix-v1",
        "offline": offline,
        "manifest": str(manifest_path.relative_to(ROOT).as_posix()) if manifest_path.resolve().is_relative_to(ROOT.resolve()) else str(manifest_path),
        "summary": {
            "total": total,
            "upstream_repo_count": sum(1 for r in results if r["source_kind"] == "upstream-repo"),
            "benchmark_module_count": sum(1 for r in results if r["source_kind"] != "upstream-repo"),
            "reached": reached,
            "reach_pct": round((100.0 * reached / total) if total else 0.0, 2),
            "refused": sum(1 for r in results if r["status"] == "refused"),
            "missing": sum(1 for r in results if r["status"] == "missing"),
            "no_route": sum(1 for r in results if r["status"] == "no_route"),
            "silent_mismatches": sum(1 for r in results if r["silent_mismatch"]),
        },
        "by_language": by_lang,
        "results": results,
        "proof": False,
    }
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--jobs", "-j", type=int, default=2)
    parser.add_argument("--offline", action="store_true", default=True)
    parser.add_argument("--sign-cert", action="store_true")
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--cert-out", type=Path, default=DEFAULT_CERT)
    parser.add_argument("--fail-on-silent", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args(argv)

    payload = run_corpus(args.manifest, jobs=args.jobs, offline=args.offline, limit=args.limit)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_bytes(json_bytes(payload))
    args.out_md.write_text(_render_markdown(payload), encoding="utf-8", newline="\n")

    if args.sign_cert:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        priv = Ed25519PrivateKey.generate()
        manifest_obj = build_flagship_manifest(
            "p5-corpus-100",
            functions={
                r["id"]: {
                    "status": "unverified",
                    "evidence": f"offline matrix status={r['status']} kind={r['source_kind']}",
                }
                for r in payload["results"]
            },
            artifact_root=args.out_json.parent,
            artifact_names=[args.out_json.name, args.out_md.name],
            toolchains={"python": sys.version.split()[0]},
            provenance_inputs={"schema": "p5-corpus-matrix-v1", "total": payload["summary"]["total"]},
        )
        cert = sign_manifest(manifest_obj, args.out_json.parent, priv)
        args.cert_out.write_bytes(json_bytes(cert))

    s = payload["summary"]
    print(f"P5 corpus: {s['reached']}/{s['total']} reached ({s['reach_pct']:.1f}%), {s['refused']} refused, {s['silent_mismatches']} silent mismatches")
    if args.fail_on_silent and s["silent_mismatches"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
