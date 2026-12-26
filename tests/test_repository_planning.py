"""Equivalence of indexed, selected and streamed repository planning."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from repository_engine.compiler_evidence import link_candidates
from repository_engine.engine import iter_plans, plan, plan_target, target_closures
from repository_engine.impact import compare
from repository_engine.inventory import Limits, inventory
from repository_engine.model import Graph


class PlanningTests(unittest.TestCase):
    def test_directory_only_trees_have_a_budget(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for index in range(5):
                (root / str(index)).mkdir()
            graph = Graph()
            self.assertEqual(list(inventory(root, graph, Limits(files=4, entries=4))), [])
            self.assertEqual([d.code for d in graph.diagnostics], ['FILE_LIMIT'])

    def test_impact_merges_disjoint_and_shared_targets_in_order(self):
        def snapshot(names, version):
            graph = Graph()
            graph.node('input', 'file', version=version)
            for name in names:
                graph.node(name, 'target')
            graph.edge('c', 'input', 'source')
            return graph.report()

        rows = compare(snapshot('acd', 1), snapshot('bcde', 2))['targets']
        self.assertEqual([(row['target'], row['status']) for row in rows], [
            ('a', 'removed'), ('b', 'added'), ('c', 'affected'),
            ('d', 'unchanged_evidence'), ('e', 'added')])
        self.assertEqual(rows[2]['changed_evidence'], ['input'])

    def test_link_candidates_are_local_to_target_and_compiler_version(self):
        graph = Graph()
        graph.node("source", "file")
        signature = {"mangled": "_f", "symbol": "f", "signature": "int()"}
        graph.node("call", "compiler-call", binding="compiler_decl", **signature)
        graph.node("caller", "compiler-evidence", source="source", compiler_version="v1")
        graph.edge("caller", "call", "observed-call")
        for name, version in [("first", "v1"), ("second", "v1"), ("other", "v2")]:
            graph.node(name, "compiler-evidence", source="source", compiler_version=version)
            graph.node(name + "-definition", "compiler-symbol", **signature)
            graph.edge(name, name + "-definition", "declares-symbol")
        for target, reports in {"one": ["first", "other"], "two": ["first", "second"], "none": ["other"]}.items():
            graph.node(target, "target")
            for report in ["caller", *reports]:
                graph.edge(target, report, "compiler-observation")
        link_candidates(graph)
        self.assertEqual([(e.target, e.evidence) for e in graph.edges if e.kind == "compiler-link-candidate"],
                         [("first-definition", "one")])
        self.assertEqual({(d.code, d.detail) for d in graph.diagnostics},
                         {("COMPILER_LINK_CANDIDATE_AMBIGUOUS", "two"), ("COMPILER_LINK_CANDIDATE_MISSING", "none")})
        previous = graph.report()
        link_candidates(graph)
        self.assertEqual(graph.report(), previous)

    def test_wide_project_scopes_and_canonical_order(self):
        graph = Graph()
        graph.node("repository", "repository")
        graph.node("project", "project")
        graph.node("shared", "file")
        graph.node("flask", "dependency", ecosystem="pypi", name="flask")
        graph.edge("project", "shared", "manifest")
        graph.edge("project", "flask", "depends")
        for i in range(80):
            target = graph.node(f"t{i}", "target")
            graph.edge("project", target, "declares")
            graph.edge("project", target, "note", "additional evidence")
        graph.edge("t0", "t2", "links")
        graph.edge("project", "t79", "compiler-link-candidate", "t0")
        graph.edge("shared", "t79", "compiler-link-candidate", "t1")
        for owner in ("repository", "project", "shared"):
            graph.diag(owner, "ZZZ", "common")
            graph.diag(owner, "COMPILER_LINK_CANDIDATE_MISSING", "t2")
        graph.diag("repository", "COMPILER_LINK_CANDIDATE_AMBIGUOUS", "t0")

        plans = {p["target"]: p for p in plan(graph, "rust")}
        self.assertEqual(plans["t1"]["blockers"], ["ZZZ"])
        self.assertNotIn("t79", plans["t0"]["closure_nodes"])
        self.assertIn("t2", plans["t0"]["closure_nodes"])
        self.assertIn("COMPILER_LINK_CANDIDATE_MISSING", plans["t2"]["blockers"])
        for target in ("t0", "t1", "t2", "t79"):
            self.assertEqual(plan_target(graph, target, "rust"), plans[target])
        for summary in iter_plans(graph, summary_only=True):
            self.assertEqual(summary, {k: plans[summary["target"]][k] for k in
                                       ("target", "blockers", "input_fingerprint", "closure_nodes")})
        with self.assertRaisesRegex(ValueError, "unknown target"):
            plan_target(graph, "shared")

    def test_closure_only_preserves_membership_budget_and_excludes_siblings(self):
        graph = Graph()
        graph.node("p", "project")
        for name in ("a", "b"):
            graph.node(name, "target")
            graph.edge("p", name, "declares")
        self.assertEqual(list(target_closures(graph, target="a", max_memberships=2)), [("a", {"a", "p"})])
        with self.assertRaisesRegex(ValueError, "aggregate membership"):
            list(target_closures(graph, max_memberships=3))
