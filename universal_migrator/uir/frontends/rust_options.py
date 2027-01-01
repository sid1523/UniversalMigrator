"""Rust's ``Option``, written with a record or with the question that it answers.

* ``if let Some(x) = map.get(k)``, ``while let Some(x) = stack.pop()`` and the same in ``match`` ask whether the item is there.
* A function, field or variable of the type ``Option<T>`` holds a record of whether there is a value, and the value.

``Some`` and ``None`` in a place whose type is not written down are refused.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from universal_migrator.uir import nodes as N
from universal_migrator.uir.closed import SCALARS, walk
from universal_migrator.uir.frontends.rust_tuples import (
    is_tuple,
    loop_over_tuples,
    scopes,
    split_tuples,
    type_from_use,
)

_FAIL = "source uses constructs this engine does not model: "
_ASKS = {"to_digit": 1, "get": 1, "get_mut": 1, "first": 0, "last": 0, "peek": 0, "front": 0, "back": 0, "pop": 0, "pop_back": 0, "pop_front": 0}
_SAME = ("as_ref", "as_mut", "as_deref", "cloned", "copied")
_CONTAINERS = {"Vec", "VecDeque", "HashMap", "BTreeMap", "vec", "["}
SOME, VALUE = "um_some", "um_value"


def _code(ty: N.UIRType) -> str:
    return "char" if ty.bits == N.T_LETTER.bits and ty.kind == "i64" else ty.name if ty.kind == "struct" else "_".join([ty.kind, *(_code(p) for p in ty.params)])


def _plain(e: Any) -> bool:
    return isinstance(e, (N.Var, N.Lit)) or (isinstance(e, N.FieldAccess) and _plain(e.receiver)) or (isinstance(e, N.Index) and _plain(e.receiver) and _plain(e.index))


class Options:
    """What the Rust frontend reads of these."""

    options: dict[str, N.UIRType]

    def words(self) -> list[str]:
        """The text of each token, without that of literals: ``'{'`` opens nothing."""
        return ["" if t.kind in ("STR", "CHAR", "BSTR", "BCHAR", "ISTR") else t.text for t in self.tokens]

    def find_options(self) -> None:
        texts = self._texts = self.words()
        self.options = {}
        self.in_order = {b for a, b, c in zip(texts, texts[1:], texts[2:]) if a == "struct" and c == "("}   # struct Metres(f64);
        self._own_fns = {b for a, b in zip(texts, texts[1:]) if a == "fn"}
        self.struct_names |= {b for a, b, c in zip(texts, texts[1:], texts[2:]) if a == "struct" and c in ("{", "(", ";")}   # also those further down

    def option_of(self, inner: N.UIRType) -> N.UIRType:
        inner = N.t_struct(self._impl_name) if inner == N.T_ANY and self._impl_name else inner
        if inner == N.T_ANY:
            return inner
        name = f"Option_{_code(inner)}"
        self.options[name] = inner
        return N.t_struct(name)

    def _container(self, e: Any, method: str) -> bool:
        """Whether this is a list or a map, by how the program declares its name."""
        if method not in self._own_fns or isinstance(e, N.Index):
            return True
        name = e.field_name if isinstance(e, N.FieldAccess) else getattr(e, "name", "")
        return any(t == name and self._texts[k + 1:k + 2] in ([":"], ["="]) and next((w for w in self._texts[k + 2:k + 12] if w not in ("&", "mut", "std", "::", "collections", "'a")), "") in _CONTAINERS for k, t in enumerate(self._texts))

    def lookup(self, e: Any) -> tuple[list, Any] | None:
        """(what comes before, the question) for ``map.get(k)`` and ``stack.pop()``."""
        while isinstance(e, N.MethodCall) and e.method in _SAME and not e.args:
            e = e.receiver
        if not (isinstance(e, N.MethodCall) and _ASKS.get(e.method) == len(e.args) and self._container(e.receiver, e.method)):
            return None
        if not _plain(e.receiver):
            raise ValueError(f"{_FAIL}{e.method} of something without a name in a pattern")
        first: list = []
        if e.args and not _plain(e.args[0]):
            held = self._fresh("key")
            first.append(N.Decl(held, N.T_ANY, e.args[0]))
            e.args[0] = N.Var(held)
        return first, e

    def asked(self, e: N.MethodCall) -> tuple[Any, Any]:
        """(whether it is there, the item)."""
        of = e.receiver
        if e.method == "to_digit":
            if not (isinstance(e.args[0], N.Lit) and e.args[0].value == 10):
                raise ValueError(f"{_FAIL}to_digit in another base than ten")
            return N.Intrinsic("char_is_digit", [deepcopy(of)], N.T_BOOL), N.Binary("-", N.Cast(deepcopy(of), N.T_U32), N.Lit(N.T_U32, 48), N.T_U32)
        there = N.MethodCall(deepcopy(of), "has item", deepcopy(e.args))
        if e.method in ("get", "get_mut"):
            item: Any = N.Index(deepcopy(of), deepcopy(e.args[0]))
        elif e.method in ("first", "front", "peek"):
            item = N.Index(deepcopy(of), N.Lit(N.T_I64, 0))
        else:
            item = N.MethodCall(deepcopy(of), {"pop": "pop there", "pop_back": "pop there", "pop_front": "pop_front there"}.get(e.method, "last there"), [])
            item.once = e.method.startswith("pop")
        return there, item

    def option_pattern(self, subject: Any) -> tuple[Any, list]:
        """``Some(x)`` and ``None``, where one of them stands."""
        some = self.pop().text == "Some"
        if isinstance(subject, N.MethodCall):
            test, item = self.asked(subject)
        else:
            test, item = N.FieldAccess(deepcopy(subject), SOME), N.FieldAccess(deepcopy(subject), VALUE)
        if not some:
            return N.Unary("!", test, N.T_BOOL), []
        once = getattr(item, "once", False)
        held = N.Var(self._fresh("taken")) if once else item
        whole, names = self._parts(test, {"0": held})
        if once:   # it is taken away one time, whatever the pattern makes of it
            if whole is not test:
                raise ValueError(f"{_FAIL}a pattern that looks into what it takes away")
            if len(names) == 1 and isinstance(names[0].init, N.Var) and names[0].init.name == held.name:
                names[0].init = item
            else:
                names = [N.Decl(held.name, N.T_ANY, item), *names]
        return whole, names


def settle_options(mod: N.UIRModule, options: dict[str, N.UIRType], lookups: Options) -> None:
    """Give every ``Some`` and ``None`` its type, and add the records."""
    fields: dict[str, set] = {}
    for s in mod.structs:
        for f in s.fields:
            fields.setdefault(f.name, set()).add(f.ty)
    by_struct = {s.name: s.fields for s in mod.structs}
    functions: dict[str, list] = {}
    everything = [*mod.functions, *(m for s in mod.structs for m in (*s.methods, *s.static_methods))]
    for f in everything:
        functions.setdefault(f.name, []).append([p.ty for p in f.params if p.name != "self"])

    tuples, results = lookups.tuples, lookups.result_fns

    def fill(e: Any, ty: Any) -> Any:
        if isinstance(e, N.TupleLit) and is_tuple(ty) and len(tuples[ty.name]) == len(e.items):
            return N.NewStruct(ty.name, [fill(i, t) for i, t in zip(e.items, tuples[ty.name], strict=True)])
        if isinstance(e, N.ListLit) and ty is not None and ty.kind == "list" and ty.params and ty.params[0].kind in ("struct", "list") and (e.items or e.ty != ty):
            e.items, e.elem_ty, e.ty = [fill(i, ty.params[0]) for i in e.items], ty.params[0], ty
            return e
        if isinstance(e, N.Ternary) and is_tuple(ty):
            e.then_expr, e.else_expr = fill(e.then_expr, ty), fill(e.else_expr, ty)
            return e
        if ty is None or ty.kind != "struct" or ty.name not in options:
            return e
        inner = options[ty.name]
        if isinstance(e, N.Call) and e.callee == "Some" and len(e.args) == 1:
            return N.NewStruct(ty.name, [N.Lit(N.T_BOOL, True), fill(e.args[0], inner)])
        if isinstance(e, N.Var) and e.name == "None":
            return N.NewStruct(ty.name, [N.Lit(N.T_BOOL, False), N.Intrinsic("rust_zero", [], inner)])
        if isinstance(e, N.Ternary):
            e.then_expr, e.else_expr = fill(e.then_expr, ty), fill(e.else_expr, ty)
        elif isinstance(e, N.MethodCall) and (found := lookups.lookup(e)) is not None:
            if found[0]:
                raise ValueError(f"{_FAIL}{found[1].method} with a key that is worked out, as an Option")
            there, item = lookups.asked(found[1])
            return N.Ternary(there, N.NewStruct(ty.name, [N.Lit(N.T_BOOL, True), item]), fill(N.Var("None"), ty), ty)
        return e

    for f, body in [*((f, f.body) for f in everything), (None, mod.main_body)]:
        known = {p.name: p.ty for p in f.params} if f else {}
        nodes = list(walk(body))
        known |= {d.name: d.ty for d in nodes if isinstance(d, N.Decl) and d.ty != N.T_ANY}
        wanted = results[id(f)][0] if id(f) in results else f.return_ty if f else None
        type_from_use(body, wanted, functions, options)
        env = scopes(body, {p.name: p.ty for p in f.params} if f else {}, {g.name: g.return_ty for g in mod.functions if id(g) not in results})

        def place(e: Any) -> Any:
            """What the thing that a loop goes over, or a method changes, was declared as."""
            while isinstance(e, N.MethodCall) and e.method in ("iter", "into_iter", "iter_mut", "clone") and not e.args:
                e = e.receiver
            if isinstance(e, N.Call):
                kinds = {g.return_ty for g in mod.functions if g.name == e.callee}
            elif isinstance(e, N.Var):
                return env.get(id(e), {}).get(e.name)   # noqa: B023
            elif isinstance(e, N.Index):
                of = place(e.receiver)
                if of is not None and getattr(e, "tuple_part", False):
                    return tuples[of.name][e.index.value] if is_tuple(of) and e.index.value < len(tuples[of.name]) else None
                return of.params[-1] if of is not None and of.kind in ("list", "dict") and of.params else None
            elif isinstance(e, N.MethodCall):
                kinds = {m.return_ty for s in mod.structs for m in s.methods if m.name == e.method and id(m) not in results}
            else:
                kinds = fields.get(e.field_name, set()) if isinstance(e, N.FieldAccess) else set()
            return next(iter(kinds)) if len(kinds) == 1 else None

        def ended(e: Any) -> Any:
            """``Ok`` and ``Err`` of the value of a function."""
            if isinstance(e, N.Ternary):
                e.then_expr, e.else_expr = ended(e.then_expr), ended(e.else_expr)
            elif isinstance(e, N.Call) and e.callee in ("Ok", "Err") and len(e.args) == 1:
                e.args = [fill(e.args[0], results[id(f)][e.callee == "Err"])]   # noqa: B023
            return e

        for n in nodes:
            if isinstance(n, N.ForEach):
                loop_over_tuples(n, place(n.iterable))
            if isinstance(n, N.Binary) and n.op in ("==", "!=", "<", "<=", ">", ">="):
                if (ty := place(n.left)) is not None:
                    n.right = fill(n.right, ty)
                elif (ty := place(n.right)) is not None:
                    n.left = fill(n.left, ty)
            if isinstance(n, N.MethodCall) and n.args and (ty := place(n.receiver)) is not None:
                if ty.kind == "list" and ty.params and n.method in ("push", "push_back", "push_front", "insert", "contains"):
                    n.args[-1] = fill(n.args[-1], ty.params[0])
                elif ty.kind == "dict" and len(ty.params) == 2 and n.method == "insert":
                    n.args[-1] = fill(n.args[-1], ty.params[1])
            if isinstance(n, N.Return) and n.value is not None and id(f) in results:
                n.value = ended(n.value)
            elif isinstance(n, N.Return) and n.value is not None and f is not None:
                n.value = fill(n.value, f.return_ty)
            elif isinstance(n, N.Decl) and n.init is not None:
                n.init = fill(n.init, n.ty)
            elif isinstance(n, N.Assign):
                at = n.target
                kinds = fields.get(at.field_name, set()) if isinstance(at, N.FieldAccess) else {known.get(at.name)} if isinstance(at, N.Var) else set()
                n.value = fill(n.value, next(iter(kinds))) if len(kinds) == 1 else n.value
            elif isinstance(n, N.NewStruct):
                shape = by_struct.get(n.struct_name, ())
                n.args = [fill(a, p.ty) for a, p in zip(n.args, shape)] if len(n.args) == len(shape) else n.args
                for p in shape:
                    if p.name in n.named_args:
                        n.named_args[p.name] = fill(n.named_args[p.name], p.ty)
            elif isinstance(n, (N.Call, N.MethodCall, N.StaticCall)):
                kinds = functions.get(n.callee if isinstance(n, N.Call) else n.method, [])
                if len(kinds) == 1 and len(kinds[0]) == len(n.args):
                    n.args = [fill(a, ty) for a, ty in zip(n.args, kinds[0])]
    for body in [*(f.body for f in everything), mod.main_body]:
        split_tuples(body)
    for name, kinds in tuples.items():
        mod.structs.append(N.UIRStruct(name=name, fields=[N.UIRField(f"um_{k}", ty) for k, ty in enumerate(kinds)]))
        mod.structs[-1].copies = all(ty.kind in SCALARS for ty in kinds)
    for n in walk([mod.structs, mod.functions, mod.main_body, mod.constants]):
        if isinstance(n, (N.TupleLit, N.Call, N.Var)):
            break   # rust_library.py settles those that have no type here

    no = N.T_BOOL
    for name, inner in options.items():
        me = N.Var("self", N.t_struct(name))

        def has() -> N.FieldAccess:
            return N.FieldAccess(deepcopy(me), SOME, no)   # noqa: B023

        def value(inner=inner) -> N.FieldAccess:
            return N.FieldAccess(deepcopy(me), VALUE, inner)   # noqa: B023

        def method(called: str, params: list, ty: N.UIRType, body: list) -> N.UIRFunc:
            return N.UIRFunc(called, [N.UIRParam("self", N.t_struct(name)), *params], ty, body)   # noqa: B023

        def stop(text: Any) -> N.If:
            return N.If(N.Unary("!", has(), no), [N.Throw("RuntimeError", text)], [])   # noqa: B023

        record = N.UIRStruct(name=name, fields=[N.UIRField(SOME, no), N.UIRField(VALUE, inner)])
        used = {n.method for n in walk([mod.structs, mod.functions, mod.main_body]) if isinstance(n, N.MethodCall)}
        made = [method("is_some", [], no, [N.Return(has())]), method("is_none", [], no, [N.Return(N.Unary("!", has(), no))]),
                method("unwrap", [], inner, [stop(N.Lit(N.T_STR, "called `Option::unwrap()` on a `None` value")), N.Return(value())]),
                method("expect", [N.UIRParam("why", N.T_STR)], inner, [stop(N.Var("why", N.T_STR)), N.Return(value())]),
                method("unwrap_or", [N.UIRParam("other", inner)], inner, [N.If(has(), [N.Return(value())], []), N.Return(N.Var("other", inner))])]
        record.methods = [m for m in made if m.name in used]
        if "in debug" in used and ((inner.is_int and inner.bits != N.T_LETTER.bits) or inner == no):
            shown = N.Binary("+", N.Binary("+", N.Lit(N.T_STR, "Some("), N.Cast(value(), N.T_STR), N.T_STR), N.Lit(N.T_STR, ")"), N.T_STR)
            record.methods.append(method("um_debug", [], N.T_STR, [N.If(has(), [N.Return(shown)], []), N.Return(N.Lit(N.T_STR, "None"))]))
        record.copies = inner.kind in SCALARS
        mod.structs.append(record)
