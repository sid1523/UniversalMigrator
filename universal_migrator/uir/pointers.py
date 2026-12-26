"""A local pointer to a struct of C or C++ is another name for that struct, and is written as such."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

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


def _refuse(name: str, why: str) -> None:
    raise ValueError(f"source uses constructs this engine does not model: the pointer {name}, {why}")


def _settle(body: list, lang: str) -> None:
    from universal_migrator.uir.closed import _rewrite, walk

    at = 0
    while at < len(body):
        st = body[at]
        if isinstance(st, N.Decl) and getattr(st, "points", False):
            fresh = isinstance(st.init, (N.NewStruct, N.Call, N.MethodCall, N.StaticCall, N.Intrinsic))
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
                _rewrite(rest, lambda e: deepcopy(place) if isinstance(e, N.Var) and e.name == st.name else e)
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


def settle_pointers(mod: N.UIRModule) -> None:
    for func in [*mod.functions, *(m for s in mod.structs for m in [*s.methods, *s.static_methods])]:
        _settle(func.body, mod.source_lang)
    _settle(mod.main_body, mod.source_lang)
    from universal_migrator.uir.closed import walk

    for node in walk([mod.functions, mod.structs, mod.main_body]):
        if isinstance(node, N.ForRange) and node.var_ty.kind == "struct":
            _refuse(node.var, "which walks through an array")


__all__ = ["settle_pointers"]
