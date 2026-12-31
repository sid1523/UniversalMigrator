"""LIR from Rust scalar functions."""
from __future__ import annotations

from typing import Any

from compiler_pipeline.lir_from_c import _RUST_SCALAR_MAP, _unsupported

from .lir import (
    _BINOP_ALIASES,
    _CMP_ALIASES,
    contract_for_language,
    fits_int,
    is_int_kind,
    is_signed_int,
    make_inst,
    scalar_type,
    validate_contract,
    validate_lir_function,
    wrap_int,
)
from .lir_ssa import _finalize_cfg_to_ssa, _RawBlock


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
