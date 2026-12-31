"""A local pointer to a struct of C or C++ is another name for that struct, and is written as such."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, NoReturn

from universal_migrator.uir import nodes as N


def _is_place(e: Any) -> bool:
    """A variable, or a field or an element of one, whose position does not depend on a call."""
    if isinstance(e, N.Var):
        return True
    if isinstance(e, N.FieldAccess):
        return _is_place(e.receiver)
    return isinstance(e, N.Index) and _is_place(e.receiver) and _is_number(e.index)


def _is_number(e: Any) -> bool:
    if isinstance(e, N.Binary):
        return _is_number(e.left) and _is_number(e.right)
    return isinstance(e, N.Lit) or _is_place(e) or (isinstance(e, N.Cast) and _is_number(e.expr))


def _changes(part: Any, names: set[str]) -> bool:
    """Whether a name gets another value, or is declared again, or an index that is read from memory may be another one."""
    from universal_migrator.uir.closed import walk

    for node in walk(part):
        target = node.target if isinstance(node, (N.Assign, N.AugAssign)) else None
        if isinstance(node, N.Intrinsic) and node.name.startswith(("post_", "pre_", "c_char_next")) and node.args:
            target = node.args[0]
        if (isinstance(target, N.Var) and target.name in names) or (isinstance(node, N.Decl) and node.name in names):
            return True
        if isinstance(node, (N.ForRange, N.ForEach)) and (node.var in names or getattr(node, "index_var", None) in names):
            return True
    return False


def _refuse(name: str, why: str) -> NoReturn:
    raise ValueError(f"source uses constructs this engine does not model: the pointer {name}, {why}")


def _settle(body: list, lang: str) -> None:
    from universal_migrator.uir.closed import _rewrite, walk

    at = 0
    while at < len(body):
        st = body[at]
        if lang == "c" and isinstance(st, N.Decl) and st.ty.kind == "list" and isinstance(st.init, (N.Index, N.FieldAccess)):
            st.points = True   # ``int *row = grid[1];`` is the row, not a copy of it
        if isinstance(st, N.Decl) and getattr(st, "points", False):
            init_inner = st.init
            while isinstance(init_inner, N.Cast):
                init_inner = init_inner.expr
            fresh = isinstance(init_inner, (N.NewStruct, N.Call, N.MethodCall, N.StaticCall, N.Intrinsic))
            if st.init is not None and _is_place(st.init):
                rest = body[at + 1:]
                parts = [n for n in walk([st.init])]
                if any(isinstance(n, N.Index) and any(not isinstance(i, (N.Var, N.Lit, N.Binary, N.Cast)) for i in walk([n.index])) for n in parts):
                    _refuse(st.name, "whose position is read from memory")
                if _changes(rest, {st.name} | {n.name for n in parts if isinstance(n, N.Var)}):
                    _refuse(st.name, "which does not always point to the same struct")
                if any(isinstance(n, N.Return) and isinstance(n.value, N.Var) and n.value.name == st.name for n in walk(rest)):
                    _refuse(st.name, "which is returned")
                place = st.init
                _rewrite(rest, lambda e, place=place, name=st.name: deepcopy(place) if isinstance(e, N.Var) and e.name == name else e)
                body[at:] = rest
                continue
            if lang == "c" and not fresh:
                _refuse(st.name, "which is set later")
        for value in list(vars(st).values()):
            if isinstance(value, list) and value and isinstance(value[0], N.UIRStmt):
                _settle(value, lang)
            elif isinstance(value, list) and value and isinstance(value[0], N.SwitchCase):
                for case in value:
                    _settle(case.body, lang)
        at += 1


def _cursor_origin(init: Any, list_vars: dict[str, N.UIRType], cursors: dict[str, tuple[str, N.UIRType]]) -> tuple[str, N.UIRType, N.UIRExpr] | None:
    """Resolve ``arr``, ``arr + off``, or ``cur + off`` to ``(base, elem_ty, index_expr)``."""
    if isinstance(init, N.Var):
        if init.name in list_vars:
            return init.name, list_vars[init.name], N.Lit(N.T_I64, 0)
        if init.name in cursors:
            base, elem_ty = cursors[init.name]
            return base, elem_ty, N.Var(init.name, N.T_I64)
    if isinstance(init, N.Binary) and init.op in ("+", "-") and isinstance(init.left, N.Var):
        right = init.right if init.op == "+" else N.Unary("-", init.right, N.T_I64)
        if init.left.name in list_vars:
            off = right if isinstance(right, N.Lit) and right.ty == N.T_I64 else N.Cast(right, N.T_I64)
            return init.left.name, list_vars[init.left.name], off
        if init.left.name in cursors:
            base, elem_ty = cursors[init.left.name]
            off = N.Binary(init.op, N.Var(init.left.name, N.T_I64), init.right, N.T_I64)
            return base, elem_ty, off
    return None


def _lower_array_cursors(params: list, body: list, lang: str) -> None:
    """Rewrite single-base C array pointer cursors (``p = arr``, ``*p``, ``*p++``, ``p < end``) into indices."""
    if lang != "c":
        return
    from universal_migrator.uir.closed import _rewrite, walk

    list_vars: dict[str, N.UIRType] = {
        p.name: (N.T_U8 if p.ty == N.T_BYTES else p.ty.params[0])
        for p in params
        if p.ty == N.T_BYTES or (p.ty.kind == "list" and p.ty.params)
    }
    list_types: dict[str, N.UIRType] = {
        p.name: p.ty
        for p in params
        if p.ty == N.T_BYTES or (p.ty.kind == "list" and p.ty.params)
    }
    cursors: dict[str, tuple[str, N.UIRType]] = {}
    cursor_lists: dict[str, N.UIRType] = {}

    def collect(stmts: list) -> None:
        for st in stmts:
            if isinstance(st, N.Decl) and not getattr(st, "points", False) and (st.ty == N.T_BYTES or (st.ty.kind == "list" and st.ty.params)):
                origin = _cursor_origin(st.init, list_vars, cursors) if st.init is not None else None
                if origin is not None:
                    base, elem_ty, index_expr = origin
                    cursors[st.name] = (base, elem_ty)
                    cursor_lists[st.name] = list_types.get(base, N.t_list(elem_ty))
                    st.ty = N.T_I64
                    st.init = index_expr
                else:
                    list_vars[st.name] = N.T_U8 if st.ty == N.T_BYTES else st.ty.params[0]
                    list_types[st.name] = st.ty
            for value in vars(st).values():
                if isinstance(value, list) and value and isinstance(value[0], N.UIRStmt):
                    collect(value)
                elif isinstance(value, list) and value and isinstance(value[0], N.SwitchCase):
                    for case in value:
                        collect(case.body)

    collect(body)
    if not cursors:
        return

    # Reject reassigning a cursor base or a cursor variable (other than index += / -=).
    for node in walk(body):
        if isinstance(node, N.Assign) and isinstance(node.target, N.Var) and not getattr(node.target, "deref", False):
            if node.target.name in cursors:
                _refuse(node.target.name, "which is reassigned")
            if node.target.name in {b for b, _ in cursors.values()}:
                _refuse(node.target.name, "whose backing array is reassigned")
        if isinstance(node, N.Return) and isinstance(node.value, N.Var) and node.value.name in cursors and not getattr(node.value, "deref", False):
            _refuse(node.value.name, "which is returned")

    def rewrite_expr(e: Any) -> Any:
        if isinstance(e, N.Intrinsic) and e.name in ("c_char_next", "c_char_peek") and len(e.args) == 1:
            arg = e.args[0]
            if isinstance(arg, N.Var) and arg.name in cursors:
                base, elem_ty = cursors[arg.name]
                idx = N.Intrinsic("post_inc", [N.Var(arg.name, N.T_I64)], N.T_I64) if e.name == "c_char_next" else N.Var(arg.name, N.T_I64)
                return N.Index(N.Var(base, cursor_lists[arg.name]), idx, elem_ty)
        if isinstance(e, N.Index) and isinstance(e.receiver, N.Var) and e.receiver.name in cursors:
            base, elem_ty = cursors[e.receiver.name]
            idx = N.Binary("+", N.Var(e.receiver.name, N.T_I64), e.index, N.T_I64)
            return N.Index(N.Var(base, cursor_lists[e.receiver.name]), idx, elem_ty)
        if isinstance(e, N.Binary) and e.op in ("<", "<=", ">", ">=", "==", "!=", "-"):
            if isinstance(e.left, N.Var) and e.left.name in cursors and not getattr(e.left, "deref", False):
                base_l = cursors[e.left.name][0]
                if isinstance(e.right, N.Var) and e.right.name in cursors and not getattr(e.right, "deref", False):
                    if cursors[e.right.name][0] != base_l:
                        _refuse(e.left.name, "which is compared with a pointer to another array")
                    e.left.ty = N.T_I64
                    e.right.ty = N.T_I64
                    return e
                origin_r = _cursor_origin(e.right, list_vars, cursors)
                if origin_r is not None and origin_r[0] == base_l:
                    e.left.ty = N.T_I64
                    e.right = origin_r[2]
                    return e
        if isinstance(e, N.Var) and e.name in cursors:
            base, elem_ty = cursors[e.name]
            if getattr(e, "deref", False):
                return N.Index(N.Var(base, cursor_lists[e.name]), N.Var(e.name, N.T_I64), elem_ty)
            e.ty = N.T_I64
        return e

    def rewrite_stmt(stmts: list) -> None:
        for st in stmts:
            if isinstance(st, N.Assign) and isinstance(st.target, N.Var) and st.target.name in cursors and getattr(st.target, "deref", False):
                base, elem_ty = cursors[st.target.name]
                st.target = N.Index(N.Var(base, cursor_lists[st.target.name]), N.Var(st.target.name, N.T_I64), elem_ty)
            elif isinstance(st, N.AugAssign) and isinstance(st.target, N.Var) and st.target.name in cursors and getattr(st.target, "deref", False):
                base, elem_ty = cursors[st.target.name]
                st.target = N.Index(N.Var(base, cursor_lists[st.target.name]), N.Var(st.target.name, N.T_I64), elem_ty)
            for value in vars(st).values():
                if isinstance(value, list) and value and isinstance(value[0], N.UIRStmt):
                    rewrite_stmt(value)
                elif isinstance(value, list) and value and isinstance(value[0], N.SwitchCase):
                    for case in value:
                        rewrite_stmt(case.body)

    rewrite_stmt(body)
    _rewrite(body, rewrite_expr)


def settle_pointers(mod: N.UIRModule) -> None:
    for func in [*mod.functions, *(m for s in mod.structs for m in [*s.methods, *s.static_methods])]:
        _settle(func.body, mod.source_lang)
        _lower_array_cursors(func.params, func.body, mod.source_lang)
    _settle(mod.main_body, mod.source_lang)
    _lower_array_cursors([], mod.main_body, mod.source_lang)
    from universal_migrator.uir.closed import walk

    for node in walk([mod.functions, mod.structs, mod.main_body]):
        if isinstance(node, N.ForRange) and node.var_ty.kind == "struct":
            _refuse(node.var, "which walks through an array")


__all__ = ["settle_pointers"]
