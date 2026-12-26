"""Variables that a function changes for its caller: ``int *n`` with ``&n``, ``int& n`` and ``&mut n``.

C's pointer to one number becomes a reference. Where a target has no references, the variable is a list of one item, which the
function and its caller both hold.
"""
from __future__ import annotations

import re
from copy import deepcopy
from typing import Any

from universal_migrator.uir import nodes as N
from universal_migrator.uir.closed import SCALARS, _rewrite, walk
from universal_migrator.uir.steps import _inner, bodies

_FAIL = "source uses constructs this engine does not model: "
_KEEP = SCALARS | {"str"}


def _called(node: Any) -> str | None:
    return node.callee if isinstance(node, N.Call) else node.method if isinstance(node, (N.MethodCall, N.StaticCall)) else f"new {node.struct_name}" if isinstance(node, N.NewStruct) else None


def _params(func: N.UIRFunc) -> list:
    return [p for p in func.params if p.name not in ("self", "this")]


def settle_number_pointers(mod: N.UIRModule) -> None:
    """``void add(int *n) { (*n)++; }`` takes a reference, if every use of ``n`` is ``*n`` and every caller gives ``&x``."""
    if mod.source_lang != "c":
        return
    functions = {f.name: f for f in mod.functions}
    chosen = {(f.name, i) for f in mod.functions for i, p in enumerate(f.params) if (p.ty.kind == "list" and p.ty.params and p.ty.params[0].kind in SCALARS) or p.ty.kind == "bytes"}

    def handed(node: Any):
        if isinstance(node, N.Call) and node.callee in functions:
            yield from ((a, (node.callee, i)) for i, a in enumerate(node.args))

    more = True
    while more:
        more = False
        for func, body in bodies(mod):
            mine = {p.name: (func.name, i) for i, p in enumerate(func.params)} if func else {}
            onward = {id(a): to for n in walk(body) for a, to in handed(n)}
            single = {id(n.receiver) for n in walk(body) if isinstance(n, N.Index) and isinstance(n.receiver, N.Var) and isinstance(n.index, N.Lit) and n.index.value == 0 and getattr(n, "deref", False)}
            for n in walk(body):
                if isinstance(n, N.Var) and mine.get(n.name) in chosen and not (getattr(n, "deref", False) or id(n) in single or (onward.get(id(n)) in chosen and not getattr(n, "address", False))):
                    chosen.discard(mine[n.name])
                    more = True
            for n in walk(body):
                for a, to in handed(n):
                    if to in chosen and not ((getattr(a, "address", False) and isinstance(a, (N.Var, N.FieldAccess, N.Index))) or (isinstance(a, N.Var) and mine.get(a.name) in chosen and not getattr(a, "deref", False))):
                        chosen.discard(to)
                        more = True
    for f in mod.functions:
        names = {p.name for i, p in enumerate(f.params) if (f.name, i) in chosen}
        if not names:
            continue
        for p in f.params:
            if p.name in names:
                p.ty, p.is_ref = p.ty.params[0] if p.ty.kind == "list" else N.T_U8, True
        _rewrite(f.body, lambda e, names=names: e.receiver if isinstance(e, N.Index) and getattr(e, "deref", False) and isinstance(e.receiver, N.Var) and e.receiver.name in names else e)


def _refill(mod: N.UIRModule) -> None:
    """``void reset(vector<int>& a) { a = {7}; }`` empties the caller's list and fills it again. Another list would be lost."""
    if mod.source_lang not in ("cpp", "rust"):
        return
    count = 0

    def fill(stmts: list, names: dict) -> None:
        nonlocal count
        at = 0
        while at < len(stmts):
            st = stmts[at]
            for part in _inner(st):
                fill(part, names)
            ty = names.get(st.target.name) if isinstance(st, N.Assign) and isinstance(st.target, N.Var) else None
            if ty is not None:
                if ty.kind != "list" or not ty.params or ty.params[0].kind not in _KEEP:
                    raise ValueError(f"{_FAIL}{st.target.name} is set to another {ty.kind} for the caller")
                count += 1
                new, item = N.Var(f"um_new{count}", ty), N.Var(f"um_item{count}", ty.params[0])
                stmts[at:at + 1] = [N.Decl(new.name, ty, st.value), N.ExprStmt(N.Intrinsic("list_clear", [st.target], N.T_VOID)),
                                    N.ForEach(item.name, item.ty, new, [N.ExprStmt(N.Intrinsic("list_push", [deepcopy(st.target), item], N.T_VOID))])]
                at += 2
            at += 1

    for f, body in bodies(mod):
        names = {p.name: p.ty for p in f.params if p.is_ref and p.ty.kind not in _KEEP} if f else {}
        if names:
            fill(body, names)


def settle_boxes(mod: N.UIRModule, target: str) -> None:
    """For targets that pass numbers and text by value only, and for two places of one variable in Rust."""
    if target in ("python", "java", "csharp", "javascript", "typescript"):
        _refill(mod)
    if target not in ("python", "java", "csharp", "javascript", "typescript", "rust", "c"):
        return
    by_name = target in ("rust", "c")
    work = bodies(mod)
    named: dict[str, list[N.UIRFunc]] = {}
    for f, _ in work:
        if f is not None:
            named.setdefault(f.name, []).append(f)
    for s in mod.structs:
        for m in s.methods:
            if m.is_ctor:
                named.setdefault(f"new {s.name}", []).append(m)
    taken = {id(p) for f, _ in work if f for p in f.params if p.is_ref and p.ty.kind in _KEEP}
    if not taken:
        return

    def given(node: Any) -> list[tuple[int, Any]]:
        """The arguments that the callee has as references, by position."""
        name = _called(node)
        found = [f for f in named.get(name, ()) if len(_params(f)) == len(node.args)] if name else []
        flags = {i for f in found for i, p in enumerate(_params(f)) if id(p) in taken}
        if any(id(_params(f)[i]) not in taken for f in found for i in flags):
            raise ValueError(f"{_FAIL}two functions {name}, one of which takes a reference")
        return [(i, node.args[i]) for i in sorted(flags)]

    # a function that writes nothing through a reference can have the value
    writing: set[str] = set()
    more = not by_name
    while more:
        more = False
        for f, body in work:
            if f is None or f.name in writing:
                continue
            refs = {p.name for p in f.params if id(p) in taken}
            if (refs and any(isinstance(n, (N.Assign, N.AugAssign)) and isinstance(n.target, N.Var) and n.target.name in refs for n in walk(body))) or any(
                    _called(n) in writing and any(isinstance(a, N.Var) and a.name in refs for _, a in given(n)) for n in walk(body) if _called(n) in named):
                writing.add(f.name)
                more = True
    for f, _ in work:
        for p in f.params if f and f.name not in writing and not by_name else ():
            if id(p) in taken:
                p.is_ref = False
                taken.discard(id(p))
    outside = {c.name for c in mod.constants} | {n.name for n in mod.main_body if isinstance(n, N.Decl) and any(
        isinstance(v, N.Var) and v.name == n.name for f, body in work if f is not None and n.name not in {p.name for p in f.params} | {d.name for d in walk(body) if isinstance(d, N.Decl)} for v in walk(body))}
    count = 0
    swapping = {id(f) for f, _ in work if f and _swaps(f)}
    plain = {id(f) for f, _ in work if f and all(p.ty.kind in _KEEP for p in _params(f))}
    for f, body in work:
        boxed: dict[str, N.UIRType] = {p.name: p.ty for p in f.params if id(p) in taken} if f else {}
        own = set(boxed)
        declared: dict[str, list] = {}
        for n in walk(body):
            if isinstance(n, N.Decl):
                declared.setdefault(n.name, []).append(n)
        values = {p.name: p for p in f.params if id(p) not in taken} if f else {}
        for n in walk(body):
            for _, a in given(n) if not by_name else ():
                if isinstance(a, N.Var) and a.name not in boxed:
                    if a.name in outside or (a.name not in declared and a.name not in values) or a.ty.kind not in _KEEP:
                        raise ValueError(f"{_FAIL}{a.name}, which a function changes for its caller")
                    boxed[a.name] = a.ty
        # ``swap(v[i], v[j])``: into boxes before the statement, and back after it
        def places(stmts: list) -> None:
            nonlocal count
            at = 0
            while at < len(stmts):
                st = stmts[at]
                for part in _inner(st):
                    places(part)
                direct = st.expr if isinstance(st, N.ExprStmt) else st.init if isinstance(st, N.Decl) else st.value if isinstance(st, (N.Assign, N.Return)) else None
                before, after = [], []
                for n in walk([v for v in vars(st).values() if isinstance(v, N.UIRExpr) or (isinstance(v, list) and v and isinstance(v[0], N.UIRExpr))]):
                    todo = [(i, a) for i, a in given(n) if not isinstance(a, N.Var)]
                    for i, a in list(todo) if mod.source_lang == "cpp" else ():
                        if isinstance(a, (N.FieldAccess, N.Index)) or a.ty.kind not in _KEEP:
                            continue
                        if not by_name:   # ``const std::string& s`` and a value: nothing is written back
                            n.args[i] = N.ListLit(a.ty, [a])
                            todo.remove((i, a))
                        elif target == "c" and isinstance(a, N.Lit) and n is direct and not isinstance(st, N.Return):
                            count += 1
                            before.append(N.Decl(f"um_box{count}", a.ty, a))
                            n.args[i] = N.Var(f"um_box{count}", a.ty)
                            todo.remove((i, a))
                    if not todo or target == "c" or (target == "rust" and (len(todo) < 2 or len({_way(a).partition("[")[0].partition(".")[0] for _, a in todo}) == len(todo))):
                        continue   # Rust lends out one place, but not two of one variable
                    callee = next(g for g in named[_called(n)] if len(_params(g)) == len(n.args))
                    if n is not direct or isinstance(st, N.Return) or not all(isinstance(a, (N.FieldAccess, N.Index)) and _still(a) for _, a in todo) or id(callee) not in plain or isinstance(n, N.MethodCall) or (
                            len(todo) > 1 and id(callee) not in swapping and any(_meet(_way(a), _way(b)) for k, (_, a) in enumerate(todo) for _, b in todo[:k])):
                        raise ValueError(f"{_FAIL}an element or a field that {_called(n)} changes for its caller")
                    for i, a in todo:
                        count += 1
                        held = N.Var(f"um_box{count}", a.ty if target == "rust" else N.t_list(a.ty))
                        before.append(N.Decl(held.name, held.ty, a if target == "rust" else N.ListLit(a.ty, [a])))
                        after.append(N.Assign(deepcopy(a), deepcopy(held) if target == "rust" else N.Index(held, N.Lit(N.T_I64, 0), a.ty)))
                        n.args[i] = held
                stmts[at:at + 1] = [*before, st, *after]
                at += len(before) + 1 + len(after)

        places(body)
        if not boxed or by_name:
            continue
        whole = {id(a) for n in walk(body) for _, a in given(n)}
        loops = {n.var for n in walk(body) if isinstance(n, (N.ForRange, N.ForEach))}
        if loops & boxed.keys():
            raise ValueError(f"{_FAIL}{sorted(loops & boxed.keys())[0]}, a loop's variable which a function changes")
        for name in boxed:
            for d in declared.get(name, ()):
                if d.ty.kind != boxed[name].kind:
                    raise ValueError(f"{_FAIL}two variables of the name {name}")

        def change(e: Any) -> Any:
            if isinstance(e, N.Var) and e.name in boxed:   # noqa: B023
                ty = boxed[e.name]   # noqa: B023
                e.ty = N.t_list(ty)
                return e if id(e) in whole else N.Index(e, N.Lit(N.T_I64, 0), ty)   # noqa: B023
            return e

        _rewrite(body, change)
        for name, ty in boxed.items():
            for d in declared.get(name, ()):
                zero = N.Lit(ty, "" if ty.kind == "str" else False if ty.kind == "bool" else 0.0 if ty.kind == "f64" else 0)
                d.ty, d.init = N.t_list(ty), N.ListLit(ty, [d.init if d.init is not None else zero])
        start = []
        for name in boxed:
            if name in values:   # it came by value, and is handed on by reference
                p = values[name]
                p.name = f"um_given_{name}"
                start.append(N.Decl(name, N.t_list(p.ty), N.ListLit(p.ty, [N.Var(p.name, p.ty)])))
        body[:0] = start
        for p in f.params if f else ():
            if p.name in own:
                p.ty = N.t_list(p.ty)   # still a reference, so nothing copies it


def _still(e: Any) -> bool:
    """A place that is the same when it is read again."""
    if isinstance(e, N.Index):
        return _still(e.receiver) and _still(e.index)
    return isinstance(e, (N.Var, N.Lit)) or (isinstance(e, N.FieldAccess) and _still(e.receiver)) or (isinstance(e, N.Binary) and _still(e.left) and _still(e.right))


def _way(e: Any) -> str:
    """The same for two places that may be one."""
    if isinstance(e, N.Index):
        return f"{_way(e.receiver)}[{e.index.value if isinstance(e.index, N.Lit) else ''}]"
    return f"{_way(e.receiver)}.{e.field_name}" if isinstance(e, N.FieldAccess) else getattr(e, "name", "")


def _meet(a: str, b: str) -> bool:
    return a == b or ("[]" in a + b and re.sub(r"\[\d+\]", "[]", a) == re.sub(r"\[\d+\]", "[]", b))


def _swaps(f: N.UIRFunc) -> bool:
    """``t = a; a = b; b = t``, which does nothing to one place given twice."""
    b = f.body
    return (len(b) == 3 and len(_params(f)) == 2 and isinstance(b[0], N.Decl) and isinstance(b[1], N.Assign) and isinstance(b[2], N.Assign) and all(isinstance(x, N.Var) for x in (b[0].init, b[1].target, b[1].value, b[2].target, b[2].value))
            and b[0].init.name == b[1].target.name and b[1].value.name == b[2].target.name and b[2].value.name == b[0].name)
