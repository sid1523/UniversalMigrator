"""Read-only migration-readiness assessment (`umig assess`)."""
from __future__ import annotations

import argparse
from collections import Counter
from importlib import resources
import json
from pathlib import Path
import sys

from migration_io import json_bytes, write_new_file
from repository_engine.engine import analyze, report as build_repo_report
from repository_engine.inventory import Limits
from repository_engine.suite import discover_suite_commands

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

_GAP_GRAPH_FILE = Path(__file__).resolve().parent.parent / "validation" / "portable-capability-gaps.json"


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
    if _GAP_GRAPH_FILE.is_file():
        try:
            data = json.loads(_GAP_GRAPH_FILE.read_text(encoding="utf-8"))
            caps = data.get("capabilities")
            if isinstance(caps, dict):
                return {str(k): str(v) for k, v in caps.items()}
        except (OSError, ValueError):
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
        },
        "ranked_blockers": ranked_blockers,
        "suite_candidates": suite_rep["candidates"],
        "recommendations": recommendations,
    }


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
    parser.add_argument("--json", action="store_true", help="Emit JSON output to stdout")
    args = parser.parse_args(argv)
    try:
        rep = assess_repository(args.root, target_language=args.to)
        if args.output is not None:
            write_new_file(args.output, json_bytes(rep))
        if args.json or args.output is None:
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
