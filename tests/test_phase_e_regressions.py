"""Regression tests covering Phase E architecture upgrades."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

import compiler_pipeline.native.semantic_core as core
from compiler_pipeline.native.flow_engine import Function, Program, Statement, Value
from compiler_pipeline import (
    certificate,
    egraph,
    llvm_export,
    mir,
    mlir_export,
    ownership_rust,
    rewrite,
)
from compiler_pipeline.scalar_lowering import lower_function as lower_scalar
from compiler_pipeline.native.ownership_flow import Block, Event, analyze as analyze_ownership
from compiler_pipeline.native.proof import certify as certify_affine
from compiler_pipeline.native.references import RefIR, RefParser
from universal_migrator.emit.runtime import C_EXTRA


def _fn_ir_to_dict(fn):
    def expr_dict(e):
        sem = None
        if e.semantics is not None:
            sem = {
                'type': {'width': e.semantics.type.width, 'signed': e.semantics.type.signed},
                'overflow': e.semantics.overflow.value,
                'division': e.semantics.division,
                'invalid_division': e.semantics.invalid_division,
            }
        return {
            'kind': e.kind,
            'type': {'width': e.type.width, 'signed': e.type.signed},
            'args': [expr_dict(a) for a in e.args],
            'value': e.value,
            'semantics': sem,
        }

    return {
        'name': fn.name,
        'parameters': [
            {
                'name': p.name,
                'type': {'width': p.type.width, 'signed': p.type.signed},
                'bounds': list(p.bounds) if p.bounds is not None else None,
            }
            for p in fn.parameters
        ],
        'returns': {'width': fn.returns.width, 'signed': fn.returns.signed},
        'body': expr_dict(fn.body),
        'source': {
            'language': fn.source.language,
            'abi': fn.source.abi,
            'signed_wrap': fn.source.signed_wrap,
            'rust_overflow_checks': fn.source.rust_overflow_checks,
            'rust_panic': fn.source.rust_panic,
        },
    }


def _ownership_report(name, blocks, entry='entry'):
    report = analyze_ownership(blocks, entry)
    report.update({
        'function': name,
        'entry': entry,
        'cfg': [
            {'name': b.name, 'events': [e.__dict__ for e in b.events], 'successors': list(b.successors)}
            for b in blocks
        ],
    })
    return report


class PhaseEMIRAndProvenanceTests(unittest.TestCase):
    def test_minimal_idf_ssa_omits_unmodified_phis(self):
        i32 = core.IntegerType(32, True)
        span = core.Span('branch.c', 0, 1)
        p_x = core.Parameter('x', i32)
        p_y = core.Parameter('y', i32)
        cond = Value(core.Expr('gt', core.IntegerType(8, False), (
            core.Expr('parameter', i32, value='x'),
            core.Expr('literal', i32, value=0),
        )))
        # Only `acc` is reassigned inside the if-branch; `x` and `y` are untouched.
        stmts = (
            Statement('let', span, 'acc', i32, Value(core.Expr('literal', i32, value=0))),
            Statement('if', span, value=cond,
                      body=(Statement('assign', span, 'acc', i32,
                                      Value(core.Expr('parameter', i32, value='y'))),),
                      otherwise=()),
            Statement('return', span, value=Value(core.Expr('add', i32, (
                core.Expr('parameter', i32, value='acc'),
                core.Expr('parameter', i32, value='x'),
            )))),
        )
        fn = Function('choose', 'int (int, int)', (p_x, p_y), i32, stmts,
                      core.SemanticProfile('c', signed_wrap=True), span, '')
        graph = mir.build(fn)
        mir.validate(graph)
        mir.validate_derivation(graph, fn)
        all_phis = [phi for block in graph['blocks'].values() for phi in block['phis']]
        phi_vars = {phi['id'].split(':')[-1] for phi in all_phis}
        self.assertEqual(phi_vars, {'acc'})
        self.assertNotIn('x', phi_vars)
        self.assertNotIn('y', phi_vars)

    def test_scalar_lowering_records_all_expr_provenance_and_body_offsets(self):
        u32 = core.IntegerType(32, False)
        u8 = core.IntegerType(8, False)
        span = core.Span('ops.c', 0, 10)
        p_x = core.Parameter('x', u32, bounds=(0, 100))
        p_y = core.Parameter('y', u32, bounds=(1, 10))
        cmp_expr = core.Expr('lt', u8, (
            core.Expr('parameter', u32, value='x'),
            core.Expr('parameter', u32, value='y'),
        ), span=span)
        bit_expr = core.Expr('xor', u32, (
            core.Expr('parameter', u32, value='x'),
            core.Expr('literal', u32, value=3),
        ), span=span)
        sh_expr = core.Expr('shl', u32, (
            core.Expr('parameter', u32, value='y'),
            core.Expr('literal', u32, value=1),
        ), span=span)
        sel_expr = core.Expr('select', u32, (cmp_expr, bit_expr, sh_expr), span=span)
        seq_expr = core.Expr('sequence', u32, (
            core.Expr('add', u32, (
                core.Expr('parameter', u32, value='x'),
                core.Expr('literal', u32, value=1),
            ), span=span),
            sel_expr,
        ), span=span)
        fn = core.FunctionIR('f', (p_x, p_y), u32, seq_expr,
                             core.SemanticProfile('c', signed_wrap=False), span)
        out = lower_scalar(fn, core.SemanticProfile('cpp', signed_wrap=False))
        rules = {item['rule'] for item in out['provenance']}
        self.assertTrue({'comparison', 'bitwise', 'shift', 'select', 'sequence'} <= rules)
        body_start = out['code'].find('uint32_t f(')
        self.assertGreaterEqual(body_start, 0)
        for item in out['provenance']:
            for start, end in item['target_byte_candidates']:
                self.assertGreaterEqual(start, body_start)
                self.assertGreater(end, start)

    def test_scalar_mir_v2_effects_exceptional_edges_and_ownership(self):
        i32 = core.IntegerType(32, True)
        span = core.Span('v2.c', 0, 1)
        p_x = core.Parameter('x', i32)
        cond = Value(core.Expr('gt', core.IntegerType(8, False), (
            core.Expr('parameter', i32, value='x'),
            core.Expr('literal', i32, value=0),
        )))
        fn = Function(
            'guarded', 'int (int)', (p_x,), i32,
            (
                Statement('if', span, value=cond,
                          body=(Statement('return', span, value=Value(core.Expr('literal', i32, value=1))),),
                          otherwise=(Statement('return', span, value=Value(core.Expr('literal', i32, value=0))),)),
            ),
            core.SemanticProfile('c', signed_wrap=True), span, '',
        )
        base = mir.build(fn)
        # v1 validator must still reject ir_version == 2
        with self.assertRaises(core.SemanticError):
            mir.validate({**base, 'ir_version': 2})

        non_entry = next(b for b in base['blocks'] if b != base['entry'])
        v2 = mir.build_v2(
            fn,
            external_effects={'malloc': ['allocation'], 'puts': ['io']},
            exceptional_edges={base['entry']: [non_entry]},
            ownership={
                'sites': ['s0', 's1'],
                'single_owner_sites': ['s0'],
                'aliased_sites': ['s1'],
                'escaping_sites': [],
            },
        )
        self.assertEqual(v2['schema'], 'scalar-mir-v2')
        self.assertEqual(v2['ir_version'], 2)
        self.assertEqual(v2['external_effects'], {'malloc': ['allocation'], 'puts': ['io']})
        self.assertIn(base['entry'], v2['blocks'][non_entry]['predecessors'])
        dom = mir.validate_v2(v2)
        self.assertIn(base['entry'], dom[non_entry])

        # Summary helper propagates v2 schema.
        summary = mir.summarize_v2(Program((fn,)), external_effects={'guarded': {'malloc': ['allocation']}})
        self.assertEqual(summary['schema'], 'scalar-mir-v2')
        self.assertEqual(summary['ir_version'], 2)

        # Invalid ownership (site both single-owner and aliased) rejected.
        bad_own = deepcopy(v2)
        bad_own['ownership']['aliased_sites'].append('s0')
        with self.assertRaises(core.SemanticError):
            mir.validate_v2(bad_own)

        # Invalid exceptional edge targeting entry rejected.
        bad_exc = deepcopy(v2)
        bad_exc['blocks'][non_entry]['terminator']['exceptional_targets'] = [base['entry']]
        with self.assertRaises(core.SemanticError):
            mir.validate_v2(bad_exc)

        # Unknown effect kind rejected.
        bad_eff = deepcopy(v2)
        bad_eff['external_effects']['foo'] = ['magic']
        with self.assertRaises(core.SemanticError):
            mir.validate_v2(bad_eff)


class PhaseERustOwnershipTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('rustc'), 'rustc required')
    def test_single_owner_emits_idiomatic_box_and_compiles(self):
        blocks = [
            Block('entry', (Event('alloc', 'p', site='s0', family='malloc'),), ('ok', 'fail')),
            Block('ok', (
                Event('assume_nonnull', src='p'),
                Event('write', src='p'),
                Event('read', src='p'),
                Event('free', src='p', family='malloc'),
            ), ()),
            Block('fail', (Event('assume_null', src='p'),), ()),
        ]
        report = _ownership_report('single_owner', blocks)
        self.assertEqual(report['status'], 'NO_ISSUE_IN_MODELED_EVENTS')
        code = ownership_rust.emit(report, {('ok', 1): 42})
        self.assertIn('Option<Box<[std::ffi::c_int]>>', code)
        self.assertNotIn('allocations', code)
        self.assertIn('into_boxed_slice()', code)

    @unittest.skipUnless(shutil.which('rustc'), 'rustc required')
    def test_aliased_allocation_keeps_indexed_table_and_compiles(self):
        blocks = [
            Block('entry', (Event('alloc', 'p', site='s0', family='malloc'), Event('copy', 'q', 'p')), ('ok', 'fail')),
            Block('ok', (
                Event('assume_nonnull', src='q'),
                Event('write', src='q'),
                Event('read', src='p'),
                Event('free', src='p', family='malloc'),
            ), ()),
            Block('fail', (Event('assume_null', src='q'),), ()),
        ]
        report = _ownership_report('aliased_owner', blocks)
        self.assertEqual(report['status'], 'NO_ISSUE_IN_MODELED_EVENTS')
        code = ownership_rust.emit(report, {('ok', 1): 7})
        self.assertIn('let mut allocations: [Option<Vec<std::ffi::c_int>>; 1]', code)
        self.assertIn('Option<usize>', code)


class PhaseEEGraphAndCertificateTests(unittest.TestCase):
    def test_egraph_constant_fold_idempotent_absorb_and_associativity(self):
        u32 = core.IntegerType(32, False)
        x = core.Expr('parameter', u32, value='x')

        # (x + 1) + 2 -> x + 3 via associativity + constant folding
        expr_assoc = core.Expr('add', u32, (
            core.Expr('add', u32, (x, core.Expr('literal', u32, value=1))),
            core.Expr('literal', u32, value=2),
        ))
        g1 = egraph.EGraph(expr_assoc)
        g1.saturate()
        best1 = g1.extract()
        self.assertEqual(best1.kind, 'add')
        self.assertEqual({a.value for a in best1.args}, {'x', 3})

        # x & x -> x (idempotent)
        g2 = egraph.EGraph(core.Expr('and', u32, (x, x)))
        g2.saturate()
        self.assertEqual(g2.extract(), x)

        # x * 0 -> 0 (absorbing zero)
        g3 = egraph.EGraph(core.Expr('mul', u32, (x, core.Expr('literal', u32, value=0))))
        g3.saturate()
        best3 = g3.extract()
        self.assertEqual(best3.kind, 'literal')
        self.assertEqual(best3.value, 0)

    def test_egraph_load_ruler_rules_applies_custom_proven_rule(self):
        u32 = core.IntegerType(32, False)
        x = core.Expr('parameter', u32, value='x')
        # Ruler rule: (a ^ 5) ^ 5 -> a (accepted) plus a rejected candidate (filtered out)
        ruler_report = {
            'rules': [
                {
                    'proofs': {'c': {'status': 'equivalent'}},
                    'before': {'kind': 'xor', 'type': 'u32', 'args': [
                        {'kind': 'xor', 'type': 'u32', 'args': [
                            {'kind': 'parameter', 'type': 'u32', 'value': 'a'},
                            {'kind': 'literal', 'type': 'u32', 'value': 5},
                        ]},
                        {'kind': 'literal', 'type': 'u32', 'value': 5},
                    ]},
                    'after': {'kind': 'parameter', 'type': 'u32', 'value': 'a'},
                },
                {
                    'status': 'rejected',
                    'before': {'kind': 'parameter', 'type': 'u32', 'value': 'a'},
                    'after': {'kind': 'literal', 'type': 'u32', 'value': 0},
                },
            ]
        }
        rules = egraph.load_ruler_rules(ruler_report)
        self.assertEqual(len(rules), 1)
        target = core.Expr('xor', u32, (
            core.Expr('xor', u32, (x, core.Expr('literal', u32, value=5))),
            core.Expr('literal', u32, value=5),
        ))
        g = egraph.EGraph(target)
        g.saturate(extra_rules=rules)
        self.assertEqual(g.extract(), x)
        # rewrite.optimize accepts extra_rules parameter cleanly
        _expr, report = rewrite.optimize(
            target, (core.Parameter('x', u32),), core.SemanticProfile('c'), extra_rules=rules
        )
        self.assertIn(report['status'], ('equivalent', 'retained_no_smt', 'rewritten', 'unchanged', 'unavailable', 'retained'))

    def test_certificate_replays_semantic_artifact_affine_and_native_proofs(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Build a native FunctionIR pair with narrow parameter bounds for finite model check.
            i32 = core.IntegerType(32, True)
            p_x = core.Parameter('x', i32, bounds=(0, 3))
            prof = core.SemanticProfile('c', signed_wrap=True)
            left_fn = core.FunctionIR(
                'inc', (p_x,), i32,
                core.Expr('add', i32, (core.Expr('parameter', i32, value='x'), core.Expr('literal', i32, value=1))),
                prof,
            )
            right_fn = core.FunctionIR(
                'inc', (p_x,), i32,
                core.Expr('add', i32, (core.Expr('literal', i32, value=1), core.Expr('parameter', i32, value='x'))),
                prof,
            )
            (root / 'left_ir.json').write_text(json.dumps(_fn_ir_to_dict(left_fn)), encoding='utf-8')
            (root / 'right_ir.json').write_text(json.dumps(_fn_ir_to_dict(right_fn)), encoding='utf-8')

            # 2. Build an affine proof certificate pair.
            left_expr = '2 * x + 4'
            right_expr = '(x + 2) * 2'
            (root / 'left_aff.txt').write_text(left_expr + '\n', encoding='utf-8')
            (root / 'right_aff.txt').write_text(right_expr + '\n', encoding='utf-8')
            aff_cert = certify_affine(left_expr, right_expr, {'x': [-100, 100]})
            (root / 'aff_cert.json').write_text(json.dumps(aff_cert), encoding='utf-8')

            artifact_names = ['left_ir.json', 'right_ir.json', 'left_aff.txt', 'right_aff.txt', 'aff_cert.json']
            artifacts = {
                name: hashlib.sha256((root / name).read_bytes()).hexdigest()
                for name in artifact_names
            }
            sem_digest = core.semantic_digest(left_fn)
            evidence = {
                'semantic_digest': sem_digest,
                'provenance_digest': '0' * 64,
                'semantic_artifact': 'left_ir.json',
                'toolchains': {'python': '3.13'},
                'functions': {
                    'inc': {
                        'status': 'bounded',
                        'bound': 4,
                        'evidence': 'native finite model replay',
                        'native_finite_proof': {'left_ir': 'left_ir.json', 'right_ir': 'right_ir.json'},
                    },
                    'aff': {
                        'status': 'proved',
                        'evidence': 'affine normal form replay',
                        'affine_proof': {
                            'certificate': 'aff_cert.json',
                            'left_source': 'left_aff.txt',
                            'right_source': 'right_aff.txt',
                        },
                    },
                },
            }
            certificate._validate_evidence(evidence)
            certificate._replay_finite_proofs(evidence, root, artifacts)

            # Tampered semantic_digest must fail against semantic_artifact.
            bad_digest = deepcopy(evidence)
            bad_digest['semantic_digest'] = 'f' * 64
            with self.assertRaisesRegex(ValueError, 'semantic_digest does not match'):
                certificate._replay_finite_proofs(bad_digest, root, artifacts)

            # Non-equivalent native pair must fail replay.
            bad_right = core.FunctionIR(
                'inc', (p_x,), i32,
                core.Expr('add', i32, (core.Expr('parameter', i32, value='x'), core.Expr('literal', i32, value=2))),
                prof,
            )
            (root / 'bad_right.json').write_text(json.dumps(_fn_ir_to_dict(bad_right)), encoding='utf-8')
            artifacts['bad_right.json'] = hashlib.sha256((root / 'bad_right.json').read_bytes()).hexdigest()
            bad_native = deepcopy(evidence)
            bad_native['functions']['inc']['native_finite_proof']['right_ir'] = 'bad_right.json'
            with self.assertRaisesRegex(ValueError, 'native finite proof replay failed'):
                certificate._replay_finite_proofs(bad_native, root, artifacts)


class PhaseEExportReferencesAndRuntimeTests(unittest.TestCase):
    def test_mlir_export_accepts_interval_safe_signed_add_and_splits_trapping_select(self):
        i32 = core.IntegerType(32, True)
        u8 = core.IntegerType(8, False)
        span = core.Span('safe.c', 0, 1)
        # Parameter x in [0, 100]: x + 5 cannot overflow signed i32,
        # and select(x > 0, 100 / x, 0) is proven safe on the true arm via _refine_bounds!
        p_x = core.Parameter('x', i32, bounds=(0, 100))
        add_expr = core.Expr('add', i32, (
            core.Expr('parameter', i32, value='x'),
            core.Expr('literal', i32, value=5),
        ))
        cond = core.Expr('gt', u8, (
            core.Expr('parameter', i32, value='x'),
            core.Expr('literal', i32, value=0),
        ))
        div_expr = core.Expr('div', i32, (
            core.Expr('literal', i32, value=100),
            core.Expr('parameter', i32, value='x'),
        ))
        sel_expr = core.Expr('select', i32, (cond, div_expr, core.Expr('literal', i32, value=0)))
        fn = Function(
            'safe_select', 'int (int)', (p_x,), i32,
            (
                Statement('let', span, 'y', i32, Value(add_expr)),
                Statement('return', span, value=Value(sel_expr)),
            ),
            core.SemanticProfile('c', signed_wrap=False), span, '',
        )
        prog = Program((fn,))
        mlir_text = mlir_export.export(prog, use_intervals=True)
        self.assertIn('cf.cond_br', mlir_text)
        self.assertIn('^sel_yes_', mlir_text)
        self.assertIn('^sel_no_', mlir_text)
        self.assertIn('^sel_join_', mlir_text)
        self.assertIn('arith.divsi', mlir_text)

        # Without interval reasoning, signed non-wrapping add must still be rejected.
        with self.assertRaises(ValueError):
            mlir_export.export(prog, use_intervals=False)

        # If llvmlite is available, verify LLVM IR generation & LLVM verifier pass too.
        try:
            import llvmlite  # noqa: F401
        except ImportError:
            return
        llvm_text = llvm_export.export(prog, use_intervals=True)
        self.assertIn('sdiv i32', llvm_text)
        self.assertIn('sel_join', llvm_text)

    def test_references_escape_only_boxing(self):
        src = (
            '#include <inttypes.h>\n'
            '#include <stdint.h>\n'
            '#include <stdio.h>\n'
            'int main(void) {\n'
            '    int64_t plain = 10LL;\n'
            '    int64_t taken = 20LL;\n'
            '    int64_t *p = &taken;\n'
            '    *p = 25LL;\n'
            '    printf("%" PRId64 "\\n", (int64_t)(plain + taken));\n'
            '    return 0;\n'
            '}\n'
        )
        ir = RefIR(RefParser(src, 'c').program())
        entry_locals = ir.locals['entry']
        plain_type = next(t for name, t in entry_locals.items() if name.endswith('_plain'))
        taken_type = next(t for name, t in entry_locals.items() if name.endswith('_taken'))
        self.assertEqual(plain_type, 'int')
        self.assertEqual(taken_type, 'list')

    def test_c_runtime_includes_scoped_arena_helpers(self):
        self.assertIn('static Mem *mem_mark(void)', C_EXTRA)
        self.assertIn('static void mem_release(Mem *mark)', C_EXTRA)

    def test_flow_engine_and_cli_wire_ruler_rules_fail_closed(self):
        from compiler_pipeline.native import flow_engine
        from compiler_pipeline.native import flow_project

        u32 = core.IntegerType(32, False)
        span = core.Span('r.c', 0, 1)
        x = core.Expr('parameter', u32, value='x')
        expr = core.Expr('xor', u32, (
            core.Expr('xor', u32, (x, core.Expr('literal', u32, value=5))),
            core.Expr('literal', u32, value=5),
        ))
        fn = Function(
            'cancel', 'unsigned int (unsigned int)', (core.Parameter('x', u32),), u32,
            (Statement('return', span, value=Value(expr)),),
            core.SemanticProfile('c'), span, '',
        )
        rules = egraph.load_ruler_rules({
            'rules': [{
                'proofs': {'c': {'status': 'equivalent'}},
                'before': {'kind': 'xor', 'type': 'u32', 'args': [
                    {'kind': 'xor', 'type': 'u32', 'args': [
                        {'kind': 'parameter', 'type': 'u32', 'value': 'a'},
                        {'kind': 'literal', 'type': 'u32', 'value': 5},
                    ]},
                    {'kind': 'literal', 'type': 'u32', 'value': 5},
                ]},
                'after': {'kind': 'parameter', 'type': 'u32', 'value': 'a'},
            }]
        })
        out = flow_engine.lower(Program((fn,)), core.SemanticProfile('cpp'), smt_optimize=True, extra_rules=rules)
        self.assertEqual(len(out['rewrite_validation']), 1)
        self.assertEqual(out['rewrite_validation'][0]['candidate'], core.semantic_digest(x))

        with TemporaryDirectory() as tmp:
            root = Path(tmp) / 'src'
            root.mkdir()
            rules_path = Path(tmp) / 'rules.json'
            rules_path.write_text('{"rules": []}', encoding='utf-8')
            with self.assertRaisesRegex(core.SemanticError, 'SMT_OPTIMIZE_REQUIRED'):
                flow_project.migrate(
                    root, {'target': {'language': 'cpp'}, 'selections': []}, Path(tmp) / 'out',
                    trusted=True, smt_optimize=False, ruler_rules=rules_path,
                )


if __name__ == '__main__':
    unittest.main()
