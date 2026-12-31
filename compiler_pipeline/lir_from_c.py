"""LIR from C scalar functions."""
from __future__ import annotations

import re
from typing import Any

import compiler_pipeline.native.semantic_core as core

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
