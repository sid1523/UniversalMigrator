"""LIR from Python scalar functions."""
from __future__ import annotations

import ast
from typing import Any

from compiler_pipeline.lir_from_c import _PY_SCALAR_MAP, _unsupported

from .lir import (
    contract_for_language,
    fits_int,
    is_int_kind,
    is_signed_int,
    make_inst,
    scalar_type,
    validate_contract,
    validate_lir_function,
)
from .lir_ssa import _finalize_cfg_to_ssa, _RawBlock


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
