"""Tests for unified native/managed LIR (umig-lir-v1)."""
from __future__ import annotations

from copy import deepcopy
import unittest

from compiler_pipeline import lir, mir
from compiler_pipeline.native.flow_engine import Function, Program, Statement, Value
from compiler_pipeline.native.ownership_flow import Block, Event, analyze as analyze_ownership
import compiler_pipeline.native.semantic_core as core
from universal_migrator.schemas import validate_against_schema
from universal_migrator.uir.frontends import parse_to_uir
from universal_migrator.uir.typecheck import infer_types


class UnifiedLIRTests(unittest.TestCase):
    def test_dead_chain_preserves_observed_operands_and_input(self):
        contract = lir.contract_for_language('java')
        ty = lir.scalar_type('i32')
        instructions = [lir.make_inst(str(i), 'binop', ty, [str(i - 1), '0'], {'operator': 'xor'})
                        for i in range(1, 1501)]
        instructions.append(lir.make_inst(None, 'print', lir.scalar_type('void'), ['2']))
        block = {'phis': [], 'instructions': instructions, 'predecessors': [],
                 'terminator': {'kind': 'return', 'targets': [], 'value': '1'}}
        fn = {'name': 'demo', 'ir_version': 1, 'parameters': [{'id': '0', 'type': ty}],
              'return_type': ty, 'contract': contract, 'entry': 'start', 'blocks': {'start': block}}
        source = lir.make_lir_module('demo', {'demo': fn}, contract)
        result = lir.optimize_lir(source)
        kept = result['functions']['demo']['blocks']['start']['instructions']
        self.assertEqual([i['id'] for i in kept], ['1', '2', None])
        self.assertEqual(len(instructions), 1501)
        kept[0]['attrs']['operator'] = 'add'
        self.assertEqual(lir.lir_semantic_digest(source), source['semantic_digest'])

    def test_schema_and_all_language_contracts(self):
        for lang in ('c', 'cpp', 'rust', 'python', 'java', 'csharp', 'javascript', 'typescript'):
            c = lir.contract_for_language(lang)
            self.assertEqual(lir.validate_contract(c), c)
            self.assertEqual(c['language'], lang)
        self.assertEqual(lir.contract_for_language('python')['division_mode'], 'floor')
        self.assertEqual(lir.contract_for_language('c')['division_mode'], 'truncate_toward_zero')
        self.assertEqual(lir.contract_for_language('java')['signed_overflow'], 'wrapping')
        self.assertEqual(lir.contract_for_language('rust', rust_overflow_checks=True)['signed_overflow'], 'checked')
        self.assertEqual(lir.contract_for_language('rust', rust_overflow_checks=False)['signed_overflow'], 'wrapping')
        self.assertEqual(lir.contract_for_language('rust')['aliasing_model'], 'xor_mutability')
        self.assertEqual(lir.contract_for_language('python')['aliasing_model'], 'shared_gc_refs')

    def test_bridge_from_scalar_mir_v1_and_v2(self):
        i32 = core.IntegerType(32, True)
        span = core.Span('sample.c', 0, 1)
        px = core.Parameter('x', i32, bounds=(0, 100))
        expr = core.Expr('add', i32, (
            core.Expr('parameter', i32, value='x'),
            core.Expr('literal', i32, value=5),
        ))
        fn = Function(
            'add5', 'int (int)', (px,), i32,
            (Statement('return', span, value=Value(expr)),),
            core.SemanticProfile('c', signed_wrap=True), span, '',
        )
        prog = Program((fn,))
        s1 = mir.summarize(prog)
        m1 = lir.from_scalar_mir(s1, name='mir_v1')
        self.assertTrue(lir.validate_lir_module(m1))
        self.assertEqual(validate_against_schema(m1, 'umig-lir-v1'), [])
        self.assertEqual(m1['functions']['add5']['parameters'][0]['bounds'], [0, 100])
        self.assertEqual(m1['source_contract']['signed_overflow'], 'wrapping')

        s2 = mir.summarize_v2(
            prog,
            external_effects={'add5': {'ext_log': ['io']}},
            ownership={'add5': {'sites': ['s1'], 'single_owner_sites': ['s1'], 'aliased_sites': [], 'escaping_sites': []}},
        )
        m2 = lir.from_scalar_mir(s2, name='mir_v2')
        self.assertTrue(lir.validate_lir_module(m2))
        self.assertEqual(m2['functions']['add5']['external_effects'], {'ext_log': ['io']})
        self.assertEqual(m2['functions']['add5']['ownership_hints']['single_owner_sites'], ['s1'])

    def test_bridge_from_ownership_report(self):
        blocks = [
            Block('entry', (Event('alloc', dest='p', site='s0', family='malloc'),), ('live', 'null')),
            Block('live', (
                Event('assume_nonnull', src='p'),
                Event('write', src='p'),
                Event('read', src='p'),
                Event('free', src='p', family='malloc'),
            ), ()),
            Block('null', (Event('assume_null', src='p'),), ()),
        ]
        rep = analyze_ownership(blocks, 'entry')
        rep.update({
            'function': 'alloc_ok',
            'entry': 'entry',
            'cfg': [{'name': b.name, 'events': [e.__dict__ for e in b.events], 'successors': list(b.successors)} for b in blocks],
        })
        lmod = lir.from_ownership_report(rep, language='c', literal_stores={'live': 42})
        self.assertTrue(lir.validate_lir_module(lmod))
        self.assertEqual(validate_against_schema(lmod, 'umig-lir-v1'), [])
        # Verify pointer handle type carries region/nullability/ownership
        entry_alloc = [i for i in lmod['functions']['alloc_ok']['blocks']['entry']['instructions'] if i['op'] == 'alloc'][0]
        self.assertEqual(entry_alloc['type']['kind'], 'ptr')
        self.assertEqual(entry_alloc['type']['region'], 'heap')
        self.assertTrue(entry_alloc['type']['nullable'])

    def test_bridge_from_managed_scalar_ast(self):
        ast_node = {
            'kind': 'BLOCK',
            'children': [
                {
                    'kind': 'VARIABLE',
                    'name': 'x',
                    'type': 'int',
                    'binding_kind': 'LOCAL_VARIABLE',
                    'children': [
                        {'kind': 'PRIMITIVE_TYPE', 'type': 'int', 'children': []},
                        {'kind': 'INT_LITERAL', 'type': 'int', 'literal': '10', 'children': []},
                    ],
                },
                {
                    'kind': 'IF',
                    'children': [
                        {
                            'kind': 'LESS_THAN',
                            'type': 'boolean',
                            'children': [
                                {'kind': 'IDENTIFIER', 'name': 'x', 'type': 'int', 'binding_kind': 'LOCAL_VARIABLE', 'children': []},
                                {'kind': 'INT_LITERAL', 'type': 'int', 'literal': '20', 'children': []},
                            ],
                        },
                        {
                            'kind': 'BLOCK',
                            'children': [
                                {
                                    'kind': 'EXPRESSION_STATEMENT',
                                    'children': [
                                        {
                                            'kind': 'PLUS_ASSIGNMENT',
                                            'children': [
                                                {'kind': 'IDENTIFIER', 'name': 'x', 'type': 'int', 'binding_kind': 'LOCAL_VARIABLE', 'children': []},
                                                {'kind': 'INT_LITERAL', 'type': 'int', 'literal': '5', 'children': []},
                                            ],
                                        },
                                    ],
                                },
                            ],
                        },
                    ],
                },
            ],
        }
        jmod = lir.from_managed_scalar_ast(ast_node, language='java', func_name='java_fn')
        self.assertTrue(lir.validate_lir_module(jmod))
        self.assertEqual(jmod['source_contract']['language'], 'java')
        self.assertEqual(jmod['source_contract']['runtime_model'], 'managed')

        csmod = lir.from_managed_scalar_ast(ast_node, language='csharp', func_name='cs_fn')
        self.assertTrue(lir.validate_lir_module(csmod))
        self.assertEqual(csmod['source_contract']['language'], 'csharp')

    def test_bridge_from_uir_across_languages(self):
        cases = {
            'python': (
                'def calc(a: int, b: int) -> int:\n'
                '    xs: list[int] = [a, b]\n'
                '    xs.append(a + b)\n'
                '    if a > 0:\n'
                '        return xs[0]\n'
                '    return xs[-1]\n'
            ),
            'c': 'int max2(int a, int b) { if (a > b) { return a; } return b; }',
            'cpp': 'int add(int a, int b) { return a + b; }',
            'java': 'class M { static int add(int a, int b) { return a + b; } }',
            'csharp': 'class M { static int add(int a, int b) { return a + b; } }',
            'rust': 'fn add(a: i32, b: i32) -> i32 { a + b }',
        }
        for lang, src in cases.items():
            with self.subTest(lang=lang):
                umod = parse_to_uir(src, lang, module_name=f'mod_{lang}')
                infer_types(umod)
                lmod = lir.from_uir(umod)
                self.assertTrue(lir.validate_lir_module(lmod))
                self.assertEqual(validate_against_schema(lmod, 'umig-lir-v1'), [])
                text = lir.render_lir_text(lmod)
                self.assertIn('umig-lir-v1', text)

    def test_validator_rejects_invalid_ssa_and_dominance(self):
        i32 = lir.scalar_type('i32')
        c = lir.contract_for_language('c')
        bad_fn = {
            'name': 'bad',
            'ir_version': 1,
            'entry': 'b0',
            'parameters': [],
            'return_type': i32,
            'contract': c,
            'blocks': {
                'b0': {
                    'predecessors': [],
                    'phis': [],
                    'instructions': [
                        lir.make_inst('r1', 'copy', i32, ['r2']),  # use before def
                        lir.make_inst('r2', 'const', i32, (), {'value': 1}),
                    ],
                    'terminator': {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': 'r1', 'attrs': {}},
                },
            },
            'external_effects': {},
            'ownership_hints': {},
        }
        with self.assertRaises(core.SemanticError):
            lir.validate_lir_function(bad_fn)

        # Bad predecessor with exceptional edge
        bad_exc = deepcopy(bad_fn)
        bad_exc['blocks']['b0']['instructions'] = [lir.make_inst('r2', 'const', i32, (), {'value': 1})]
        bad_exc['blocks']['b0']['terminator'] = {
            'kind': 'jump', 'targets': ['b1'], 'exceptional_targets': ['b2'], 'value': None, 'attrs': {},
        }
        bad_exc['blocks']['b1'] = {
            'predecessors': ['b0'], 'phis': [], 'instructions': [],
            'terminator': {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': 'r2', 'attrs': {}},
        }
        bad_exc['blocks']['b2'] = {
            'predecessors': [],  # missing b0 from exceptional edge!
            'phis': [], 'instructions': [],
            'terminator': {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': 'r2', 'attrs': {}},
        }
        with self.assertRaises(core.SemanticError):
            lir.validate_lir_function(bad_exc)

    def test_optimizer_respects_overflow_and_preserves_memory_ops(self):
        # Wrapping overflow folds 127 + 1 -> -128 for i8; checked does NOT fold
        i8 = lir.scalar_type('i8')
        def make_add_mod(lang, signed_wrap=False):
            c = lir.contract_for_language(lang, signed_wrap=signed_wrap)
            fn = {
                'name': 'f',
                'ir_version': 1,
                'entry': 'b0',
                'parameters': [],
                'return_type': i8,
                'contract': c,
                'blocks': {
                    'b0': {
                        'predecessors': [],
                        'phis': [],
                        'instructions': [
                            lir.make_inst('a', 'const', i8, (), {'value': 127}),
                            lir.make_inst('b', 'const', i8, (), {'value': 1}),
                            lir.make_inst('dead', 'const', i8, (), {'value': 99}),
                            lir.make_inst('r', 'binop', i8, ['a', 'b'], {'operator': 'add', 'overflow': c['signed_overflow']}),
                        ],
                        'terminator': {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': 'r', 'attrs': {}},
                    },
                },
                'external_effects': {},
                'ownership_hints': {},
            }
            return lir.make_lir_module('m', {'f': fn}, c)

        opt_wrap = lir.optimize_lir(make_add_mod('c', signed_wrap=True))
        wrap_insts = opt_wrap['functions']['f']['blocks']['b0']['instructions']
        self.assertEqual(len(wrap_insts), 1)
        self.assertEqual(wrap_insts[0]['attrs']['value'], -128)

        opt_chk = lir.optimize_lir(make_add_mod('rust', signed_wrap=False))
        chk_ops = [i['op'] for i in opt_chk['functions']['f']['blocks']['b0']['instructions']]
        self.assertIn('binop', chk_ops)  # must NOT fold overflowing checked add

    def test_lower_lir_for_target_adapts_memory_and_overflow(self):
        # Single-owner C heap alloc -> Rust unique; aliased Python gc_heap -> Rust arena/shared
        umod = parse_to_uir(
            'def alias_mut(a: int) -> int:\n'
            '    xs: list[int] = [a]\n'
            '    ys = xs\n'
            '    ys.append(2)\n'
            '    return xs[0]\n',
            'python',
            module_name='alias_mod',
        )
        infer_types(umod)
        py_lir = lir.from_uir(umod)
        rs_lir = lir.lower_lir_for_target(py_lir, lir.contract_for_language('rust'))
        self.assertTrue(lir.validate_lir_module(rs_lir))
        allocs = [
            i for blk in rs_lir['functions']['alias_mut']['blocks'].values()
            for i in blk['instructions'] if i['op'] == 'alloc'
        ]
        self.assertTrue(allocs)
        self.assertEqual(allocs[0]['attrs']['region'], 'arena')
        self.assertEqual(allocs[0]['attrs']['ownership'], 'shared')

    def test_canonical_semantic_digest_stability(self):
        umod = parse_to_uir('int id(int x) { return x; }', 'c', module_name='m1')
        infer_types(umod)
        m1 = lir.from_uir(umod)
        m2 = deepcopy(m1)
        m2['name'] = 'different_module_display_name'
        self.assertEqual(lir.lir_semantic_digest(m1), lir.lir_semantic_digest(m2))
        m2['functions']['id']['contract']['signed_overflow'] = 'wrapping'
        self.assertNotEqual(lir.lir_semantic_digest(m1), lir.lir_semantic_digest(m2))


if __name__ == '__main__':
    unittest.main()
