"""Tests for memory-model equivalence across pointers, ownership, aliasing, lifetimes, and mutation."""
from __future__ import annotations

from copy import deepcopy
import unittest

from compiler_pipeline import lir, memory_model as mm
from universal_migrator.schemas import validate_against_schema


def _ptr_i32(region='heap', ownership='raw', nullable=False, mutability='mut'):
    return lir.ptr_type(lir.scalar_type('i32'), region=region, ownership=ownership, nullable=nullable, mutability=mutability)


def _fn(name, lang, blocks, params=(), ret=None, entry='b0'):
    c = lir.contract_for_language(lang)
    return lir.make_lir_module(
        name,
        {
            name: {
                'name': name,
                'ir_version': 1,
                'entry': entry,
                'parameters': list(params),
                'return_type': ret or lir.scalar_type('i32'),
                'contract': c,
                'blocks': blocks,
                'external_effects': {},
                'ownership_hints': {},
            },
        },
        c,
    )


class MemoryModelEquivalenceTests(unittest.TestCase):
    def test_single_owner_c_to_rust_unique_is_equivalent(self):
        i32 = lir.scalar_type('i32')
        c_mod = _fn('single', 'c', {
            'b0': {
                'predecessors': [],
                'phis': [],
                'instructions': [
                    lir.make_inst('p', 'alloc', _ptr_i32('heap', 'raw'), (), {'site': 's0', 'region': 'heap', 'family': 'malloc', 'ownership': 'raw', 'fallible': False}),
                    lir.make_inst('v', 'const', i32, (), {'value': 7}),
                    lir.make_inst(None, 'store', lir.scalar_type('void'), ['p', 'v'], {'null_checked': True}),
                    lir.make_inst('r', 'load', i32, ['p'], {'null_checked': True}),
                    lir.make_inst(None, 'free', lir.scalar_type('void'), ['p'], {'family': 'malloc'}),
                ],
                'terminator': {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': 'r', 'attrs': {}},
            },
        })
        rs_mod = lir.lower_lir_for_target(c_mod, lir.contract_for_language('rust'))
        rs_alloc = rs_mod['functions']['single']['blocks']['b0']['instructions'][0]
        self.assertEqual(rs_alloc['attrs']['ownership'], 'unique')

        eq = mm.verify_memory_equivalence(c_mod, rs_mod)
        self.assertEqual(validate_against_schema(eq, 'umig-memory-equivalence-v1'), [])
        self.assertEqual(eq['status'], 'EQUIVALENT')
        for dim in ('pointers', 'ownership', 'aliasing', 'lifetimes', 'object_mutation'):
            self.assertEqual(eq['dimensions'][dim]['status'], 'PASS')

    def test_aliased_site_unsoundly_lowered_to_unique_is_rejected(self):
        i32 = lir.scalar_type('i32')
        c_mod = _fn('aliased', 'c', {
            'b0': {
                'predecessors': [],
                'phis': [],
                'instructions': [
                    lir.make_inst('p', 'alloc', _ptr_i32('heap', 'raw'), (), {'site': 's0', 'region': 'heap', 'family': 'malloc', 'ownership': 'raw', 'fallible': False}),
                    lir.make_inst('q', 'copy', _ptr_i32('heap', 'raw'), ['p']),
                    lir.make_inst('v', 'const', i32, (), {'value': 9}),
                    lir.make_inst(None, 'store', lir.scalar_type('void'), ['q', 'v'], {'null_checked': True}),
                    lir.make_inst('r', 'load', i32, ['p'], {'null_checked': True}),
                    lir.make_inst(None, 'free', lir.scalar_type('void'), ['p'], {'family': 'malloc'}),
                ],
                'terminator': {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': 'r', 'attrs': {}},
            },
        })
        # Sound auto-lowering uses arena/shared
        rs_sound = lir.lower_lir_for_target(c_mod, lir.contract_for_language('rust'))
        self.assertEqual(mm.verify_memory_equivalence(c_mod, rs_sound)['status'], 'EQUIVALENT')

        # Unsound lowering forces exclusive unique ownership on aliased site s0
        rs_bad = deepcopy(rs_sound)
        alloc_inst = rs_bad['functions']['aliased']['blocks']['b0']['instructions'][0]
        alloc_inst['attrs']['ownership'] = 'unique'
        alloc_inst['attrs']['region'] = 'heap'
        alloc_inst['type']['ownership'] = 'unique'
        alloc_inst['type']['region'] = 'heap'
        eq = mm.verify_memory_equivalence(c_mod, rs_bad)
        self.assertEqual(eq['status'], 'UNSOUND_LOWERING')
        self.assertEqual(eq['dimensions']['ownership']['status'], 'FAIL')
        codes = {v['code'] for v in eq['dimensions']['ownership']['violations']}
        self.assertIn('UNSOUND_UNIQUE_FOR_ALIASED_SITE', codes)

    def test_managed_alias_mutation_vs_unsound_deep_clone(self):
        i32 = lir.scalar_type('i32')
        lst_ref = lir.ref_type(lir.container_type('list', [i32]), region='gc_heap', ownership='gc_shared')
        py_mod = _fn('shared_mut', 'python', {
            'b0': {
                'predecessors': [],
                'phis': [],
                'instructions': [
                    lir.make_inst('a', 'alloc', lst_ref, (), {'site': 'list_1', 'region': 'gc_heap', 'family': 'gc', 'ownership': 'gc_shared', 'count': 1}),
                    lir.make_inst('b', 'copy', lst_ref, ['a']),
                    lir.make_inst('v', 'const', i32, (), {'value': 42}),
                    lir.make_inst(None, 'mutate_container', lir.scalar_type('void'), ['b', 'v'], {'mutation': 'push'}),
                    lir.make_inst('z', 'const', i32, (), {'value': 0}),
                    lir.make_inst('r', 'load', i32, ['a', 'z'], {'bounds_checked': True, 'negative_wrap': True}),
                ],
                'terminator': {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': 'r', 'attrs': {}},
            },
        })
        # Sound shared lowering preserves alias-observable mutation
        rs_sound = lir.lower_lir_for_target(py_lir := py_mod, lir.contract_for_language('rust'))
        self.assertEqual(mm.verify_memory_equivalence(py_lir, rs_sound)['status'], 'EQUIVALENT')

        # Unsound lowering replaces `b = a` copy with deep clone `b = clone(a)`
        rs_clone = deepcopy(rs_sound)
        rs_clone['functions']['shared_mut']['blocks']['b0']['instructions'][1] = lir.make_inst(
            'b', 'clone', lst_ref, ['a'], {'deep': True, 'site': 'bad_clone'},
        )
        eq = mm.verify_memory_equivalence(py_mod, rs_clone)
        self.assertEqual(eq['status'], 'UNSOUND_LOWERING')
        self.assertEqual(eq['dimensions']['aliasing']['status'], 'FAIL')
        codes = {v['code'] for v in eq['dimensions']['aliasing']['violations']}
        self.assertIn('BROKEN_ALIAS_MUTATION', codes)

    def test_borrow_exclusivity_and_lifetime_violations(self):
        i32 = lir.scalar_type('i32')
        # Conflicting &mut and & borrows under Rust xor_mutability
        bad_borrow = _fn('borrow_conflict', 'rust', {
            'b0': {
                'predecessors': [],
                'phis': [],
                'instructions': [
                    lir.make_inst('x', 'alloc', _ptr_i32('stack', 'unique'), (), {'site': 'x0', 'region': 'stack', 'family': 'stack', 'ownership': 'unique'}),
                    lir.make_inst('b1', 'borrow', _ptr_i32('stack', 'borrowed_mut'), ['x'], {'kind': 'mut', 'lifetime': 'L1'}),
                    lir.make_inst('b2', 'borrow', _ptr_i32('stack', 'borrowed_shared', mutability='const'), ['x'], {'kind': 'shared', 'lifetime': 'L2'}),
                    lir.make_inst(None, 'end_borrow', lir.scalar_type('void'), (), {'lifetime': 'L2'}),
                    lir.make_inst(None, 'end_borrow', lir.scalar_type('void'), (), {'lifetime': 'L1'}),
                    lir.make_inst('r', 'const', i32, (), {'value': 0}),
                ],
                'terminator': {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': 'r', 'attrs': {}},
            },
        })
        mem = mm.analyze_lir_memory(bad_borrow['functions']['borrow_conflict'])
        self.assertEqual(mem['status'], 'VIOLATIONS_FOUND')
        self.assertIn('MUTABLE_ALIAS_CONFLICT', {d['code'] for d in mem['diagnostics']})

        # Returning stack pointer -> STACK_ESCAPE_DANGLING
        dangling = _fn('escape_stack', 'c', {
            'b0': {
                'predecessors': [],
                'phis': [],
                'instructions': [
                    lir.make_inst('p', 'addr_of', _ptr_i32('stack', 'borrowed_mut'), (), {'slot': 'local_x', 'region': 'stack', 'mutability': 'mut'}),
                ],
                'terminator': {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': 'p', 'attrs': {}},
            },
        }, ret=_ptr_i32('stack', 'borrowed_mut'))
        dmem = mm.analyze_lir_memory(dangling['functions']['escape_stack'])
        self.assertIn('STACK_ESCAPE_DANGLING', {d['code'] for d in dmem['diagnostics']})

        # Free while borrowed -> FREE_WHILE_BORROWED
        fwb = _fn('free_borrowed', 'rust', {
            'b0': {
                'predecessors': [],
                'phis': [],
                'instructions': [
                    lir.make_inst('p', 'alloc', _ptr_i32('heap', 'unique'), (), {'site': 'h0', 'region': 'heap', 'family': 'box', 'ownership': 'unique'}),
                    lir.make_inst('b', 'borrow', _ptr_i32('heap', 'borrowed_shared', mutability='const'), ['p'], {'kind': 'shared', 'lifetime': 'L1'}),
                    lir.make_inst(None, 'drop', lir.scalar_type('void'), ['p'], {'family': 'box'}),
                    lir.make_inst('r', 'const', i32, (), {'value': 0}),
                ],
                'terminator': {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': 'r', 'attrs': {}},
            },
        })
        fmem = mm.analyze_lir_memory(fwb['functions']['free_borrowed'])
        self.assertIn('FREE_WHILE_BORROWED', {d['code'] for d in fmem['diagnostics']})

    def test_resource_hazards_on_normal_and_exceptional_paths(self):
        i32 = lir.scalar_type('i32')
        # Use-after-free & double-free
        uaf = _fn('uaf_df', 'c', {
            'b0': {
                'predecessors': [],
                'phis': [],
                'instructions': [
                    lir.make_inst('p', 'alloc', _ptr_i32('heap', 'raw'), (), {'site': 'h0', 'region': 'heap', 'family': 'malloc', 'ownership': 'raw'}),
                    lir.make_inst(None, 'free', lir.scalar_type('void'), ['p'], {'family': 'malloc'}),
                    lir.make_inst('r', 'load', i32, ['p'], {'null_checked': True}),
                    lir.make_inst(None, 'free', lir.scalar_type('void'), ['p'], {'family': 'malloc'}),
                ],
                'terminator': {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': 'r', 'attrs': {}},
            },
        })
        codes = {d['code'] for d in mm.analyze_lir_memory(uaf['functions']['uaf_df'])['diagnostics']}
        self.assertIn('USE_AFTER_FREE', codes)
        self.assertIn('DOUBLE_FREE', codes)

        # Leak on throw path -> LIVE_ALLOCATION_ON_EXCEPTION
        exc_leak = _fn('exc_leak', 'cpp', {
            'b0': {
                'predecessors': [],
                'phis': [],
                'instructions': [
                    lir.make_inst('p', 'alloc', _ptr_i32('heap', 'raw'), (), {'site': 'h0', 'region': 'heap', 'family': 'new', 'ownership': 'raw'}),
                    lir.make_inst('msg', 'const', lir.scalar_type('str'), (), {'value': 'boom'}),
                ],
                'terminator': {'kind': 'throw', 'targets': [], 'exceptional_targets': [], 'value': 'msg', 'attrs': {'exc_type': 'runtime_error'}},
            },
        })
        ecodes = {d['code'] for d in mm.analyze_lir_memory(exc_leak['functions']['exc_leak'])['diagnostics']}
        self.assertIn('LIVE_ALLOCATION_ON_EXCEPTION', ecodes)

        # Allocator mismatch
        mismatch = _fn('alloc_mismatch', 'cpp', {
            'b0': {
                'predecessors': [],
                'phis': [],
                'instructions': [
                    lir.make_inst('p', 'alloc', _ptr_i32('heap', 'raw'), (), {'site': 'h0', 'region': 'heap', 'family': 'new', 'ownership': 'raw'}),
                    lir.make_inst(None, 'free', lir.scalar_type('void'), ['p'], {'family': 'malloc'}),
                    lir.make_inst('r', 'const', i32, (), {'value': 0}),
                ],
                'terminator': {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': 'r', 'attrs': {}},
            },
        })
        mcodes = {d['code'] for d in mm.analyze_lir_memory(mismatch['functions']['alloc_mismatch'])['diagnostics']}
        self.assertIn('ALLOCATOR_MISMATCH', mcodes)

    def test_dropped_observable_mutation_detected(self):
        i32 = lir.scalar_type('i32')
        p_param = {'id': 'arg:p', 'name': 'p', 'type': _ptr_i32('external', 'raw'), 'bounds': None, 'is_ref': True, 'ownership': 'raw'}
        src = _fn('mutate_arg', 'c', {
            'b0': {
                'predecessors': [],
                'phis': [],
                'instructions': [
                    lir.make_inst('v', 'const', i32, (), {'value': 99}),
                    lir.make_inst(None, 'store', lir.scalar_type('void'), ['arg:p', 'v'], {'null_checked': True}),
                    lir.make_inst('r', 'const', i32, (), {'value': 0}),
                ],
                'terminator': {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': 'r', 'attrs': {}},
            },
        }, params=[p_param])
        tgt_dropped = deepcopy(src)
        tgt_dropped['functions']['mutate_arg']['blocks']['b0']['instructions'] = [
            lir.make_inst('r', 'const', i32, (), {'value': 0}),
        ]
        eq = mm.verify_memory_equivalence(src, tgt_dropped)
        self.assertEqual(eq['status'], 'MISMATCH')
        self.assertEqual(eq['dimensions']['object_mutation']['status'], 'FAIL')
        self.assertIn('MUTATION_TRACE_MISMATCH', {v['code'] for v in eq['dimensions']['object_mutation']['violations']})

    def test_points_to_store_into_escaped_site_propagates_transitively(self):
        from compiler_pipeline.points_to import solve

        res = solve(
            [('addr', 'p', 's1'), ('addr', 'q', 's2'), ('store', 'p', 'q')],
            escapes=('p',),
        )
        self.assertEqual(res['status'], 'FIXPOINT')
        self.assertIn('s1', res['escaping_sites'])
        self.assertIn('s2', res['escaping_sites'])


if __name__ == '__main__':
    unittest.main()
