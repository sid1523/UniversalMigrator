"""What Rust finds out about a list or map from how it is used later: ``let mut out = Vec::new()``."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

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
                if isinstance(n, N.MethodCall) and it(n.receiver) and n.method in ("push", "push_back", "push_front") and len(n.args) == 1 and not _loose(n.args[0]):
                    told.append(N.t_list(n.args[0].ty))
                elif isinstance(n, N.MethodCall) and it(n.receiver) and n.method == "insert" and len(n.args) == 2:
                    told.append(N.UIRType("dict", (n.args[0].ty, n.args[1].ty)))
                    if not _loose(n.args[1]):
                        told.append(N.t_list(n.args[1].ty))
                elif isinstance(n, N.MethodCall) and it(n.receiver) and n.method == "insert" and len(n.args) == 1 and not _loose(n.args[0]):
                    told.append(N.UIRType("dict", (n.args[0].ty, N.T_BOOL), bits=-9))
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
                    if want == "dict":   # a BTreeMap stays one, whatever is put into it
                        fits = [replace(t, name=real.init.ty.name) for t in fits]
                    elif real.init.ty.bits:   # and so does a BinaryHeap
                        fits = [replace(t, bits=real.init.ty.bits) for t in fits]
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
            if isinstance(st, N.ExprStmt) and isinstance(st.expr, N.Index) and getattr(st.expr, "borrowed", "") == "mut":
                del body[at]   # map.entry(k).or_insert(v); has done its work before
                continue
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
                if of is not None and getattr(st, "pairs", None) is not None:   # of a map, or of a list of pairs: rust_library.py knows it
                    st.iterable, st.changes = of, True
                elif of is not None:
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


# -- Rust exact-width arithmetic, bit intrinsics, and str::parse (ref: umig_rust_rt.h) ----------------------------------------

_INT_META: dict[str, tuple[bool, int, int, int, N.UIRType, N.UIRType]] = {
    "u8": (False, 8, 0, 255, N.T_U8, N.T_U8),
    "u16": (False, 16, 0, 65535, N.T_U16, N.T_U16),
    "i32": (True, 32, -(1 << 31), (1 << 31) - 1, N.T_I32, N.T_U32),
    "u32": (False, 32, 0, (1 << 32) - 1, N.T_U32, N.T_U32),
    "i64": (True, 64, -(1 << 63), (1 << 63) - 1, N.T_I64, N.T_U64),
    "u64": (False, 64, 0, (1 << 64) - 1, N.T_U64, N.T_U64),
}

_RUST_NUM_METHODS = frozenset({
    "wrapping_neg", "wrapping_abs", "wrapping_div", "wrapping_rem", "wrapping_shl", "wrapping_shr", "wrapping_pow",
    "saturating_add", "saturating_sub", "saturating_mul", "saturating_neg", "saturating_pow",
    "checked_add", "checked_sub", "checked_mul", "checked_div", "checked_rem",
    "div_euclid", "rem_euclid", "abs_diff", "signum", "pow",
    "is_power_of_two", "next_power_of_two", "ilog2",
    "leading_ones", "trailing_ones", "count_zeros", "reverse_bits",
})


def _ensure_option_struct(mod: N.UIRModule, kind: str, inner_ty: N.UIRType) -> str:
    opt_name = f"Option_{kind}"
    existing = next((s for s in mod.structs if s.name == opt_name), None)
    if existing is None:
        existing = N.UIRStruct(
            name=opt_name,
            fields=[N.UIRField("um_some", N.T_BOOL), N.UIRField("um_value", inner_ty)],
        )
        existing.copies = True
        mod.structs.append(existing)
    have = {m.name for m in existing.methods}
    me = N.Var("self", N.t_struct(opt_name))

    def has() -> N.FieldAccess:
        return N.FieldAccess(deepcopy(me), "um_some", N.T_BOOL)

    def val() -> N.FieldAccess:
        return N.FieldAccess(deepcopy(me), "um_value", inner_ty)

    def mk(name: str, params: list[N.UIRParam], ret: N.UIRType, body: list) -> N.UIRFunc:
        return N.UIRFunc(name, [N.UIRParam("self", N.t_struct(opt_name)), *params], ret, body)

    def stop(msg: N.UIRExpr) -> N.If:
        return N.If(N.Unary("!", has(), N.T_BOOL), [N.Throw("RuntimeError", msg)], [])

    for method in (
        mk("is_some", [], N.T_BOOL, [N.Return(has())]),
        mk("is_none", [], N.T_BOOL, [N.Return(N.Unary("!", has(), N.T_BOOL))]),
        mk("unwrap", [], inner_ty, [stop(N.Lit(N.T_STR, "called `Option::unwrap()` on a `None` value")), N.Return(val())]),
        mk("expect", [N.UIRParam("why", N.T_STR)], inner_ty, [stop(N.Var("why", N.T_STR)), N.Return(val())]),
        mk("unwrap_or", [N.UIRParam("other", inner_ty)], inner_ty, [N.If(has(), [N.Return(val())], []), N.Return(N.Var("other", inner_ty))]),
    ):
        if method.name not in have:
            existing.methods.append(method)
    return opt_name


def _rust_num_helper(method: str, kind: str) -> tuple[str, list[N.UIRParam], N.UIRType, str, str]:
    """Return ``(helper_name, extra_lang, src_text, ret_ty, ...)`` using umig_rust_rt.h semantics."""
    signed, bits, tmin, tmax, ty, uty = _INT_META[kind]
    mask = (1 << bits) - 1
    lit = (lambda v: f"{v}u64") if kind == "u64" else (lambda v: f"{v}i64" if kind == "i64" else str(v))
    if kind == "i64":
        tmin_s, tmax_s = "(-9223372036854775807i64 - 1i64)", "9223372036854775807i64"
    elif kind == "i32":
        tmin_s, tmax_s = "(-2147483647i32 - 1i32)", "2147483647i32"
    else:
        tmin_s, tmax_s = lit(tmin), lit(tmax)
    zero_s = lit(0)
    one_s = lit(1)
    rt = kind
    name = f"_um_rs_{method}_{kind}"
    if method == "wrapping_neg":
        return name, "rust", f"fn {name}(a: {rt}) -> {rt} {{ return {zero_s}.wrapping_sub(a); }}\n", ty
    if method == "wrapping_abs" and signed:
        return name, "rust", f"fn {name}(a: {rt}) -> {rt} {{ if a == {tmin_s} {{ return {tmin_s}; }} if a < {zero_s} {{ return {zero_s}.wrapping_sub(a); }} return a; }}\n", ty
    if method == "wrapping_div":
        if signed:
            return name, "rust", f'fn {name}(a: {rt}, b: {rt}) -> {rt} {{ if b == {zero_s} {{ panic!("attempt to divide by zero"); }} if a == {tmin_s} && b == -1 {{ return {tmin_s}; }} return a / b; }}\n', ty
        return name, "rust", f'fn {name}(a: {rt}, b: {rt}) -> {rt} {{ if b == {zero_s} {{ panic!("attempt to divide by zero"); }} return a / b; }}\n', ty
    if method == "wrapping_rem":
        if signed:
            return name, "rust", f'fn {name}(a: {rt}, b: {rt}) -> {rt} {{ if b == {zero_s} {{ panic!("attempt to calculate the remainder with a divisor of zero"); }} if a == {tmin_s} && b == -1 {{ return {zero_s}; }} return a % b; }}\n', ty
        return name, "rust", f'fn {name}(a: {rt}, b: {rt}) -> {rt} {{ if b == {zero_s} {{ panic!("attempt to calculate the remainder with a divisor of zero"); }} return a % b; }}\n', ty
    if method == "wrapping_shl":
        shmask = bits - 1
        return name, "rust", f"fn {name}(a: {rt}, s: u32) -> {rt} {{ return ((a << (s & {shmask}u32)) as {rt}); }}\n", ty
    if method == "wrapping_shr":
        shmask = bits - 1
        return name, "rust", f"fn {name}(a: {rt}, s: u32) -> {rt} {{ return ((a >> (s & {shmask}u32)) as {rt}); }}\n", ty
    if method == "saturating_neg" and signed:
        return name, "rust", f"fn {name}(a: {rt}) -> {rt} {{ if a == {tmin_s} {{ return {tmax_s}; }} return {zero_s}.wrapping_sub(a); }}\n", ty
    if method == "saturating_add":
        if signed:
            return name, "rust", (
                f"fn {name}(a: {rt}, b: {rt}) -> {rt} {{\n"
                f"    if b > {zero_s} && a > {tmax_s}.wrapping_sub(b) {{ return {tmax_s}; }}\n"
                f"    if b < {zero_s} && a < {tmin_s}.wrapping_sub(b) {{ return {tmin_s}; }}\n"
                f"    return a.wrapping_add(b);\n}}\n"
            ), ty
        return name, "rust", (
            f"fn {name}(a: {rt}, b: {rt}) -> {rt} {{\n"
            f"    if a > {tmax_s}.wrapping_sub(b) {{ return {tmax_s}; }}\n"
            f"    return a.wrapping_add(b);\n}}\n"
        ), ty
    if method == "saturating_sub":
        if signed:
            return name, "rust", (
                f"fn {name}(a: {rt}, b: {rt}) -> {rt} {{\n"
                f"    if b < {zero_s} && a > {tmax_s}.wrapping_add(b) {{ return {tmax_s}; }}\n"
                f"    if b > {zero_s} && a < {tmin_s}.wrapping_add(b) {{ return {tmin_s}; }}\n"
                f"    return a.wrapping_sub(b);\n}}\n"
            ), ty
        return name, "rust", (
            f"fn {name}(a: {rt}, b: {rt}) -> {rt} {{\n"
            f"    if a < b {{ return {zero_s}; }}\n"
            f"    return a.wrapping_sub(b);\n}}\n"
        ), ty
    if method == "saturating_mul":
        if signed:
            return name, "rust", (
                f"fn {name}(a: {rt}, b: {rt}) -> {rt} {{\n"
                f"    if a == {zero_s} || b == {zero_s} {{ return {zero_s}; }}\n"
                f"    if (a == -1 && b == {tmin_s}) || (b == -1 && a == {tmin_s}) {{ return {tmax_s}; }}\n"
                f"    let r: {rt} = a.wrapping_mul(b);\n"
                f"    if r / b != a {{ if (a > {zero_s}) == (b > {zero_s}) {{ return {tmax_s}; }} else {{ return {tmin_s}; }} }}\n"
                f"    return r;\n}}\n"
            ), ty
        return name, "rust", (
            f"fn {name}(a: {rt}, b: {rt}) -> {rt} {{\n"
            f"    if a != {zero_s} && b > {tmax_s} / a {{ return {tmax_s}; }}\n"
            f"    return a.wrapping_mul(b);\n}}\n"
        ), ty
    if method == "div_euclid":
        if not signed:
            return name, "rust", f'fn {name}(a: {rt}, b: {rt}) -> {rt} {{ if b == {zero_s} {{ panic!("attempt to divide by zero"); }} return a / b; }}\n', ty
        return name, "rust", (
            f"fn {name}(a: {rt}, b: {rt}) -> {rt} {{\n"
            f'    if b == {zero_s} {{ panic!("attempt to divide by zero"); }}\n'
            f'    if a == {tmin_s} && b == -1 {{ panic!("attempt to divide with overflow"); }}\n'
            f"    let mut q: {rt} = a / b;\n"
            f"    let r: {rt} = a % b;\n"
            f"    if r < {zero_s} {{ if b > {zero_s} {{ q = q.wrapping_sub({one_s}); }} else {{ q = q.wrapping_add({one_s}); }} }}\n"
            f"    return q;\n}}\n"
        ), ty
    if method == "rem_euclid":
        if not signed:
            return name, "rust", f'fn {name}(a: {rt}, b: {rt}) -> {rt} {{ if b == {zero_s} {{ panic!("attempt to calculate the remainder with a divisor of zero"); }} return a % b; }}\n', ty
        return name, "rust", (
            f"fn {name}(a: {rt}, b: {rt}) -> {rt} {{\n"
            f'    if b == {zero_s} {{ panic!("attempt to calculate the remainder with a divisor of zero"); }}\n'
            f'    if a == {tmin_s} && b == -1 {{ panic!("attempt to calculate the remainder with overflow"); }}\n'
            f"    let mut r: {rt} = a % b;\n"
            f"    if r < {zero_s} {{ if b > {zero_s} {{ r = r.wrapping_add(b); }} else {{ r = r.wrapping_sub(b); }} }}\n"
            f"    return r;\n}}\n"
        ), ty
    if method == "abs_diff":
        un = "u32" if kind == "i32" else "u64" if kind == "i64" else kind
        return name, "rust", (
            f"fn {name}(a: {rt}, b: {rt}) -> {un} {{\n"
            f"    if a >= b {{ return (a as {un}).wrapping_sub(b as {un}); }}\n"
            f"    return (b as {un}).wrapping_sub(a as {un});\n}}\n"
        ), uty
    if method == "signum" and signed:
        return name, "rust", (
            f"fn {name}(a: {rt}) -> {rt} {{\n"
            f"    if a > {zero_s} {{ return {one_s}; }}\n"
            f"    if a < {zero_s} {{ return -1; }}\n"
            f"    return {zero_s};\n}}\n"
        ), ty
    if method in ("pow", "wrapping_pow", "saturating_pow"):
        if method == "pow":
            if signed:
                guard_mul = (
                    f"if acc != {zero_s} && b != {zero_s} {{\n"
                    f'    if (acc == -1 && b == {tmin_s}) || (b == -1 && acc == {tmin_s}) {{ panic!("attempt to multiply with overflow"); }}\n'
                    f"    let t: {rt} = acc.wrapping_mul(b);\n"
                    f'    if t / b != acc {{ panic!("attempt to multiply with overflow"); }}\n'
                    f"    acc = t;\n"
                    f"}} else {{ acc = {zero_s}; }}"
                )
                guard_sq = (
                    f"if b != {zero_s} {{\n"
                    f'    if b == -1 && b == {tmin_s} {{ panic!("attempt to multiply with overflow"); }}\n'
                    f"    let t2: {rt} = b.wrapping_mul(b);\n"
                    f'    if t2 / b != b {{ panic!("attempt to multiply with overflow"); }}\n'
                    f"    b = t2;\n"
                    f"}} else {{ b = {zero_s}; }}"
                )
            else:
                guard_mul = f'if acc != {zero_s} && b > {tmax_s} / acc {{ panic!("attempt to multiply with overflow"); }} acc = acc.wrapping_mul(b);'
                guard_sq = f'if b != {zero_s} && b > {tmax_s} / b {{ panic!("attempt to multiply with overflow"); }} b = b.wrapping_mul(b);'
            return name, "rust", (
                f"fn {name}(base: {rt}, mut exp: u32) -> {rt} {{\n"
                f"    let mut acc: {rt} = {one_s};\n"
                f"    let mut b: {rt} = base;\n"
                f"    while exp > 0u32 {{\n"
                f"        if (exp & 1u32) != 0u32 {{ {guard_mul} }}\n"
                f"        exp = exp >> 1u32;\n"
                f"        if exp > 0u32 {{ {guard_sq} }}\n"
                f"    }}\n"
                f"    return acc;\n}}\n"
            ), ty
        if method == "wrapping_pow":
            mul_expr, sq_expr = "acc.wrapping_mul(b)", "b.wrapping_mul(b)"
        else:
            sm_name = f"_um_rs_saturating_mul_{kind}"
            mul_expr, sq_expr = f"{sm_name}(acc, b)", f"{sm_name}(b, b)"
        return name, "rust", (
            f"fn {name}(base: {rt}, mut exp: u32) -> {rt} {{\n"
            f"    let mut acc: {rt} = {one_s};\n"
            f"    let mut b: {rt} = base;\n"
            f"    while exp > 0u32 {{\n"
            f"        if (exp & 1u32) != 0u32 {{ acc = {mul_expr}; }}\n"
            f"        exp = exp >> 1u32;\n"
            f"        if exp > 0u32 {{ b = {sq_expr}; }}\n"
            f"    }}\n"
            f"    return acc;\n}}\n"
        ), ty
    if method == "is_power_of_two" and not signed:
        return name, "rust", f"fn {name}(x: {rt}) -> bool {{ return x != {zero_s} && (x & x.wrapping_sub({one_s})) == {zero_s}; }}\n", N.T_BOOL
    if method == "next_power_of_two" and not signed:
        return name, "rust", (
            f"fn {name}(x: {rt}) -> {rt} {{\n"
            f"    if x <= {one_s} {{ return {one_s}; }}\n"
            f"    let lz: u32 = x.wrapping_sub({one_s}).leading_zeros();\n"
            f'    if lz == 0u32 {{ panic!("attempt to add with overflow"); }}\n'
            f"    return ({one_s} << ({bits}u32 - lz)) as {rt};\n}}\n"
        ), ty
    if method == "ilog2":
        cond = f"x <= {zero_s}" if signed else f"x == {zero_s}"
        return name, "rust", (
            f"fn {name}(x: {rt}) -> u32 {{\n"
            f'    if {cond} {{ panic!("argument of integer logarithm must be positive"); }}\n'
            f"    return ({bits - 1}u32).wrapping_sub(x.leading_zeros());\n}}\n"
        ), N.T_U32
    if method == "count_zeros":
        return name, "rust", f"fn {name}(x: {rt}) -> u32 {{ return ({bits}u32).wrapping_sub(x.count_ones()); }}\n", N.T_U32
    if method == "leading_ones":
        if kind == "u64":
            return name, "rust", f"fn {name}(x: u64) -> u32 {{ return (x ^ 18446744073709551615u64).leading_zeros(); }}\n", N.T_U32
        if kind == "i64":
            return name, "rust", f"fn {name}(x: i64) -> u32 {{ return (x ^ -1i64).leading_zeros(); }}\n", N.T_U32
        return name, "rust", f"fn {name}(x: {rt}) -> u32 {{ return ((x as u32) ^ {mask}u32).leading_zeros() - {32 - bits}u32; }}\n", N.T_U32
    if method == "trailing_ones":
        if kind == "u64":
            return name, "rust", f"fn {name}(x: u64) -> u32 {{ return (x ^ 18446744073709551615u64).trailing_zeros(); }}\n", N.T_U32
        if kind == "i64":
            return name, "rust", f"fn {name}(x: i64) -> u32 {{ return (x ^ -1i64).trailing_zeros(); }}\n", N.T_U32
        return name, "rust", f"fn {name}(x: {rt}) -> u32 {{ return (((x as u32) ^ {mask}u32) | {1 << bits}u32).trailing_zeros(); }}\n", N.T_U32
    if method == "reverse_bits":
        return name, "rust", (
            f"fn {name}(mut x: {rt}) -> {rt} {{\n"
            f"    let mut r: {rt} = {zero_s};\n"
            f"    let mut i: i32 = 0;\n"
            f"    while i < {bits} {{\n"
            f"        r = ((r << 1u32) | (x & {one_s})) as {rt};\n"
            f"        x = x >> 1u32;\n"
            f"        i = i.wrapping_add(1);\n"
            f"    }}\n"
            f"    return r;\n}}\n"
        ), ty
    raise ValueError(f"{_FAIL}method {method} of a {kind}")


def _make_checked_fn(mod: N.UIRModule, method: str, kind: str, created: dict[str, N.UIRFunc]) -> tuple[str, N.UIRType]:
    """Emit a ``checked_add/sub/mul/div/rem`` helper returning ``Option_<kind>``."""
    signed, _, _, _, ty, _ = _INT_META[kind]
    opt_name = _ensure_option_struct(mod, kind, ty)
    opt_ty = N.t_struct(opt_name)
    fname = f"_um_rs_{method}_{kind}"
    if fname in created or any(f.name == fname for f in mod.functions):
        return fname, opt_ty
    tmin = -(1 << 63) if kind == "i64" else -(1 << 31) if kind == "i32" else 0
    tmax = (1 << 64) - 1 if kind == "u64" else (1 << 32) - 1 if kind == "u32" else (1 << 63) - 1 if kind == "i64" else (1 << 31) - 1 if kind == "i32" else 65535 if kind == "u16" else 255
    a, b = N.Var("a", ty), N.Var("b", ty)
    zero, neg1 = N.Lit(ty, 0), N.Lit(ty, -1)
    lo_lit, hi_lit = N.Lit(ty, tmin), N.Lit(ty, tmax)
    none_ret = N.Return(N.NewStruct(opt_name, [N.Lit(N.T_BOOL, False), N.Lit(ty, 0)]))
    some_ret = lambda expr: N.Return(N.NewStruct(opt_name, [N.Lit(N.T_BOOL, True), expr]))
    wrap = lambda op: N.Cast(N.Intrinsic(f"wrap_{op}64", [a, b], N.T_I64), ty) if kind != "u64" else N.Intrinsic(f"wrap_{op}64", [a, b], N.T_U64)
    body: list[N.UIRStmt] = []
    if method == "checked_add":
        if signed:
            cond = N.Binary("||",
                            N.Binary("&&", N.Binary(">", b, zero, N.T_BOOL), N.Binary(">", a, N.Cast(N.Intrinsic("wrap_sub64", [hi_lit, b], N.T_I64), ty), N.T_BOOL), N.T_BOOL),
                            N.Binary("&&", N.Binary("<", b, zero, N.T_BOOL), N.Binary("<", a, N.Cast(N.Intrinsic("wrap_sub64", [lo_lit, b], N.T_I64), ty), N.T_BOOL), N.T_BOOL), N.T_BOOL)
        else:
            sub_expr = N.Intrinsic("wrap_sub64", [hi_lit, b], ty)
            if kind != "u64":
                sub_expr = N.Cast(sub_expr, ty)
            cond = N.Binary(">", a, sub_expr, N.T_BOOL)
        body = [N.If(cond, [none_ret], []), some_ret(wrap("add"))]
    elif method == "checked_sub":
        if signed:
            cond = N.Binary("||",
                            N.Binary("&&", N.Binary("<", b, zero, N.T_BOOL), N.Binary(">", a, N.Cast(N.Intrinsic("wrap_add64", [hi_lit, b], N.T_I64), ty), N.T_BOOL), N.T_BOOL),
                            N.Binary("&&", N.Binary(">", b, zero, N.T_BOOL), N.Binary("<", a, N.Cast(N.Intrinsic("wrap_add64", [lo_lit, b], N.T_I64), ty), N.T_BOOL), N.T_BOOL), N.T_BOOL)
        else:
            cond = N.Binary("<", a, b, N.T_BOOL)
        body = [N.If(cond, [none_ret], []), some_ret(wrap("sub"))]
    elif method == "checked_mul":
        if signed:
            min_neg = N.Binary("||",
                               N.Binary("&&", N.Binary("==", a, neg1, N.T_BOOL), N.Binary("==", b, lo_lit, N.T_BOOL), N.T_BOOL),
                               N.Binary("&&", N.Binary("==", b, neg1, N.T_BOOL), N.Binary("==", a, lo_lit, N.T_BOOL), N.T_BOOL), N.T_BOOL)
            r = N.Var("r", ty)
            body = [
                N.If(N.Binary("||", N.Binary("==", a, zero, N.T_BOOL), N.Binary("==", b, zero, N.T_BOOL), N.T_BOOL), [some_ret(zero)], []),
                N.If(min_neg, [none_ret], []),
                N.Decl("r", ty, wrap("mul")),
                N.If(N.Binary("!=", N.Binary("/", r, b, ty), a, N.T_BOOL), [none_ret], []),
                some_ret(r),
            ]
        else:
            cond = N.Binary("&&", N.Binary("!=", a, zero, N.T_BOOL), N.Binary(">", b, N.Binary("/", hi_lit, a, ty), N.T_BOOL), N.T_BOOL)
            body = [N.If(cond, [none_ret], []), some_ret(wrap("mul"))]
    elif method in ("checked_div", "checked_rem"):
        op = "/" if method == "checked_div" else "%"
        cond = N.Binary("==", b, zero, N.T_BOOL)
        if signed:
            cond = N.Binary("||", cond, N.Binary("&&", N.Binary("==", a, lo_lit, N.T_BOOL), N.Binary("==", b, neg1, N.T_BOOL), N.T_BOOL), N.T_BOOL)
        body = [N.If(cond, [none_ret], []), some_ret(N.Binary(op, a, b, ty))]
    created[fname] = N.UIRFunc(fname, [N.UIRParam("a", ty), N.UIRParam("b", ty)], opt_ty, body)
    return fname, opt_ty


def _make_parse_fn(mod: N.UIRModule, kind: str) -> None:
    """Emit ``_um_rust_parse_<kind>(s: &str) -> Result_<kind>_str`` matching Rust's strict ``str::parse``."""
    fname = f"_um_rust_parse_{kind}"
    if any(f.name == fname for f in mod.functions):
        return
    if kind == "f64":
        from universal_migrator.uir.frontends.rust_fe import parse_rust_to_uir
        from universal_migrator.uir.rust_words import PARSE_FLOAT
        from universal_migrator.uir.typecheck import infer_types

        name = "Result_f64_str"
        text = PARSE_FLOAT.replace("NAME", fname).replace("RESULT", name)
        made = parse_rust_to_uir(f"struct {name} {{ um_ok: bool, um_value: f64, um_error: String }}\n{text}\n")
        _rewrite(made.functions, lambda e: N.Intrinsic("str_to_float", e.args, N.T_F64) if isinstance(e, N.Call) and e.callee == "um_float_of"
                 else N.Intrinsic("bytes_copy", [e.receiver], N.T_BYTES) if isinstance(e, N.MethodCall) and e.method == "to_vec" else e)
        infer_types(made)
        if not any(s.name == name for s in mod.structs):
            mod.structs += made.structs
        mod.functions[:0] = made.functions
        return
    signed, _, tmin, tmax, ty, _ = _INT_META.get(kind, (False, 1, 0, 1, N.T_BOOL, N.T_BOOL))
    res_name = f"Result_{kind}_str"
    if not any(s.name == res_name for s in mod.structs):
        mod.structs.append(N.UIRStruct(
            name=res_name,
            fields=[N.UIRField("um_ok", N.T_BOOL), N.UIRField("um_value", ty), N.UIRField("um_error", N.T_STR)],
        ))
    res_ty = N.t_struct(res_name)
    s = N.Var("s", N.T_STR)
    ok_ret = lambda v: N.Return(N.NewStruct(res_name, [N.Lit(N.T_BOOL, True), v, N.Lit(N.T_STR, "")]))
    err_ret = lambda msg: N.Return(N.NewStruct(res_name, [N.Lit(N.T_BOOL, False), N.Lit(ty, False if kind == "bool" else 0), N.Lit(N.T_STR, msg)]))
    if kind == "bool":
        body: list[N.UIRStmt] = [
            N.If(N.Binary("==", s, N.Lit(N.T_STR, "true"), N.T_BOOL), [ok_ret(N.Lit(N.T_BOOL, True))], []),
            N.If(N.Binary("==", s, N.Lit(N.T_STR, "false"), N.T_BOOL), [ok_ret(N.Lit(N.T_BOOL, False))], []),
            err_ret("provided string was not `true` or `false`"),
        ]
        mod.functions.insert(0, N.UIRFunc(fname, [N.UIRParam("s", N.T_STR)], res_ty, body))
        return
    n_var, data = N.Var("n", N.T_I64), N.Var("data", N.T_BYTES)
    i_var = N.Var("i", N.T_I64)
    ch_var = N.Var("c", N.T_I64)
    neg_var = N.Var("neg", N.T_BOOL)
    if kind == "u64":
        # Strict unsigned 64-bit decimal parse using u64 wrapping arithmetic
        acc = N.Var("acc", N.T_U64)
        d_u = N.Var("d", N.T_U64)
        u_ten = N.Lit(N.T_U64, 10)
        u_max_div10 = N.Lit(N.T_U64, ((1 << 64) - 1) // 10)
        body = [
            N.Decl("data", N.T_BYTES, N.Intrinsic("str_to_bytes", [s], N.T_BYTES)),
            N.Decl("n", N.T_I64, N.Intrinsic("bytes_len", [data], N.T_I64)),
            N.If(N.Binary("==", n_var, N.Lit(N.T_I64, 0), N.T_BOOL), [err_ret("cannot parse integer from empty string")], []),
            N.Decl("i", N.T_I64, N.Lit(N.T_I64, 0)),
            N.If(N.Binary("==", N.Cast(N.Index(data, i_var, N.T_U8), N.T_I64), N.Lit(N.T_I64, 43), N.T_BOOL),
                 [N.Assign(i_var, N.Lit(N.T_I64, 1))], []),
            N.If(N.Binary(">=", i_var, n_var, N.T_BOOL), [err_ret("invalid digit found in string")], []),
            N.Decl("acc", N.T_U64, N.Lit(N.T_U64, 0)),
            N.While(N.Binary("<", i_var, n_var, N.T_BOOL), [
                N.Decl("c", N.T_I64, N.Cast(N.Index(data, i_var, N.T_U8), N.T_I64)),
                N.If(N.Binary("||", N.Binary("<", ch_var, N.Lit(N.T_I64, 48), N.T_BOOL), N.Binary(">", ch_var, N.Lit(N.T_I64, 57), N.T_BOOL), N.T_BOOL),
                     [err_ret("invalid digit found in string")], []),
                N.Decl("d", N.T_U64, N.Cast(N.Binary("-", ch_var, N.Lit(N.T_I64, 48), N.T_I64), N.T_U64)),
                N.If(N.Binary("||", N.Binary(">", acc, u_max_div10, N.T_BOOL),
                              N.Binary("&&", N.Binary("==", acc, u_max_div10, N.T_BOOL), N.Binary(">", d_u, N.Lit(N.T_U64, 5), N.T_BOOL), N.T_BOOL), N.T_BOOL),
                     [err_ret("number too large to fit in target type")], []),
                N.Assign(acc, N.Intrinsic("wrap_add64", [N.Intrinsic("wrap_mul64", [acc, u_ten], N.T_U64), d_u], N.T_U64)),
                N.AugAssign(i_var, "+", N.Lit(N.T_I64, 1)),
            ]),
            ok_ret(acc),
        ]
    else:
        # Accumulate negatively in i64 so i64::MIN (-9223372036854775808) never overflows
        acc_i = N.Var("acc", N.T_I64)
        d_i = N.Var("d", N.T_I64)
        least = N.Var("least", N.T_I64)
        min_div10 = N.Lit(N.T_I64, -(9223372036854775807 // 10))
        sign_stmts: list[N.UIRStmt] = [
            N.Decl("neg", N.T_BOOL, N.Lit(N.T_BOOL, False)),
            N.Decl("first", N.T_I64, N.Cast(N.Index(data, i_var, N.T_U8), N.T_I64)),
            N.If(N.Binary("==", N.Var("first", N.T_I64), N.Lit(N.T_I64, 43), N.T_BOOL), [N.Assign(i_var, N.Lit(N.T_I64, 1))], []),
        ]
        if signed:
            sign_stmts.append(N.If(N.Binary("==", N.Var("first", N.T_I64), N.Lit(N.T_I64, 45), N.T_BOOL), [N.Assign(neg_var, N.Lit(N.T_BOOL, True)), N.Assign(i_var, N.Lit(N.T_I64, 1))], []))
        body = [
            N.Decl("data", N.T_BYTES, N.Intrinsic("str_to_bytes", [s], N.T_BYTES)),
            N.Decl("n", N.T_I64, N.Intrinsic("bytes_len", [data], N.T_I64)),
            N.If(N.Binary("==", n_var, N.Lit(N.T_I64, 0), N.T_BOOL), [err_ret("cannot parse integer from empty string")], []),
            N.Decl("i", N.T_I64, N.Lit(N.T_I64, 0)),
            *sign_stmts,
            N.If(N.Binary(">=", i_var, n_var, N.T_BOOL), [err_ret("invalid digit found in string")], []),
            N.Decl("least", N.T_I64, N.Ternary(neg_var, N.Lit(N.T_I64, tmin), N.Lit(N.T_I64, -tmax), N.T_I64)),
            N.Decl("acc", N.T_I64, N.Lit(N.T_I64, 0)),
            N.While(N.Binary("<", i_var, n_var, N.T_BOOL), [
                N.Decl("c", N.T_I64, N.Cast(N.Index(data, i_var, N.T_U8), N.T_I64)),
                N.If(N.Binary("||", N.Binary("<", ch_var, N.Lit(N.T_I64, 48), N.T_BOOL), N.Binary(">", ch_var, N.Lit(N.T_I64, 57), N.T_BOOL), N.T_BOOL),
                     [err_ret("invalid digit found in string")], []),
                N.Decl("d", N.T_I64, N.Binary("-", ch_var, N.Lit(N.T_I64, 48), N.T_I64)),
                N.If(N.Binary("||", N.Binary("<", acc_i, min_div10, N.T_BOOL),
                              N.Binary("<", N.Binary("*", acc_i, N.Lit(N.T_I64, 10), N.T_I64), N.Binary("+", least, d_i, N.T_I64), N.T_BOOL), N.T_BOOL),
                     [N.If(neg_var, [err_ret("number too small to fit in target type")], [err_ret("number too large to fit in target type")])], []),
                N.Assign(acc_i, N.Binary("-", N.Binary("*", acc_i, N.Lit(N.T_I64, 10), N.T_I64), d_i, N.T_I64)),   # checked just before
                N.AugAssign(i_var, "+", N.Lit(N.T_I64, 1)),
            ]),
            N.Decl("res", N.T_I64, N.Ternary(neg_var, acc_i, N.Unary("-", acc_i, N.T_I64), N.T_I64)),
            ok_ret(N.Var("res", N.T_I64) if ty == N.T_I64 else N.Cast(N.Var("res", N.T_I64), ty)),
        ]
    mod.functions.insert(0, N.UIRFunc(fname, [N.UIRParam("s", N.T_STR)], res_ty, body))


_WIDTH_64_TO_32 = frozenset({
    "wrap_add64", "wrap_sub64", "wrap_mul64", "rotl64", "rotr64", "bswap64",
    "clz64", "ctz64", "popcount64",
})


def _narrow_rust_intrinsics(mod: N.UIRModule, loose: dict[int, object] | None = None) -> bool:
    """Specialize parse-time ``*64`` wrapping/bit intrinsics to the inferred operand width."""
    changed = False

    def fix(e):
        nonlocal changed
        if not isinstance(e, N.Intrinsic) or e.name not in _WIDTH_64_TO_32 or not e.args:
            return e
        src_ty = e.args[0].ty
        if src_ty.kind not in ("u8", "u16", "i32", "u32"):
            return e
        base = e.name[:-2]
        if base in ("clz", "ctz", "popcount"):
            e.name = f"{base}32"
            changed = True
            return e
        changed = True
        # Emit T_U32 (matching typecheck.py and java_emit.py) so Cast(..., src_ty) is never folded away.
        narrow = N.Intrinsic(f"{base}32", e.args, N.T_U32)
        return N.Cast(narrow, src_ty) if src_ty.kind in ("u8", "u16", "i32") else narrow

    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        _rewrite(part, fix)
        if loose:
            for d in walk(part):
                if (
                    isinstance(d, N.Decl)
                    and id(d) in loose
                    and d.init is not None
                    and d.ty == N.T_U64
                    and d.init.ty.kind in ("u8", "u16", "i32", "u32")
                ):
                    d.ty = d.init.ty
                    changed = True
    return changed


def _order_helper(kinds: list[str]) -> tuple[str, str]:
    """A stable merge sort of the positions of the items by their keys, the first list first."""
    name = "_um_order_" + "_".join(kinds)
    params = ", ".join(f"k{i}: &Vec<{k}>" for i, k in enumerate(kinds))
    steps = "".join(f"    if k{i}[y as usize] < k{i}[x as usize] {{ return true; }}\n    if k{i}[y as usize] > k{i}[x as usize] {{ return false; }}\n" for i in range(len(kinds)))
    given = ", ".join(f"k{i}" for i in range(len(kinds)))
    return name, (
        f"fn {name}_before({params}, y: i64, x: i64) -> bool {{\n{steps}    return false;\n}}\n"
        f"fn {name}({params}) -> Vec<i64> {{\n"
        "    let n: i64 = k0.len() as i64;\n    let mut a: Vec<i64> = Vec::new();\n    let mut i: i64 = 0;\n    while i < n { a.push(i); i += 1; }\n"
        "    let mut width: i64 = 1;\n    while width < n {\n        let mut b: Vec<i64> = Vec::new();\n        let mut lo: i64 = 0;\n        while lo < n {\n"
        "            let mut mid: i64 = lo + width;\n            if mid > n { mid = n; }\n            let mut hi: i64 = lo + width * 2;\n            if hi > n { hi = n; }\n"
        "            let mut l: i64 = lo;\n            let mut r: i64 = mid;\n            while l < mid || r < hi {\n"
        "                let mut right: bool = l >= mid;\n"
        f"                if l < mid && r < hi {{ right = {name}_before({given}, a[r as usize], a[l as usize]); }}\n"
        "                if right { b.push(a[r as usize]); r += 1; } else { b.push(a[l as usize]); l += 1; }\n"
        "            }\n            lo = hi;\n        }\n        a = b;\n        width = width * 2;\n    }\n    return a;\n}\n")


def settle_rust_numbers(mod: N.UIRModule, loose: dict[int, object] | None = None) -> None:
    """Lower Rust exact-width arithmetic/bit methods and ``str::parse`` helpers after type inference."""
    if mod.source_lang != "rust":
        return
    from universal_migrator.uir.frontends.rust_fe import parse_rust_to_uir
    from universal_migrator.uir.typecheck import infer_types

    # ``&[]`` for a parameter of bytes
    takes = {f.name: [p.ty for p in f.params] for f in mod.functions}
    for n in walk([mod.constants, mod.structs, mod.functions, mod.main_body]):
        if isinstance(n, N.Call) and n.callee in takes:
            n.args = [N.Intrinsic("bytes_new", [N.Lit(N.T_I64, 0)], N.T_BYTES) if ty == N.T_BYTES and isinstance(a, N.ListLit) and not a.items else a
                      for a, ty in zip(n.args, takes[n.callee], strict=True)] if len(n.args) == len(takes[n.callee]) else n.args

    # 1. Inject any str::parse helpers referenced during parsing.
    parse_kinds: set[str] = set()
    for n in walk([mod.constants, mod.structs, mod.functions, mod.main_body]):
        if isinstance(n, N.Call) and n.callee.startswith("_um_rust_parse_"):
            parse_kinds.add(n.callee[len("_um_rust_parse_"):])
    for kind in sorted(parse_kinds):
        _make_parse_fn(mod, kind)

    # 2. Rewrite Rust integer methods & narrow parse-time *64 intrinsics so chained widths propagate.
    helpers: dict[str, tuple[str, str]] = {}
    checked_created: dict[str, N.UIRFunc] = {}
    changed = bool(parse_kinds)

    def ensure_helper(method: str, kind: str) -> tuple[str, N.UIRType]:
        if method.startswith("checked_"):
            return _make_checked_fn(mod, method, kind, checked_created)
        if method == "saturating_pow":
            ensure_helper("saturating_mul", kind)
        name, lang, text, ret_ty = _rust_num_helper(method, kind)
        helpers.setdefault(name, (lang, text))
        return name, ret_ty

    for _ in range(5):
        pass_changed = _narrow_rust_intrinsics(mod, loose)
        if pass_changed:
            infer_types(mod)

        def rewrite_node(e):
            nonlocal pass_changed
            if isinstance(e, N.Call) and e.callee == "_um_rust_order":
                from universal_migrator.uir.library import item_type

                kinds = [item_type(a.ty).kind for a in e.args]
                if not set(kinds) <= _INT_META.keys():
                    return e
                name, text = _order_helper(kinds)
                helpers.setdefault(name, ("rust", text))
                pass_changed = True
                return N.Call(name, e.args, N.t_list(N.T_I64))
            if not isinstance(e, N.MethodCall) or e.method not in _RUST_NUM_METHODS:
                return e
            kind = e.receiver.ty.kind
            if kind not in _INT_META:
                return e
            arity = 0 if e.method in ("wrapping_neg", "wrapping_abs", "saturating_neg", "is_power_of_two", "next_power_of_two", "ilog2", "leading_ones", "trailing_ones", "count_zeros", "reverse_bits", "signum") else 1
            if len(e.args) != arity:
                return e
            if e.method in ("wrapping_abs", "saturating_neg", "signum") and not _INT_META[kind][0]:
                return e
            if e.method in ("is_power_of_two", "next_power_of_two") and _INT_META[kind][0]:
                return e
            fname, ret_ty = ensure_helper(e.method, kind)
            pass_changed = True
            return N.Call(fname, [e.receiver, *e.args], ret_ty)

        for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
            _rewrite(part, rewrite_node)
        if checked_created:
            existing = {f.name for f in mod.functions}
            to_add = [fn for name, fn in checked_created.items() if name not in existing]
            checked_created.clear()
            if to_add:
                mod.functions[:0] = to_add
        if not pass_changed:
            break
        changed = True
        if helpers:
            existing = {f.name for f in mod.functions}
            new_srcs = [(n, src) for n, (_, src) in sorted(helpers.items()) if n not in existing]
            if new_srcs:
                hmod = parse_rust_to_uir("".join(src for _, src in new_srcs))
                infer_types(hmod)
                _narrow_rust_intrinsics(hmod)
                infer_types(hmod)
                mod.functions[:0] = [f for f in hmod.functions if f.name not in existing]
        infer_types(mod)
    if changed and not helpers:
        infer_types(mod)

