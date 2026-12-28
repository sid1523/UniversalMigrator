"""Nightly differential oracle runner across all 56 language directions."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from compiler_pipeline.oracle import (
    ALL_LANGS,
    COMPILER_BACKED_ROUTES,
    append_stability_cases,
    available_toolchains,
    run_direction_oracle,
)

SCHEMA = "umig-oracle-nightly-v1"


def _parse_directions(raw: str | None) -> list[tuple[str, str]]:
    if not raw:
        return [(s, d) for s in ALL_LANGS for d in ALL_LANGS if s != d]
    pairs: list[tuple[str, str]] = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        if "-" not in item:
            raise ValueError(f"invalid direction {item!r}; expected src-dst")
        src, dst = item.split("-", 1)
        if src not in ALL_LANGS or dst not in ALL_LANGS or src == dst:
            raise ValueError(f"invalid direction {item!r}")
        pairs.append((src, dst))
    return pairs


def _fmt_pct(val: float | None) -> str:
    return "n/a" if val is None else f"{val * 100:.2f}%"


def _build_summary_md(report: dict[str, Any], prev_report: dict[str, Any] | None = None) -> str:
    agg = report["totals"]
    lines = [
        "## Differential Oracle Nightly Report",
        "",
        f"- **Engine:** {report.get('engine', 'uir')} (adversarial={report.get('adversarial', False)})",
        f"- **Generated:** {agg['generated']}",
        f"- **Accepted:** {agg['accepted']} ({_fmt_pct(agg['acceptance_rate'])})",
        f"- **Clean Refusal:** {agg.get('clean_refusal', agg['rejected'])}",
        f"- **Matched:** {agg['matched']}",
        f"- **Reliability (`matched / accepted`):** {_fmt_pct(agg['reliability'])}",
        f"- **Mismatch Rate:** {_fmt_pct(agg['mismatch_rate'])}",
        (
            f"- **Outcomes:** silent_wrong_output={agg.get('silent_wrong_output', agg['runtime_mismatch'])}, "
            f"runtime_trap={agg.get('runtime_trap', 0)}, opt_div={agg['opt_divergence']}, "
            f"build_failed={agg['build_failed']}, migrator_crash={agg.get('migrator_crash', 0)}, "
            f"timeout={agg['timeout']}"
        ),
        f"- **Throughput:** {agg['programs_per_sec']} programs/s ({agg['elapsed_s']}s)",
    ]
    if prev_report and "totals" in prev_report:
        prev_rel = prev_report["totals"].get("reliability")
        cur_rel = agg.get("reliability")
        if prev_rel is not None and cur_rel is not None:
            delta = (cur_rel - prev_rel) * 100
            lines.append(f"- **Reliability Delta vs Previous:** {delta:+.2f} pp")
    lines.extend([
        "",
        "| Direction | Route | Mode | Gen | Acc | CleanRef | Matched | Trap | SilentP0 | BuildFail | Reliability |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for row in report["directions"]:
        lines.append(
            f"| {row['direction']} | {row.get('route') or 'uir'} | {row['mode']} | "
            f"{row['generated']} | {row['accepted']} | {row.get('clean_refusal', row['rejected'])} | "
            f"{row['matched']} | {row.get('runtime_trap', 0)} | "
            f"{row.get('silent_wrong_output', row['runtime_mismatch'])} | "
            f"{row['build_failed']} | {_fmt_pct(row['reliability'])} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directions", default=None, help="Comma-separated src-dst list (default: all 56 for uir, registered routes for routes)")
    parser.add_argument("--per-direction", type=int, default=10000)
    parser.add_argument("--exec-per-direction", type=int, default=50)
    parser.add_argument("--data-per-direction", type=int, default=0, help="Programs over text, lists, maps and objects to compile and run")
    parser.add_argument("--mode", choices=("lir", "exec", "hybrid"), default="hybrid")
    parser.add_argument("--engine", choices=("uir", "routes", "both"), default="uir",
                        help="Oracle engine: uir (migrate_source/LIR), routes (compiler-backed routes), or both")
    parser.add_argument("--adversarial", action="store_true",
                        help="Inject adversarial edge cases (boundary ints, floats, Unicode, shadowing/aliasing, trap boundaries)")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--complexity", type=int, default=2)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=15)
    parser.add_argument("-o", "--output", type=Path, default=None)
    parser.add_argument("--summary-md", type=Path, default=None)
    parser.add_argument("--history", nargs="*", type=Path, default=())
    parser.add_argument("--append-stability", type=Path, default=None)
    parser.add_argument("--require-all", action="store_true")
    parser.add_argument("--fail-on-mismatch", action="store_true")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    if args.directions:
        pairs = _parse_directions(args.directions)
    elif args.engine == "routes":
        pairs = list(COMPILER_BACKED_ROUTES.keys())
    else:
        pairs = _parse_directions(None)
    toolchains = available_toolchains()

    run_pairs: list[tuple[str, str]] = []
    unavailable: list[dict[str, Any]] = []
    for src, dst in pairs:
        if args.mode in ("exec", "hybrid") and not (toolchains[src] and toolchains[dst]):
            if args.mode == "exec":
                unavailable.append({"direction": f"{src}-{dst}", "source": src, "target": dst, "status": "unavailable"})
                continue
        run_pairs.append((src, dst))

    def _run_one(pair: tuple[str, str]) -> dict[str, Any]:
        src, dst = pair
        dir_mode = args.mode
        exec_n = args.exec_per_direction if dir_mode == "hybrid" else 0
        if dir_mode == "hybrid" and not (toolchains[src] and toolchains[dst]):
            dir_mode = "lir"
            exec_n = 0
        count_n = args.per_direction if dir_mode in ("lir", "hybrid") else args.exec_per_direction
        return run_direction_oracle(
            src,
            dst,
            count=count_n,
            exec_count=exec_n,
            mode=dir_mode,
            engine=args.engine,
            adversarial=args.adversarial,
            base_seed=args.seed,
            complexity=args.complexity,
            data_count=args.data_per_direction if dir_mode != "lir" else 0,
            timeout=args.timeout,
        )

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        rows = list(pool.map(_run_one, run_pairs))

    elapsed = max(1e-6, time.monotonic() - t0)
    totals = {
        k: sum(r.get(k, 0) for r in rows)
        for k in (
            "generated",
            "baseline_ok",
            "accepted",
            "rejected",
            "clean_refusal",
            "matched_opt_off",
            "matched_opt_on",
            "matched",
            "runtime_trap",
            "build_failed",
            "timeout",
            "runtime_mismatch",
            "silent_wrong_output",
            "migrator_crash",
            "opt_divergence",
        )
    }
    acc = totals["accepted"]
    gen = totals["generated"]
    totals["reliability"] = (totals["matched"] / acc) if acc else None
    totals["mismatch_rate"] = ((acc - totals["matched"]) / acc) if acc else None
    totals["acceptance_rate"] = (acc / gen) if gen else None
    totals["elapsed_s"] = round(elapsed, 3)
    totals["programs_per_sec"] = round(gen / elapsed, 1)

    all_mismatches = [m for r in rows for m in r["mismatches"]]
    appended = 0
    if args.append_stability is not None and all_mismatches:
        appended = append_stability_cases(args.append_stability, all_mismatches)

    prev_report = None
    for hp in reversed(args.history):
        if hp.is_file():
            prev_report = json.loads(hp.read_text(encoding="utf-8"))
            break

    report = {
        "schema": SCHEMA,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "mode": args.mode,
        "engine": args.engine,
        "adversarial": args.adversarial,
        "per_direction": args.per_direction,
        "exec_per_direction": args.exec_per_direction,
        "data_per_direction": args.data_per_direction,
        "toolchains": toolchains,
        "unavailable": unavailable,
        "totals": totals,
        "directions": rows,
        "total_mismatches": len(all_mismatches),
        "appended_stability_cases": appended,
    }

    md = _build_summary_md(report, prev_report)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.summary_md is not None:
        args.summary_md.parent.mkdir(parents=True, exist_ok=True)
        args.summary_md.write_text(md, encoding="utf-8")
    print(md)

    if args.require_all and unavailable:
        return 1
    if args.fail_on_mismatch and totals["accepted"] and totals["matched"] < totals["accepted"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
