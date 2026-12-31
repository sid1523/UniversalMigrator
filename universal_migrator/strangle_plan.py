"""Incremental strangler migration plan generator (`umig strangle-plan`)."""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

from compiler_pipeline.routes import COMPILER_ROUTES, FROZEN_LANGUAGES, get_route
from repository_engine import engine as _repo_engine
from repository_engine.inventory import Limits
from repository_engine.schedule import schedule
from repository_engine.suite import discover_suite_commands
from universal_migrator.io import json_bytes, write_new_file
from universal_migrator.languages import normalize_language

_MANIFEST_LANGUAGES = (
    ((".csproj", ".sln", ".slnx"), "csharp"),
    (("pom.xml", "build.gradle", "build.gradle.kts", "build.xml"), "java"),
    (("cargo.toml", ".rs"), "rust"),
    (("pyproject.toml", "setup.cfg", "setup.py", ".py"), "python"),
    ((".cpp", ".cc", ".cxx", ".hpp", ".hh"), "cpp"),
    ((".c", ".h", "cmakelists.txt", "meson.build", "makefile"), "c"),
    ((".java",), "java"),
    ((".cs",), "csharp"),
    ((".ts", ".tsx", ".mts", ".cts"), "typescript"),
    (("package.json", ".js", ".mjs", ".cjs"), "javascript"),
)
# Extra strangler-only bridges that are not standalone direct routes in COMPILER_ROUTES,
# plus incremental strangler annotations for registered routes that also offer a bridge mode.
_STRANGLER_ONLY_ROUTES: dict[tuple[str, str], str] = {
    ("csharp", "python"): "umig managed (strict single-file frontend)",
    ("cpp", "rust"): "umig strangle (C/C++ SCC incremental bridge)",
    ("python", "rust"): "umig pyo3",
}
_STRANGLER_ANNOTATIONS: dict[tuple[str, str], str] = {
    ("c", "rust"): "umig c-rust --c-abi (safe Rust crate + C-ABI bridge) / umig strangle",
    ("c", "cpp"): "umig c-cpp / umig strangle --to cpp",
    ("java", "python"): "umig java-python / umig managed",
    ("csharp", "java"): "umig csharp-java / umig managed",
    ("python", "java"): "umig python-java / umig py-migrate --to java",
}


def _route_suggestion(source: str, target: str) -> str | None:
    """Derive the incremental route command from COMPILER_ROUTES + strangler bridges."""
    pair = (source.lower(), target.lower())
    if pair in _STRANGLER_ONLY_ROUTES:
        return _STRANGLER_ONLY_ROUTES[pair]
    if pair in _STRANGLER_ANNOTATIONS:
        return _STRANGLER_ANNOTATIONS[pair]
    route = get_route(pair[0], pair[1])
    # The dynamic engine writes whole programs around its own runtime, so one module of them cannot be replaced.
    return route.command if route is not None and route.module not in ("compiler_pipeline.dynamic", "compiler_pipeline.composed") else None


def _build_routes_table() -> dict[tuple[str, str], str]:
    table: dict[tuple[str, str], str] = {
        (route.source.lower(), route.target.lower()): route.command
        for route in COMPILER_ROUTES
        if route.module not in ("compiler_pipeline.dynamic", "compiler_pipeline.composed")
    }
    table.update(_STRANGLER_ANNOTATIONS)
    table.update(_STRANGLER_ONLY_ROUTES)
    return table


_ROUTES: dict[tuple[str, str], str] = _build_routes_table()


def _language(graph, target: str, sources: set[str]) -> str | None:
    """The language of a target: what the build model says, else its sources, else its manifest."""
    declared = normalize_language(str(graph.nodes[target].get("language") or ""))
    if declared in {name for _, name in _MANIFEST_LANGUAGES}:
        return declared
    if len(sources) == 1:
        return normalize_language(next(iter(sources)))
    path = target.strip().lower().removeprefix("target:").partition("#")[0].strip()
    for endings, name in _MANIFEST_LANGUAGES:
        if path.endswith(endings):
            return name
    return "python" if target.lower().startswith("module:") else None


def _suggest_route(languages: set[str | None], target_language: str) -> tuple[str | None, list[str]]:
    """The command for a component and what is missing when there is none."""
    if languages == {target_language}:
        return "none needed (already in the target language)", []
    routes, missing = set(), []
    for language in sorted(languages, key=str):
        if language is None:
            missing.append("source language could not be determined from the build model")
        elif language != target_language:
            route = _route_suggestion(language, target_language)
            if route:
                routes.add(route)
            else:
                missing.append(f"no incremental route from {language} to {target_language}")
    return (" + ".join(sorted(routes)) if routes and not missing else None), missing


def _target_metadata(graph):
    owners = {}
    sources = defaultdict(set)
    for edge in graph.edges:
        src, dst = graph.nodes[edge.source], graph.nodes[edge.target]
        if edge.kind == "declares" and src["kind"] == "project" and dst["kind"] == "target":
            # Preserve the last declaration in canonical source order.
            owners[edge.target] = max(edge.source, owners.get(edge.target, ""))
        if src["kind"] == "target" and dst["kind"] == "file" and dst.get("role") != "build" and dst.get("language"):
            sources[edge.source].add(dst["language"])
    return {t: graph.nodes[p].get("root") or "." for t, p in owners.items()}, sources


def _ancestors(directory):
    while directory and directory != ".":
        yield directory
        directory = directory.rpartition("/")[0]
    yield "."


def _suites(root: Path, graph) -> list[dict[str, object]]:
    """Every test command in the repository, with the directory it must run in."""
    roots = {"."} | {node["root"] for node in graph.nodes.values() if node["kind"] == "project" and node.get("root")}
    found = []
    for directory in sorted(roots):
        folder = root / directory
        if folder.is_dir() and folder.resolve().is_relative_to(root):
            for candidate in discover_suite_commands(folder)["candidates"]:
                manifest = candidate["manifest"] if directory == "." else f"{directory}/{candidate['manifest']}"
                found.append({**candidate, "directory": directory, "manifest": manifest})
    return found


_SUITE_LANGUAGES = {"python": {"python"}, "rust": {"rust"}, "c-cpp": {"c", "cpp"}, "java": {"java"}, "csharp": {"csharp"}}


def _bind(directory: str, languages: set[str | None], suites: dict[str, list]) -> dict[str, object] | None:
    """The closest test command whose ecosystem and directory cover a component.

    A multi-module build is run from its outermost directory, narrowed to the module,
    because a module on its own may not see its siblings.
    """
    usable = [s for folder in _ancestors(directory) for s in suites.get(folder, ())
              if _SUITE_LANGUAGES[s["ecosystem"]] & languages]
    if not usable:
        return None
    nearest = max(usable, key=lambda s: (len(s["directory"]) if s["directory"] != "." else 0, s["id"]))
    outer = min((s for s in usable if s["id"] == nearest["id"]), key=lambda s: len(s["directory"]) if s["directory"] != "." else 0)
    module = directory if outer["directory"] == "." else directory[len(outer["directory"]) + 1:]
    if outer is not nearest and nearest["id"] == "java-maven-test":
        return {**outer, "command": ["mvn", "-o", "-pl", module, "-am", "test"]}
    if outer is not nearest and nearest["id"] == "java-gradle-test":
        return {**outer, "command": ["gradle", "--offline", ":" + module.replace("/", ":") + ":test"]}
    return nearest


def _tested_roots(graph, roots):
    """Assign each test source only to its innermost project."""
    roots = roots | {"."}
    return {
        next(p for p in _ancestors(node["path"].rpartition("/")[0]) if p in roots)
        for node in graph.nodes.values()
        if node["kind"] == "file" and node.get("role") == "test" and node.get("language")
    }


def build_strangle_plan(
    root: Path,
    *,
    target_language: str = "rust",
    limits: Limits | None = None,
    graph=None,
) -> dict[str, object]:
    """Generate a dependency-ordered incremental migration plan with verification gates."""
    root_path = Path(root).resolve()
    if graph is None:
        graph = _repo_engine.analyze(root_path, limits=limits if limits is not None else Limits())
    sched = schedule(graph)
    suites = _suites(root_path, graph)
    suites_by_root = defaultdict(list)
    for suite in suites:
        suites_by_root[suite["directory"]].append(suite)
    owners, sources = _target_metadata(graph)
    tested = _tested_roots(graph, set(owners.values()))

    comp_to_step: dict[int, int] = {}
    for idx, comp in enumerate(sched["components"], start=1):
        comp_to_step[comp["component"]] = idx

    steps: list[dict[str, object]] = []
    direct: dict[int, list[dict[str, object]]] = {}
    for idx, comp in enumerate(sched["components"], start=1):
        targets = comp["targets"]
        blockers = comp["blockers"]
        deps = [comp_to_step[c] for c in comp["requires_components"] if c in comp_to_step]
        languages = {_language(graph, t, sources.get(t, set())) for t in targets}
        route, missing = _suggest_route(languages, target_language)
        bound = []
        for directory in sorted({owners.get(t, ".") for t in targets} & tested):
            suite = _bind(directory, languages, suites_by_root)
            if suite is not None and suite not in bound:
                bound.append(suite)
        direct[idx] = bound
        steps.append({
            "step": idx,
            "wave": comp["parallel_wave"],
            "targets": targets,
            "source_languages": sorted(x or "unknown" for x in languages),
            "mutually_dependent": comp["mutually_dependent"],
            "depends_on_steps": deps,
            "blockers": blockers,
            "suggested_route": route or "none (" + "; ".join(missing) + ")",
            "route_available": route is not None,
        })

    # Schedule dependencies already contain the transitive closure. Only
    # tested dependents can supply a verification gate for an untested step.
    dependents = defaultdict(list)
    for step in steps:
        if direct[step["step"]]:
            for needed in step["depends_on_steps"]:
                if not direct[needed]:
                    dependents[needed].append(step["step"])
    for step in steps:
        own = direct[step["step"]]
        through = dependents.get(step["step"], [])
        chosen = list(own)
        for later in through:
            chosen += [s for s in direct[later] if s not in chosen]
        needs = []
        if not chosen:
            needs.append("no runnable verification suite discovered; manual or harness verification required")
        elif not own:
            needs.append("this component has no tests of its own; only the suites of its dependents exercise it")
        step["verification_gate"] = {
            "mode": "upstream-suite" if chosen else "verification-unavailable",
            "coverage": "direct" if own else "through-dependents" if chosen else "none",
            "covering_steps": [step["step"]] if own else through,
            "commands": [s["command"] for s in chosen],
            "directories": [s["directory"] for s in chosen],
            "requires_blocker_resolution": bool(step["blockers"]),
            **({"missing_requirements": needs} if needs else {}),
        }

    return {
        "schema": "strangle-plan-v1",
        "root": str(root_path),
        "target_language": target_language,
        "step_count": len(steps),
        "suite_candidates": suites,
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
        cmds = "; ".join(
            " ".join(c) + ("" if d == "." else f" (in {d})") for c, d in zip(gate["commands"], gate["directories"])
        ) or "none (verification unavailable)"
        lines.append(f"    Gate ({gate['mode']}, {gate['coverage']}): {cmds}")
    if not plan_doc["steps"]:
        lines.append("  No formal build targets discovered; start with `umig assess`.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="umig strangle-plan", description=__doc__)
    parser.add_argument("root", type=Path, help="Repository root directory")
    parser.add_argument("--to", default="rust", choices=FROZEN_LANGUAGES)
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
