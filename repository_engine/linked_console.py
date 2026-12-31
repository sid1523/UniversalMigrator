"""Generate and compiler-check a C++ candidate for a declared Python console script."""
import argparse
import sys
from hashlib import sha256
from pathlib import Path, PurePosixPath

from universal_migrator.io import json_bytes, write_new_directory
from universal_migrator.io import source_root as _source_root
from universal_migrator.uir.check import check_target
from universal_migrator.uir.pipeline import migrate_project

from .engine import analyze, plan_target
from .inventory import read_regular


def link_console(root, target_id, output):
    root, output = _source_root(root), Path(output)
    if output.resolve().is_relative_to(root):
        raise ValueError("output must be outside repository")
    graph = analyze(root)
    target = graph.nodes.get(target_id, {})
    if target.get("entry_kind") != "console" or "import_root" not in target:
        raise ValueError("select a uniquely resolved Python console target")
    selected = plan_target(graph, target_id, "cpp")
    # These discovery warnings remain visible. Linking resolves the selected
    # imports independently and makes no packaging or installation claim.
    blockers = set(selected["blockers"]) - {"PYTHON_BINDINGS_UNRESOLVED", "PYTHON_PACKAGING_UNEVALUATED"}
    if blockers or selected["dependencies"]:
        raise ValueError(f"unresolved repository requirements: {sorted(blockers)} {selected['dependencies']}")
    sources = [graph.nodes[e.target]["path"] for e in graph.edges if e.source == target_id and e.kind == "source"]
    if len(sources) != 1:
        raise ValueError("ambiguous console source")
    base = PurePosixPath(target["import_root"])
    entry = PurePosixPath(sources[0]).relative_to(base)
    function = target["entry"].partition(":")[2]
    if not function.isidentifier():
        raise ValueError("expected a directly declared console function")
    digests = {}
    _, code = migrate_project(root / base, entry, "cpp", console_function=function, source_digests=digests)
    scope = set(selected["candidate_files"])
    linked = {}
    for path, digest in digests.items():
        relative = Path(path).relative_to(root).as_posix()
        key = "file:" + relative
        if key not in scope or graph.nodes[key]["sha256"] != digest:
            raise ValueError(f"linked input outside plan or changed: {relative}")
        linked[relative] = digest
    check = check_target(code, "cpp")
    for key in sorted(scope):
        node = graph.nodes[key]
        data = read_regular(root / node["path"], node["size"])
        if sha256(data).hexdigest() != node["sha256"]:
            raise ValueError(f"input changed during linking: {node['path']}")
    report = {
        "target": target_id, "entry": target["entry"], "input_fingerprint": selected["input_fingerprint"],
        "planner_warnings": selected["blockers"], "linked_inputs": linked,
        "untranslated_inputs": sorted(graph.nodes[k]["path"] for k in scope if graph.nodes[k]["path"] not in linked),
        "target_check": check, "execution": "not_attempted", "equivalence": "unverified",
        "output_sha256": sha256(code.encode()).hexdigest(),
    }
    write_new_directory(output, {"migrated.cpp": code.encode(), "link-report.json": json_bytes(report)})
    return report


def main(argv):
    parser = argparse.ArgumentParser(prog="umig repository link", description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("target_id")
    parser.add_argument("output", type=Path)
    args = parser.parse_args(argv)
    try:
        link_console(args.root, args.target_id, args.output)
        print("Generated compiler-checked C++ candidate. Behavior remains unverified.")
        return 0
    except (OSError, ValueError, RuntimeError, SyntaxError, TypeError, KeyError, StopIteration) as exc:
        print(f"console linking rejected: {exc}", file=sys.stderr)
        return 2
