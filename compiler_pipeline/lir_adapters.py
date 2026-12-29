"""Lift scalar MIR, ownership reports and managed ASTs to LIR."""
from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
import ast
import re
from typing import Any

import compiler_pipeline.native.semantic_core as core

from .lir import (
    _BINOP_ALIASES,
    _CMP_ALIASES,
    LIR_VERSION,
    contract_for_language,
    contract_from_scalar_profile,
    fits_int,
    is_int_kind,
    is_signed_int,
    make_inst,
    make_lir_module,
    ptr_type,
    scalar_type,
    validate_contract,
    validate_lir_function,
    wrap_int,
)
from .lir_ssa import _finalize_cfg_to_ssa, _RawBlock


def from_scalar_mir(mir_summary: dict[str, Any], *, source_contract: dict[str, str] | None = None, name: str = 'mir_module') -> dict[str, Any]:
    """Lift a scalar-mir-v1 or scalar-mir-v2 program summary into umig-lir-v1."""
    schema = mir_summary.get('schema', 'scalar-mir-v1')
    if schema not in ('scalar-mir-v1', 'scalar-mir-v2'):
        raise core.SemanticError('LIR_INVALID', f'unsupported MIR schema: {schema!r}')
    lir_funcs: dict[str, dict[str, Any]] = {}
    first_contract: dict[str, str] | None = source_contract

    for fname, mfn in mir_summary['functions'].items():
        contract = validate_contract(source_contract) if source_contract is not None else contract_from_scalar_profile(mfn['profile'])
        if first_contract is None:
            first_contract = contract
        bounds_map = mfn.get('parameter_bounds', {})
        params = [
            {
                'id': pid,
                'name': pid.removeprefix('arg:'),
                'type': scalar_type(tid),
                'bounds': list(bounds_map[pid]) if pid in bounds_map else None,
                'is_ref': False,
                'ownership': 'value',
            }
            for pid, tid in mfn['parameters'].items()
        ]
        blocks: dict[str, dict[str, Any]] = {}
        tmp_counter = 0

        def fresh() -> str:
            nonlocal tmp_counter
            tmp_counter += 1
            return f'_m{tmp_counter}'

        def lower_node(node: dict[str, Any], env: dict[str, str], insts: list[dict[str, Any]], *, contract: dict[str, str] = contract) -> str:
            op = node['op']
            tid = node['type']
            ltype = scalar_type(tid)
            if op == 'literal':
                dst = fresh()
                insts.append(make_inst(dst, 'const', ltype, (), {'value': node['value']}))
                return dst
            if op == 'parameter':
                return env[node['value']]
            if op == 'let':
                init_id = lower_node(node['args'][0], env, insts)
                return lower_node(node['args'][1], {**env, node['value']: init_id}, insts)
            if op == 'sequence':
                lower_node(node['args'][0], env, insts)
                return lower_node(node['args'][1], env, insts)
            if op == 'select':
                c = lower_node(node['args'][0], env, insts)
                t = lower_node(node['args'][1], env, insts)
                f = lower_node(node['args'][2], env, insts)
                dst = fresh()
                insts.append(make_inst(dst, 'select', ltype, [c, t, f]))
                return dst
            if op == 'cast':
                a = lower_node(node['args'][0], env, insts)
                dst = fresh()
                insts.append(make_inst(dst, 'cast', ltype, [a], {'from_type': node['args'][0]['type'], 'checked': False}))
                return dst
            if op in _CMP_ALIASES:
                a = lower_node(node['args'][0], env, insts)
                b = lower_node(node['args'][1], env, insts)
                dst = fresh()
                insts.append(make_inst(dst, 'cmp', ltype, [a, b], {'operator': _CMP_ALIASES[op], 'signed': is_signed_int(node['args'][0]['type'])}))
                return dst
            if op in _BINOP_ALIASES:
                a = lower_node(node['args'][0], env, insts)
                b = lower_node(node['args'][1], env, insts)
                dst = fresh()
                sem = node.get('semantics')
                if sem is None:
                    sem = contract['signed_overflow'] if is_signed_int(tid) else contract['unsigned_overflow']
                attrs: dict[str, Any] = {'operator': _BINOP_ALIASES[op], 'overflow': sem}
                if op in ('div', 'rem'):
                    attrs['division'] = contract['division_mode']
                    attrs['invalid_division'] = contract['invalid_division']
                if op in ('shl', 'shr', 'ushr'):
                    attrs['shift_mode'] = contract['shift_semantics']
                insts.append(make_inst(dst, 'binop', ltype, [a, b], attrs))
                return dst
            raise core.SemanticError('LIR_INVALID', f'unsupported MIR op: {op!r}')

        def lower_value(payload: dict[str, Any], uses: dict[str, str], insts: list[dict[str, Any]]) -> str:
            env = dict(uses)
            for call in payload.get('calls', ()):
                cargs = [lower_value(arg, uses, insts) for arg in call['args']]
                dst = fresh()
                insts.append(make_inst(
                    dst, 'call', scalar_type(call['type']), cargs,
                    {'callee': call['symbol'], 'signature': call['signature'], 'external': False},
                ))
                env[call['slot']] = dst
            return lower_node(payload['core'], env, insts)

        for bname, mblk in mfn['blocks'].items():
            phis = [
                {'id': p['id'], 'type': scalar_type(p['type']), 'inputs': dict(p['inputs'])}
                for p in mblk['phis']
            ]
            insts: list[dict[str, Any]] = []
            for mop in mblk['operations']:
                val_id = lower_value(mop['expression'], mop['uses'], insts)
                insts.append(make_inst(mop['id'], 'copy', scalar_type(mop['type']), [val_id]))
            mt = mblk['terminator']
            tval = None
            if mt['expression'] is not None:
                tval = lower_value(mt['expression'], mt['uses'], insts)
            blocks[bname] = {
                'predecessors': list(mblk['predecessors']),
                'phis': phis,
                'instructions': insts,
                'terminator': {
                    'kind': mt['kind'],
                    'targets': list(mt['targets']),
                    'exceptional_targets': list(mt.get('exceptional_targets', ())),
                    'value': tval,
                    'attrs': {},
                },
            }

        lir_funcs[fname] = {
            'name': fname,
            'ir_version': LIR_VERSION,
            'entry': mfn['entry'],
            'parameters': params,
            'return_type': scalar_type(mfn['return_type']),
            'contract': contract,
            'blocks': blocks,
            'external_effects': deepcopy(mfn.get('external_effects', {})),
            'ownership_hints': deepcopy(mfn.get('ownership', {})),
        }

    assert first_contract is not None
    return make_lir_module(name, lir_funcs, first_contract)


# ---------------------------------------------------------------------------
# Adapter 2: From ownership_flow / ownership_extract report
# ---------------------------------------------------------------------------

def from_ownership_report(
    report: dict[str, Any],
    *,
    language: str = 'c',
    literal_stores: dict[Any, int] | None = None,
) -> dict[str, Any]:
    """Lift an ownership_flow/ownership_extract CFG report into umig-lir-v1."""
    contract = contract_for_language(language)
    fname = report.get('function', 'ownership_fn')
    entry = report['entry']
    raw_blocks: dict[str, _RawBlock] = {}
    i32 = scalar_type('i32')
    p_i32 = ptr_type(i32, region='heap', mutability='mut', nullable=True, ownership='raw')
    var_types: dict[str, dict[str, Any]] = {}
    stores = literal_stores or {}
    tmp = 0

    def fresh() -> str:
        nonlocal tmp
        tmp += 1
        return f'_ow{tmp}'

    cfg_blocks = {b['name']: b for b in report['cfg']}
    for bname in cfg_blocks:
        raw_blocks[bname] = _RawBlock(bname)

    for bname, bspec in cfg_blocks.items():
        rb = raw_blocks[bname]
        events = bspec['events']
        write_count = sum(1 for e in events if e['op'] == 'write')
        for idx, ev in enumerate(events):
            op = ev['op']
            if op == 'alloc':
                var_types[ev['dest']] = p_i32
                rb.instructions.append(make_inst(
                    f'$var:{ev["dest"]}', 'alloc', p_i32, (),
                    {
                        'site': ev['site'],
                        'region': 'heap',
                        'family': ev.get('family', 'malloc'),
                        'elem_type': i32,
                        'count': 1,
                        'ownership': 'raw',
                        'fallible': True,
                    },
                ))
            elif op == 'null':
                var_types[ev['dest']] = p_i32
                rb.instructions.append(make_inst(f'$var:{ev["dest"]}', 'const', p_i32, (), {'value': None}))
            elif op == 'copy':
                var_types[ev['dest']] = p_i32
                rb.instructions.append(make_inst(f'$var:{ev["dest"]}', 'copy', p_i32, [f'$var:{ev["src"]}']))
            elif op == 'assume_nonnull':
                rb.instructions.append(make_inst(None, 'assume_nonnull', scalar_type('void'), [f'$var:{ev["src"]}']))
            elif op == 'assume_null':
                rb.instructions.append(make_inst(None, 'assume_null', scalar_type('void'), [f'$var:{ev["src"]}']))
            elif op == 'read':
                rb.instructions.append(make_inst(fresh(), 'load', i32, [f'$var:{ev["src"]}'], {'null_checked': False, 'bounds_checked': False}))
            elif op == 'write':
                key = (bname, idx)
                val = stores.get(key, stores.get(bname, 0) if write_count == 1 else 0)
                cid = fresh()
                rb.instructions.append(make_inst(cid, 'const', i32, (), {'value': int(val)}))
                rb.instructions.append(make_inst(None, 'store', scalar_type('void'), [f'$var:{ev["src"]}', cid], {'null_checked': False, 'bounds_checked': False}))
            elif op == 'free':
                rb.instructions.append(make_inst(None, 'free', scalar_type('void'), [f'$var:{ev["src"]}'], {'family': ev.get('family', 'malloc')}))
            elif op == 'escape':
                rb.instructions.append(make_inst(None, 'escape', scalar_type('void'), [f'$var:{ev["src"]}'], {'reason': 'ownership_event'}))
            elif op == 'unknown':
                var_types[ev['dest']] = p_i32
                rb.instructions.append(make_inst(f'$var:{ev["dest"]}', 'const', p_i32, (), {'value': 'unknown'}))
            else:
                raise core.SemanticError('LIR_INVALID', f'unsupported ownership event: {op!r}')

        succs = list(bspec['successors'])
        if not succs:
            rb.terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': None, 'attrs': {}}
        elif len(succs) == 1:
            rb.terminator = {'kind': 'jump', 'targets': succs, 'exceptional_targets': [], 'value': None, 'attrs': {}}
        elif len(succs) == 2:
            # Determine condition pointer from assume_nonnull/assume_null successors
            cptr = None
            nonnull_b = null_b = None
            for sb in succs:
                sevs = cfg_blocks[sb]['events']
                if sevs and sevs[0]['op'] == 'assume_nonnull':
                    nonnull_b = sb
                    cptr = sevs[0]['src']
                elif sevs and sevs[0]['op'] == 'assume_null':
                    null_b = sb
                    cptr = sevs[0]['src']
            if nonnull_b and null_b and cptr:
                null_id = fresh()
                cond_id = fresh()
                rb.instructions.append(make_inst(null_id, 'const', p_i32, (), {'value': None}))
                rb.instructions.append(make_inst(cond_id, 'cmp', scalar_type('bool'), [f'$var:{cptr}', null_id], {'operator': 'ne'}))
                rb.terminator = {'kind': 'branch', 'targets': [nonnull_b, null_b], 'exceptional_targets': [], 'value': cond_id, 'attrs': {}}
            else:
                cond_id = fresh()
                rb.instructions.append(make_inst(cond_id, 'const', scalar_type('bool'), (), {'value': True}))
                rb.terminator = {'kind': 'branch', 'targets': succs, 'exceptional_targets': [], 'value': cond_id, 'attrs': {}}
        else:
            raise core.SemanticError('LIR_INVALID', f'unsupported ownership branch arity: {len(succs)}')

    fn = _finalize_cfg_to_ssa(
        fname, [], scalar_type('void'), contract, entry, raw_blocks, var_types,
    )
    return make_lir_module(fname, {fname: fn}, contract)


# ---------------------------------------------------------------------------
# Adapter 4: From managed_scalar_ir AST JSON
# ---------------------------------------------------------------------------

_MANAGED_BINOPS = {
    'PLUS': 'add', 'MINUS': 'sub', 'MULTIPLY': 'mul', 'DIVIDE': 'div', 'REMAINDER': 'rem',
    'LEFT_SHIFT': 'shl', 'RIGHT_SHIFT': 'shr', 'UNSIGNED_RIGHT_SHIFT': 'ushr',
    'AND': 'and', 'OR': 'or', 'XOR': 'xor',
    'CONDITIONAL_AND': 'land', 'CONDITIONAL_OR': 'lor',
    'EQUAL_TO': 'eq', 'NOT_EQUAL_TO': 'ne', 'LESS_THAN': 'lt',
    'GREATER_THAN': 'gt', 'LESS_THAN_EQUAL': 'le', 'GREATER_THAN_EQUAL': 'ge',
}
_MANAGED_TYPES = {'boolean': 'bool', 'int': 'i32', 'long': 'i64'}


def from_managed_scalar_ast(
    ast_node: dict[str, Any],
    *,
    language: str = 'java',
    func_name: str = 'main',
) -> dict[str, Any]:
    """Lift a normalized managed scalar AST (javac/Roslyn schema) into umig-lir-v1."""
    if language not in ('java', 'csharp'):
        raise core.SemanticError('LIR_INVALID', f'unsupported managed scalar language: {language!r}')
    contract = contract_for_language(language)
    raw_blocks: dict[str, _RawBlock] = {}
    var_types: dict[str, dict[str, Any]] = {}
    scope_stack: list[dict[str, str]] = [{}]
    tmp = 0
    scope_counter = 0

    def new_block() -> str:
        b = f'b{len(raw_blocks)}'
        raw_blocks[b] = _RawBlock(b)
        return b

    def fresh(prefix: str = '_j') -> str:
        nonlocal tmp
        tmp += 1
        return f'{prefix}{tmp}'

    def resolve_var(name: str) -> str:
        for frame in reversed(scope_stack):
            if name in frame:
                return frame[name]
        return name

    def declare_var(name: str, vt: dict[str, Any]) -> str:
        nonlocal scope_counter
        if name in var_types:
            scope_counter += 1
            scoped = f'{name}__s{scope_counter}'
        else:
            scoped = name
        scope_stack[-1][name] = scoped
        var_types[scoped] = vt
        return scoped

    def mtype(node: dict[str, Any]) -> dict[str, Any]:
        tname = node.get('type', 'int')
        if tname not in _MANAGED_TYPES:
            raise core.SemanticError('LIR_INVALID', f'unsupported managed scalar type: {tname!r}')
        return scalar_type(_MANAGED_TYPES[tname])

    def _is_java_static_member(node: dict[str, Any], owner: str) -> bool:
        children = node.get('children', [])
        return (
            node.get('kind') == 'MEMBER_SELECT'
            and len(children) == 1
            and children[0].get('binding_kind') == 'CLASS'
            and children[0].get('type') == 'java.lang.' + owner
        )

    def lower_expr(node: dict[str, Any], cur: str) -> tuple[str, str]:
        kind = node['kind']
        children = node.get('children', [])
        if kind in ('INT_LITERAL', 'LONG_LITERAL', 'BOOLEAN_LITERAL'):
            dst = fresh()
            val = (node['literal'] == 'true') if kind == 'BOOLEAN_LITERAL' else int(node['literal'])
            raw_blocks[cur].instructions.append(make_inst(dst, 'const', mtype(node), (), {'value': val}))
            return dst, cur
        if kind == 'IDENTIFIER':
            return f'$var:{resolve_var(node["name"])}', cur
        if kind == 'MEMBER_SELECT' and node.get('name') in ('MIN_VALUE', 'MAX_VALUE', 'SIZE', 'BYTES'):
            for owner, width in (('Integer', 32), ('Long', 64)):
                if _is_java_static_member(node, owner):
                    half = 1 << (width - 1)
                    vals = {
                        'MIN_VALUE': -half,
                        'MAX_VALUE': half - 1,
                        'SIZE': width,
                        'BYTES': width // 8,
                    }
                    dst = fresh()
                    raw_blocks[cur].instructions.append(make_inst(dst, 'const', mtype(node), (), {'value': vals[node['name']]}))
                    return dst, cur
            raise core.SemanticError('LIR_INVALID', f'unsupported managed member select: {node.get("name")!r}')
        if kind == 'METHOD_INVOCATION' and language == 'java' and children:
            method, *arguments = children
            owner = next((name for name in ('Math', 'Integer', 'Long') if _is_java_static_member(method, name)), None)
            if owner is not None:
                from compiler_pipeline.native.java_integer_ops import (
                    BOX_ARITIES,
                    MATH_ARITIES,
                )
                arities = MATH_ARITIES if owner == 'Math' else BOX_ARITIES
                mname = method.get('name', '')
                sel = node.get('selected_type', '')
                params = [p for p in sel.partition(')')[0].removeprefix('(').split(',') if p]
                if len(arguments) != arities.get(mname) or any(p not in ('int', 'long') for p in params):
                    raise core.SemanticError('LIR_INVALID', f'unsupported Java integer call: {node.get("signature", mname)!r}')
                arg_ids = []
                for arg in arguments:
                    aid, cur = lower_expr(arg, cur)
                    arg_ids.append(aid)
                width = 32 if mname == 'toIntExact' else max(32 if p == 'int' else 64 for p in params)
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'intrinsic', mtype(node), arg_ids,
                    {'name': 'java_integer_api', 'api': mname, 'width': width},
                ))
                return dst, cur
            raise core.SemanticError('LIR_INVALID', f'unsupported managed method invocation: {node.get("signature", "")!r}')
        if kind in ('PARENTHESIZED', 'UNARY_PLUS'):
            return lower_expr(children[0], cur)
        if kind in ('UNARY_MINUS', 'BITWISE_COMPLEMENT', 'LOGICAL_COMPLEMENT'):
            val_id, cur = lower_expr(children[-1], cur)
            dst = fresh()
            op = {'UNARY_MINUS': '-', 'BITWISE_COMPLEMENT': '~', 'LOGICAL_COMPLEMENT': '!'}[kind]
            raw_blocks[cur].instructions.append(make_inst(dst, 'unary', mtype(node), [val_id], {'operator': op}))
            return dst, cur
        if kind == 'TYPE_CAST':
            val_id, cur = lower_expr(children[-1], cur)
            dst = fresh()
            raw_blocks[cur].instructions.append(make_inst(dst, 'cast', mtype(node), [val_id], {'checked': False}))
            return dst, cur
        if kind in ('CONDITIONAL_AND', 'CONDITIONAL_OR'):
            sc_op = '&&' if kind == 'CONDITIONAL_AND' else '||'
            left, cur = lower_expr(children[0], cur)
            rhs_b, short_b, join_b = new_block(), new_block(), new_block()
            tv = fresh('sc_')
            res_ty = scalar_type('bool')
            var_types[tv] = res_ty
            sc_attrs = {
                'short_circuit': sc_op, 'result_var': tv,
                'join_block': join_b, 'short_block': short_b, 'rhs_block': rhs_b,
            }
            if sc_op == '&&':
                raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [rhs_b, short_b], 'exceptional_targets': [], 'value': left, 'attrs': sc_attrs}
                raw_blocks[short_b].instructions.append(make_inst(f'$var:{tv}', 'const', res_ty, (), {'value': False}))
            else:
                raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [short_b, rhs_b], 'exceptional_targets': [], 'value': left, 'attrs': sc_attrs}
                raw_blocks[short_b].instructions.append(make_inst(f'$var:{tv}', 'const', res_ty, (), {'value': True}))
            raw_blocks[short_b].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            right, rhs_end = lower_expr(children[1], rhs_b)
            raw_blocks[rhs_end].instructions.append(make_inst(f'$var:{tv}', 'copy', res_ty, [right]))
            raw_blocks[rhs_end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            return f'$var:{tv}', join_b
        if kind in _MANAGED_BINOPS:
            # ``a + b + c + …`` leans left; walk that side in a loop so its length is not limited
            chain = [node]
            while chain[-1]['children'][0]['kind'] in _MANAGED_BINOPS:
                chain.append(chain[-1]['children'][0])
            l_id, cur = lower_expr(chain[-1]['children'][0], cur)
            for part in reversed(chain):
                op = _MANAGED_BINOPS[part['kind']]
                r_id, cur = lower_expr(part['children'][1], cur)
                dst = fresh()
                if op in _CMP_ALIASES:
                    raw_blocks[cur].instructions.append(make_inst(dst, 'cmp', scalar_type('bool'), [l_id, r_id], {'operator': op, 'signed': True}))
                else:
                    attrs: dict[str, Any] = {'operator': op, 'overflow': contract['signed_overflow']}
                    if op in ('div', 'rem'):
                        attrs['division'] = contract['division_mode']
                        attrs['invalid_division'] = contract['invalid_division']
                    if op in ('shl', 'shr', 'ushr'):
                        attrs['shift_mode'] = contract['shift_semantics']
                    raw_blocks[cur].instructions.append(make_inst(dst, 'binop', mtype(part), [l_id, r_id], attrs))
                l_id = dst
            return l_id, cur
        if kind == 'CONDITIONAL_EXPRESSION':
            c_id, cur = lower_expr(children[0], cur)
            y_b, n_b, j_b = new_block(), new_block(), new_block()
            tv = fresh('ter_')
            vt = mtype(node)
            var_types[tv] = vt
            raw_blocks[cur].terminator = {
                'kind': 'branch', 'targets': [y_b, n_b], 'exceptional_targets': [], 'value': c_id,
                'attrs': {'ternary': True, 'result_var': tv, 'join_block': j_b},
            }
            yv, ye = lower_expr(children[1], y_b)
            raw_blocks[ye].instructions.append(make_inst(f'$var:{tv}', 'copy', vt, [yv]))
            raw_blocks[ye].terminator = {'kind': 'jump', 'targets': [j_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            nv, ne = lower_expr(children[2], n_b)
            raw_blocks[ne].instructions.append(make_inst(f'$var:{tv}', 'copy', vt, [nv]))
            raw_blocks[ne].terminator = {'kind': 'jump', 'targets': [j_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            return f'$var:{tv}', j_b
        raise core.SemanticError('LIR_INVALID', f'unsupported managed scalar expr: {kind!r}')

    def lower_stmt(node: dict[str, Any], cur: str) -> str:
        kind = node['kind']
        children = node.get('children', [])
        if kind == 'BLOCK':
            scope_stack.append({})
            try:
                for child in children:
                    cur = lower_stmt(child, cur)
            finally:
                scope_stack.pop()
            return cur
        if kind == 'VARIABLE':
            parts = [c for c in children if c['kind'] != 'MODIFIERS']
            vt = mtype(node)
            val_id, cur = lower_expr(parts[-1], cur)
            vname = declare_var(node['name'], vt)
            raw_blocks[cur].instructions.append(make_inst(f'$var:{vname}', 'copy', vt, [val_id], {'decl': True, 'had_init': True}))
            return cur
        if kind == 'EXPRESSION_STATEMENT':
            expr = children[0]
            ek = expr['kind']
            ech = expr.get('children', [])
            if ek == 'METHOD_INVOCATION':
                if ech and ech[0].get('kind') == 'MEMBER_SELECT':
                    mname = ech[0].get('name', 'println')
                    arg_nodes = ech[1:]
                else:
                    mname = expr.get('name', 'WriteLine')
                    arg_nodes = ech
                args = []
                for arg in arg_nodes:
                    aid, cur = lower_expr(arg, cur)
                    args.append(aid)
                newline = mname in ('println', 'WriteLine')
                raw_blocks[cur].instructions.append(make_inst(
                    None, 'print', scalar_type('void'), args,
                    {'newline': newline, 'stderr': False, 'sep': ''},
                ))
                return cur
            if ek == 'ASSIGNMENT':
                vname = resolve_var(ech[0]['name'])
                val_id, cur = lower_expr(ech[1], cur)
                raw_blocks[cur].instructions.append(make_inst(f'$var:{vname}', 'copy', var_types[vname], [val_id]))
                return cur
            op_key = 'PLUS' if ek in ('PREFIX_INCREMENT', 'POSTFIX_INCREMENT') else (
                'MINUS' if ek in ('PREFIX_DECREMENT', 'POSTFIX_DECREMENT') else ek.removesuffix('_ASSIGNMENT')
            )
            if op_key in _MANAGED_BINOPS:
                vname = resolve_var(ech[0]['name'])
                vt = var_types[vname]
                if len(ech) == 2:
                    rhs, cur = lower_expr(ech[1], cur)
                else:
                    rhs = fresh()
                    raw_blocks[cur].instructions.append(make_inst(rhs, 'const', vt, (), {'value': 1}))
                res = fresh()
                raw_blocks[cur].instructions.append(make_inst(res, 'binop', vt, [f'$var:{vname}', rhs], {'operator': _MANAGED_BINOPS[op_key], 'overflow': contract['signed_overflow']}))
                raw_blocks[cur].instructions.append(make_inst(f'$var:{vname}', 'copy', vt, [res]))
                return cur
            raise core.SemanticError('LIR_INVALID', f'unsupported managed expr statement: {ek!r}')
        if kind == 'IF':
            cond, cur = lower_expr(children[0], cur)
            y_b, n_b, j_b = new_block(), new_block(), new_block()
            raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [y_b, n_b], 'exceptional_targets': [], 'value': cond, 'attrs': {}}
            ye = lower_stmt(children[1], y_b)
            raw_blocks[ye].terminator = {'kind': 'jump', 'targets': [j_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            ne = lower_stmt(children[2], n_b) if len(children) == 3 else n_b
            raw_blocks[ne].terminator = {'kind': 'jump', 'targets': [j_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            return j_b
        if kind == 'WHILE_LOOP':
            h_b, b_b, d_b = new_block(), new_block(), new_block()
            raw_blocks[cur].terminator = {'kind': 'jump', 'targets': [h_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            cond, he = lower_expr(children[0], h_b)
            raw_blocks[he].terminator = {'kind': 'branch', 'targets': [b_b, d_b], 'exceptional_targets': [], 'value': cond, 'attrs': {'loop_kind': 'while'}}
            be = lower_stmt(children[1], b_b)
            raw_blocks[be].terminator = {'kind': 'jump', 'targets': [h_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            return d_b
        raise core.SemanticError('LIR_INVALID', f'unsupported managed statement: {kind!r}')

    entry = new_block()
    end = lower_stmt(ast_node, entry)
    raw_blocks[end].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': None, 'attrs': {}}
    fn = _finalize_cfg_to_ssa(func_name, [], scalar_type('void'), contract, entry, raw_blocks, var_types)
    return make_lir_module(func_name, {func_name: fn}, contract)


# ---------------------------------------------------------------------------
# Adapter 5: Flagship C / Rust / Python scalar function lifters (fail-closed)
# ---------------------------------------------------------------------------

_C_SCALAR_PRELUDE = (
    'typedef unsigned long long size_t; typedef signed char int8_t; typedef unsigned char uint8_t; '
    'typedef short int16_t; typedef unsigned short uint16_t; typedef int int32_t; '
    'typedef unsigned int uint32_t; typedef long long int64_t; typedef unsigned long long uint64_t; '
    'typedef _Bool bool; typedef long long ptrdiff_t; typedef long long ssize_t; '
    'typedef long long intptr_t; typedef unsigned long long uintptr_t;\n'
)

_C_STD_MACROS: dict[str, dict[str, str]] = {
    'stdbool.h': {'true': '1', 'false': '0'},
    'limits.h': {
        'CHAR_BIT': '8',
        'INT_MAX': '2147483647', 'INT_MIN': '(-2147483647-1)',
        'UINT_MAX': '4294967295U',
        'SHRT_MAX': '32767', 'SHRT_MIN': '(-32768)', 'USHRT_MAX': '65535U',
        'SCHAR_MAX': '127', 'SCHAR_MIN': '(-128)', 'UCHAR_MAX': '255U',
        'LLONG_MAX': '9223372036854775807LL', 'LLONG_MIN': '(-9223372036854775807LL-1)',
        'ULLONG_MAX': '18446744073709551615ULL',
    },
    'stdint.h': {
        'INT8_MAX': '127', 'INT8_MIN': '(-128)', 'UINT8_MAX': '255U',
        'INT16_MAX': '32767', 'INT16_MIN': '(-32768)', 'UINT16_MAX': '65535U',
        'INT32_MAX': '2147483647', 'INT32_MIN': '(-2147483647-1)', 'UINT32_MAX': '4294967295U',
        'INT64_MAX': '9223372036854775807LL', 'INT64_MIN': '(-9223372036854775807LL-1)',
        'UINT64_MAX': '18446744073709551615ULL', 'SIZE_MAX': '18446744073709551615ULL',
    },
}

_C_TYPE_MAP: dict[tuple[str, ...], str] = {
    ('void',): 'void',
    ('_Bool',): 'bool',
    ('bool',): 'bool',
    ('char',): 'i8',
    ('signed', 'char'): 'i8',
    ('int8_t',): 'i8',
    ('unsigned', 'char'): 'u8',
    ('uint8_t',): 'u8',
    ('short',): 'i16',
    ('short', 'int'): 'i16',
    ('signed', 'short'): 'i16',
    ('signed', 'short', 'int'): 'i16',
    ('int16_t',): 'i16',
    ('unsigned', 'short'): 'u16',
    ('unsigned', 'short', 'int'): 'u16',
    ('uint16_t',): 'u16',
    ('int',): 'i32',
    ('signed',): 'i32',
    ('signed', 'int'): 'i32',
    ('int32_t',): 'i32',
    ('unsigned',): 'u32',
    ('unsigned', 'int'): 'u32',
    ('uint32_t',): 'u32',
    ('long',): 'i64',
    ('long', 'int'): 'i64',
    ('signed', 'long'): 'i64',
    ('signed', 'long', 'int'): 'i64',
    ('long', 'long'): 'i64',
    ('long', 'long', 'int'): 'i64',
    ('signed', 'long', 'long'): 'i64',
    ('signed', 'long', 'long', 'int'): 'i64',
    ('int64_t',): 'i64',
    ('intptr_t',): 'i64',
    ('ptrdiff_t',): 'i64',
    ('ssize_t',): 'i64',
    ('unsigned', 'long'): 'u64',
    ('unsigned', 'long', 'int'): 'u64',
    ('unsigned', 'long', 'long'): 'u64',
    ('unsigned', 'long', 'long', 'int'): 'u64',
    ('uint64_t',): 'u64',
    ('size_t',): 'u64',
    ('uintptr_t',): 'u64',
}

_UMIG_RT_HELPER_RE = re.compile(
    r'^umig_(wrapping_add|wrapping_sub|wrapping_mul|wrapping_neg|wrapping_shl|wrapping_shr|'
    r'saturating_add|saturating_sub|saturating_mul|'
    r'add|sub|mul|div|rem|neg|shl|shr|min|max)_'
    r'(i8|i16|i32|i64|i128|u8|u16|u32|u64|u128)$'
)

_RUST_SCALAR_MAP: dict[str, str] = {
    'bool': 'bool',
    'i8': 'i8', 'i16': 'i16', 'i32': 'i32', 'i64': 'i64', 'i128': 'i128',
    'u8': 'u8', 'u16': 'u16', 'u32': 'u32', 'u64': 'u64', 'u128': 'u128',
    'isize': 'i64', 'usize': 'u64',
}

_PY_SCALAR_MAP: dict[str, str] = {
    'int': 'i64', 'bool': 'bool',
    'i8': 'i8', 'i16': 'i16', 'i32': 'i32', 'i64': 'i64', 'i128': 'i128',
    'u8': 'u8', 'u16': 'u16', 'u32': 'u32', 'u64': 'u64', 'u128': 'u128',
}


def _unsupported(reason: str) -> core.SemanticError:
    return core.SemanticError('LIR_UNSUPPORTED', reason)


def _preprocess_c_scalar_source(source: str) -> str:
    """Preprocess standalone C text for pycparser without reading external files."""
    from universal_migrator.uir.frontends.c_preproc import CPreprocessor

    class _StandaloneCPreproc(CPreprocessor):
        def _handle_include(self, arg, current_file, depth):
            if arg.startswith('<') and arg.endswith('>'):
                hdr = arg[1:-1]
                macros = _C_STD_MACROS.get(hdr, {})
                if hdr == 'inttypes.h':
                    macros = _C_STD_MACROS['stdint.h']
                for k, v in macros.items():
                    self.obj_macros.setdefault(k, v)
            return ''

    pp = _StandaloneCPreproc()
    for macros in _C_STD_MACROS.values():
        for k, v in macros.items():
            pp.obj_macros.setdefault(k, v)
    cleaned = pp.process(source)
    return _C_SCALAR_PRELUDE + cleaned


def _c_scalar_kind(type_node: Any) -> str:
    from pycparser import c_ast as c

    if isinstance(type_node, c.Typename):
        type_node = type_node.type
    if not isinstance(type_node, c.TypeDecl):
        raise _unsupported(f'unsupported C type node: {type(type_node).__name__}')
    inner = type_node.type
    if not isinstance(inner, c.IdentifierType):
        raise _unsupported(f'unsupported C type specifier: {type(inner).__name__}')
    names = tuple(inner.names)
    if names in _C_TYPE_MAP:
        return _C_TYPE_MAP[names]
    # Normalize reordered qualifiers like ('int', 'unsigned')
    sorted_key = tuple(sorted(names))
    for k, v in _C_TYPE_MAP.items():
        if tuple(sorted(k)) == sorted_key:
            return v
    raise _unsupported(f'unsupported C scalar type: {" ".join(names)!r}')


def _parse_c_int_literal(raw: str, c_type: str, expected_kind: str | None) -> tuple[int, str]:
    text = raw.strip()
    suffix = ''
    while text and text[-1] in 'uUlL':
        suffix = text[-1] + suffix
        text = text[:-1]
    if not text:
        raise _unsupported(f'invalid C integer literal: {raw!r}')
    if text.startswith(('0x', '0X')):
        val = int(text, 16)
    elif text.startswith(('0b', '0B')):
        val = int(text, 2)
    elif len(text) > 1 and text.startswith('0'):
        val = int(text, 8)
    else:
        val = int(text, 10)
    suf_low = suffix.lower()
    if expected_kind is not None and is_int_kind(expected_kind) and fits_int(val, expected_kind):
        return val, expected_kind
    if 'u' in suf_low or 'unsigned' in c_type:
        kind = 'u64' if ('l' in suf_low or 'long' in c_type or val > 0xFFFFFFFF) else 'u32'
    else:
        kind = 'i64' if ('l' in suf_low or 'long' in c_type or not fits_int(val, 'i32')) else 'i32'
    if not fits_int(val, kind):
        raise _unsupported(f'C integer literal out of range for {kind}: {raw!r}')
    return val, kind


def from_c_function_ast(
    func_def: Any,
    *,
    contract: dict[str, str] | None = None,
    known_functions: set[str] | None = None,
) -> dict[str, Any]:
    """Lift a pycparser FuncDef for a pure/scalar C function into umig-lir-v1 (fail-closed)."""
    from pycparser import c_ast as c

    if not isinstance(func_def, c.FuncDef):
        raise _unsupported(f'expected pycparser FuncDef, got {type(func_def).__name__}')
    c_contract = validate_contract(contract) if contract is not None else contract_for_language('c')
    fname = func_def.decl.name
    fdecl = func_def.decl.type
    if not isinstance(fdecl, c.FuncDecl):
        raise _unsupported(f'unexpected function declarator in {fname}')
    ret_kind = _c_scalar_kind(fdecl.type)
    ret_ty = scalar_type(ret_kind)

    raw_blocks: dict[str, _RawBlock] = {}
    var_types: dict[str, dict[str, Any]] = {}
    var_kinds: dict[str, str] = {}
    scope_stack: list[dict[str, str]] = [{}]
    params: list[tuple[str, dict[str, Any], tuple[int, int] | None, bool, str]] = []
    tmp = 0
    scope_counter = 0

    def new_block() -> str:
        b = f'b{len(raw_blocks)}'
        raw_blocks[b] = _RawBlock(b)
        return b

    def fresh(prefix: str = '_c') -> str:
        nonlocal tmp
        tmp += 1
        return f'{prefix}{tmp}'

    def resolve_var(name: str) -> tuple[str, str]:
        for frame in reversed(scope_stack):
            if name in frame:
                scoped = frame[name]
                return scoped, var_kinds[scoped]
        raise _unsupported(f'unresolved C identifier or global {name!r}')

    def declare_var(name: str, kind: str) -> str:
        nonlocal scope_counter
        if name in var_types:
            scope_counter += 1
            scoped = f'{name}__s{scope_counter}'
        else:
            scoped = name
        scope_stack[-1][name] = scoped
        var_types[scoped] = scalar_type(kind)
        var_kinds[scoped] = kind
        return scoped

    if fdecl.args is not None:
        param_nodes = list(fdecl.args.params or ())
        if len(param_nodes) == 1 and isinstance(param_nodes[0], c.Typename):
            if _c_scalar_kind(param_nodes[0]) != 'void':
                raise _unsupported('unnamed non-void parameter')
            param_nodes = []
        for pnode in param_nodes:
            if isinstance(pnode, c.EllipsisParam):
                raise _unsupported('variadic parameters are unsupported')
            if not isinstance(pnode, c.Decl) or not pnode.name:
                raise _unsupported('unnamed or non-Decl parameter')
            pkind = _c_scalar_kind(pnode.type)
            if pkind == 'void':
                raise _unsupported('void parameter')
            pty = scalar_type(pkind)
            scope_stack[0][pnode.name] = pnode.name
            var_types[pnode.name] = pty
            var_kinds[pnode.name] = pkind
            params.append((pnode.name, pty, None, False, 'value'))

    def ensure_bool(vid: str, vkind: str, cur: str) -> str:
        if vkind == 'bool':
            return vid
        if is_int_kind(vkind):
            z = fresh()
            dst = fresh()
            raw_blocks[cur].instructions.append(make_inst(z, 'const', scalar_type(vkind), (), {'value': 0}))
            raw_blocks[cur].instructions.append(make_inst(dst, 'cmp', scalar_type('bool'), [vid, z], {'operator': 'ne', 'signed': is_signed_int(vkind)}))
            return dst
        raise _unsupported(f'cannot coerce {vkind!r} to bool')

    def coerce_to(vid: str, vkind: str, target_kind: str, cur: str) -> str:
        if vkind == target_kind:
            return vid
        if vkind == 'bool' and is_int_kind(target_kind):
            one, zero, dst = fresh(), fresh(), fresh()
            tt = scalar_type(target_kind)
            raw_blocks[cur].instructions.append(make_inst(one, 'const', tt, (), {'value': 1}))
            raw_blocks[cur].instructions.append(make_inst(zero, 'const', tt, (), {'value': 0}))
            raw_blocks[cur].instructions.append(make_inst(dst, 'select', tt, [vid, one, zero]))
            return dst
        if is_int_kind(vkind) and target_kind == 'bool':
            return ensure_bool(vid, vkind, cur)
        raise _unsupported(f'implicit C conversion from {vkind!r} to {target_kind!r}')

    def emit_binop(op: str, l_id: str, l_kind: str, r_id: str, r_kind: str, cur: str, *, attrs_override: dict[str, Any] | None = None, result_kind: str | None = None) -> tuple[str, str]:
        if op in _CMP_ALIASES:
            if l_kind != r_kind:
                raise _unsupported(f'mixed-type comparison {l_kind!r} {op} {r_kind!r}')
            dst = fresh()
            raw_blocks[cur].instructions.append(make_inst(
                dst, 'cmp', scalar_type('bool'), [l_id, r_id],
                {'operator': _CMP_ALIASES[op], 'signed': is_signed_int(l_kind)},
            ))
            return dst, 'bool'
        op_name = _BINOP_ALIASES.get(op)
        if op_name is None:
            raise _unsupported(f'unsupported C binary operator: {op!r}')
        if op_name in ('shl', 'shr'):
            if not (is_int_kind(l_kind) and is_int_kind(r_kind)):
                raise _unsupported(f'non-integer shift operands: {l_kind!r}, {r_kind!r}')
            rk = result_kind or l_kind
        else:
            if l_kind != r_kind or not is_int_kind(l_kind):
                raise _unsupported(f'mixed-type or non-integer C binop {op!r}: {l_kind!r}, {r_kind!r}')
            rk = result_kind or l_kind
        attrs: dict[str, Any] = {'operator': op_name}
        if op_name in ('add', 'sub', 'mul'):
            attrs['overflow'] = c_contract['signed_overflow'] if is_signed_int(rk) else c_contract['unsigned_overflow']
        elif op_name in ('div', 'rem'):
            attrs['overflow'] = c_contract['signed_overflow'] if is_signed_int(rk) else c_contract['unsigned_overflow']
            attrs['division'] = c_contract['division_mode']
            attrs['invalid_division'] = c_contract['invalid_division']
        elif op_name in ('shl', 'shr'):
            attrs['shift_mode'] = c_contract['shift_semantics']
        if attrs_override:
            attrs.update(attrs_override)
        dst = fresh()
        raw_blocks[cur].instructions.append(make_inst(dst, 'binop', scalar_type(rk), [l_id, r_id], attrs))
        return dst, rk

    def lower_umig_rt_call(callee: str, arg_nodes: list[Any], cur: str) -> tuple[str, str, str]:
        m = _UMIG_RT_HELPER_RE.match(callee)
        if not m:
            raise _unsupported(f'unsupported C call {callee!r}')
        helper, tk = m.group(1), m.group(2)
        if helper in ('neg', 'wrapping_neg'):
            if len(arg_nodes) != 1:
                raise _unsupported(f'unexpected arity for {callee}')
            aid, ak, cur = lower_expr(arg_nodes[0], cur, expected_kind=tk)
            if ak != tk:
                raise _unsupported(f'argument type mismatch for {callee}: {ak!r} vs {tk!r}')
            z = fresh()
            raw_blocks[cur].instructions.append(make_inst(z, 'const', scalar_type(tk), (), {'value': 0}))
            ov = 'wrapping' if helper == 'wrapping_neg' else 'checked'
            dst, rk = emit_binop('sub', z, tk, aid, tk, cur, attrs_override={'overflow': ov}, result_kind=tk)
            return dst, rk, cur
        if len(arg_nodes) != 2:
            raise _unsupported(f'unexpected arity for {callee}')
        l_id, l_k, cur = lower_expr(arg_nodes[0], cur, expected_kind=tk)
        r_exp = 'u32' if helper in ('shl', 'shr', 'wrapping_shl', 'wrapping_shr') else tk
        r_id, r_k, cur = lower_expr(arg_nodes[1], cur, expected_kind=r_exp)
        if l_k != tk:
            raise _unsupported(f'lhs type mismatch for {callee}: {l_k!r} vs {tk!r}')
        if helper in ('min', 'max'):
            if r_k != tk:
                raise _unsupported(f'rhs type mismatch for {callee}: {r_k!r} vs {tk!r}')
            cmp_op = 'lt' if helper == 'min' else 'gt'
            cid = fresh()
            dst = fresh()
            raw_blocks[cur].instructions.append(make_inst(cid, 'cmp', scalar_type('bool'), [l_id, r_id], {'operator': cmp_op, 'signed': is_signed_int(tk)}))
            raw_blocks[cur].instructions.append(make_inst(dst, 'select', scalar_type(tk), [cid, l_id, r_id]))
            return dst, tk, cur
        if helper in ('add', 'sub', 'mul'):
            dst, rk = emit_binop(helper, l_id, l_k, r_id, r_k, cur, attrs_override={'overflow': 'checked'}, result_kind=tk)
            return dst, rk, cur
        if helper in ('wrapping_add', 'wrapping_sub', 'wrapping_mul'):
            base_op = helper.removeprefix('wrapping_')
            dst, rk = emit_binop(base_op, l_id, l_k, r_id, r_k, cur, attrs_override={'overflow': 'wrapping'}, result_kind=tk)
            return dst, rk, cur
        if helper in ('saturating_add', 'saturating_sub', 'saturating_mul'):
            base_op = helper.removeprefix('saturating_')
            dst, rk = emit_binop(base_op, l_id, l_k, r_id, r_k, cur, attrs_override={'overflow': 'saturating'}, result_kind=tk)
            return dst, rk, cur
        if helper in ('div', 'rem'):
            dst, rk = emit_binop(
                helper, l_id, l_k, r_id, r_k, cur,
                attrs_override={'overflow': 'checked', 'division': 'truncate_toward_zero', 'invalid_division': 'panic'},
                result_kind=tk,
            )
            return dst, rk, cur
        if helper in ('shl', 'shr'):
            dst, rk = emit_binop(helper, l_id, l_k, r_id, r_k, cur, attrs_override={'shift_mode': 'checked_panic'}, result_kind=tk)
            return dst, rk, cur
        if helper in ('wrapping_shl', 'wrapping_shr'):
            base_op = helper.removeprefix('wrapping_')
            dst, rk = emit_binop(base_op, l_id, l_k, r_id, r_k, cur, attrs_override={'shift_mode': 'masked'}, result_kind=tk)
            return dst, rk, cur
        raise _unsupported(f'unsupported runtime helper {callee!r}')

    def lower_expr(node: Any, cur: str, *, expected_kind: str | None = None) -> tuple[str, str, str]:
        if isinstance(node, c.Constant):
            if any(tok in node.type for tok in ('float', 'double', 'string', 'char')):
                raise _unsupported(f'unsupported C constant type: {node.type!r}')
            val, kind = _parse_c_int_literal(node.value, node.type, expected_kind)
            dst = fresh()
            raw_blocks[cur].instructions.append(make_inst(dst, 'const', scalar_type(kind), (), {'value': val}))
            return dst, kind, cur

        if isinstance(node, c.ID):
            scoped, kind = resolve_var(node.name)
            return f'$var:{scoped}', kind, cur

        if isinstance(node, c.UnaryOp):
            op = node.op
            if op == '+':
                return lower_expr(node.expr, cur, expected_kind=expected_kind)
            if op == '-':
                if isinstance(node.expr, c.Constant) and not any(tok in node.expr.type for tok in ('float', 'double', 'string', 'char')):
                    pos_val, base_k = _parse_c_int_literal(node.expr.value, node.expr.type, None)
                    neg_val = -pos_val
                    tk = expected_kind if (expected_kind and is_int_kind(expected_kind) and fits_int(neg_val, expected_kind)) else base_k
                    if is_int_kind(tk) and fits_int(neg_val, tk):
                        dst = fresh()
                        raw_blocks[cur].instructions.append(make_inst(dst, 'const', scalar_type(tk), (), {'value': neg_val}))
                        return dst, tk, cur
                aid, ak, cur = lower_expr(node.expr, cur, expected_kind=expected_kind)
                if not is_int_kind(ak):
                    raise _unsupported(f'unary minus on non-integer {ak!r}')
                z = fresh()
                raw_blocks[cur].instructions.append(make_inst(z, 'const', scalar_type(ak), (), {'value': 0}))
                dst, rk = emit_binop('sub', z, ak, aid, ak, cur)
                return dst, rk, cur
            if op == '~':
                aid, ak, cur = lower_expr(node.expr, cur, expected_kind=expected_kind)
                if not is_int_kind(ak):
                    raise _unsupported(f'bitwise complement on non-integer {ak!r}')
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(dst, 'unary', scalar_type(ak), [aid], {'operator': '~'}))
                return dst, ak, cur
            if op == '!':
                aid, ak, cur = lower_expr(node.expr, cur)
                if ak == 'bool':
                    dst = fresh()
                    raw_blocks[cur].instructions.append(make_inst(dst, 'unary', scalar_type('bool'), [aid], {'operator': '!'}))
                    return dst, 'bool', cur
                if is_int_kind(ak):
                    z = fresh()
                    dst = fresh()
                    raw_blocks[cur].instructions.append(make_inst(z, 'const', scalar_type(ak), (), {'value': 0}))
                    raw_blocks[cur].instructions.append(make_inst(dst, 'cmp', scalar_type('bool'), [aid, z], {'operator': 'eq', 'signed': is_signed_int(ak)}))
                    return dst, 'bool', cur
                raise _unsupported(f'logical not on {ak!r}')
            raise _unsupported(f'unsupported C unary operator: {op!r}')

        if isinstance(node, c.Cast):
            target_kind = _c_scalar_kind(node.to_type)
            if target_kind == 'void':
                raise _unsupported('cast to void is unsupported')
            # Fold integer literal casts such as ((uint32_t)(255ULL))
            if isinstance(node.expr, c.Constant) and is_int_kind(target_kind) and not any(
                tok in node.expr.type for tok in ('float', 'double', 'string', 'char')
            ):
                raw_val, _ = _parse_c_int_literal(node.expr.value, node.expr.type, None)
                folded = wrap_int(raw_val, target_kind)
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(dst, 'const', scalar_type(target_kind), (), {'value': folded}))
                return dst, target_kind, cur
            aid, ak, cur = lower_expr(node.expr, cur, expected_kind=target_kind)
            if ak == target_kind:
                return aid, ak, cur
            if ak == 'bool' and is_int_kind(target_kind):
                return coerce_to(aid, ak, target_kind, cur), target_kind, cur
            if is_int_kind(ak) and target_kind == 'bool':
                return ensure_bool(aid, ak, cur), 'bool', cur
            if is_int_kind(ak) and is_int_kind(target_kind):
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(dst, 'cast', scalar_type(target_kind), [aid], {'from_type': ak, 'checked': False}))
                return dst, target_kind, cur
            raise _unsupported(f'unsupported C cast from {ak!r} to {target_kind!r}')

        if isinstance(node, c.BinaryOp):
            op = node.op
            if op in ('&&', '||'):
                l_id, l_k, cur = lower_expr(node.left, cur)
                l_bool = ensure_bool(l_id, l_k, cur)
                rhs_b, short_b, join_b = new_block(), new_block(), new_block()
                tv = fresh('sc_')
                bty = scalar_type('bool')
                var_types[tv] = bty
                var_kinds[tv] = 'bool'
                if op == '&&':
                    raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [rhs_b, short_b], 'exceptional_targets': [], 'value': l_bool, 'attrs': {}}
                    raw_blocks[short_b].instructions.append(make_inst(f'$var:{tv}', 'const', bty, (), {'value': False}))
                else:
                    raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [short_b, rhs_b], 'exceptional_targets': [], 'value': l_bool, 'attrs': {}}
                    raw_blocks[short_b].instructions.append(make_inst(f'$var:{tv}', 'const', bty, (), {'value': True}))
                raw_blocks[short_b].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                r_id, r_k, r_end = lower_expr(node.right, rhs_b)
                r_bool = ensure_bool(r_id, r_k, r_end)
                raw_blocks[r_end].instructions.append(make_inst(f'$var:{tv}', 'copy', bty, [r_bool]))
                raw_blocks[r_end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                return f'$var:{tv}', 'bool', join_b

            # Infer contextual type from the non-constant side if one side is a Constant
            l_hint = expected_kind if op not in _CMP_ALIASES else None
            r_hint = expected_kind if op not in _CMP_ALIASES and op not in ('<<', '>>') else None
            if isinstance(node.left, c.Constant) and not isinstance(node.right, c.Constant):
                r_id, r_k, cur = lower_expr(node.right, cur, expected_kind=r_hint)
                l_id, l_k, cur = lower_expr(node.left, cur, expected_kind=r_k if op not in ('<<', '>>') else l_hint)
            else:
                l_id, l_k, cur = lower_expr(node.left, cur, expected_kind=l_hint)
                r_id, r_k, cur = lower_expr(node.right, cur, expected_kind=l_k if op not in ('<<', '>>') else None)
            dst, rk = emit_binop(op, l_id, l_k, r_id, r_k, cur)
            return dst, rk, cur

        if isinstance(node, c.TernaryOp):
            c_id, c_k, cur = lower_expr(node.cond, cur)
            c_bool = ensure_bool(c_id, c_k, cur)
            yes_b, no_b, join_b = new_block(), new_block(), new_block()
            tv = fresh('ter_')
            raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [yes_b, no_b], 'exceptional_targets': [], 'value': c_bool, 'attrs': {}}
            y_id, y_k, y_end = lower_expr(node.iftrue, yes_b, expected_kind=expected_kind)
            n_id, n_k, n_end = lower_expr(node.iffalse, no_b, expected_kind=expected_kind or y_k)
            if y_k != n_k:
                raise _unsupported(f'ternary arm type mismatch: {y_k!r} vs {n_k!r}')
            ty = scalar_type(y_k)
            var_types[tv] = ty
            var_kinds[tv] = y_k
            raw_blocks[y_end].instructions.append(make_inst(f'$var:{tv}', 'copy', ty, [y_id]))
            raw_blocks[y_end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            raw_blocks[n_end].instructions.append(make_inst(f'$var:{tv}', 'copy', ty, [n_id]))
            raw_blocks[n_end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            return f'$var:{tv}', y_k, join_b

        if isinstance(node, c.FuncCall):
            if not isinstance(node.name, c.ID):
                raise _unsupported('indirect function call is unsupported')
            callee = node.name.name
            arg_nodes = list(node.args.exprs) if node.args is not None else []
            if _UMIG_RT_HELPER_RE.match(callee):
                return lower_umig_rt_call(callee, arg_nodes, cur)
            raise _unsupported(f'unsupported C function call {callee!r}')

        raise _unsupported(f'unsupported C expression: {type(node).__name__}')

    def lower_stmt(node: Any, cur: str | None) -> str | None:
        if cur is None or node is None or isinstance(node, c.EmptyStatement):
            return cur
        if isinstance(node, c.Compound):
            scope_stack.append({})
            try:
                for item in node.block_items or ():
                    cur = lower_stmt(item, cur)
                    if cur is None:
                        break
            finally:
                scope_stack.pop()
            return cur
        if isinstance(node, c.Decl):
            if any(s in ('static', 'extern') for s in (node.storage or ())):
                raise _unsupported(f'unsupported storage class {node.storage} on {node.name!r}')
            vkind = _c_scalar_kind(node.type)
            if vkind == 'void':
                raise _unsupported('void local variable')
            if node.init is None:
                raise _unsupported(f'uninitialized local variable {node.name!r}')
            vid, vk, cur = lower_expr(node.init, cur, expected_kind=vkind)
            vid = coerce_to(vid, vk, vkind, cur)
            scoped = declare_var(node.name, vkind)
            raw_blocks[cur].instructions.append(make_inst(f'$var:{scoped}', 'copy', scalar_type(vkind), [vid]))
            return cur
        if isinstance(node, c.Assignment):
            if not isinstance(node.lvalue, c.ID):
                raise _unsupported(f'unsupported C assignment target: {type(node.lvalue).__name__}')
            scoped, vkind = resolve_var(node.lvalue.name)
            op = node.op
            if op == '=':
                vid, vk, cur = lower_expr(node.rvalue, cur, expected_kind=vkind)
                vid = coerce_to(vid, vk, vkind, cur)
                raw_blocks[cur].instructions.append(make_inst(f'$var:{scoped}', 'copy', scalar_type(vkind), [vid]))
                return cur
            base_op = op[:-1]
            r_exp = None if base_op in ('<<', '>>') else vkind
            rid, rk, cur = lower_expr(node.rvalue, cur, expected_kind=r_exp)
            res_id, res_k = emit_binop(base_op, f'$var:{scoped}', vkind, rid, rk, cur)
            res_id = coerce_to(res_id, res_k, vkind, cur)
            raw_blocks[cur].instructions.append(make_inst(f'$var:{scoped}', 'copy', scalar_type(vkind), [res_id]))
            return cur
        if isinstance(node, c.If):
            c_id, c_k, cur = lower_expr(node.cond, cur)
            c_bool = ensure_bool(c_id, c_k, cur)
            yes_b, no_b, join_b = new_block(), new_block(), new_block()
            raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [yes_b, no_b], 'exceptional_targets': [], 'value': c_bool, 'attrs': {}}
            ye = lower_stmt(node.iftrue, yes_b)
            ne = lower_stmt(node.iffalse, no_b) if node.iffalse is not None else no_b
            for end in (ye, ne):
                if end is not None:
                    raw_blocks[end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            return join_b if (ye is not None or ne is not None) else None
        if isinstance(node, c.While):
            head_b, body_b, done_b = new_block(), new_block(), new_block()
            raw_blocks[cur].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            c_id, c_k, h_end = lower_expr(node.cond, head_b)
            c_bool = ensure_bool(c_id, c_k, h_end)
            raw_blocks[h_end].terminator = {'kind': 'branch', 'targets': [body_b, done_b], 'exceptional_targets': [], 'value': c_bool, 'attrs': {}}
            be = lower_stmt(node.stmt, body_b)
            if be is not None:
                raw_blocks[be].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            return done_b
        if isinstance(node, c.Return):
            if ret_kind == 'void':
                if node.expr is not None:
                    raise _unsupported('void function returning a value')
                raw_blocks[cur].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                return None
            if node.expr is None:
                raise _unsupported(f'missing return value in non-void function {fname!r}')
            vid, vk, cur = lower_expr(node.expr, cur, expected_kind=ret_kind)
            vid = coerce_to(vid, vk, ret_kind, cur)
            raw_blocks[cur].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': vid, 'attrs': {}}
            return None
        raise _unsupported(f'unsupported C statement: {type(node).__name__}')

    entry = new_block()
    end = lower_stmt(func_def.body, entry)
    if end is not None:
        if ret_kind != 'void':
            raise _unsupported(f'control reaches end of non-void C function {fname!r}')
        raw_blocks[end].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': None, 'attrs': {}}
    fn = _finalize_cfg_to_ssa(fname, params, ret_ty, c_contract, entry, raw_blocks, var_types)
    validate_lir_function(fn, return_dom=False)
    return fn


def _rust_scalar_kind(type_ref: Any) -> str:
    if type_ref is None:
        return 'void'
    if type_ref.kind == 'unit':
        return 'void'
    if type_ref.kind != 'path' or type_ref.args:
        raise _unsupported(f'unsupported Rust type kind: {type_ref.kind!r} ({type_ref.name!r})')
    mapped = _RUST_SCALAR_MAP.get(type_ref.name)
    if mapped is None:
        raise _unsupported(f'unsupported Rust scalar type: {type_ref.name!r}')
    return mapped


def from_rust_function_ast(
    fn_def: Any,
    *,
    contract: dict[str, str] | None = None,
    known_functions: set[str] | None = None,
) -> dict[str, Any]:
    """Lift a rust_c.parser.FnDef for a pure/scalar Rust function into umig-lir-v1 (fail-closed)."""
    r_contract = validate_contract(contract) if contract is not None else contract_for_language('rust')
    if getattr(fn_def, 'generics', None):
        raise _unsupported('generic Rust functions are unsupported')
    if getattr(fn_def, 'body', None) is None:
        raise _unsupported('bodyless Rust function declaration')
    fname = fn_def.name
    ret_kind = _rust_scalar_kind(fn_def.ret_ty)
    ret_ty = scalar_type(ret_kind)

    raw_blocks: dict[str, _RawBlock] = {}
    var_types: dict[str, dict[str, Any]] = {}
    var_kinds: dict[str, str] = {}
    scope_stack: list[dict[str, str]] = [{}]
    params: list[tuple[str, dict[str, Any], tuple[int, int] | None, bool, str]] = []
    tmp = 0
    scope_counter = 0

    def new_block() -> str:
        b = f'b{len(raw_blocks)}'
        raw_blocks[b] = _RawBlock(b)
        return b

    def fresh(prefix: str = '_r') -> str:
        nonlocal tmp
        tmp += 1
        return f'{prefix}{tmp}'

    def resolve_var(name: str) -> tuple[str, str]:
        for frame in reversed(scope_stack):
            if name in frame:
                scoped = frame[name]
                return scoped, var_kinds[scoped]
        raise _unsupported(f'unresolved Rust identifier {name!r}')

    def declare_var(name: str, kind: str) -> str:
        nonlocal scope_counter
        if name in var_types:
            scope_counter += 1
            scoped = f'{name}__s{scope_counter}'
        else:
            scoped = name
        scope_stack[-1][name] = scoped
        var_types[scoped] = scalar_type(kind)
        var_kinds[scoped] = kind
        return scoped

    for p in fn_def.params:
        if p.is_self:
            raise _unsupported('method self parameter is unsupported')
        if p.pattern.kind != 'ident' or not p.pattern.name:
            raise _unsupported(f'unsupported Rust parameter pattern: {p.pattern.kind!r}')
        pkind = _rust_scalar_kind(p.ty)
        if pkind == 'void':
            raise _unsupported('unit parameter is unsupported')
        pty = scalar_type(pkind)
        scope_stack[0][p.pattern.name] = p.pattern.name
        var_types[p.pattern.name] = pty
        var_kinds[p.pattern.name] = pkind
        params.append((p.pattern.name, pty, None, False, 'value'))

    def emit_binop(op: str, l_id: str, l_kind: str, r_id: str, r_kind: str, cur: str, *, attrs_override: dict[str, Any] | None = None) -> tuple[str, str]:
        if op in _CMP_ALIASES:
            if l_kind != r_kind:
                raise _unsupported(f'mixed-type Rust comparison {l_kind!r} {op} {r_kind!r}')
            dst = fresh()
            raw_blocks[cur].instructions.append(make_inst(
                dst, 'cmp', scalar_type('bool'), [l_id, r_id],
                {'operator': _CMP_ALIASES[op], 'signed': is_signed_int(l_kind)},
            ))
            return dst, 'bool'
        op_name = _BINOP_ALIASES.get(op)
        if op_name is None:
            raise _unsupported(f'unsupported Rust binary operator: {op!r}')
        if op_name in ('shl', 'shr'):
            if not (is_int_kind(l_kind) and is_int_kind(r_kind)):
                raise _unsupported(f'non-integer Rust shift operands: {l_kind!r}, {r_kind!r}')
        elif l_kind != r_kind or not is_int_kind(l_kind):
            raise _unsupported(f'mixed-type or non-integer Rust binop {op!r}: {l_kind!r}, {r_kind!r}')
        attrs: dict[str, Any] = {'operator': op_name}
        if op_name in ('add', 'sub', 'mul'):
            attrs['overflow'] = r_contract['signed_overflow'] if is_signed_int(l_kind) else r_contract['unsigned_overflow']
        elif op_name in ('div', 'rem'):
            attrs['overflow'] = r_contract['signed_overflow'] if is_signed_int(l_kind) else r_contract['unsigned_overflow']
            attrs['division'] = r_contract['division_mode']
            attrs['invalid_division'] = r_contract['invalid_division']
        elif op_name in ('shl', 'shr'):
            attrs['shift_mode'] = r_contract['shift_semantics']
        if attrs_override:
            attrs.update(attrs_override)
        dst = fresh()
        raw_blocks[cur].instructions.append(make_inst(dst, 'binop', scalar_type(l_kind), [l_id, r_id], attrs))
        return dst, l_kind

    def lower_block(blk: Any, cur: str | None, *, expected_kind: str | None = None, as_value: bool = False) -> tuple[str | None, str | None, str | None]:
        if cur is None:
            return None, None, None
        scope_stack.append({})
        try:
            for st in blk.stmts:
                if cur is None:
                    break
                cur = lower_stmt(st, cur)
            if cur is None:
                return None, None, None
            if blk.tail is not None:
                if blk.tail.kind == 'return':
                    cur = lower_stmt_expr(blk.tail, cur)
                    return None, None, cur
                if as_value:
                    vid, vk, cur = lower_expr(blk.tail, cur, expected_kind=expected_kind)
                    return vid, vk, cur
                # Statement block with a tail expression (e.g. `if` without `;` or implicit return handled by caller)
                vid, vk, cur = lower_expr(blk.tail, cur, expected_kind=expected_kind)
                return vid, vk, cur
            return None, None, cur
        finally:
            scope_stack.pop()

    def lower_expr(expr: Any, cur: str, *, expected_kind: str | None = None) -> tuple[str, str, str]:
        kind = expr.kind
        data = expr.data

        if kind == 'paren':
            return lower_expr(data['expr'], cur, expected_kind=expected_kind)

        if kind == 'int':
            val = int(data['value'])
            suf = data.get('suffix', '')
            if suf:
                tk = _RUST_SCALAR_MAP.get(suf)
                if tk is None or not is_int_kind(tk):
                    raise _unsupported(f'unsupported Rust int suffix: {suf!r}')
            elif expected_kind is not None and is_int_kind(expected_kind) and fits_int(val, expected_kind):
                tk = expected_kind
            else:
                tk = 'i32' if fits_int(val, 'i32') else 'i64'
            if not fits_int(val, tk):
                raise _unsupported(f'Rust integer literal {val} out of range for {tk}')
            dst = fresh()
            raw_blocks[cur].instructions.append(make_inst(dst, 'const', scalar_type(tk), (), {'value': val}))
            return dst, tk, cur

        if kind == 'bool':
            dst = fresh()
            raw_blocks[cur].instructions.append(make_inst(dst, 'const', scalar_type('bool'), (), {'value': bool(data['value'])}))
            return dst, 'bool', cur

        if kind == 'path':
            name = data['name']
            if '::' in name or data.get('targs'):
                raise _unsupported(f'unsupported Rust qualified path {name!r}')
            scoped, vk = resolve_var(name)
            return f'$var:{scoped}', vk, cur

        if kind in ('unary', 'unop'):
            op = data['op']
            inner = data['expr']
            if op == '-':
                if inner.kind == 'int':
                    val = -int(inner.data['value'])
                    suf = inner.data.get('suffix', '')
                    if suf:
                        tk = _RUST_SCALAR_MAP.get(suf)
                        if tk is None or not is_int_kind(tk):
                            raise _unsupported(f'unsupported Rust int suffix: {suf!r}')
                    elif expected_kind is not None and is_int_kind(expected_kind) and fits_int(val, expected_kind):
                        tk = expected_kind
                    else:
                        tk = 'i32' if fits_int(val, 'i32') else 'i64'
                    if is_int_kind(tk) and fits_int(val, tk):
                        dst = fresh()
                        raw_blocks[cur].instructions.append(make_inst(dst, 'const', scalar_type(tk), (), {'value': val}))
                        return dst, tk, cur
                aid, ak, cur = lower_expr(inner, cur, expected_kind=expected_kind)
                if not is_int_kind(ak):
                    raise _unsupported(f'Rust unary minus on {ak!r}')
                z = fresh()
                raw_blocks[cur].instructions.append(make_inst(z, 'const', scalar_type(ak), (), {'value': 0}))
                dst, rk = emit_binop('sub', z, ak, aid, ak, cur)
                return dst, rk, cur
            if op == '!':
                aid, ak, cur = lower_expr(inner, cur, expected_kind=expected_kind)
                if ak == 'bool':
                    dst = fresh()
                    raw_blocks[cur].instructions.append(make_inst(dst, 'unary', scalar_type('bool'), [aid], {'operator': '!'}))
                    return dst, 'bool', cur
                if is_int_kind(ak):
                    dst = fresh()
                    raw_blocks[cur].instructions.append(make_inst(dst, 'unary', scalar_type(ak), [aid], {'operator': '~'}))
                    return dst, ak, cur
                raise _unsupported(f'Rust unary ! on {ak!r}')
            raise _unsupported(f'unsupported Rust unary operator: {op!r}')

        if kind == 'cast':
            target_kind = _rust_scalar_kind(data['ty'])
            if target_kind == 'void':
                raise _unsupported('Rust cast to unit is unsupported')
            inner = data['expr']
            if inner.kind == 'int' and is_int_kind(target_kind):
                folded = wrap_int(int(inner.data['value']), target_kind)
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(dst, 'const', scalar_type(target_kind), (), {'value': folded}))
                return dst, target_kind, cur
            aid, ak, cur = lower_expr(inner, cur, expected_kind=target_kind if is_int_kind(target_kind) else None)
            if ak == target_kind:
                return aid, ak, cur
            if ak == 'bool' and is_int_kind(target_kind):
                one, zero, dst = fresh(), fresh(), fresh()
                tt = scalar_type(target_kind)
                raw_blocks[cur].instructions.append(make_inst(one, 'const', tt, (), {'value': 1}))
                raw_blocks[cur].instructions.append(make_inst(zero, 'const', tt, (), {'value': 0}))
                raw_blocks[cur].instructions.append(make_inst(dst, 'select', tt, [aid, one, zero]))
                return dst, target_kind, cur
            if is_int_kind(ak) and is_int_kind(target_kind):
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(dst, 'cast', scalar_type(target_kind), [aid], {'from_type': ak, 'checked': False}))
                return dst, target_kind, cur
            raise _unsupported(f'unsupported Rust cast from {ak!r} to {target_kind!r}')

        if kind == 'binop':
            op = data['op']
            lhs, rhs = data['lhs'], data['rhs']
            if op in ('&&', '||'):
                l_id, l_k, cur = lower_expr(lhs, cur, expected_kind='bool')
                if l_k != 'bool':
                    raise _unsupported(f'non-bool operand to Rust {op!r}: {l_k!r}')
                rhs_b, short_b, join_b = new_block(), new_block(), new_block()
                tv = fresh('sc_')
                bty = scalar_type('bool')
                var_types[tv] = bty
                var_kinds[tv] = 'bool'
                if op == '&&':
                    raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [rhs_b, short_b], 'exceptional_targets': [], 'value': l_id, 'attrs': {}}
                    raw_blocks[short_b].instructions.append(make_inst(f'$var:{tv}', 'const', bty, (), {'value': False}))
                else:
                    raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [short_b, rhs_b], 'exceptional_targets': [], 'value': l_id, 'attrs': {}}
                    raw_blocks[short_b].instructions.append(make_inst(f'$var:{tv}', 'const', bty, (), {'value': True}))
                raw_blocks[short_b].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                r_id, r_k, r_end = lower_expr(rhs, rhs_b, expected_kind='bool')
                if r_k != 'bool':
                    raise _unsupported(f'non-bool rhs to Rust {op!r}: {r_k!r}')
                raw_blocks[r_end].instructions.append(make_inst(f'$var:{tv}', 'copy', bty, [r_id]))
                raw_blocks[r_end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                return f'$var:{tv}', 'bool', join_b

            l_hint = expected_kind if op not in _CMP_ALIASES else None
            r_hint = expected_kind if op not in _CMP_ALIASES and op not in ('<<', '>>') else None
            if lhs.kind == 'int' and not lhs.data.get('suffix') and rhs.kind != 'int':
                r_id, r_k, cur = lower_expr(rhs, cur, expected_kind=r_hint)
                l_id, l_k, cur = lower_expr(lhs, cur, expected_kind=r_k if op not in ('<<', '>>') else l_hint)
            else:
                l_id, l_k, cur = lower_expr(lhs, cur, expected_kind=l_hint)
                r_id, r_k, cur = lower_expr(rhs, cur, expected_kind=l_k if op not in ('<<', '>>') else None)
            dst, rk = emit_binop(op, l_id, l_k, r_id, r_k, cur)
            return dst, rk, cur

        if kind == 'method':
            mname = data['name']
            margs = data.get('args', [])
            obj_id, obj_k, cur = lower_expr(data['obj'], cur, expected_kind=expected_kind)
            if not is_int_kind(obj_k):
                raise _unsupported(f'unsupported Rust method {mname!r} on {obj_k!r}')
            if mname == 'wrapping_neg' and len(margs) == 0:
                z = fresh()
                raw_blocks[cur].instructions.append(make_inst(z, 'const', scalar_type(obj_k), (), {'value': 0}))
                dst, rk = emit_binop('sub', z, obj_k, obj_id, obj_k, cur, attrs_override={'overflow': 'wrapping'})
                return dst, rk, cur
            if len(margs) == 1 and mname in (
                'wrapping_add', 'wrapping_sub', 'wrapping_mul',
                'saturating_add', 'saturating_sub', 'saturating_mul',
                'wrapping_shl', 'wrapping_shr', 'min', 'max',
            ):
                r_exp = 'u32' if mname in ('wrapping_shl', 'wrapping_shr') else obj_k
                r_id, r_k, cur = lower_expr(margs[0], cur, expected_kind=r_exp)
                if mname in ('min', 'max'):
                    if r_k != obj_k:
                        raise _unsupported(f'Rust .{mname} operand mismatch: {obj_k!r} vs {r_k!r}')
                    cid, dst = fresh(), fresh()
                    raw_blocks[cur].instructions.append(make_inst(cid, 'cmp', scalar_type('bool'), [obj_id, r_id], {'operator': 'lt' if mname == 'min' else 'gt', 'signed': is_signed_int(obj_k)}))
                    raw_blocks[cur].instructions.append(make_inst(dst, 'select', scalar_type(obj_k), [cid, obj_id, r_id]))
                    return dst, obj_k, cur
                if mname in ('wrapping_shl', 'wrapping_shr'):
                    base_op = mname.removeprefix('wrapping_')
                    dst, rk = emit_binop(base_op, obj_id, obj_k, r_id, r_k, cur, attrs_override={'shift_mode': 'masked'})
                    return dst, rk, cur
                if mname.startswith('wrapping_'):
                    base_op = mname.removeprefix('wrapping_')
                    dst, rk = emit_binop(base_op, obj_id, obj_k, r_id, r_k, cur, attrs_override={'overflow': 'wrapping'})
                    return dst, rk, cur
                base_op = mname.removeprefix('saturating_')
                dst, rk = emit_binop(base_op, obj_id, obj_k, r_id, r_k, cur, attrs_override={'overflow': 'saturating'})
                return dst, rk, cur
            raise _unsupported(f'unsupported Rust method .{mname}()')

        if kind == 'if':
            if data.get('else') is None:
                raise _unsupported('if-expression without else branch used as value')
            c_id, c_k, cur = lower_expr(data['cond'], cur, expected_kind='bool')
            if c_k != 'bool':
                raise _unsupported(f'non-bool if condition: {c_k!r}')
            yes_b, no_b, join_b = new_block(), new_block(), new_block()
            tv = fresh('ifv_')
            raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [yes_b, no_b], 'exceptional_targets': [], 'value': c_id, 'attrs': {}}
            y_id, y_k, y_end = lower_block(data['then'], yes_b, expected_kind=expected_kind, as_value=True)
            else_expr = data['else']
            if else_expr.kind == 'block':
                n_id, n_k, n_end = lower_block(else_expr.data['block'], no_b, expected_kind=expected_kind or y_k, as_value=True)
            else:
                n_id, n_k, n_end = lower_expr(else_expr, no_b, expected_kind=expected_kind or y_k)
            if y_end is not None and (y_id is None or y_k is None):
                raise _unsupported('then-branch of if-expression did not yield a value')
            if n_end is not None and (n_id is None or n_k is None):
                raise _unsupported('else-branch of if-expression did not yield a value')
            if y_end is None and n_end is None:
                raise _unsupported('both branches of if-expression diverged')
            arm_kind = y_k if y_end is not None else n_k
            assert arm_kind is not None
            if y_end is not None and n_end is not None and y_k != n_k:
                raise _unsupported(f'Rust if-expression branch type mismatch: {y_k!r} vs {n_k!r}')
            ty = scalar_type(arm_kind)
            var_types[tv] = ty
            var_kinds[tv] = arm_kind
            if y_end is not None:
                raw_blocks[y_end].instructions.append(make_inst(f'$var:{tv}', 'copy', ty, [y_id]))
                raw_blocks[y_end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            if n_end is not None:
                raw_blocks[n_end].instructions.append(make_inst(f'$var:{tv}', 'copy', ty, [n_id]))
                raw_blocks[n_end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            return f'$var:{tv}', arm_kind, join_b

        if kind == 'block':
            vid, vk, end = lower_block(data['block'], cur, expected_kind=expected_kind, as_value=True)
            if end is None or vid is None or vk is None:
                raise _unsupported('Rust block expression did not yield a scalar value')
            return vid, vk, end

        raise _unsupported(f'unsupported Rust expression: {kind!r}')

    def lower_stmt_expr(expr: Any, cur: str) -> str | None:
        kind = expr.kind
        data = expr.data
        if kind == 'return':
            val_expr = data.get('value')
            if ret_kind == 'void':
                if val_expr is not None:
                    raise _unsupported('unit Rust function returning a value')
                raw_blocks[cur].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                return None
            if val_expr is None:
                raise _unsupported(f'missing return value in Rust function {fname!r}')
            vid, vk, cur = lower_expr(val_expr, cur, expected_kind=ret_kind)
            if vk != ret_kind:
                raise _unsupported(f'return type mismatch in {fname!r}: {vk!r} vs {ret_kind!r}')
            raw_blocks[cur].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': vid, 'attrs': {}}
            return None

        if kind == 'assign':
            lhs = data['lhs']
            if lhs.kind != 'path' or '::' in lhs.data.get('name', ''):
                raise _unsupported('unsupported Rust assignment target')
            scoped, vkind = resolve_var(lhs.data['name'])
            op = data['op']
            if op == '=':
                vid, vk, cur = lower_expr(data['rhs'], cur, expected_kind=vkind)
                if vk != vkind:
                    raise _unsupported(f'assignment type mismatch: {vk!r} vs {vkind!r}')
                raw_blocks[cur].instructions.append(make_inst(f'$var:{scoped}', 'copy', scalar_type(vkind), [vid]))
                return cur
            base_op = op[:-1]
            r_exp = None if base_op in ('<<', '>>') else vkind
            rid, rk, cur = lower_expr(data['rhs'], cur, expected_kind=r_exp)
            res_id, res_k = emit_binop(base_op, f'$var:{scoped}', vkind, rid, rk, cur)
            if res_k != vkind:
                raise _unsupported(f'compound assignment type mismatch: {res_k!r} vs {vkind!r}')
            raw_blocks[cur].instructions.append(make_inst(f'$var:{scoped}', 'copy', scalar_type(vkind), [res_id]))
            return cur

        if kind == 'if':
            c_id, c_k, cur = lower_expr(data['cond'], cur, expected_kind='bool')
            if c_k != 'bool':
                raise _unsupported(f'non-bool if condition: {c_k!r}')
            yes_b, no_b, join_b = new_block(), new_block(), new_block()
            raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [yes_b, no_b], 'exceptional_targets': [], 'value': c_id, 'attrs': {}}
            _, _, ye = lower_block(data['then'], yes_b, as_value=False)
            else_expr = data.get('else')
            if else_expr is None:
                ne = no_b
            elif else_expr.kind == 'block':
                _, _, ne = lower_block(else_expr.data['block'], no_b, as_value=False)
            else:
                ne = lower_stmt_expr(else_expr, no_b)
            for end in (ye, ne):
                if end is not None:
                    raw_blocks[end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            return join_b if (ye is not None or ne is not None) else None

        if kind == 'while':
            head_b, body_b, done_b = new_block(), new_block(), new_block()
            raw_blocks[cur].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            c_id, c_k, h_end = lower_expr(data['cond'], head_b, expected_kind='bool')
            if c_k != 'bool':
                raise _unsupported(f'non-bool while condition: {c_k!r}')
            raw_blocks[h_end].terminator = {'kind': 'branch', 'targets': [body_b, done_b], 'exceptional_targets': [], 'value': c_id, 'attrs': {}}
            _, _, be = lower_block(data['body'], body_b, as_value=False)
            if be is not None:
                raw_blocks[be].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            return done_b

        if kind == 'block':
            _, _, end = lower_block(data['block'], cur, as_value=False)
            return end

        # Pure expression statement: validate by lowering it
        _, _, cur = lower_expr(expr, cur)
        return cur

    def lower_stmt(stmt: Any, cur: str) -> str | None:
        sk = stmt.kind
        data = stmt.data
        if sk == 'let':
            if data.get('else') is not None:
                raise _unsupported('let-else is unsupported')
            pat = data['pattern']
            if pat.kind != 'ident' or not pat.name:
                raise _unsupported(f'unsupported Rust let pattern: {pat.kind!r}')
            init_expr = data.get('init')
            if init_expr is None:
                raise _unsupported(f'uninitialized Rust let binding {pat.name!r}')
            ty_ref = data.get('ty')
            exp_k = None if (ty_ref is None or ty_ref.kind == 'infer') else _rust_scalar_kind(ty_ref)
            vid, vk, cur = lower_expr(init_expr, cur, expected_kind=exp_k)
            if exp_k is not None and vk != exp_k:
                raise _unsupported(f'let binding type mismatch for {pat.name!r}: {vk!r} vs {exp_k!r}')
            scoped = declare_var(pat.name, vk)
            raw_blocks[cur].instructions.append(make_inst(f'$var:{scoped}', 'copy', scalar_type(vk), [vid]))
            return cur
        if sk in ('semi', 'expr'):
            return lower_stmt_expr(data['expr'], cur)
        raise _unsupported(f'unsupported Rust statement kind: {sk!r}')

    entry = new_block()
    tail_val, tail_kind, end = lower_block(fn_def.body, entry, expected_kind=ret_kind if ret_kind != 'void' else None, as_value=(ret_kind != 'void'))
    if end is not None:
        if ret_kind == 'void':
            raw_blocks[end].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': None, 'attrs': {}}
        else:
            if tail_val is None or tail_kind is None:
                raise _unsupported(f'control reaches end of non-unit Rust function {fname!r}')
            if tail_kind != ret_kind:
                raise _unsupported(f'tail return type mismatch in {fname!r}: {tail_kind!r} vs {ret_kind!r}')
            raw_blocks[end].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': tail_val, 'attrs': {}}

    fn = _finalize_cfg_to_ssa(fname, params, ret_ty, r_contract, entry, raw_blocks, var_types)
    validate_lir_function(fn, return_dom=False)
    return fn


def _py_scalar_kind(ann: Any) -> str:
    if ann is None:
        raise _unsupported('missing Python scalar type annotation')
    if isinstance(ann, ast.Name) and ann.id in _PY_SCALAR_MAP:
        return _PY_SCALAR_MAP[ann.id]
    if isinstance(ann, ast.Constant) and ann.value is None:
        return 'void'
    raise _unsupported(f'unsupported Python type annotation: {ast.dump(ann)}')


def from_python_function_ast(
    fn_def: ast.FunctionDef,
    *,
    contract: dict[str, str] | None = None,
    known_functions: set[str] | None = None,
) -> dict[str, Any]:
    """Lift a Python ast.FunctionDef for a typed pure/scalar function into umig-lir-v1 (fail-closed)."""
    if not isinstance(fn_def, ast.FunctionDef):
        raise _unsupported(f'expected ast.FunctionDef, got {type(fn_def).__name__}')
    if fn_def.decorator_list:
        raise _unsupported('decorated Python functions are unsupported')
    if fn_def.args.vararg or fn_def.args.kwarg or fn_def.args.kwonlyargs or fn_def.args.defaults or fn_def.args.posonlyargs:
        raise _unsupported('unsupported Python parameter signature (defaults/varargs/kwonly)')
    p_contract = validate_contract(contract) if contract is not None else contract_for_language('python')
    fname = fn_def.name
    ret_kind = _py_scalar_kind(fn_def.returns)
    ret_ty = scalar_type(ret_kind)

    raw_blocks: dict[str, _RawBlock] = {}
    var_types: dict[str, dict[str, Any]] = {}
    var_kinds: dict[str, str] = {}
    params: list[tuple[str, dict[str, Any], tuple[int, int] | None, bool, str]] = []
    tmp = 0

    def new_block() -> str:
        b = f'b{len(raw_blocks)}'
        raw_blocks[b] = _RawBlock(b)
        return b

    def fresh(prefix: str = '_p') -> str:
        nonlocal tmp
        tmp += 1
        return f'{prefix}{tmp}'

    for arg in fn_def.args.args:
        pkind = _py_scalar_kind(arg.annotation)
        if pkind == 'void':
            raise _unsupported(f'None parameter annotation on {arg.arg!r}')
        pty = scalar_type(pkind)
        var_types[arg.arg] = pty
        var_kinds[arg.arg] = pkind
        params.append((arg.arg, pty, None, False, 'value'))

    _PY_BINOPS: dict[type, str] = {
        ast.Add: 'add', ast.Sub: 'sub', ast.Mult: 'mul',
        ast.FloorDiv: 'fdiv', ast.Mod: 'rem',
        ast.BitAnd: 'and', ast.BitOr: 'or', ast.BitXor: 'xor',
        ast.LShift: 'shl', ast.RShift: 'shr',
    }
    _PY_CMPS: dict[type, str] = {
        ast.Eq: 'eq', ast.NotEq: 'ne', ast.Lt: 'lt',
        ast.LtE: 'le', ast.Gt: 'gt', ast.GtE: 'ge',
    }

    def emit_py_binop(op_node: Any, l_id: str, l_k: str, r_id: str, r_k: str, cur: str) -> tuple[str, str]:
        op_name = _PY_BINOPS.get(type(op_node))
        if op_name is None:
            raise _unsupported(f'unsupported Python binary op: {type(op_node).__name__}')
        if op_name in ('shl', 'shr'):
            if not (is_int_kind(l_k) and is_int_kind(r_k)):
                raise _unsupported(f'non-integer Python shift: {l_k!r}, {r_k!r}')
        elif l_k != r_k or not is_int_kind(l_k):
            raise _unsupported(f'mixed-type or non-integer Python binop {op_name!r}: {l_k!r}, {r_k!r}')
        attrs: dict[str, Any] = {'operator': op_name}
        if op_name in ('add', 'sub', 'mul'):
            attrs['overflow'] = p_contract['signed_overflow'] if is_signed_int(l_k) else p_contract['unsigned_overflow']
        elif op_name in ('fdiv', 'rem'):
            attrs['overflow'] = p_contract['signed_overflow'] if is_signed_int(l_k) else p_contract['unsigned_overflow']
            attrs['division'] = 'floor'
            attrs['invalid_division'] = p_contract['invalid_division']
        elif op_name in ('shl', 'shr'):
            attrs['shift_mode'] = p_contract['shift_semantics']
        dst = fresh()
        raw_blocks[cur].instructions.append(make_inst(dst, 'binop', scalar_type(l_k), [l_id, r_id], attrs))
        return dst, l_k

    def lower_expr(node: ast.AST, cur: str, *, expected_kind: str | None = None) -> tuple[str, str, str]:
        if isinstance(node, ast.Constant):
            if type(node.value) is bool:
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(dst, 'const', scalar_type('bool'), (), {'value': node.value}))
                return dst, 'bool', cur
            if type(node.value) is int:
                tk = expected_kind if (expected_kind and is_int_kind(expected_kind) and fits_int(node.value, expected_kind)) else 'i64'
                if not fits_int(node.value, tk):
                    raise _unsupported(f'Python int literal {node.value} out of range for {tk}')
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(dst, 'const', scalar_type(tk), (), {'value': node.value}))
                return dst, tk, cur
            raise _unsupported(f'unsupported Python constant: {type(node.value).__name__}')

        if isinstance(node, ast.Name):
            if node.id not in var_kinds:
                raise _unsupported(f'unresolved Python variable or global {node.id!r}')
            return f'$var:{node.id}', var_kinds[node.id], cur

        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.UAdd):
                return lower_expr(node.operand, cur, expected_kind=expected_kind)
            if isinstance(node.op, ast.USub):
                if isinstance(node.operand, ast.Constant) and type(node.operand.value) is int:
                    neg = -node.operand.value
                    tk = expected_kind if (expected_kind and is_int_kind(expected_kind) and fits_int(neg, expected_kind)) else 'i64'
                    if fits_int(neg, tk):
                        dst = fresh()
                        raw_blocks[cur].instructions.append(make_inst(dst, 'const', scalar_type(tk), (), {'value': neg}))
                        return dst, tk, cur
                aid, ak, cur = lower_expr(node.operand, cur, expected_kind=expected_kind)
                if not is_int_kind(ak):
                    raise _unsupported(f'Python unary minus on {ak!r}')
                z = fresh()
                raw_blocks[cur].instructions.append(make_inst(z, 'const', scalar_type(ak), (), {'value': 0}))
                dst, rk = emit_py_binop(ast.Sub(), z, ak, aid, ak, cur)
                return dst, rk, cur
            if isinstance(node.op, ast.Invert):
                aid, ak, cur = lower_expr(node.operand, cur, expected_kind=expected_kind)
                if not is_int_kind(ak):
                    raise _unsupported(f'Python bitwise invert on {ak!r}')
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(dst, 'unary', scalar_type(ak), [aid], {'operator': '~'}))
                return dst, ak, cur
            if isinstance(node.op, ast.Not):
                aid, ak, cur = lower_expr(node.operand, cur, expected_kind='bool')
                if ak != 'bool':
                    raise _unsupported(f'Python logical not on non-bool {ak!r}')
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(dst, 'unary', scalar_type('bool'), [aid], {'operator': '!'}))
                return dst, 'bool', cur
            raise _unsupported(f'unsupported Python unary op: {type(node.op).__name__}')

        if isinstance(node, ast.BinOp):
            if isinstance(node.left, ast.Constant) and type(node.left.value) is int and not isinstance(node.right, ast.Constant):
                r_id, r_k, cur = lower_expr(node.right, cur, expected_kind=expected_kind)
                l_id, l_k, cur = lower_expr(node.left, cur, expected_kind=r_k)
            else:
                l_id, l_k, cur = lower_expr(node.left, cur, expected_kind=expected_kind)
                r_id, r_k, cur = lower_expr(node.right, cur, expected_kind=l_k if not isinstance(node.op, (ast.LShift, ast.RShift)) else None)
            dst, rk = emit_py_binop(node.op, l_id, l_k, r_id, r_k, cur)
            return dst, rk, cur

        if isinstance(node, ast.Compare):
            if len(node.ops) != 1 or len(node.comparators) != 1:
                raise _unsupported('chained Python comparisons are unsupported')
            cop = _PY_CMPS.get(type(node.ops[0]))
            if cop is None:
                raise _unsupported(f'unsupported Python comparison: {type(node.ops[0]).__name__}')
            l_id, l_k, cur = lower_expr(node.left, cur)
            r_id, r_k, cur = lower_expr(node.comparators[0], cur, expected_kind=l_k)
            if l_k != r_k:
                raise _unsupported(f'mixed-type Python comparison: {l_k!r} vs {r_k!r}')
            dst = fresh()
            raw_blocks[cur].instructions.append(make_inst(dst, 'cmp', scalar_type('bool'), [l_id, r_id], {'operator': cop, 'signed': is_signed_int(l_k)}))
            return dst, 'bool', cur

        if isinstance(node, ast.BoolOp):
            if len(node.values) < 2:
                raise _unsupported('invalid Python BoolOp')
            is_and = isinstance(node.op, ast.And)
            cur_id, cur_k, cur = lower_expr(node.values[0], cur, expected_kind='bool')
            if cur_k != 'bool':
                raise _unsupported(f'non-bool operand to Python BoolOp: {cur_k!r}')
            for nxt in node.values[1:]:
                rhs_b, short_b, join_b = new_block(), new_block(), new_block()
                tv = fresh('sc_')
                bty = scalar_type('bool')
                var_types[tv] = bty
                var_kinds[tv] = 'bool'
                if is_and:
                    raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [rhs_b, short_b], 'exceptional_targets': [], 'value': cur_id, 'attrs': {}}
                    raw_blocks[short_b].instructions.append(make_inst(f'$var:{tv}', 'const', bty, (), {'value': False}))
                else:
                    raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [short_b, rhs_b], 'exceptional_targets': [], 'value': cur_id, 'attrs': {}}
                    raw_blocks[short_b].instructions.append(make_inst(f'$var:{tv}', 'const', bty, (), {'value': True}))
                raw_blocks[short_b].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                r_id, r_k, r_end = lower_expr(nxt, rhs_b, expected_kind='bool')
                if r_k != 'bool':
                    raise _unsupported(f'non-bool operand to Python BoolOp: {r_k!r}')
                raw_blocks[r_end].instructions.append(make_inst(f'$var:{tv}', 'copy', bty, [r_id]))
                raw_blocks[r_end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                cur_id, cur_k, cur = f'$var:{tv}', 'bool', join_b
            return cur_id, 'bool', cur

        if isinstance(node, ast.IfExp):
            c_id, c_k, cur = lower_expr(node.test, cur, expected_kind='bool')
            if c_k != 'bool':
                raise _unsupported(f'non-bool ternary condition: {c_k!r}')
            yes_b, no_b, join_b = new_block(), new_block(), new_block()
            tv = fresh('ter_')
            raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [yes_b, no_b], 'exceptional_targets': [], 'value': c_id, 'attrs': {}}
            y_id, y_k, y_end = lower_expr(node.body, yes_b, expected_kind=expected_kind)
            n_id, n_k, n_end = lower_expr(node.orelse, no_b, expected_kind=expected_kind or y_k)
            if y_k != n_k:
                raise _unsupported(f'Python ternary branch type mismatch: {y_k!r} vs {n_k!r}')
            ty = scalar_type(y_k)
            var_types[tv] = ty
            var_kinds[tv] = y_k
            raw_blocks[y_end].instructions.append(make_inst(f'$var:{tv}', 'copy', ty, [y_id]))
            raw_blocks[y_end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            raw_blocks[n_end].instructions.append(make_inst(f'$var:{tv}', 'copy', ty, [n_id]))
            raw_blocks[n_end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
            return f'$var:{tv}', y_k, join_b

        raise _unsupported(f'unsupported Python expression: {type(node).__name__}')

    def lower_stmts(stmts: list[ast.stmt], cur: str | None) -> str | None:
        for st in stmts:
            if cur is None:
                break
            if isinstance(st, ast.Pass):
                continue
            if isinstance(st, ast.Assign):
                if len(st.targets) != 1 or not isinstance(st.targets[0], ast.Name):
                    raise _unsupported('unsupported Python assignment target')
                vname = st.targets[0].id
                exp_k = var_kinds.get(vname)
                vid, vk, cur = lower_expr(st.value, cur, expected_kind=exp_k)
                if exp_k is not None and vk != exp_k:
                    raise _unsupported(f'Python variable type change on {vname!r}: {exp_k!r} -> {vk!r}')
                var_types[vname] = scalar_type(vk)
                var_kinds[vname] = vk
                raw_blocks[cur].instructions.append(make_inst(f'$var:{vname}', 'copy', scalar_type(vk), [vid]))
            elif isinstance(st, ast.AnnAssign):
                if not isinstance(st.target, ast.Name) or st.value is None:
                    raise _unsupported('unsupported Python annotated assignment')
                vname = st.target.id
                vkind = _py_scalar_kind(st.annotation)
                vid, vk, cur = lower_expr(st.value, cur, expected_kind=vkind)
                if vk != vkind:
                    raise _unsupported(f'Python AnnAssign type mismatch on {vname!r}: {vk!r} vs {vkind!r}')
                var_types[vname] = scalar_type(vkind)
                var_kinds[vname] = vkind
                raw_blocks[cur].instructions.append(make_inst(f'$var:{vname}', 'copy', scalar_type(vkind), [vid]))
            elif isinstance(st, ast.AugAssign):
                if not isinstance(st.target, ast.Name) or st.target.id not in var_kinds:
                    raise _unsupported('unsupported Python augmented assignment')
                vname = st.target.id
                vkind = var_kinds[vname]
                rid, rk, cur = lower_expr(st.value, cur, expected_kind=vkind if not isinstance(st.op, (ast.LShift, ast.RShift)) else None)
                res_id, res_k = emit_py_binop(st.op, f'$var:{vname}', vkind, rid, rk, cur)
                if res_k != vkind:
                    raise _unsupported(f'Python AugAssign type mismatch on {vname!r}')
                raw_blocks[cur].instructions.append(make_inst(f'$var:{vname}', 'copy', scalar_type(vkind), [res_id]))
            elif isinstance(st, ast.If):
                c_id, c_k, cur = lower_expr(st.test, cur, expected_kind='bool')
                if c_k != 'bool':
                    raise _unsupported(f'non-bool Python if condition: {c_k!r}')
                yes_b, no_b, join_b = new_block(), new_block(), new_block()
                raw_blocks[cur].terminator = {'kind': 'branch', 'targets': [yes_b, no_b], 'exceptional_targets': [], 'value': c_id, 'attrs': {}}
                ye = lower_stmts(st.body, yes_b)
                ne = lower_stmts(st.orelse, no_b)
                for end in (ye, ne):
                    if end is not None:
                        raw_blocks[end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                cur = join_b if (ye is not None or ne is not None) else None
            elif isinstance(st, ast.While):
                if st.orelse:
                    raise _unsupported('while-else is unsupported')
                head_b, body_b, done_b = new_block(), new_block(), new_block()
                raw_blocks[cur].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                c_id, c_k, h_end = lower_expr(st.test, head_b, expected_kind='bool')
                if c_k != 'bool':
                    raise _unsupported(f'non-bool Python while condition: {c_k!r}')
                raw_blocks[h_end].terminator = {'kind': 'branch', 'targets': [body_b, done_b], 'exceptional_targets': [], 'value': c_id, 'attrs': {}}
                be = lower_stmts(st.body, body_b)
                if be is not None:
                    raw_blocks[be].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                cur = done_b
            elif isinstance(st, ast.Return):
                if ret_kind == 'void':
                    if st.value is not None:
                        raise _unsupported('None-returning Python function returned a value')
                    raw_blocks[cur].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cur = None
                else:
                    if st.value is None:
                        raise _unsupported(f'missing return value in Python function {fname!r}')
                    vid, vk, cur = lower_expr(st.value, cur, expected_kind=ret_kind)
                    if vk != ret_kind:
                        raise _unsupported(f'Python return type mismatch in {fname!r}: {vk!r} vs {ret_kind!r}')
                    raw_blocks[cur].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': vid, 'attrs': {}}
                    cur = None
            else:
                raise _unsupported(f'unsupported Python statement: {type(st).__name__}')
        return cur

    entry = new_block()
    end = lower_stmts(fn_def.body, entry)
    if end is not None:
        if ret_kind != 'void':
            raise _unsupported(f'control reaches end of Python function {fname!r}')
        raw_blocks[end].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': None, 'attrs': {}}
    fn = _finalize_cfg_to_ssa(fname, params, ret_ty, p_contract, entry, raw_blocks, var_types)
    validate_lir_function(fn, return_dom=False)
    return fn


def from_flagship_scalar_source(
    source: str,
    language: str,
    *,
    functions: Sequence[str] | None = None,
    contract: dict[str, str] | None = None,
    name: str = 'flagship_module',
) -> tuple[dict[str, Any] | None, dict[str, str]]:
    """Extract eligible pure/scalar functions from C, Rust, or Python source into umig-lir-v1.

    Fail-closed: every function containing unsupported constructs is skipped with an
    explicit reason in ``skipped_reasons`` and is never approximated.
    Returns ``(lir_module_or_None, skipped_reasons)``.
    """
    lang_norm = {'c': 'c', 'rust': 'rust', 'rs': 'rust', 'python': 'python', 'py': 'python'}.get(language.lower())
    if lang_norm is None:
        return None, {'<module>': f'unsupported language for scalar lifting: {language!r}'}

    resolved_contract = validate_contract(contract) if contract is not None else contract_for_language(lang_norm)
    requested = set(functions) if functions is not None else None
    skipped: dict[str, str] = {}
    lifted: dict[str, dict[str, Any]] = {}
    found_names: set[str] = set()

    if lang_norm == 'c':
        try:
            from pycparser import c_ast as c
            from pycparser import c_parser

            preprocessed = _preprocess_c_scalar_source(source)
            ast_mod = c_parser.CParser().parse(preprocessed)
        except Exception as exc:
            return None, {'<module>': f'C parse failed: {exc}'}

        func_defs = [ext for ext in ast_mod.ext if isinstance(ext, c.FuncDef)]
        known = {fd.decl.name for fd in func_defs}
        for fd in func_defs:
            fname = fd.decl.name
            found_names.add(fname)
            if requested is not None and fname not in requested:
                continue
            try:
                lifted[fname] = from_c_function_ast(fd, contract=resolved_contract, known_functions=known)
            except core.SemanticError as exc:
                skipped[fname] = exc.detail if hasattr(exc, 'detail') else str(exc)

    elif lang_norm == 'rust':
        try:
            from compiler_pipeline.rust_c.parser import FnDef, parse_rust

            crate = parse_rust(source, filename=f'{name}.rs')
        except Exception as exc:
            return None, {'<module>': f'Rust parse failed: {exc}'}

        fn_defs = [item for item in crate.items if isinstance(item, FnDef)]
        known = {fd.name for fd in fn_defs}
        for fd in fn_defs:
            fname = fd.name
            found_names.add(fname)
            if requested is not None and fname not in requested:
                continue
            try:
                lifted[fname] = from_rust_function_ast(fd, contract=resolved_contract, known_functions=known)
            except core.SemanticError as exc:
                skipped[fname] = exc.detail if hasattr(exc, 'detail') else str(exc)

    else:
        try:
            py_mod = ast.parse(source)
        except SyntaxError as exc:
            return None, {'<module>': f'Python parse failed: {exc}'}

        fn_defs = [node for node in py_mod.body if isinstance(node, ast.FunctionDef)]
        known = {fd.name for fd in fn_defs}
        for fd in fn_defs:
            fname = fd.name
            found_names.add(fname)
            if requested is not None and fname not in requested:
                continue
            try:
                lifted[fname] = from_python_function_ast(fd, contract=resolved_contract, known_functions=known)
            except core.SemanticError as exc:
                skipped[fname] = exc.detail if hasattr(exc, 'detail') else str(exc)

    if requested is not None:
        for req_name in sorted(requested - found_names):
            skipped[req_name] = 'function not found in source'

    if not lifted:
        return None, skipped

    mod = make_lir_module(name, lifted, resolved_contract, validate=True)
    return mod, skipped
