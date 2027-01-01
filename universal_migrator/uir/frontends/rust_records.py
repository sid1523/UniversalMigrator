"""Rust records: fields by name in any order, ``..base``, and the ``default()`` that ``#[derive(Default)]`` writes."""
from __future__ import annotations

from copy import deepcopy

from universal_migrator.uir import nodes as N
from universal_migrator.uir.closed import walk

_NO_EFFECT = {"to_string", "to_owned", "clone", "into", "len", "is_empty", "to_vec", "as_str", "trim", "to_lowercase", "to_uppercase", "abs", "sqrt", "min", "max", "cloned", "as_ref"}


def _acts(e: N.UIRExpr) -> bool:
    """Whether working this out may change something, stop the program or print."""
    return any((isinstance(n, N.MethodCall) and n.method not in _NO_EFFECT) or isinstance(n, (N.Call, N.Index, N.Intrinsic))
               or (isinstance(n, N.StaticCall) and n.method not in ("new", "from", "default", "with_capacity")) for n in walk(e))


class Records:
    def fields_of(self, name: str) -> list[str] | None:
        """The fields in the order in which the struct lists them; it may stand further down in the file."""
        known = self.__dict__.setdefault("_orders", {})
        if name not in known:
            known[name] = None
            texts = [t.text for t in self.tokens]
            at = next((k for k in range(len(texts) - 2) if texts[k] == "struct" and texts[k + 1] == name and texts[k + 2] in ("{", "<", "where")), None)
            if at is not None:
                while texts[at] not in ("{", ";", "("):
                    at += 1
                if texts[at] == "{":
                    depth, found = 0, []
                    for k in range(at, len(texts)):
                        depth += (texts[k] in ("{", "(", "[", "<")) + 2 * (texts[k] == "<<") - (texts[k] in ("}", ")", "]", ">")) - 2 * (texts[k] == ">>") - 3 * (texts[k] == ">>>")
                        if depth == 0:
                            break
                        if depth == 1 and texts[k + 1] == ":" and texts[k] not in (":", "::"):
                            found.append(texts[k])
                    known[name] = found
        return known[name]

    def with_fields(self, name: str, told: list[str], values: list, rest: N.UIRExpr | None) -> N.UIRExpr:
        order = self.fields_of(name)
        if isinstance(rest, N.StaticCall) and rest.owner == "Default" and rest.method == "default" and not rest.args:
            rest.owner = name
        if len(told) != len(values):
            return self.unparsed("a struct with parts that have no name")
        if order is None:   # it is declared in another file
            return N.NewStruct(name, values) if rest is None and len(values) < 2 else self.unparsed(f"the fields of {name}, which is not declared here")
        if len(set(told)) != len(told) or not set(told) <= set(order) or (rest is None and len(told) != len(order)):
            return self.unparsed(f"fields that {name} does not have")
        if rest is None and told == order:
            return N.NewStruct(name, values)
        held = []   # worked out in the order in which they are written
        if len(values) + (rest is not None) > 1 and any(map(_acts, [*values, *([rest] if rest is not None else [])])):
            for k, v in enumerate(values):
                if _acts(v) or any(isinstance(n, N.Var) for n in walk(v)):
                    values[k] = N.Var(self._fresh("field"))
                    held.append(N.Decl(values[k].name, N.T_ANY, v))
                    held[-1].of_field = (name, told[k])
        if rest is not None and not isinstance(rest, N.Var):
            whole = N.Var(self._fresh("rest"))
            held.append(N.Decl(whole.name, N.t_struct(name), rest))
            rest = whole
        self._pending_stmts.extend(held)
        given = dict(zip(told, values, strict=True))
        return N.NewStruct(name, [given[f] if f in given else N.FieldAccess(deepcopy(rest), f) for f in order])

    def held_fields(self, mod: N.UIRModule) -> None:
        """The values that were put before a struct are of the types of its fields."""
        kinds = {(s.name, f.name): f.ty for s in mod.structs for f in s.fields}
        for part in (mod.functions, mod.structs, mod.main_body):
            for n in walk(part):
                if isinstance(n, N.Decl) and hasattr(n, "of_field"):
                    n.ty = kinds.get(n.of_field, n.ty)

    def derived_default(self, st: N.UIRStruct, plain: bool) -> None:
        """``fn default() -> Self`` of a struct that derives it. ``plain``: no field is an array of a fixed length."""
        if "Default" not in getattr(st, "derives", ()) or any(m.name == "default" for m in (*st.methods, *st.static_methods)) or not plain:
            return
        values = [self._default_of(f.ty) for f in st.fields]
        if None not in values:
            st.static_methods.append(N.UIRFunc("default", [], N.t_struct(st.name), [N.Return(N.NewStruct(st.name, values))]))

    def _default_of(self, ty: N.UIRType) -> N.UIRExpr | None:
        if ty.is_int or ty.kind in ("f64", "bool", "str"):
            return N.Lit(ty, {"f64": 0.0, "bool": False, "str": ""}.get(ty.kind, 0))
        if ty.kind == "list" and ty.params:
            made = N.ListLit(ty.params[0], [])
        elif ty.kind == "dict" and len(ty.params) == 2:
            made = N.DictLit(*ty.params, [])
        elif ty.kind == "struct" and ty.name.startswith("Option_"):
            return N.Var("None")
        elif ty.kind == "struct" and ty.name in self.struct_names:
            return N.StaticCall(ty.name, "default", [])
        else:
            return None
        made.ty = ty
        return made

    def split_at(self, whole: N.UIRExpr, at: N.UIRExpr) -> N.UIRExpr | None:
        """``v.split_at(n)`` as the two parts."""
        if _acts(whole) or not isinstance(whole, (N.Var, N.FieldAccess)):
            return None
        if not isinstance(at, (N.Lit, N.Var)):
            held = N.Var(self._fresh("at"))
            self._pending_stmts.append(N.Decl(held.name, N.T_ANY, at))
            at = held
        return N.TupleLit([self.part_of(deepcopy(whole), None, deepcopy(at), False), self.part_of(deepcopy(whole), deepcopy(at), None, False)])

    def compared(self, e: N.UIRExpr) -> N.UIRExpr:
        """``a.cmp(&b)`` as the Ordering that it gives."""
        if isinstance(e, N.MethodCall) and e.method == "cmp" and len(e.args) == 1 and "cmp" not in self._own_fns:
            a, b = e.receiver, e.args[0]
            if any(isinstance(n, (N.Call, N.StaticCall, N.Intrinsic)) or (isinstance(n, N.MethodCall) and n.method not in _NO_EFFECT) for x in (a, b) for n in walk(x)):
                raise ValueError("source uses constructs this engine does not model: cmp of something that is worked out")

            def told(way: str) -> N.UIRExpr:
                if "Ordering" not in self.data_enums:
                    return N.FieldAccess(N.Var("Ordering"), way)
                one = N.NewStruct("Ordering", [N.Lit(N.T_I64, self.data_enums["Ordering"][way][0])])
                one.unit = True
                return one

            made = N.Ternary(N.Binary("<", a, b, N.T_BOOL), told("Less"), N.Ternary(N.Binary(">", deepcopy(a), deepcopy(b), N.T_BOOL), told("Greater"), told("Equal")))
            made.of_cmp = True
            return made
        if isinstance(e, N.MethodCall) and e.method == "reverse" and not e.args and getattr(e.receiver, "of_cmp", False):
            made = e.receiver
            made.then_expr, made.else_expr.then_expr = made.else_expr.then_expr, made.then_expr
            return made
        return self.of_maths(e)

    @staticmethod
    def of_maths(e: N.UIRExpr) -> N.UIRExpr:
        if isinstance(e, N.Call) and e.callee.startswith("_um_f_"):
            return N.Intrinsic(e.callee[len("_um_f_"):], e.args, N.T_F64)
        return e
