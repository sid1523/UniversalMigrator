"""What Rust finds out about a list or map from how it is used later: ``let mut out = Vec::new()``."""
from __future__ import annotations

from copy import deepcopy

from universal_migrator.uir import nodes as N
from universal_migrator.uir.closed import _rewrite, walk

_FAIL = "source uses constructs this engine does not model: "


def _loose(e) -> bool:
    """A whole number that is written without its type."""
    return isinstance(e, N.Lit) and e.ty == N.T_I64 and not e.ty.bits


def _open(init) -> bool:
    if isinstance(init, N.ListLit):
        return (not init.items and init.elem_ty == N.T_ANY) or (bool(init.items) and all(map(_loose, init.items)))
    if isinstance(init, N.DictLit):
        return not init.pairs and N.T_ANY in (init.key_ty, init.val_ty)
    return isinstance(init, N.Intrinsic) and init.name in ("list_fill", "grid_fill") and _loose(init.args[-1])


def _give(d: N.Decl, ty: N.UIRType) -> None:
    d.ty, init = ty, d.init
    if isinstance(init, N.DictLit):
        (init.key_ty, init.val_ty), init.ty = ty.params, ty
        return
    init.ty, leaf = ty, ty
    while leaf.kind == "list" and leaf.params:
        leaf = leaf.params[0]
    if isinstance(init, N.ListLit):
        init.elem_ty = ty.params[0]
        for item in init.items:
            item.ty = leaf
    else:
        init.args[-1].ty = leaf
        if leaf == N.T_F64:
            init.args[-1].value = float(init.args[-1].value)


def settle_containers_of_rust(mod: N.UIRModule) -> None:
    """Runs before the types are inferred, and infers them on a copy to see what goes into each container."""
    if mod.source_lang != "rust":
        return
    from universal_migrator.uir.typecheck import TypeInferencer

    def parts(m):
        return [*((f, f.body) for f in m.functions), *((x, x.body) for s in m.structs for x in (*s.methods, *s.static_methods)), (None, m.main_body)]

    for _ in range(8):
        waiting = [(at, d.name) for at, (_, body) in enumerate(parts(mod)) for d in walk(body)
                   if isinstance(d, N.Decl) and (d.ty == N.T_ANY if d.init is None else d.ty in (N.T_ANY, d.init.ty) and _open(d.init))]
        if not waiting:
            return
        trial = deepcopy(mod)
        seen = TypeInferencer(trial)
        seen.open = True
        seen.run()
        funcs = {f.name: f for f in trial.functions}
        structs = {s.name: s for s in trial.structs}
        changed = False
        for at, name in waiting:
            func, body = parts(trial)[at]
            nodes = list(walk(body))

            same = {name}   # let b = a;
            for n in nodes:
                if isinstance(n, N.Decl) and isinstance(n.init, N.Var) and n.init.name in same:
                    same.add(n.name)

            def it(e, same=same):
                return isinstance(e, N.Var) and e.name in same

            told = []
            for n in nodes:
                if isinstance(n, N.Return) and func and it(n.value):
                    told.append(func.return_ty)
                elif (isinstance(n, N.Decl) and it(n.init) and n.name not in same) or (isinstance(n, N.Assign) and it(n.value)):
                    told.append(n.ty if isinstance(n, N.Decl) else n.target.ty)
                elif isinstance(n, N.Call) and n.callee in funcs:
                    told += [p.ty for p, a in zip(funcs[n.callee].params, n.args) if it(a)]
                elif isinstance(n, N.StaticCall) and n.owner in structs:
                    told += [p.ty for m in structs[n.owner].static_methods if m.name == n.method for p, a in zip(m.params, n.args) if it(a)]
                elif isinstance(n, N.NewStruct) and n.struct_name in structs:
                    told += [f.ty for f, a in zip(structs[n.struct_name].fields, n.args) if it(a)] + [f.ty for f in structs[n.struct_name].fields if it(n.named_args.get(f.name))]
            for n in nodes if not told else ():
                if isinstance(n, N.MethodCall) and it(n.receiver) and n.method == "push" and not _loose(n.args[0]):
                    told.append(N.t_list(n.args[0].ty))
                elif isinstance(n, N.MethodCall) and it(n.receiver) and n.method == "insert" and len(n.args) == 2:
                    told.append(N.t_dict(n.args[0].ty, n.args[1].ty))
                elif isinstance(n, N.Assign) and isinstance(n.target, N.Index) and it(n.target.receiver) and not _loose(n.value):
                    told.append(N.t_list(n.value.ty))
            for real in walk(parts(mod)[at][1]):
                if isinstance(real, N.Decl) and real.name == name and real.init is None and real.ty == N.T_ANY:   # let x = match ...
                    set_to = {n.value.ty for n in nodes if isinstance(n, N.Assign) and it(n.target) and not _loose(n.value) and not getattr(n.value, "items", True) == []}
                    if len(set_to) == 1 and N.T_ANY not in set_to:
                        real.ty, changed = set_to.pop(), True
                if isinstance(real, N.Decl) and real.name == name and real.init is not None and _open(real.init):
                    want = "dict" if isinstance(real.init, N.DictLit) else "list"
                    fits = [t for t in told if t.kind == want and t.params and not any(p == N.T_ANY or N.T_ANY in p.params for p in t.params)]
                    if fits and all(t == fits[0] for t in fits) and real.ty != fits[0]:
                        _give(real, fits[0])
                        changed = True
        if not changed:
            return


# -- places that are borrowed ------------------------------------------------------------------------------------------------


def _root(e):
    while isinstance(e, (N.FieldAccess, N.Index)):
        e = e.receiver
    return e


def changes(body: list, name: str) -> bool:
    """Whether something is written through ``name``, or might be: a method may change what it is called on."""
    for n in walk(body):
        if isinstance(n, (N.Assign, N.AugAssign)) and isinstance(root := _root(n.target), N.Var) and root.name == name:
            return True
        if isinstance(n, N.MethodCall) and isinstance(root := _root(n.receiver), N.Var) and root.name == name:
            return True
        if getattr(n, "borrowed", "") == "mut" and isinstance(root := _root(n), N.Var) and root.name == name:
            return True
    return False


def put_place(body: list, name: str, place) -> None:
    """``name`` is another name of ``place`` in ``body``. Rust has checked that nothing else changes the place meanwhile."""
    root = _root(place)
    if not isinstance(root, N.Var):
        raise ValueError(f"{_FAIL}a borrow of something without a name")
    for n in walk(body):
        given = {n.name} if isinstance(n, N.Decl) else {n.var, getattr(n, "index_var", None)} if isinstance(n, (N.ForEach, N.ForRange)) else ()
        if name in given or root.name in given:
            raise ValueError(f"{_FAIL}two variables of the name {name if name in given else root.name} around a borrow")
        if isinstance(n, N.Assign) and isinstance(n.target, N.Var) and n.target.name == name and not getattr(n.target, "deref", False):
            raise ValueError(f"{_FAIL}{name}, which borrows one thing after another")

    def change(e):
        if not (isinstance(e, N.Var) and e.name == name):
            return e
        made = deepcopy(place)
        made.borrowed = getattr(e, "borrowed", "")
        return made

    _rewrite(body, change)


def settle_borrows(mod: N.UIRModule) -> None:
    """``let r = &mut v[i];`` and ``for p in v.iter_mut()``: ``r`` and ``p`` are written as the places that they stand for."""
    count = 0
    by_name = {f.name: f for f in mod.functions}

    def block(body: list) -> None:
        nonlocal count
        at = 0
        while at < len(body):
            st = body[at]
            if isinstance(st, N.Decl) and getattr(st.init, "borrowed", "") == "mut" and isinstance(st.init, (N.Var, N.FieldAccess, N.Index)):
                held, step = [], st.init
                while isinstance(step, (N.FieldAccess, N.Index)):
                    if isinstance(step, N.Index) and not isinstance(step.index, N.Lit):   # what the index is now
                        count += 1
                        held.append(N.Decl(f"um_at{count}", N.T_ANY, step.index))
                        step.index = N.Var(f"um_at{count}")
                    step = step.receiver
                rest = body[at + 1:]
                put_place(rest, st.name, st.init)
                body[at:] = [*held, *rest]
                at += len(held)
                continue
            if isinstance(st, N.ForEach):
                of = st.iterable
                if isinstance(of, N.MethodCall) and of.method == "iter_mut" and not of.args:
                    of = of.receiver
                elif getattr(of, "borrowed", "") != "mut":
                    of = None
                if of is not None:
                    count += 1
                    index = N.Var(f"um_place{count}")
                    put_place(st.body, st.var, N.Index(deepcopy(of), index))
                    if st.index_var:
                        st.body.insert(0, N.Decl(st.index_var, N.T_U64, N.Cast(deepcopy(index), N.T_U64)))
                    body[at] = st = N.ForRange(index.name, N.T_I64, N.Lit(N.T_I64, 0), N.Intrinsic("list_len", [deepcopy(of)], N.T_I64), None, st.body)
            for value in vars(st).values():
                if isinstance(value, list) and value and isinstance(value[0], N.UIRStmt):
                    block(value)
                elif isinstance(value, list):
                    for case in value:
                        if isinstance(case, N.SwitchCase):
                            block(case.body)
            at += 1

    for body in [f.body for f in mod.functions] + [m.body for s in mod.structs for m in (*s.methods, *s.static_methods)] + [mod.main_body]:
        block(body)
        loose = {d.name: d for d in walk(body) if isinstance(d, N.Decl) and _loose(d.init) and d.ty in (N.T_ANY, d.init.ty)}
        for n in walk(body):   # let mut n = 1; inc(&mut n);
            for p, a in zip(by_name[n.callee].params, n.args) if isinstance(n, N.Call) and n.callee in by_name else ():
                if p.is_ref and p.ty.is_int and isinstance(a, N.Var) and a.name in loose:
                    d = loose[a.name]
                    d.ty = d.init.ty = p.ty
