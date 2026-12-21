"""Fast UIR optimization pass: constant folding, algebraic identities, and dead code elimination.

Designed to be semantics-preserving across all 6 target languages (python, c, cpp,
java, rust, csharp) and immune to compile-time blowup (bounded string repeat).
"""
from __future__ import annotations

import math
import operator

from universal_migrator.uir.nodes import (
    Assign,
    AugAssign,
    Binary,
    Break,
    Call,
    Cast,
    Continue,
    Decl,
    DictLit,
    DoWhile,
    ExprStmt,
    FieldAccess,
    ForEach,
    ForRange,
    If,
    Index,
    Intrinsic,
    ListLit,
    Lit,
    MethodCall,
    NewStruct,
    Print,
    Return,
    Slice,
    StaticCall,
    Switch,
    T_BOOL,
    T_F64,
    T_I64,
    T_STR,
    Ternary,
    Throw,
    TryCatch,
    TupleLit,
    UIRExpr,
    UIRModule,
    UIRStmt,
    Unary,
    Var,
    While,
)

_MAX_FOLD_STR = 65536
_I64_MIN = -(1 << 63)
_I64_MAX = (1 << 63) - 1
_PURE_BINARY_OPS = frozenset(("==", "!=", "<", "<=", ">", ">=", "&&", "||", "&", "|", "^"))
_INT_FITS_BOUNDS = {
    "i64": (_I64_MIN, _I64_MAX),
    "i32": (-(1 << 31), (1 << 31) - 1),
    "u8": (0, 0xFF),
    "u16": (0, 0xFFFF),
    "u32": (0, 0xFFFFFFFF),
    "u64": (0, 0xFFFFFFFFFFFFFFFF),
}
_CMP_OPS = {
    "==": operator.eq,
    "!=": operator.ne,
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
}


def _is_pure_expr(e: UIRExpr) -> bool:
    if isinstance(e, (Lit, Var)):
        return True
    if isinstance(e, Unary):
        if e.op == "-":
            if isinstance(e.operand, Lit) and isinstance(e.operand.value, int) and not isinstance(e.operand.value, bool):
                return _fits_int_type(-e.operand.value, e.ty)
            return e.operand.ty == T_F64 and _is_pure_expr(e.operand)
        return _is_pure_expr(e.operand)
    if isinstance(e, Binary):
        return e.op in _PURE_BINARY_OPS and _is_pure_expr(e.left) and _is_pure_expr(e.right)
    if isinstance(e, Ternary):
        return _is_pure_expr(e.cond) and _is_pure_expr(e.then_expr) and _is_pure_expr(e.else_expr)
    return False


def _fits_int_type(val: int, ty) -> bool:
    bounds = _INT_FITS_BOUNDS.get(ty.kind)
    return bounds is not None and bounds[0] <= val <= bounds[1]


def _fold_expr(e: UIRExpr) -> UIRExpr:
    if isinstance(e, Unary):
        e.operand = _fold_expr(e.operand)
        op = e.op
        inner = e.operand
        if op == "!" and isinstance(inner, Unary) and inner.op == "!" and inner.operand.ty == T_BOOL:
            return inner.operand
        if isinstance(inner, Lit):
            if op == "!" and isinstance(inner.value, bool):
                return Lit(T_BOOL, not inner.value)
            if op == "-" and isinstance(inner.value, int) and not isinstance(inner.value, bool):
                v = -inner.value
                if _fits_int_type(v, e.ty):
                    return Lit(e.ty, v)
            if op == "-" and isinstance(inner.value, float) and math.isfinite(inner.value):
                return Lit(T_F64, -inner.value)
            if op == "+" and isinstance(inner.value, (int, float)) and not isinstance(inner.value, bool):
                return inner
        return e

    if isinstance(e, Binary):
        e.left = _fold_expr(e.left)
        if isinstance(e.left, Lit) and (
            (e.op == "&&" and e.left.value is False) or (e.op == "||" and e.left.value is True)
        ):
            return Lit(T_BOOL, e.left.value)
        e.right = _fold_expr(e.right)
        op = e.op
        l, r = e.left, e.right

        # Constant folding on literals
        if isinstance(l, Lit) and isinstance(r, Lit):
            lv, rv = l.value, r.value
            if isinstance(lv, bool) and isinstance(rv, bool):
                if op == "&&":
                    return Lit(T_BOOL, lv and rv)
                if op == "||":
                    return Lit(T_BOOL, lv or rv)
                if op == "==":
                    return Lit(T_BOOL, lv == rv)
                if op == "!=":
                    return Lit(T_BOOL, lv != rv)
            elif (
                isinstance(lv, int) and not isinstance(lv, bool)
                and isinstance(rv, int) and not isinstance(rv, bool)
                and l.ty == r.ty and l.ty.is_int
            ):
                if op in ("+", "-", "*"):
                    res = lv + rv if op == "+" else (lv - rv if op == "-" else lv * rv)
                    if _fits_int_type(res, e.ty):
                        return Lit(e.ty, res)
                elif op in ("&", "|", "^"):
                    res = lv & rv if op == "&" else (lv | rv if op == "|" else lv ^ rv)
                    if _fits_int_type(res, e.ty):
                        return Lit(e.ty, res)
                elif op in ("<<", ">>") and e.ty == l.ty and 0 <= rv < l.ty.bit_width:
                    # Avoid signed right-shift differences and overflowing left shifts.
                    if lv >= 0 and _fits_int_type(lv, l.ty):
                        res = lv << rv if op == "<<" else lv >> rv
                        if _fits_int_type(res, e.ty):
                            return Lit(e.ty, res)
                else:
                    cmp_fn = _CMP_OPS.get(op)
                    if cmp_fn is not None:
                        return Lit(T_BOOL, cmp_fn(lv, rv))
            elif isinstance(lv, str) and isinstance(rv, str):
                if op == "+" and len(lv) + len(rv) <= _MAX_FOLD_STR:
                    return Lit(T_STR, lv + rv)
                if op == "==":
                    return Lit(T_BOOL, lv == rv)
                if op == "!=":
                    return Lit(T_BOOL, lv != rv)
            elif (
                op == "*" and isinstance(lv, str) and isinstance(rv, int)
                and not isinstance(rv, bool) and 0 <= rv <= _MAX_FOLD_STR and len(lv) * rv <= _MAX_FOLD_STR
            ):
                return Lit(T_STR, lv * rv)

        # Safe algebraic identities
        if op == "+" and isinstance(r, Lit) and r.value == 0 and l.ty == e.ty and l.ty.is_int:
            return l
        if op == "+" and isinstance(l, Lit) and l.value == 0 and r.ty == e.ty and r.ty.is_int:
            return r
        if op == "-" and isinstance(r, Lit) and r.value == 0 and l.ty == e.ty and l.ty.is_int:
            return l
        if op == "*" and isinstance(r, Lit) and r.value == 1 and l.ty == e.ty and l.ty.is_int:
            return l
        if op == "*" and isinstance(l, Lit) and l.value == 1 and r.ty == e.ty and r.ty.is_int:
            return r
        if op == "*" and isinstance(r, Lit) and r.value == 0 and e.ty.is_int and _is_pure_expr(l):
            return Lit(e.ty, 0)
        if op == "*" and isinstance(l, Lit) and l.value == 0 and e.ty.is_int and _is_pure_expr(r):
            return Lit(e.ty, 0)
        if op in ("|", "^") and isinstance(r, Lit) and r.value == 0 and l.ty == e.ty and l.ty.is_int:
            return l
        if op == "&&" and isinstance(l, Lit) and l.value is True:
            return r
        if op == "||" and isinstance(l, Lit) and l.value is False:
            return r
        if op == "+" and isinstance(r, Lit) and r.value == "" and l.ty == T_STR:
            return l
        if op == "+" and isinstance(l, Lit) and l.value == "" and r.ty == T_STR:
            return r
        return e

    if isinstance(e, Ternary):
        e.cond = _fold_expr(e.cond)
        if isinstance(e.cond, Lit) and isinstance(e.cond.value, bool):
            return _fold_expr(e.then_expr if e.cond.value else e.else_expr)
        e.then_expr = _fold_expr(e.then_expr)
        e.else_expr = _fold_expr(e.else_expr)
        return e

    if isinstance(e, Cast):
        e.expr = _fold_expr(e.expr)
        if e.expr.ty == e.target_ty and e.target_ty != T_STR:
            return e.expr
        return e

    if isinstance(e, (Call, StaticCall)):
        e.args = [_fold_expr(a) for a in e.args]
    elif isinstance(e, MethodCall):
        e.receiver = _fold_expr(e.receiver)
        e.args = [_fold_expr(a) for a in e.args]
    elif isinstance(e, FieldAccess):
        e.receiver = _fold_expr(e.receiver)
    elif isinstance(e, Index):
        e.receiver = _fold_expr(e.receiver)
        e.index = _fold_expr(e.index)
    elif isinstance(e, Slice):
        e.receiver = _fold_expr(e.receiver)
        if e.start is not None:
            e.start = _fold_expr(e.start)
        if e.stop is not None:
            e.stop = _fold_expr(e.stop)
        if e.step is not None:
            e.step = _fold_expr(e.step)
    elif isinstance(e, (ListLit, TupleLit)):
        e.items = [_fold_expr(it) for it in e.items]
    elif isinstance(e, DictLit):
        e.pairs = [(_fold_expr(k), _fold_expr(v)) for k, v in e.pairs]
    elif isinstance(e, NewStruct):
        e.args = [_fold_expr(a) for a in e.args]
        e.named_args = {k: _fold_expr(v) for k, v in e.named_args.items()}
    elif isinstance(e, Intrinsic):
        e.args = [_fold_expr(a) for a in e.args]
        if e.name == "str_len" and len(e.args) == 1 and isinstance(e.args[0], Lit) and isinstance(e.args[0].value, str):
            return Lit(T_I64, len(e.args[0].value))
        if e.name == "str_byte_len" and len(e.args) == 1 and isinstance(e.args[0], Lit) and isinstance(e.args[0].value, str):
            try:
                return Lit(T_I64, len(e.args[0].value.encode("utf-8")))
            except UnicodeEncodeError:
                # A lone surrogate should fail only if this operation actually runs.
                return e
    return e


def _opt_stmts(stmts: list[UIRStmt]) -> list[UIRStmt]:
    out: list[UIRStmt] = []
    for st in stmts:
        if isinstance(st, Decl):
            if st.init is not None:
                st.init = _fold_expr(st.init)
            out.append(st)
        elif isinstance(st, (Assign, AugAssign)):
            st.target = _fold_expr(st.target)
            st.value = _fold_expr(st.value)
            out.append(st)
        elif isinstance(st, If):
            st.cond = _fold_expr(st.cond)
            if isinstance(st.cond, Lit) and isinstance(st.cond.value, bool):
                selected = _opt_stmts(st.then_body if st.cond.value else st.else_body)
                if any(isinstance(item, Decl) for item in selected):
                    # Keep the lexical scope of declarations that may shadow outer names.
                    out.append(If(Lit(T_BOOL, True), selected))
                else:
                    out.extend(selected)
                if selected and isinstance(selected[-1], (Return, Throw, Break, Continue)):
                    break
                continue
            st.then_body = _opt_stmts(st.then_body)
            st.else_body = _opt_stmts(st.else_body)
            out.append(st)
        elif isinstance(st, While):
            st.cond = _fold_expr(st.cond)
            if isinstance(st.cond, Lit) and st.cond.value is False:
                continue
            st.body = _opt_stmts(st.body)
            out.append(st)
        elif isinstance(st, DoWhile):
            st.body = _opt_stmts(st.body)
            st.cond = _fold_expr(st.cond)
            out.append(st)
        elif isinstance(st, ForRange):
            st.start = _fold_expr(st.start)
            st.stop = _fold_expr(st.stop)
            if st.step is not None:
                st.step = _fold_expr(st.step)
            st.body = _opt_stmts(st.body)
            out.append(st)
        elif isinstance(st, ForEach):
            st.iterable = _fold_expr(st.iterable)
            st.body = _opt_stmts(st.body)
            out.append(st)
        elif isinstance(st, Switch):
            st.expr = _fold_expr(st.expr)
            for c in st.cases:
                c.values = [_fold_expr(v) for v in c.values]
                c.body = _opt_stmts(c.body)
            out.append(st)
        elif isinstance(st, TryCatch):
            st.try_body = _opt_stmts(st.try_body)
            st.catch_body = _opt_stmts(st.catch_body)
            st.finally_body = _opt_stmts(st.finally_body)
            out.append(st)
        elif isinstance(st, Throw):
            st.message = _fold_expr(st.message)
            out.append(st)
            break
        elif isinstance(st, Return):
            if st.value is not None:
                st.value = _fold_expr(st.value)
            out.append(st)
            break
        elif isinstance(st, (Break, Continue)):
            out.append(st)
            break
        elif isinstance(st, ExprStmt):
            st.expr = _fold_expr(st.expr)
            if isinstance(st.expr, Lit):
                continue
            out.append(st)
        elif isinstance(st, Print):
            st.args = [_fold_expr(a) for a in st.args]
            out.append(st)
        else:
            out.append(st)
    return out


def optimize_uir(mod: UIRModule) -> UIRModule:
    """Run constant folding, algebraic simplification, and dead-code elimination on a UIRModule."""
    for c in mod.constants:
        c.value = _fold_expr(c.value)
    functions = list(mod.functions)
    for s in mod.structs:
        for field in s.fields:
            if field.default is not None:
                field.default = _fold_expr(field.default)
        for c in s.constants:
            c.value = _fold_expr(c.value)
        functions.extend(s.methods)
        functions.extend(s.static_methods)
    for f in functions:
        for p in f.params:
            if p.default is not None:
                p.default = _fold_expr(p.default)
        f.body = _opt_stmts(f.body)
    mod.main_body = _opt_stmts(mod.main_body)
    return mod
