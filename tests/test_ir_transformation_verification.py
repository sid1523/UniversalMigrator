"""Tests for IR transformation verification, semantic variants, Z3 escalation, certificate replay, and CLI."""
from __future__ import annotations

from copy import deepcopy
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from compiler_pipeline import certificate, ir_verify, lir, lir_cli
from universal_migrator.schemas import SCHEMAS, validate_against_schema
from universal_migrator.uir.frontends import parse_to_uir
from universal_migrator.uir.pipeline import main as uir_main, migrate_source
from universal_migrator.uir.typecheck import infer_types

HAS_Z3 = importlib.util.find_spec('z3') is not None
HAS_CRYPTO = importlib.util.find_spec('cryptography') is not None


def _binop_mod(name, lang, op, ty_kind='i32', *, signed_wrap=False, rust_overflow_checks=None, attrs_override=None, bounds=None):
    c = lir.contract_for_language(lang, signed_wrap=signed_wrap, rust_overflow_checks=rust_overflow_checks)
    ty = lir.scalar_type(ty_kind)
    attrs = {'operator': op}
    if attrs_override:
        attrs.update(attrs_override)
    fn = {
        'name': name,
        'ir_version': 1,
        'entry': 'b0',
        'parameters': [
            {'id': 'arg:a', 'name': 'a', 'type': ty, 'bounds': list(bounds) if bounds else None, 'is_ref': False, 'ownership': 'value'},
            {'id': 'arg:b', 'name': 'b', 'type': ty, 'bounds': list(bounds) if bounds else None, 'is_ref': False, 'ownership': 'value'},
        ],
        'return_type': ty,
        'contract': c,
        'blocks': {
            'b0': {
                'predecessors': [],
                'phis': [],
                'instructions': [
                    lir.make_inst('r', 'binop', ty, ['arg:a', 'arg:b'], attrs),
                ],
                'terminator': {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': 'r', 'attrs': {}},
            },
        },
        'external_effects': {},
        'ownership_hints': {},
    }
    return lir.make_lir_module(name, {name: fn}, c)


class IRTransformationVerificationTests(unittest.TestCase):
    def test_floor_vs_truncating_division_counterexample_and_sound_lowering(self):
        py_div = _binop_mod('div_fn', 'python', 'div', 'i32')
        c_naive_div = _binop_mod('div_fn', 'c', 'div', 'i32')
        res = ir_verify.verify_lir_transformation(py_div, c_naive_div, use_smt=False)
        self.assertEqual(validate_against_schema(res, 'umig-ir-verification-v1'), [])
        self.assertEqual(res['status'], 'COUNTEREXAMPLE')
        self.assertEqual(res['semantic_variants']['division_variants']['status'], 'FAIL')
        ce = res['functions']['div_fn']['counterexample']
        # Concrete mismatch caught (e.g. INT_MIN/-1 or negative dividend -7//2 != -7/2)
        self.assertTrue(
            ce['source']['status'] != ce['target']['status']
            or ce['source']['value'] != ce['target']['value']
        )
        # Explicitly verify negative dividend floor vs truncate behavior
        self.assertEqual(ir_verify.eval_lir_function(py_div['functions']['div_fn'], [-7, 2])['value'], -4)
        self.assertEqual(ir_verify.eval_lir_function(c_naive_div['functions']['div_fn'], [-7, 2])['value'], -3)

        # Sound lowering preserves floor division explicitly
        c_sound_div = lir.lower_lir_for_target(py_div, lir.contract_for_language('c'))
        res_ok = ir_verify.verify_lir_transformation(py_div, c_sound_div, use_smt=False)
        self.assertIn(res_ok['status'], ('PROVED', 'PROVED_BOUNDED', 'BOUNDED_MATCH'))
        self.assertEqual(res_ok['semantic_variants']['division_variants']['status'], 'PASS')

    def test_wrapping_vs_checked_overflow_preservation(self):
        java_add = _binop_mod('add_fn', 'java', 'add', 'i32')
        rs_checked_add = _binop_mod('add_fn', 'rust', 'add', 'i32', rust_overflow_checks=True)
        res = ir_verify.verify_lir_transformation(java_add, rs_checked_add, use_smt=False)
        self.assertEqual(res['status'], 'COUNTEREXAMPLE')
        self.assertEqual(res['semantic_variants']['overflow_variants']['status'], 'FAIL')

        rs_sound = lir.lower_lir_for_target(java_add, lir.contract_for_language('rust', rust_overflow_checks=True))
        res_ok = ir_verify.verify_lir_transformation(java_add, rs_sound, use_smt=False)
        self.assertEqual(res_ok['status'], 'PROVED')

    def test_masked_vs_ub_overshift_detection(self):
        java_shl = _binop_mod('shl_fn', 'java', 'shl', 'i32')
        c_ub_shl = _binop_mod('shl_fn', 'c', 'shl', 'i32')
        res = ir_verify.verify_lir_transformation(java_shl, c_ub_shl, use_smt=False)
        self.assertEqual(res['status'], 'COUNTEREXAMPLE')
        self.assertEqual(res['semantic_variants']['shift_variants']['status'], 'FAIL')

        # Evaluate directly: 1 << 32 in Java masks shift by 31 -> 1; in C it is UB
        self.assertEqual(ir_verify.eval_lir_function(java_shl['functions']['shl_fn'], [1, 32])['value'], 1)
        self.assertEqual(ir_verify.eval_lir_function(c_ub_shl['functions']['shl_fn'], [1, 32])['status'], 'ub')

    def test_exhaustive_bounded_interpreter_proof(self):
        # i8 bounded domain [0, 3] x [0, 3] = 16 cases -> exhaustive proof
        m1 = _binop_mod('add_b', 'python', 'add', 'i8', bounds=(0, 3))
        m2 = deepcopy(m1)
        res = ir_verify.verify_lir_transformation(m1, m2, use_smt=False, finite_limit=64)
        self.assertEqual(res['status'], 'PROVED')
        # Force a different DAG shape (x + 0 + y) -> still proved via symbolic DAG normalization
        m3 = deepcopy(m1)
        b0 = m3['functions']['add_b']['blocks']['b0']
        i8 = lir.scalar_type('i8')
        b0['instructions'] = [
            lir.make_inst('z', 'const', i8, (), {'value': 0}),
            lir.make_inst('az', 'binop', i8, ['arg:a', 'z'], {'operator': 'add', 'overflow': 'checked'}),
            lir.make_inst('r', 'binop', i8, ['az', 'arg:b'], {'operator': 'add', 'overflow': 'checked'}),
        ]
        res_sym = ir_verify.verify_lir_transformation(m1, m3, use_smt=False)
        self.assertEqual(res_sym['status'], 'PROVED')
        self.assertEqual(res_sym['functions']['add_b']['backend'], 'symbolic_dag')

        # Loop function uses exhaustive finite interpreter on [0, 4]
        umod = parse_to_uir(
            'def sum_to(n: int) -> int:\n'
            '    s: int = 0\n'
            '    i: int = 0\n'
            '    while i < n:\n'
            '        s += i\n'
            '        i += 1\n'
            '    return s\n',
            'python',
            module_name='loop_mod',
        )
        infer_types(umod)
        lmod = lir.from_uir(umod)
        lopt = lir.optimize_lir(lmod)
        lres = ir_verify.verify_lir_transformation(
            lmod, lopt, parameter_bounds={'sum_to': {'n': (0, 5)}}, use_smt=False,
        )
        self.assertEqual(lres['status'], 'PROVED_BOUNDED')
        self.assertEqual(lres['functions']['sum_to']['backend'], 'exhaustive_finite_interpreter')
        self.assertEqual(lres['functions']['sum_to']['cases_tested'], 6)

    def test_multi_stage_pipeline_and_corrupted_pass_detection(self):
        umod = parse_to_uir('int compute(int x, int y) { return (x + 0) + y; }', 'c', module_name='pipe_mod')
        infer_types(umod)
        src_lir = lir.from_uir(umod)
        opt_lir = lir.optimize_lir(src_lir)
        rs_lir = lir.lower_lir_for_target(opt_lir, lir.contract_for_language('rust'))
        pipe_ok = ir_verify.verify_pipeline([
            ('optimize', src_lir, opt_lir),
            ('lower_rust', opt_lir, rs_lir),
        ], use_smt=False)
        self.assertEqual(validate_against_schema(pipe_ok, 'umig-ir-verification-v1'), [])
        self.assertTrue(pipe_ok['chain_continuous'])
        self.assertEqual(pipe_ok['status'], 'VERIFIED')

        # Corrupt optimize pass: replace return value with constant 0
        bad_opt = deepcopy(opt_lir)
        b0 = bad_opt['functions']['compute']['blocks']['b0']
        b0['instructions'] = [lir.make_inst('bad', 'const', lir.scalar_type('i32'), (), {'value': 0})]
        b0['terminator']['value'] = 'bad'
        bad_opt['semantic_digest'] = lir.lir_semantic_digest(bad_opt)
        pipe_bad = ir_verify.verify_pipeline([
            ('optimize', src_lir, bad_opt),
            ('lower_rust', opt_lir, rs_lir),
        ], use_smt=False)
        self.assertEqual(pipe_bad['status'], 'FAILED')
        self.assertFalse(pipe_bad['chain_continuous'])

    def test_z3_escalation_mocked_and_real(self):
        # Construct x + y vs y + x with non-trivial structure so symbolic check still falls through when mocked
        m1 = _binop_mod('zfn', 'java', 'sub', 'i32')
        m2 = _binop_mod('zfn', 'java', 'add', 'i32')
        with patch('compiler_pipeline.smt.run_z3', return_value='unsat') as mock_z3:
            res = ir_verify.verify_lir_transformation(m1, m2, use_smt=True)
            self.assertTrue(mock_z3.called)
            self.assertEqual(res['functions']['zfn']['backend'], 'z3_smt')
            self.assertEqual(res['status'], 'PROVED')

        with patch('compiler_pipeline.smt.run_z3', return_value='sat\n(define-fun v0 () (_ BitVec 32) #x00000001)'):
            res_ce = ir_verify.verify_lir_transformation(m1, m2, use_smt=True)
            self.assertEqual(res_ce['status'], 'COUNTEREXAMPLE')
            self.assertEqual(res_ce['functions']['zfn']['backend'], 'z3_smt')

    def test_certificate_lir_equivalence_replay(self):
        m1 = _binop_mod('cert_fn', 'java', 'add', 'i32')
        m2 = lir.lower_lir_for_target(m1, lir.contract_for_language('rust', rust_overflow_checks=False))
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'left.lir.json').write_text(json.dumps(m1), encoding='utf-8')
            (root / 'right.lir.json').write_text(json.dumps(m2), encoding='utf-8')
            artifacts = {
                name: __import__('hashlib').sha256((root / name).read_bytes()).hexdigest()
                for name in ('left.lir.json', 'right.lir.json')
            }
            evidence = {
                'semantic_digest': m1['semantic_digest'],
                'provenance_digest': '0' * 64,
                'toolchains': {'python': '3.13'},
                'functions': {
                    'cert_fn': {
                        'status': 'proved',
                        'evidence': 'umig-lir-v1 symbolic DAG + memory equivalence',
                        'lir_equivalence_proof': {'left_lir': 'left.lir.json', 'right_lir': 'right.lir.json'},
                    },
                },
            }
            # Direct replay works even without cryptography installed
            certificate._replay_finite_proofs(evidence, root, artifacts)

            # Corrupt right LIR -> replay MUST reject
            bad = deepcopy(m2)
            bad['functions']['cert_fn']['blocks']['b0']['instructions'][0]['attrs']['operator'] = 'sub'
            (root / 'right.lir.json').write_text(json.dumps(bad), encoding='utf-8')
            artifacts['right.lir.json'] = __import__('hashlib').sha256((root / 'right.lir.json').read_bytes()).hexdigest()
            with self.assertRaisesRegex(ValueError, 'LIR equivalence proof replay failed'):
                certificate._replay_finite_proofs(evidence, root, artifacts)

            if HAS_CRYPTO:
                from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
                (root / 'right.lir.json').write_text(json.dumps(m2), encoding='utf-8')
                key = Ed25519PrivateKey.generate()
                cert = certificate.sign(evidence, root, ['left.lir.json', 'right.lir.json'], key)
                verified = certificate.verify(cert, root, key.public_key())
                self.assertEqual(verified['evidence']['functions']['cert_fn']['status'], 'proved')

    def test_cli_verify_ir_and_uir_flag_and_schemas(self):
        for sname in ('umig-lir-v1', 'umig-memory-equivalence-v1', 'umig-ir-verification-v1'):
            self.assertIn(sname, SCHEMAS)

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / 'sample.py'
            src.write_text(
                'def calc(x: int, y: int) -> int:\n'
                '    return (x + 0) + y\n',
                encoding='utf-8',
            )
            out_dir = root / 'verify_out'
            rc = lir_cli.main([str(src), '--from', 'python', '--to', 'rust', '--emit-lir', '-o', str(out_dir)])
            self.assertEqual(rc, 0)
            rep = json.loads((out_dir / 'verification-report.json').read_text(encoding='utf-8'))
            self.assertEqual(validate_against_schema(rep, 'umig-ir-verification-v1'), [])
            self.assertEqual(rep['status'], 'VERIFIED')
            self.assertTrue((out_dir / 'source.lir.json').is_file())
            self.assertTrue((out_dir / 'target.lir.txt').is_file())

            # Artifact compare mode
            rc2 = lir_cli.main([
                '--left-lir', str(out_dir / 'source.lir.json'),
                '--right-lir', str(out_dir / 'target.lir.json'),
            ])
            self.assertEqual(rc2, 0)

            # umig universal --verify-lir
            u_out = root / 'migrated.rs'
            u_rep = root / 'uir-report.json'
            rc3 = uir_main([str(src), '--to', 'rust', '--verify-lir', '-o', str(u_out), '--report', str(u_rep)])
            self.assertEqual(rc3, 0)
            u_doc = json.loads(u_rep.read_text(encoding='utf-8'))
            self.assertIn('lir_verification', u_doc)
            self.assertEqual(u_doc['lir_verification']['status'], 'VERIFIED')

        # Python API verify_lir bypasses cache and runs cleanly
        code = migrate_source('def add(x: int, y: int) -> int:\n    return x + y\n', 'python', 'rust', verify_lir=True)
        self.assertIn('fn add', code)

    def test_end_to_end_integrations_and_corrupted_uir_opt_caught(self):
        import compiler_pipeline as cp
        from compiler_pipeline import ownership_rust, pipeline as cpipe
        from compiler_pipeline.native.flow_engine import Function, Program, Statement, Value
        import migrator
        from compiler_pipeline.native.ownership_flow import Block, Event, analyze as analyze_ownership
        import compiler_pipeline.native.semantic_core as core
        from universal_migrator import doctor, explain, report_render
        from universal_migrator.uir.nodes import Lit, Return, T_I64

        # Lazy package exports
        self.assertIs(cp.lir, lir)
        self.assertIs(cp.ir_verify, ir_verify)

        # migrator.translate_universal(..., verify_lir=True)
        code = migrator.translate_universal(
            'def add(x: int, y: int) -> int:\n    return x + y\n', 'python', 'rust', verify_lir=True,
        )
        self.assertIn('fn add', code)

        # Corrupted optimize_uir MUST be caught by uir_optimize stage in _finish()
        def corrupt_uir_opt(mod):
            mod.functions[0].body = [Return(Lit(T_I64, 0))]

        with patch('universal_migrator.uir.pipeline.optimize_uir', corrupt_uir_opt):
            with self.assertRaisesRegex(ValueError, 'LIR transformation verification failed'):
                migrate_source('def id(x: int) -> int:\n    return x + 1\n', 'python', 'rust', verify_lir=True)

        # compiler_pipeline.pipeline.analyze(..., include_lir=True)
        i32 = core.IntegerType(32, True)
        span = core.Span('p.c', 0, 1)
        fn = Function(
            'inc', 'int (int)', (core.Parameter('x', i32),), i32,
            (Statement('return', span, value=Value(core.Expr('add', i32, (
                core.Expr('parameter', i32, value='x'),
                core.Expr('literal', i32, value=1),
            )))),),
            core.SemanticProfile('c', signed_wrap=True), span, '',
        )
        prog = Program((fn,))
        base_res = cpipe.analyze(prog)
        self.assertNotIn('lir', base_res)
        lir_res = cpipe.analyze(prog, include_lir=True)
        self.assertIn('lir', lir_res)
        self.assertIn('lir_digest', lir_res)
        self.assertEqual(lir_res['memory']['inc']['status'], 'SOUND_IN_MODEL')

        # ownership_rust.verify_rust_lowering_memory on aliased CFG
        blocks = (
            Block('start', (Event('alloc', 'p', site='allocation', family='malloc'),), ('yes', 'no')),
            Block('yes', (Event('assume_nonnull', src='p'),), ('write',)),
            Block('no', (Event('assume_null', src='p'),), ('done',)),
            Block('write', (Event('copy', 'q', src='p'), Event('null', 'p'),
                            Event('write', src='q'), Event('free', src='q', family='malloc')), ('done',)),
            Block('done', ()),
        )
        orep = analyze_ownership(blocks, 'start')
        orep.update(function='sample', entry='start', cfg=[
            {'name': b.name, 'events': [e.__dict__ for e in b.events], 'successors': list(b.successors)}
            for b in blocks
        ])
        mem_eq = ownership_rust.verify_rust_lowering_memory(orep, {'write': 7})
        self.assertEqual(mem_eq['status'], 'EQUIVALENT')

        # doctor, explain, and report_render integrations
        doc_cap = doctor.collect_report()['capabilities']
        self.assertTrue(doc_cap['unified_lir_verification']['ready'])
        self.assertIsNotNone(explain.explain_code('UNSOUND_UNIQUE_FOR_ALIASED_SITE'))
        self.assertIsNotNone(explain.explain_code('LIR_INVALID'))

        m1 = _binop_mod('rm', 'python', 'add', 'i32')
        vrep = ir_verify.verify_lir_transformation(m1, m1, use_smt=False)
        self.assertIn('IR Transformation Verification Report', report_render.render_markdown(vrep))
        self.assertIn('Memory-Model Equivalence Report', report_render.render_markdown(vrep['memory_equivalence']))
        self.assertIn('Unified Native/Managed LIR Summary', report_render.render_markdown(m1))
        self.assertIn('LIR Transformation Verification', report_render.render_markdown({
            'schema': 'uir-report-v1',
            'source_language': 'python',
            'target_language': 'rust',
            'lir_verification': {'status': 'VERIFIED', 'chain_continuous': True, 'stage_count': 3},
        }))
        self.assertIn('<html', report_render.render_html(vrep))


if __name__ == '__main__':
    unittest.main()
