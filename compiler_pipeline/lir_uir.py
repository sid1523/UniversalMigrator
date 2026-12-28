"""Lower typed universal IR into LIR."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

import compiler_pipeline.native.semantic_core as core

from .lir import (
    _BINOP_ALIASES,
    _CMP_ALIASES,
    SCALAR_KINDS,
    container_type,
    contract_for_language,
    is_handle_type,
    is_reference_like_type,
    is_signed_int,
    make_inst,
    make_lir_module,
    ptr_type,
    ref_type,
    scalar_type,
    validate_contract,
)
from .lir_ssa import _finalize_cfg_to_ssa, _RawBlock


def _uir_type_to_lir(ty, contract: dict[str, str]) -> dict[str, Any]:
    k = ty.kind
    if k in SCALAR_KINDS:
        return scalar_type(k)
    if k in ('list', 'dict', 'struct'):
        params = [_uir_type_to_lir(p, contract) for p in ty.params]
        inner = container_type(k, params, ty.name)
        if contract['runtime_model'] == 'managed':
            return ref_type(inner, region='gc_heap', mutability='mut', nullable=True, ownership='gc_shared')
        return inner
    if k in ('tuple', 'opt', 'enum'):
        params = [_uir_type_to_lir(p, contract) for p in ty.params]
        return container_type(k, params, ty.name)
    return scalar_type('any')


_CONTAINER_MUT_MAP = {
    'list_push': 'push',
    'list_pop': 'pop',
    'list_set': 'set',
    'list_clear': 'clear',
    'list_extend': 'extend',
    'list_sort': 'sort',
    'list_reverse': 'reverse',
    'dict_set': 'dict_set',
    'dict_del': 'dict_del',
}


def _lir_const_value(expr) -> tuple[bool, Any]:
    from universal_migrator.uir import nodes as ir
    if isinstance(expr, ir.Lit):
        return True, expr.value
    if isinstance(expr, ir.Unary) and isinstance(expr.operand, ir.Lit):
        v = expr.operand.value
        if expr.op == '-' and type(v) in (int, float):
            return True, -v
        if expr.op == '+' and type(v) in (int, float):
            return True, +v
        if expr.op == '!' and type(v) is bool:
            return True, not v
    return False, None


def from_uir(uir_mod, *, source_contract: dict[str, str] | None = None) -> dict[str, Any]:
    """Lower a typed UIRModule into umig-lir-v1 with explicit memory & semantic contracts."""
    from universal_migrator.uir import nodes as ir

    contract = validate_contract(source_contract) if source_contract is not None else contract_for_language(uir_mod.source_lang)
    structs: dict[str, Any] = {}
    for st in uir_mod.structs:
        structs[st.name] = {
            'fields': [
                {
                    'name': f.name,
                    'type': _uir_type_to_lir(f.ty, contract),
                    **({'default': _lir_const_value(f.default)[1]} if f.default is not None and _lir_const_value(f.default)[0] else {}),
                    **({'length': f.length} if isinstance(getattr(f, 'length', None), int) and f.length > 0 else {}),
                }
                for f in st.fields
            ],
            'constants': [
                {
                    'name': c.name,
                    'type': _uir_type_to_lir(c.ty, contract),
                    'is_public': bool(c.is_public),
                    **({'value': _lir_const_value(c.value)[1]} if _lir_const_value(c.value)[0] else {}),
                }
                for c in st.constants
            ],
            'is_public': bool(st.is_public),
            'base': st.base,
            'method_names': [m.name for m in st.methods],
            'static_method_names': [m.name for m in st.static_methods],
        }

    enums: list[dict[str, Any]] = [
        {
            'name': en.name,
            'variants': [[vn, int(vv)] for vn, vv in en.variants],
            'is_public': bool(en.is_public),
        }
        for en in uir_mod.enums
    ]

    constants: list[dict[str, Any]] = []
    const_map: dict[str, Any] = {}
    for c in uir_mod.constants:
        ok, val = _lir_const_value(c.value)
        c_rec: dict[str, Any] = {
            'name': c.name,
            'type': _uir_type_to_lir(c.ty, contract),
            'is_public': bool(c.is_public),
        }
        if isinstance(c.value, ir.Var):
            c_rec['ref'] = c.value.name
        elif ok:
            c_rec['value'] = val
        constants.append(c_rec)
        const_map[c.name] = c

    known_funcs: set[str] = {fn.name for fn in uir_mod.functions}
    for st in uir_mod.structs:
        for m in st.static_methods:
            known_funcs.add(f'{st.name}.{m.name}')
        for m in st.methods:
            known_funcs.add(f'{st.name}.{m.name}')

    lir_funcs: dict[str, dict[str, Any]] = {}

    def lower_func(fn_name: str, ufn, *, seed_constants: bool = False) -> dict[str, Any]:
        raw_blocks: dict[str, _RawBlock] = {}
        var_types: dict[str, dict[str, Any]] = {}
        owner = fn_name.rpartition('.')[0]
        of_object = any(s.name == owner for s in uir_mod.structs) and not getattr(ufn, 'is_static', False)
        tmp = 0
        site_counter = 0

        def new_block() -> str:
            b = f'b{len(raw_blocks)}'
            raw_blocks[b] = _RawBlock(b)
            return b

        def fresh(prefix: str = '_t') -> str:
            nonlocal tmp
            tmp += 1
            return f'{prefix}{tmp}'

        def fresh_site(prefix: str = 'site') -> str:
            nonlocal site_counter
            site_counter += 1
            return f'{fn_name}:{prefix}_{site_counter}'

        params = []
        param_names: set[str] = set()
        for p in ufn.params:
            lt = _uir_type_to_lir(p.ty, contract)
            if p.is_ref and not is_handle_type(lt):
                lt = ptr_type(lt, region='stack', mutability='mut', nullable=False, ownership='borrowed_mut')
                own = 'borrowed_mut'
            elif is_handle_type(lt):
                own = lt['ownership']
            elif is_reference_like_type(lt):
                own = 'gc_shared' if contract['runtime_model'] == 'managed' else 'shared'
            else:
                own = 'value'
            var_types[p.name] = lt
            param_names.add(p.name)
            params.append((p.name, lt, None, bool(p.is_ref), own))

        ret_ty = _uir_type_to_lir(ufn.return_ty, contract)
        var_ref_set = {p.name for p in ufn.params if p.is_ref}

        def lower_expr(e, cur: str, exc_target: str | None) -> tuple[str, str]:
            blk = raw_blocks[cur]
            et = _uir_type_to_lir(e.ty, contract)
            if isinstance(e, ir.Lit):
                dst = fresh()
                if isinstance(e.value, bytes):
                    raw_blocks[cur].instructions.append(make_inst(dst, 'const', et, (), {'value': e.value.hex(), 'encoding': 'bytes_hex'}))
                else:
                    raw_blocks[cur].instructions.append(make_inst(dst, 'const', et, (), {'value': e.value}))
                return dst, cur
            if isinstance(e, ir.Var):
                if e.name in var_ref_set and e.ty.kind not in ('list', 'dict', 'struct', 'bytes'):   # reading one of those must not copy it
                    dst = fresh()
                    blk.instructions.append(make_inst(dst, 'load', et, [f'$var:{e.name}'], {'null_checked': False}))
                    return dst, cur
                return f'$var:{e.name}', cur
            if isinstance(e, ir.Unary):
                operand, cur = lower_expr(e.operand, cur, exc_target)
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(dst, 'unary', et, [operand], {'operator': e.op}))
                return dst, cur
            if isinstance(e, ir.Binary):
                if e.op in ('&&', '||'):
                    left, cur = lower_expr(e.left, cur, exc_target)
                    rhs_b = new_block()
                    short_b = new_block()
                    join_b = new_block()
                    tmp_var = fresh('sc_')
                    preserve_operand = et['kind'] != 'bool'
                    res_ty = et if preserve_operand else scalar_type('bool')
                    var_types[tmp_var] = res_ty
                    sc_attrs = {
                        'short_circuit': e.op, 'result_var': tmp_var,
                        'join_block': join_b, 'short_block': short_b, 'rhs_block': rhs_b,
                    }
                    if e.op == '&&':
                        raw_blocks[cur].terminator = {
                            'kind': 'branch', 'targets': [rhs_b, short_b],
                            'exceptional_targets': [exc_target] if exc_target else [],
                            'value': left, 'attrs': sc_attrs,
                        }
                        if preserve_operand:
                            raw_blocks[short_b].instructions.append(make_inst(f'$var:{tmp_var}', 'copy', res_ty, [left]))
                        else:
                            raw_blocks[short_b].instructions.append(make_inst(f'$var:{tmp_var}', 'const', res_ty, (), {'value': False}))
                    else:
                        raw_blocks[cur].terminator = {
                            'kind': 'branch', 'targets': [short_b, rhs_b],
                            'exceptional_targets': [exc_target] if exc_target else [],
                            'value': left, 'attrs': sc_attrs,
                        }
                        if preserve_operand:
                            raw_blocks[short_b].instructions.append(make_inst(f'$var:{tmp_var}', 'copy', res_ty, [left]))
                        else:
                            raw_blocks[short_b].instructions.append(make_inst(f'$var:{tmp_var}', 'const', res_ty, (), {'value': True}))
                    raw_blocks[short_b].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    right, rhs_end = lower_expr(e.right, rhs_b, exc_target)
                    raw_blocks[rhs_end].instructions.append(make_inst(f'$var:{tmp_var}', 'copy', res_ty, [right]))
                    raw_blocks[rhs_end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    return f'$var:{tmp_var}', join_b
                left, cur = lower_expr(e.left, cur, exc_target)
                right, cur = lower_expr(e.right, cur, exc_target)
                dst = fresh()
                if e.op in _CMP_ALIASES:
                    signed = is_signed_int(_uir_type_to_lir(e.left.ty, contract)['kind'])
                    raw_blocks[cur].instructions.append(make_inst(dst, 'cmp', scalar_type('bool'), [left, right], {'operator': _CMP_ALIASES[e.op], 'signed': signed}))
                else:
                    op_name = _BINOP_ALIASES.get(e.op, e.op)
                    ov = contract['signed_overflow'] if is_signed_int(et['kind']) else contract['unsigned_overflow']
                    attrs: dict[str, Any] = {'operator': op_name, 'overflow': ov}
                    if op_name in ('div', 'fdiv', 'rem'):
                        attrs['division'] = 'floor' if op_name == 'fdiv' else contract['division_mode']
                        attrs['invalid_division'] = contract['invalid_division']
                    if op_name in ('shl', 'shr', 'ushr'):
                        attrs['shift_mode'] = contract['shift_semantics']
                    raw_blocks[cur].instructions.append(make_inst(dst, 'binop', et, [left, right], attrs))
                return dst, cur
            if isinstance(e, ir.Ternary):
                cond, cur = lower_expr(e.cond, cur, exc_target)
                yes_b, no_b, join_b = new_block(), new_block(), new_block()
                tmp_var = fresh('ter_')
                var_types[tmp_var] = et
                raw_blocks[cur].terminator = {
                    'kind': 'branch', 'targets': [yes_b, no_b],
                    'exceptional_targets': [exc_target] if exc_target else [],
                    'value': cond,
                    'attrs': {'ternary': True, 'result_var': tmp_var, 'join_block': join_b},
                }
                yv, ye = lower_expr(e.then_expr, yes_b, exc_target)
                raw_blocks[ye].instructions.append(make_inst(f'$var:{tmp_var}', 'copy', et, [yv]))
                raw_blocks[ye].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                nv, ne = lower_expr(e.else_expr, no_b, exc_target)
                raw_blocks[ne].instructions.append(make_inst(f'$var:{tmp_var}', 'copy', et, [nv]))
                raw_blocks[ne].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                return f'$var:{tmp_var}', join_b
            if isinstance(e, ir.Cast):
                val, cur = lower_expr(e.expr, cur, exc_target)
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'cast', et, [val],
                    {'from_type': _uir_type_to_lir(e.expr.ty, contract)['kind'], 'checked': contract['signed_overflow'] == 'checked'},
                ))
                return dst, cur
            if isinstance(e, (ir.Call, ir.StaticCall)):
                is_static = isinstance(e, ir.StaticCall)
                callee = e.callee if not is_static else f'{e.owner}.{e.method}'
                arg_ids = []
                for a in e.args:
                    aid, cur = lower_expr(a, cur, exc_target)
                    arg_ids.append(aid)
                dst = fresh()
                call_attrs: dict[str, Any] = {
                    'callee': callee, 'signature': '', 'external': callee not in known_funcs,
                    'call_kind': 'static' if is_static else 'func',
                }
                if is_static:
                    call_attrs['owner'] = e.owner
                    call_attrs['method'] = e.method
                raw_blocks[cur].instructions.append(make_inst(dst, 'call', et, arg_ids, call_attrs))
                return dst, cur
            if isinstance(e, ir.MethodCall):
                recv, cur = lower_expr(e.receiver, cur, exc_target)
                arg_ids = []
                for a in e.args:
                    aid, cur = lower_expr(a, cur, exc_target)
                    arg_ids.append(aid)
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'call', et, [recv, *arg_ids],
                    {'callee': f'.{e.method}', 'signature': '', 'external': True, 'call_kind': 'method', 'method': e.method},
                ))
                return dst, cur
            if isinstance(e, ir.FieldAccess):
                recv, cur = lower_expr(e.receiver, cur, exc_target)
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'load', et, [recv],
                    {'field': e.field_name, 'null_checked': contract['null_deref'] in ('exception', 'panic')},
                ))
                return dst, cur
            if isinstance(e, ir.Index):
                recv, cur = lower_expr(e.receiver, cur, exc_target)
                idx_id, cur = lower_expr(e.index, cur, exc_target)
                dst = fresh()
                bc = contract['bounds_check'] != 'unchecked_ub'
                nw = contract['bounds_check'] == 'negative_wrap_then_exception'
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'load', et, [recv, idx_id],
                    {'null_checked': contract['null_deref'] in ('exception', 'panic'), 'bounds_checked': bc, 'negative_wrap': nw},
                ))
                return dst, cur
            if isinstance(e, ir.Slice):
                recv, cur = lower_expr(e.receiver, cur, exc_target)
                arg_ids = [recv]
                for part in (e.start, e.stop, e.step):
                    if part is not None:
                        pid, cur = lower_expr(part, cur, exc_target)
                        arg_ids.append(pid)
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'clone', et, arg_ids,
                    {
                        'deep': True,
                        'site': fresh_site('slice'),
                        'slice': True,
                        'has_start': e.start is not None,
                        'has_stop': e.stop is not None,
                        'has_step': e.step is not None,
                    },
                ))
                return dst, cur
            if isinstance(e, ir.ListLit):
                item_ids = []
                for item in e.items:
                    iid, cur = lower_expr(item, cur, exc_target)
                    item_ids.append(iid)
                dst = fresh()
                region = 'gc_heap' if contract['runtime_model'] == 'managed' else 'heap'
                own = 'gc_shared' if region == 'gc_heap' else 'unique'
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'alloc', et, item_ids,
                    {
                        'alloc_kind': 'list',
                        'site': fresh_site('list'),
                        'region': region,
                        'family': 'gc' if region == 'gc_heap' else 'vec',
                        'elem_type': _uir_type_to_lir(e.elem_ty, contract),
                        'count': len(item_ids),
                        'ownership': own,
                        'fallible': False,
                    },
                ))
                return dst, cur
            if isinstance(e, ir.DictLit):
                pair_ids = []
                for k, v in e.pairs:
                    kid, cur = lower_expr(k, cur, exc_target)
                    vid, cur = lower_expr(v, cur, exc_target)
                    pair_ids.extend((kid, vid))
                dst = fresh()
                region = 'gc_heap' if contract['runtime_model'] == 'managed' else 'heap'
                own = 'gc_shared' if region == 'gc_heap' else 'unique'
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'alloc', et, pair_ids,
                    {
                        'alloc_kind': 'dict',
                        'site': fresh_site('dict'),
                        'region': region,
                        'family': 'gc' if region == 'gc_heap' else 'map',
                        'key_type': _uir_type_to_lir(e.key_ty, contract),
                        'elem_type': _uir_type_to_lir(e.val_ty, contract),
                        'count': len(e.pairs),
                        'ownership': own,
                        'fallible': False,
                    },
                ))
                return dst, cur
            if isinstance(e, ir.TupleLit):
                item_ids = []
                for item in e.items:
                    iid, cur = lower_expr(item, cur, exc_target)
                    item_ids.append(iid)
                dst = fresh()
                raw_blocks[cur].instructions.append(make_inst(dst, 'intrinsic', et, item_ids, {'name': 'tuple_make'}))
                return dst, cur
            if isinstance(e, ir.NewStruct):
                arg_ids = []
                for a in e.args:
                    aid, cur = lower_expr(a, cur, exc_target)
                    arg_ids.append(aid)
                for _, v in sorted(e.named_args.items()):
                    vid, cur = lower_expr(v, cur, exc_target)
                    arg_ids.append(vid)
                dst = fresh()
                region = 'gc_heap' if contract['runtime_model'] == 'managed' else 'heap'
                own = 'gc_shared' if region == 'gc_heap' else 'unique'
                raw_blocks[cur].instructions.append(make_inst(
                    dst, 'alloc', et, arg_ids,
                    {
                        'alloc_kind': 'struct',
                        'struct_name': e.struct_name,
                        'site': fresh_site(f'struct_{e.struct_name}'),
                        'region': region,
                        'family': 'gc' if region == 'gc_heap' else 'struct',
                        'elem_type': container_type('struct', (), e.struct_name),
                        'count': 1,
                        'ownership': own,
                        'fallible': False,
                        **({'named_arg_keys': sorted(e.named_args.keys())} if e.named_args else {}),
                    },
                ))
                return dst, cur
            if isinstance(e, ir.Intrinsic):
                arg_ids = []
                for a in e.args:
                    aid, cur = lower_expr(a, cur, exc_target)
                    arg_ids.append(aid)
                dst = fresh()
                if e.name in _CONTAINER_MUT_MAP and arg_ids:
                    raw_blocks[cur].instructions.append(make_inst(
                        dst, 'mutate_container', et, arg_ids,
                        {
                            'mutation': _CONTAINER_MUT_MAP[e.name],
                            'bounds_checked': contract['bounds_check'] != 'unchecked_ub',
                            'negative_wrap': contract['bounds_check'] == 'negative_wrap_then_exception',
                        },
                    ))
                elif e.name == 'list_copy' and arg_ids:
                    raw_blocks[cur].instructions.append(make_inst(
                        dst, 'clone', et, arg_ids[:1], {'deep': True, 'site': fresh_site('list_copy')},
                    ))
                else:
                    raw_blocks[cur].instructions.append(make_inst(dst, 'intrinsic', et, arg_ids, {'name': e.name}))
                return dst, cur
            raise core.SemanticError('LIR_INVALID', f'unsupported UIR expression: {type(e).__name__}')

        def lower_stmts(stmts, cur: str | None, loop_ctx, exc_target: str | None) -> str | None:
            for st in stmts:
                if cur is None:
                    break
                if isinstance(st, ir.Decl):
                    dt = _uir_type_to_lir(st.ty, contract)
                    var_types[st.name] = dt
                    decl_attrs = {'decl': True, 'is_const': bool(st.is_const), 'had_init': st.init is not None}
                    if st.init is not None:
                        val_id, cur = lower_expr(st.init, cur, exc_target)
                        raw_blocks[cur].instructions.append(make_inst(f'$var:{st.name}', 'copy', dt, [val_id], decl_attrs))
                    else:
                        decl_attrs['value'] = None if is_handle_type(dt) else 0
                        raw_blocks[cur].instructions.append(make_inst(f'$var:{st.name}', 'const', dt, (), decl_attrs))
                elif isinstance(st, (ir.Assign, ir.AugAssign)):
                    if isinstance(st.target, ir.Var):
                        vt = var_types.get(st.target.name, _uir_type_to_lir(st.target.ty, contract))
                        if isinstance(st, ir.Assign):
                            rhs_id, cur = lower_expr(st.value, cur, exc_target)
                        else:
                            cur_val, cur = lower_expr(st.target, cur, exc_target)
                            delta, cur = lower_expr(st.value, cur, exc_target)
                            rhs_id = fresh()
                            op_name = _BINOP_ALIASES.get(st.op, st.op)
                            ov = contract['signed_overflow'] if is_signed_int(vt['kind']) else contract['unsigned_overflow']
                            raw_blocks[cur].instructions.append(make_inst(rhs_id, 'binop', vt, [cur_val, delta], {'operator': op_name, 'overflow': ov}))
                        if st.target.name in var_ref_set:
                            raw_blocks[cur].instructions.append(make_inst(None, 'store', scalar_type('void'), [f'$var:{st.target.name}', rhs_id], {'null_checked': False}))
                        else:
                            raw_blocks[cur].instructions.append(make_inst(f'$var:{st.target.name}', 'copy', vt, [rhs_id]))
                    elif isinstance(st.target, ir.Index):
                        recv, cur = lower_expr(st.target.receiver, cur, exc_target)
                        idx_id, cur = lower_expr(st.target.index, cur, exc_target)
                        if isinstance(st, ir.Assign):
                            val_id, cur = lower_expr(st.value, cur, exc_target)
                        else:
                            old_id = fresh()
                            et = _uir_type_to_lir(st.target.ty, contract)
                            raw_blocks[cur].instructions.append(make_inst(old_id, 'load', et, [recv, idx_id], {'bounds_checked': contract['bounds_check'] != 'unchecked_ub'}))
                            delta, cur = lower_expr(st.value, cur, exc_target)
                            val_id = fresh()
                            raw_blocks[cur].instructions.append(make_inst(val_id, 'binop', et, [old_id, delta], {'operator': _BINOP_ALIASES.get(st.op, st.op)}))
                        raw_blocks[cur].instructions.append(make_inst(
                            None, 'store', scalar_type('void'), [recv, idx_id, val_id],
                            {
                                'bounds_checked': contract['bounds_check'] != 'unchecked_ub',
                                'negative_wrap': contract['bounds_check'] == 'negative_wrap_then_exception',
                            },
                        ))
                    elif isinstance(st.target, ir.FieldAccess):
                        recv, cur = lower_expr(st.target.receiver, cur, exc_target)
                        if isinstance(st, ir.Assign):
                            val_id, cur = lower_expr(st.value, cur, exc_target)
                        else:
                            old_id = fresh()
                            et = _uir_type_to_lir(st.target.ty, contract)
                            raw_blocks[cur].instructions.append(make_inst(old_id, 'load', et, [recv], {'field': st.target.field_name}))
                            delta, cur = lower_expr(st.value, cur, exc_target)
                            val_id = fresh()
                            raw_blocks[cur].instructions.append(make_inst(val_id, 'binop', et, [old_id, delta], {'operator': _BINOP_ALIASES.get(st.op, st.op)}))
                        raw_blocks[cur].instructions.append(make_inst(
                            None, 'store', scalar_type('void'), [recv, val_id],
                            {'field': st.target.field_name, 'null_checked': contract['null_deref'] in ('exception', 'panic')},
                        ))
                elif isinstance(st, ir.If):
                    cond, cur = lower_expr(st.cond, cur, exc_target)
                    yes_b, no_b, join_b = new_block(), new_block(), new_block()
                    raw_blocks[cur].terminator = {
                        'kind': 'branch', 'targets': [yes_b, no_b],
                        'exceptional_targets': [exc_target] if exc_target else [],
                        'value': cond, 'attrs': {},
                    }
                    ye = lower_stmts(st.then_body, yes_b, loop_ctx, exc_target)
                    ne = lower_stmts(st.else_body, no_b, loop_ctx, exc_target)
                    for end in (ye, ne):
                        if end is not None:
                            raw_blocks[end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cur = join_b if (ye is not None or ne is not None) else None
                elif isinstance(st, ir.While):
                    head_b, body_b, done_b = new_block(), new_block(), new_block()
                    raw_blocks[cur].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cond, head_end = lower_expr(st.cond, head_b, exc_target)
                    raw_blocks[head_end].terminator = {
                        'kind': 'branch', 'targets': [body_b, done_b],
                        'exceptional_targets': [exc_target] if exc_target else [],
                        'value': cond, 'attrs': {},
                    }
                    body_end = lower_stmts(st.body, body_b, (done_b, head_b), exc_target)
                    if body_end is not None:
                        raw_blocks[body_end].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cur = done_b
                elif isinstance(st, ir.DoWhile):
                    body_b, cond_b, done_b = new_block(), new_block(), new_block()
                    raw_blocks[cur].terminator = {
                        'kind': 'jump', 'targets': [body_b], 'exceptional_targets': [], 'value': None,
                        'attrs': {'do_while_entry': True, 'body_block': body_b, 'cond_block': cond_b, 'done_block': done_b},
                    }
                    body_end = lower_stmts(st.body, body_b, (done_b, cond_b), exc_target)
                    if body_end is not None:
                        raw_blocks[body_end].terminator = {'kind': 'jump', 'targets': [cond_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cond, cond_end = lower_expr(st.cond, cond_b, exc_target)
                    raw_blocks[cond_end].terminator = {
                        'kind': 'branch', 'targets': [body_b, done_b],
                        'exceptional_targets': [exc_target] if exc_target else [],
                        'value': cond, 'attrs': {'loop_kind': 'do_while', 'body_block': body_b},
                    }
                    cur = done_b
                elif isinstance(st, ir.ForRange):
                    vt = _uir_type_to_lir(st.var_ty, contract)
                    var_types[st.var] = vt
                    start_id, cur = lower_expr(st.start, cur, exc_target)
                    stop_id, cur = lower_expr(st.stop, cur, exc_target)
                    if st.step is not None:
                        step_id, cur = lower_expr(st.step, cur, exc_target)
                    else:
                        step_id = fresh()
                        raw_blocks[cur].instructions.append(make_inst(step_id, 'const', vt, (), {'value': 1}))
                    raw_blocks[cur].instructions.append(make_inst(f'$var:{st.var}', 'copy', vt, [start_id]))
                    head_b, body_b, step_b, done_b = new_block(), new_block(), new_block(), new_block()
                    raw_blocks[cur].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cmp_id = fresh()
                    neg_step = (
                        isinstance(st.step, ir.Lit) and type(st.step.value) is int and st.step.value < 0
                    ) or (
                        isinstance(st.step, ir.Unary) and st.step.op == '-'
                        and isinstance(st.step.operand, ir.Lit) and type(st.step.operand.value) is int
                        and st.step.operand.value > 0
                    )
                    if neg_step:
                        cmp_op = 'ge' if st.inclusive else 'gt'
                    else:
                        cmp_op = 'le' if st.inclusive else 'lt'
                    cmp_attrs: dict[str, Any] = {'operator': cmp_op, 'signed': is_signed_int(vt['kind'])}
                    if st.step is not None and not isinstance(st.step, (ir.Lit, ir.Unary)):
                        cmp_attrs['step_mode'] = 'dynamic'
                    raw_blocks[head_b].instructions.append(make_inst(cmp_id, 'cmp', scalar_type('bool'), [f'$var:{st.var}', stop_id], cmp_attrs))
                    raw_blocks[head_b].terminator = {
                        'kind': 'branch', 'targets': [body_b, done_b], 'exceptional_targets': [],
                        'value': cmp_id,
                        'attrs': {'loop_kind': 'for_range', 'var': st.var, 'step_block': step_b, 'inclusive': bool(st.inclusive)},
                    }
                    body_end = lower_stmts(st.body, body_b, (done_b, step_b), exc_target)
                    if body_end is not None:
                        raw_blocks[body_end].terminator = {'kind': 'jump', 'targets': [step_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    nxt_id = fresh()
                    raw_blocks[step_b].instructions.append(make_inst(nxt_id, 'binop', vt, [f'$var:{st.var}', step_id], {'operator': 'add', 'overflow': contract['signed_overflow']}))
                    raw_blocks[step_b].instructions.append(make_inst(f'$var:{st.var}', 'copy', vt, [nxt_id]))
                    raw_blocks[step_b].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {'latch_of': head_b}}
                    cur = done_b
                elif isinstance(st, ir.ForEach):
                    iter_id, cur = lower_expr(st.iterable, cur, exc_target)
                    vt = _uir_type_to_lir(st.var_ty, contract)
                    var_types[st.var] = vt
                    idx_name = st.index_var or fresh('idx_')
                    var_types[idx_name] = scalar_type('i64')
                    z_id = fresh()
                    len_id = fresh()
                    raw_blocks[cur].instructions.append(make_inst(z_id, 'const', scalar_type('i64'), (), {'value': 0}))
                    raw_blocks[cur].instructions.append(make_inst(f'$var:{idx_name}', 'copy', scalar_type('i64'), [z_id]))
                    raw_blocks[cur].instructions.append(make_inst(len_id, 'intrinsic', scalar_type('i64'), [iter_id], {'name': 'list_len'}))
                    head_b, body_b, step_b, done_b = new_block(), new_block(), new_block(), new_block()
                    raw_blocks[cur].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cmp_id = fresh()
                    raw_blocks[head_b].instructions.append(make_inst(cmp_id, 'cmp', scalar_type('bool'), [f'$var:{idx_name}', len_id], {'operator': 'lt', 'signed': True}))
                    raw_blocks[head_b].terminator = {
                        'kind': 'branch', 'targets': [body_b, done_b], 'exceptional_targets': [],
                        'value': cmp_id,
                        'attrs': {'loop_kind': 'for_each', 'var': st.var, 'index_var': st.index_var, 'step_block': step_b},
                    }
                    elem_id = fresh()
                    raw_blocks[body_b].instructions.append(make_inst(elem_id, 'load', vt, [iter_id, f'$var:{idx_name}'], {'bounds_checked': True}))
                    raw_blocks[body_b].instructions.append(make_inst(f'$var:{st.var}', 'copy', vt, [elem_id]))
                    body_end = lower_stmts(st.body, body_b, (done_b, step_b), exc_target)
                    if body_end is not None:
                        raw_blocks[body_end].terminator = {'kind': 'jump', 'targets': [step_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    one_id = fresh()
                    nxt_id = fresh()
                    raw_blocks[step_b].instructions.append(make_inst(one_id, 'const', scalar_type('i64'), (), {'value': 1}))
                    raw_blocks[step_b].instructions.append(make_inst(nxt_id, 'binop', scalar_type('i64'), [f'$var:{idx_name}', one_id], {'operator': 'add', 'overflow': contract['signed_overflow']}))
                    raw_blocks[step_b].instructions.append(make_inst(f'$var:{idx_name}', 'copy', scalar_type('i64'), [nxt_id]))
                    raw_blocks[step_b].terminator = {'kind': 'jump', 'targets': [head_b], 'exceptional_targets': [], 'value': None, 'attrs': {'latch_of': head_b}}
                    cur = done_b
                elif isinstance(st, ir.TryCatch):
                    try_b, catch_b, join_b = new_block(), new_block(), new_block()
                    if st.catch_var:
                        var_types[st.catch_var] = scalar_type('str')
                    if st.kind_var:
                        var_types[st.kind_var] = scalar_type('str')
                    raw_blocks[cur].terminator = {
                        'kind': 'jump', 'targets': [try_b], 'exceptional_targets': [catch_b], 'value': None,
                        'attrs': {
                            'try_catch': True, 'catch_type': st.catch_type, 'catch_var': st.catch_var,
                            'join_block': join_b, 'has_finally': bool(st.finally_body),
                        },
                    }
                    try_end = lower_stmts(st.try_body, try_b, loop_ctx, catch_b)
                    if st.catch_var:
                        raw_blocks[catch_b].instructions.append(make_inst(f'$var:{st.catch_var}', 'const', scalar_type('str'), (), {'value': st.catch_type or 'Exception'}))
                    if st.kind_var:
                        raw_blocks[catch_b].instructions.append(make_inst(f'$var:{st.kind_var}', 'const', scalar_type('str'), (), {'value': st.catch_type}))
                    catch_end = lower_stmts(st.catch_body, catch_b, loop_ctx, exc_target)
                    for end in (try_end, catch_end):
                        if end is not None:
                            end = lower_stmts(st.finally_body, end, loop_ctx, exc_target)
                            if end is not None:
                                raw_blocks[end].terminator = {'kind': 'jump', 'targets': [join_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cur = join_b if (try_end is not None or catch_end is not None) else None
                elif isinstance(st, ir.Throw):
                    msg_id, cur = lower_expr(st.message, cur, exc_target)
                    raw_blocks[cur].terminator = {
                        'kind': 'throw', 'targets': [],
                        'exceptional_targets': [exc_target] if exc_target else [],
                        'value': msg_id, 'attrs': {'exc_type': st.exc_type},
                    }
                    cur = None
                elif isinstance(st, ir.Switch):
                    val_id, cur = lower_expr(st.expr, cur, exc_target)
                    done_b = new_block()
                    default_case = None
                    case_cur = cur
                    for case in st.cases:
                        if not case.values:
                            default_case = case
                            continue
                        body_b = new_block()
                        next_b = new_block()
                        cond_id = None
                        for cv in case.values:
                            cv_id, case_cur = lower_expr(cv, case_cur, exc_target)
                            eq_id = fresh()
                            raw_blocks[case_cur].instructions.append(make_inst(eq_id, 'cmp', scalar_type('bool'), [val_id, cv_id], {'operator': 'eq'}))
                            if cond_id is None:
                                cond_id = eq_id
                            else:
                                or_id = fresh()
                                raw_blocks[case_cur].instructions.append(make_inst(or_id, 'binop', scalar_type('bool'), [cond_id, eq_id], {'operator': 'lor'}))
                                cond_id = or_id
                        raw_blocks[case_cur].terminator = {'kind': 'branch', 'targets': [body_b, next_b], 'exceptional_targets': [], 'value': cond_id, 'attrs': {}}
                        end_b = lower_stmts(case.body, body_b, (done_b, loop_ctx[1] if loop_ctx else None), exc_target)
                        if end_b is not None:
                            raw_blocks[end_b].terminator = {'kind': 'jump', 'targets': [done_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                        case_cur = next_b
                    if default_case is not None:
                        end_b = lower_stmts(default_case.body, case_cur, (done_b, loop_ctx[1] if loop_ctx else None), exc_target)
                        if end_b is not None:
                            raw_blocks[end_b].terminator = {'kind': 'jump', 'targets': [done_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    else:
                        raw_blocks[case_cur].terminator = {'kind': 'jump', 'targets': [done_b], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cur = done_b
                elif isinstance(st, ir.Return):
                    if st.value is not None:
                        val_id, cur = lower_expr(st.value, cur, exc_target)
                        raw_blocks[cur].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': val_id, 'attrs': {}}
                    else:
                        raw_blocks[cur].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cur = None
                elif isinstance(st, ir.Break):
                    if loop_ctx is not None and loop_ctx[0] is not None:
                        raw_blocks[cur].terminator = {'kind': 'jump', 'targets': [loop_ctx[0]], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                        cur = None
                    else:
                        raw_blocks[cur].instructions.append(make_inst(None, 'intrinsic', scalar_type('void'), (), {'name': 'switch_break'}))
                elif isinstance(st, ir.Continue) and loop_ctx is not None and loop_ctx[1] is not None:
                    raw_blocks[cur].terminator = {'kind': 'jump', 'targets': [loop_ctx[1]], 'exceptional_targets': [], 'value': None, 'attrs': {}}
                    cur = None
                elif isinstance(st, ir.ExprStmt):
                    _, cur = lower_expr(st.expr, cur, exc_target)
                elif isinstance(st, ir.Print):
                    arg_ids = []
                    for a in st.args:
                        aid, cur = lower_expr(a, cur, exc_target)
                        arg_ids.append(aid)
                    raw_blocks[cur].instructions.append(make_inst(
                        None, 'print', scalar_type('void'), arg_ids,
                        {'newline': st.newline, 'stderr': st.stderr, 'sep': st.sep},
                    ))
                else:
                    raise core.SemanticError('LIR_INVALID', f'unsupported UIR statement: {type(st).__name__}')
            return cur

        entry = new_block()
        init_cur = entry
        if seed_constants and uir_mod.constants:
            for c in uir_mod.constants:
                if c.name not in param_names:
                    ct = _uir_type_to_lir(c.ty, contract)
                    var_types[c.name] = ct
                    val_id, init_cur = lower_expr(c.value, init_cur, None)
                    raw_blocks[init_cur].instructions.append(make_inst(f'$var:{c.name}', 'copy', ct, [val_id]))
        end = lower_stmts(ufn.body, init_cur, None, None)
        if end is not None:
            raw_blocks[end].terminator = {'kind': 'return', 'targets': [], 'exceptional_targets': [], 'value': None, 'attrs': {}}
        # Seed any referenced module-level constants (or external/class symbols) not shadowed by params/locals.
        defined_vars = set(param_names)
        referenced_vars: set[str] = set()
        for blk in raw_blocks.values():
            for inst in blk.instructions:
                iid = inst['id']
                if iid and iid.startswith('$var:'):
                    defined_vars.add(iid[5:])
                for a in inst['args']:
                    if a.startswith('$var:'):
                        referenced_vars.add(a[5:])
            tv = blk.terminator.get('value')
            if isinstance(tv, str) and tv.startswith('$var:'):
                referenced_vars.add(tv[5:])
        missing_vars = sorted(referenced_vars - defined_vars)
        if missing_vars:
            saved_insts = raw_blocks[entry].instructions
            raw_blocks[entry].instructions = []
            for vn in missing_vars:
                if not seed_constants and vn in const_map:
                    c = const_map[vn]
                    ct = _uir_type_to_lir(c.ty, contract)
                    var_types[vn] = ct
                    cid, _ = lower_expr(c.value, entry, None)
                    raw_blocks[entry].instructions.append(make_inst(f'$var:{vn}', 'copy', ct, [cid], {'seeded_const': True}))
                else:
                    st_ty = var_types.get(vn, scalar_type('any'))
                    var_types[vn] = st_ty
                    raw_blocks[entry].instructions.append(make_inst(
                        f'$var:{vn}', 'const', st_ty, (),
                        {'symbol': vn, 'struct': owner} if of_object and vn in ('self', 'this') else {'symbol': vn}))
            raw_blocks[entry].instructions.extend(saved_insts)
        fn_doc = _finalize_cfg_to_ssa(fn_name, params, ret_ty, contract, entry, raw_blocks, var_types)
        fn_doc['is_public'] = bool(getattr(ufn, 'is_public', True))
        fn_doc['is_static'] = bool(getattr(ufn, 'is_static', False))
        fn_doc['is_ctor'] = bool(getattr(ufn, 'is_ctor', False))
        for p_spec, p_uir in zip(fn_doc['parameters'], ufn.params):
            if p_uir.default is not None:
                ok, dval = _lir_const_value(p_uir.default)
                if ok:
                    p_spec['default'] = dval
        return fn_doc

    for ufn in uir_mod.functions:
        lir_funcs[ufn.name] = lower_func(ufn.name, ufn)
    for st in uir_mod.structs:
        for m in st.static_methods:
            name = f'{st.name}.{m.name}'
            lir_funcs[name] = lower_func(name, m)
        for m in st.methods:
            name = f'{st.name}.{m.name}'
            lir_funcs[name] = lower_func(name, m)
    if uir_mod.main_body and '__main__' not in lir_funcs:
        from universal_migrator.uir.nodes import T_VOID, UIRFunc
        main_fn = UIRFunc('__main__', [], T_VOID, list(uir_mod.main_body))
        lir_funcs['__main__'] = lower_func('__main__', main_fn, seed_constants=True)

    if not lir_funcs and not (constants or enums or structs):
        raise core.SemanticError('LIR_INVALID', 'UIRModule contains no functions or declarations to lower')
    module_flags = {
        'uses_cli': bool(uir_mod.uses_cli),
        'uses_files': bool(uir_mod.uses_files),
        'uses_math': bool(uir_mod.uses_math),
        'uses_regex': bool(uir_mod.uses_regex),
        'uses_json': bool(uir_mod.uses_json),
        'source_files': list(uir_mod.source_files),
        'resolutions': deepcopy(uir_mod.resolutions),
        'dispositions': deepcopy(getattr(uir_mod, 'dispositions', [])),
    }
    return make_lir_module(
        uir_mod.name, lir_funcs, contract,
        structs=structs, constants=constants, enums=enums, module_flags=module_flags,
    )
