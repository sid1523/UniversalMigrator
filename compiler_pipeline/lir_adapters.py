"""Lift scalar MIR, ownership reports and managed ASTs to LIR."""
from __future__ import annotations

import ast
from copy import deepcopy
from typing import TYPE_CHECKING, Any

import compiler_pipeline.native.semantic_core as core
from compiler_pipeline.lir_from_c import (
    _preprocess_c_scalar_source,
    from_c_function_ast,
)
from compiler_pipeline.lir_from_python import from_python_function_ast
from compiler_pipeline.lir_from_rust import from_rust_function_ast

from .lir import (
    _BINOP_ALIASES,
    _CMP_ALIASES,
    LIR_VERSION,
    contract_for_language,
    contract_from_scalar_profile,
    is_signed_int,
    make_inst,
    make_lir_module,
    ptr_type,
    scalar_type,
    validate_contract,
)
from .lir_ssa import _finalize_cfg_to_ssa, _RawBlock

if TYPE_CHECKING:
    from collections.abc import Sequence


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
