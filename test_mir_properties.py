"""Bounded graph properties and compiler-independent MIR derivation checks."""
from copy import deepcopy
from itertools import product
import unittest
from unittest.mock import patch

from compiler_pipeline import mir, mixed
from flow_engine import Function, Statement, Value
import semantic_core as core


def three_vertex_graphs():
    names = ('f', 'g', 'h')
    edges = tuple(product(names, repeat=2))
    for present in product((False, True), repeat=len(edges)):
        graph = {name: [] for name in names}
        for (src, dst), enabled in zip(edges, present):
            if enabled:
                graph[src].append(dst)
        yield graph


def reachable(graph, start):
    seen = set()
    todo = list(graph[start])
    while todo:
        node = todo.pop()
        if node not in seen:
            seen.add(node)
            todo.extend(graph[node])
    return seen


class MIRProperties(unittest.TestCase):
    def test_mir_version_and_legacy_derivation(self):
        from flow_engine import Program

        typ = core.IntegerType(32, False)
        span = core.Span('source.c', 0, 1)
        result = Value(core.Expr('literal', typ, value=42))
        fn = Function('f', 'unsigned int (void)', (), typ,
                      (Statement('return', span, value=result),), core.SemanticProfile('c'), span, '')
        summary = mir.summarize(Program((fn,)))
        graph = summary['functions']['f']
        self.assertEqual((summary['ir_version'], graph['ir_version']), (1, 1))
        legacy = dict(graph)
        del legacy['ir_version']
        self.assertTrue(mir.validate_derivation(legacy, fn))
        with self.assertRaisesRegex(core.SemanticError, 'unsupported MIR version'):
            mir.validate(dict(graph, ir_version=2))

    def test_transitive_calls_match_positive_length_reachability(self):
        for graph in three_vertex_graphs():
            with self.subTest(graph=graph):
                expected = {name: sorted(reachable(graph, name)) for name in graph}
                self.assertEqual(mir._transitive_calls(graph), expected)
                reordered = {name: list(reversed(graph[name])) for name in reversed(graph)}
                self.assertEqual(mir._transitive_calls(reordered), expected)

    def test_a17_mixed_selection_is_closed_and_sccs_are_atomic(self):
        for graph in three_vertex_graphs():
            from pathlib import Path
            from flow_engine import ClangUnit

            path = Path('unused.c').resolve()
            unit = ClangUnit(path, b'', core.SemanticProfile('c'), {'inner': [
                {'kind': 'FunctionDecl', 'name': name, 'loc': {'file': str(path)}, 'inner': [
                    {'kind': 'CompoundStmt', 'inner': [
                        {'kind': 'CallExpr', 'inner': [{'kind': 'DeclRefExpr', 'referencedDecl': {'name': dst}}]}
                        for dst in edges]}]}
                for name, edges in graph.items()]})
            closure = {name: reachable(graph, name) for name in graph}
            for unsupported in (set(), {'h'}):
                expected = {name for name, edges in closure.items() if not (edges | {name}) & unsupported}

                def generate(path, names, **kwargs):
                    selected = set(names)
                    if selected & unsupported or any(set(graph[n]) - selected for n in names):
                        raise ValueError('unsupported or unclosed')
                    return {}, {}

                with self.subTest(graph=graph, unsupported=unsupported), patch(
                    'flow_engine.prepare_clang_unit', return_value=unit
                ), patch.object(mixed, '_generate', side_effect=generate):
                    if not expected:
                        with self.assertRaisesRegex(ValueError, 'no eligible'):
                            mixed.automatic('unused.c', trusted=True)
                        continue
                    _, report = mixed.automatic('unused.c', trusted=True)
                    selection = report['automatic_selection']
                    self.assertEqual(set(selection['selected']), expected)
                    groups = selection['dependency_groups']
                    positions = {name: i for i, group in enumerate(groups) for name in group}
                    self.assertCountEqual([name for group in groups for name in group], graph.keys())
                    for name, edges in graph.items():
                        for target in edges:
                            if name in closure[target]:
                                self.assertEqual(positions[target], positions[name])
                            else:
                                self.assertLess(positions[target], positions[name])

    def test_derivation_rejects_any_earlier_dominating_version(self):
        typ = core.IntegerType(32, False)
        span = core.Span('source.c', 1, 1)
        ref = Value(core.Expr('parameter', typ, value='x'))
        for count in range(2, 9):
            writes = tuple(
                Statement('let' if i == 0 else 'assign', span, 'x', typ,
                          Value(core.Expr('literal', typ, value=i)))
                for i in range(count)
            )
            fn = Function('f', 'unsigned int (void)', (), typ,
                          writes + (Statement('return', span, value=ref),),
                          core.SemanticProfile('c'), span, '')
            graph = mir.build(fn)
            self.assertTrue(mir.validate_derivation(graph, fn))
            block = graph['blocks'][graph['entry']]
            for earlier in block['operations'][:-1]:
                forged = deepcopy(graph)
                forged['blocks'][graph['entry']]['terminator']['uses']['x'] = earlier['id']
                mir.validate(forged)
                with self.assertRaisesRegex(core.SemanticError, 'SSA_DERIVATION_MISMATCH'):
                    mir.validate_derivation(forged, fn)
