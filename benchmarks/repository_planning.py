"""Measure in-memory target planning or end-to-end Makefile analysis."""
import argparse
import hashlib
import json
import sys
import tracemalloc
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from timeit import repeat

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from repository_engine import engine
from repository_engine.model import Graph
from universal_migrator.strangle_plan import build_strangle_plan


def wide_project(count):
    graph = Graph()
    graph.node("project", "project")
    graph.node("manifest", "file")
    graph.edge("project", "manifest", "manifest")
    for index in range(count):
        target = graph.node(f"target:{index}", "target")
        source = graph.node(f"file:{index}", "file", language="c")
        graph.edge("project", target, "declares")
        graph.edge(target, source, "source")
    return graph


def measure(fn, runs, memory):
    result = fn()
    digest = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    del result
    seconds = median(repeat(fn, number=1, repeat=runs))
    row = {"seconds": seconds, "sha256": digest}
    if memory:
        tracemalloc.start()
        fn()
        row["peak_bytes"] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--targets", type=int, default=2000)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--memory", action="store_true")
    parser.add_argument("--makefile", action="store_true", help="Include discovery, parsing, scheduling and suite selection")
    args = parser.parse_args()
    if min(args.targets, args.runs) < 1:
        parser.error("targets and runs must be positive")
    if args.makefile:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Makefile").write_text("".join(f"unit{i}: main.c\n" for i in range(args.targets)), encoding="utf-8")
            (root / "main.c").write_text("int run(void) {return 1;}", encoding="utf-8")

            def analyze():
                result = build_strangle_plan(root)
                if result["step_count"] != args.targets:
                    raise RuntimeError("incomplete target discovery")
                del result["root"]  # Temporary path differs between runs.
                return result

            print("makefile", measure(analyze, args.runs, args.memory))
        sys.exit()
    graph = wide_project(args.targets)

    def selected():
        if hasattr(engine, "plan_target"):
            return engine.plan_target(graph, "target:0")
        return next(p for p in engine.plan(graph) if p["target"] == "target:0")

    for label, fn in [("all", lambda: engine.plan(graph)), ("selected", selected)]:
        print(label, measure(fn, args.runs, args.memory), flush=True)
