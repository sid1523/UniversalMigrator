"""Incremental strangler migration plan generator (`umig strangle-plan`)."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

from migration_io import json_bytes, write_new_file
from repository_engine.engine import analyze
from repository_engine.inventory import Limits
from repository_engine.schedule import schedule
from repository_engine.suite import discover_suite_commands


def _target_paths(targets: list[str]) -> list[str]:
    paths: list[str] = []
    for raw in targets:
        s = raw.strip().lower()
        if s.startswith("target:"):
            s = s[7:]
        s = s.split("#", 1)[0].strip()
        paths.append(s)
    return paths


def _suggest_route(targets: list[str], target_language: str) -> str:
    lower_raw = [t.strip().lower() for t in targets]
    paths = _target_paths(targets)
    if any(p.endswith((".csproj", ".sln")) or p.endswith(("pom.xml", "build.gradle", "build.gradle.kts")) for p in paths):
        return "umig managed / strict single-file frontend"
    if any(p.endswith((".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".hh", "cmakelists.txt")) for p in paths):
        if target_language == "cpp":
            return "umig repository cxx-port / umig strangle"
        return "umig strangle (C/C++ SCC incremental bridge)"
    if any(r.startswith("module:") for r in lower_raw) or any(p.endswith(("pyproject.toml", "setup.cfg", ".py")) for p in paths):
        return "umig pyo3 / umig repository generate"
    if any(p.endswith(("cargo.toml", ".rs")) for p in paths):
        return "umig analyze rust / native flow"
    return "umig repository generate / umig assess"


def build_strangle_plan(root: Path, *, target_language: str = "rust") -> dict[str, object]:
    """Generate a dependency-ordered incremental migration plan with verification gates."""
    root_path = Path(root).resolve()
    graph = analyze(root_path, limits=Limits())
    sched = schedule(graph)
    suite_rep = discover_suite_commands(root_path)
    gate_cmds = [c["command"] for c in suite_rep["candidates"]]

    comp_to_step: dict[int, int] = {}
    for idx, comp in enumerate(sched["components"], start=1):
        comp_to_step[comp["component"]] = idx

    steps: list[dict[str, object]] = []
    for idx, comp in enumerate(sched["components"], start=1):
        targets = comp["targets"]
        blockers = comp["blockers"]
        deps = [comp_to_step[c] for c in comp["requires_components"] if c in comp_to_step]
        gate: dict[str, object] = {
            "mode": "upstream-suite" if gate_cmds else "verification-unavailable",
            "commands": gate_cmds,
            "requires_blocker_resolution": bool(blockers),
            **({"missing_requirements": ["no runnable verification suite discovered; manual or harness verification required"]} if not gate_cmds else {}),
        }
        steps.append({
            "step": idx,
            "wave": comp["parallel_wave"],
            "targets": targets,
            "mutually_dependent": comp["mutually_dependent"],
            "depends_on_steps": deps,
            "blockers": blockers,
            "suggested_route": _suggest_route(targets, target_language),
            "verification_gate": gate,
        })

    return {
        "schema": "strangle-plan-v1",
        "root": str(root_path),
        "target_language": target_language,
        "step_count": len(steps),
        "suite_candidates": suite_rep["candidates"],
        "steps": steps,
        "authorization": False,
    }


def format_text(plan_doc: dict[str, object]) -> str:
    """Format a strangle plan as readable text."""
    lines = [
        f"Incremental Strangler Plan: {plan_doc['root']} (target: {plan_doc['target_language']})",
        f"Steps: {plan_doc['step_count']}",
    ]
    for step in plan_doc["steps"]:
        deps = f" after steps {step['depends_on_steps']}" if step["depends_on_steps"] else ""
        lines.append(
            f"  Step {step['step']} [wave {step['wave']}{deps}]: {', '.join(step['targets'])}"
        )
        lines.append(f"    Route: {step['suggested_route']}")
        if step["blockers"]:
            lines.append(f"    Blockers: {', '.join(step['blockers'])}")
        gate = step["verification_gate"]
        cmds = "; ".join(" ".join(c) for c in gate["commands"]) or "none (verification unavailable)"
        lines.append(f"    Gate ({gate['mode']}): {cmds}")
    if not plan_doc["steps"]:
        lines.append("  No formal build targets discovered; start with `umig assess`.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="umig strangle-plan", description=__doc__)
    parser.add_argument("root", type=Path, help="Repository root directory")
    parser.add_argument("--to", default="rust", choices=("python", "c", "cpp", "java", "rust", "csharp"))
    parser.add_argument("-o", "--output", type=Path, help="Write JSON strangle plan to a new file")
    parser.add_argument("--json", action="store_true", help="Emit JSON output to stdout")
    args = parser.parse_args(argv)
    try:
        plan_doc = build_strangle_plan(args.root, target_language=args.to)
        if args.output is not None:
            write_new_file(args.output, json_bytes(plan_doc))
        if args.json or args.output is None:
            if args.json:
                sys.stdout.write(json_bytes(plan_doc).decode("utf-8"))
            else:
                print(format_text(plan_doc))
        return 0
    except (OSError, ValueError) as exc:
        print(f"strangle-plan rejected: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
