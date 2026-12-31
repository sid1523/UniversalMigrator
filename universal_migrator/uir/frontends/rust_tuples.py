"""Tuples of Rust, written as records.

Each tuple type that the program writes down becomes a record with the fields ``um_0``, ``um_1`` and so on. A tuple gets its type
from where it goes (``settle_options`` fills it in), and one whose type nothing says is refused. ``p.0`` stays an index until the
types are known, and is then the field.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from universal_migrator.uir import nodes as N
from universal_migrator.uir.closed import _rewrite, walk

_FAIL = "source uses constructs this engine does not model: "
PREFIX = "Tuple_"


def part(of: Any, at: int) -> Any:
    """``of.0``"""
    if isinstance(of, N.TupleLit):
        return of.items[at]
    made = N.Index(of, N.Lit(N.T_I64, at))
    made.tuple_part = True
    return made


def is_tuple(ty: Any) -> bool:
    return ty is not None and ty.kind == "struct" and ty.name.startswith(PREFIX)


class Tuples:
    """Part of the parser of Rust."""

    def tuple_type(self) -> N.UIRType:
        """``(A, B)``, where the bracket stands."""
        from universal_migrator.uir.frontends.rust_options import _code

        saved, kinds, commas = self.i, [], 0
        self.need("(")
        while self.peek() != ")":
            ty = self.try_parse_type()
            if ty is None or ty in (N.T_ANY, N.T_VOID) or N.T_ANY in ty.params:
                self.i = saved
                self.skip_balanced("(", ")")
                return N.T_ANY
            kinds.append(ty)
            if not self.take(","):
                break
            commas += 1
        if self.peek() != ")":
            self.i = saved
            self.skip_balanced("(", ")")
            return N.T_ANY
        self.pop()
        if not commas:   # (T) is T
            return kinds[0]
        name = PREFIX + "_".join(map(_code, kinds))
        if self.tuples.setdefault(name, kinds) != kinds:
            raise ValueError(f"{_FAIL}two tuple types that are both called {name}")
        return N.t_struct(name)

    def tuple_names(self) -> list | None:
        """``(a, mut b, _, (c, d))`` as a tree of names. None, and nothing read, for another pattern."""
        saved, names = self.i, []
        self.need("(")
        while not self.take(")"):
            while self.take("mut") or self.take("ref") or self.take("&"):
                pass
            if self.peek() == "(":
                inner = self.tuple_names()
                if inner is None:
                    self.i = saved
                    return None
                names.append(inner)
            elif self.peek_kind() == "IDENT" and self.peek(1) in (",", ")"):
                names.append(self.pop().text)
            else:
                self.i = saved
                return None
            if not self.take(",") and self.peek() != ")":
                self.i = saved
                return None
        return names

    def taken_apart(self, names: list, of: Any) -> list:
        out: list = []
        for at, name in enumerate(names):
            if isinstance(name, list):
                out += self.taken_apart(name, part(of, at))
            elif name != "_":
                out.append(N.Decl(name, N.T_ANY, part(deepcopy(of), at)))
        return out

    def let_tuple(self) -> list | None:
        """``let (a, b) = value;``, where the bracket stands."""
        saved = self.i
        names = self.tuple_names()
        ty = N.T_ANY
        if names is not None and self.take(":"):
            ty = self.try_parse_type() or N.T_ANY
        if names is None or not self.take("="):
            self.i = saved
            return None
        whole = self._fresh("whole")
        if self.peek() in ("match", "if"):
            return [*self.value_of(whole, ty), *self.taken_apart(names, N.Var(whole))]
        value = self.parse_expr()
        if isinstance(value, N.Var) and value.name != "None" and value.name not in str(names):
            self.take(";")
            return self.taken_apart(names, value)
        if self.peek() == "else":
            self.i = saved
            self._drain_pending()
            return None
        self.take(";")
        if isinstance(value, N.TupleLit) and len(value.items) == len(names) and ty == N.T_ANY:   # let (a, b) = (b, a);
            held = [self._fresh("part") for _ in names]
            return [*self._drain_pending(), *(N.Decl(h, i.ty, i) for h, i in zip(held, value.items, strict=True)),
                    *(d for h, n in zip(held, names, strict=True) for d in (self.taken_apart(n, N.Var(h)) if isinstance(n, list) else [N.Decl(n, N.T_ANY, N.Var(h))] if n != "_" else []))]
        return [*self._drain_pending(), N.Decl(whole, ty, value), *self.taken_apart(names, N.Var(whole))]

    def _pairs_loop(self, names: list[str], over: Any, body: list, by_reference: bool = False) -> N.ForEach:
        if len(names) == 2 and not self._of_pairs(over):
            made = super()._pairs_loop(names, over, body, by_reference)
            made.pairs = sum(n != "_" for n in names)
            return made
        whole = self._fresh("whole")
        return N.ForEach(whole, N.T_ANY, over, [*self.taken_apart(names, N.Var(whole)), *body])


    @staticmethod
    def _of_pairs(over: Any) -> bool:
        """Whether this chain gives pairs, whatever it goes over."""
        while isinstance(over, N.MethodCall) and over.method in ("filter", "rev", "skip", "take", "step_by", "cloned", "copied", "iter", "into_iter", "take_while", "skip_while", "chain"):
            over = over.receiver
        return isinstance(over, N.MethodCall) and over.method in ("values", "into_values", "keys", "into_keys", "zip", "map", "enumerate", "char_indices", "filter_map", "flat_map", "windows", "chunks")


def loop_over_tuples(loop: N.ForEach, ty: Any) -> None:
    """A loop over pairs that turns out to go over a list."""
    if getattr(loop, "pairs", None) is None or ty is None or ty.kind != "list" or not ty.params or not is_tuple(ty.params[0]):
        return
    for d in loop.body[:loop.pairs]:
        d.init = part(d.init.receiver, d.init.method == "getValue" and 1 or 0)


def scopes(body: list, given: dict, functions: dict) -> dict[int, dict]:
    """For each node, the declared types of the names that it can see. None for a name whose type is not written down."""
    from universal_migrator.uir.steps import _inner

    seen: dict[int, dict] = {}

    def block(stmts: list, env: dict) -> None:
        env = dict(env)
        for st in stmts:
            here = dict(env)
            for n in walk(st):
                seen[id(n)] = here
            inside = {**here, st.var: None} if isinstance(st, (N.ForEach, N.ForRange)) else here
            for inner in _inner(st):
                block(inner, inside)
            if isinstance(st, N.Decl):
                ty = st.ty if st.ty != N.T_ANY else functions.get(st.init.callee) if isinstance(st.init, N.Call) else None
                env[st.name] = None if ty == N.T_ANY else ty

    block(body, given)
    return seen


def _after(body: list, test: Any):
    """(declaration, the statements of its block after it) for each declaration that passes the test."""
    blocks = [body, *(v for n in walk(body) for v in vars(n).values() if isinstance(v, list) and v and isinstance(v[0], N.UIRStmt))]
    for stmts in blocks:
        for i, d in enumerate(stmts):
            if isinstance(d, N.Decl) and d.ty in (N.T_ANY, getattr(d.init, "ty", None)) and test(d.init):
                rest = stmts[i + 1:]
                hidden = any(d.name in (getattr(n, "name", None), getattr(n, "var", None), getattr(n, "index_var", None)) for n in walk(rest) if isinstance(n, (N.Decl, N.ForEach, N.ForRange)))
                yield d, stmts, rest, hidden


def type_from_use(body: list, wanted: Any, functions: dict, options: dict) -> None:
    """``let mut out = Vec::new(); ... out`` at the end, and ``let a = (1, 2); f(a)``."""
    for d, _, rest, hidden in _after(body, lambda e: isinstance(e, N.TupleLit) or (isinstance(e, N.ListLit) and not e.items)):
        found = set()
        for n in walk(rest) if not hidden else ():
            if isinstance(n, N.Return) and wanted is not None:
                value, ty = n.value, wanted
                while isinstance(value, N.Call) and value.callee in ("Ok", "Some") and len(value.args) == 1 and ty is not None:
                    value, ty = value.args[0], ty if value.callee == "Ok" else options.get(ty.name)
                if isinstance(value, N.Var) and value.name == d.name and ty is not None:
                    found.add(ty)
            if isinstance(n, (N.Call, N.MethodCall, N.StaticCall)):
                kinds = functions.get(n.callee if isinstance(n, N.Call) else n.method, [])
                if len(kinds) == 1 and len(kinds[0]) == len(n.args):
                    found |= {ty for a, ty in zip(n.args, kinds[0], strict=True) if isinstance(a, N.Var) and a.name == d.name}
        if len(found) != 1:
            continue
        ty = found.pop()
        if isinstance(d.init, N.TupleLit) and is_tuple(ty):
            d.ty = ty
        elif isinstance(d.init, N.ListLit) and ty.kind == "list" and ty.params and is_tuple(ty.params[0]):
            d.ty = d.init.ty = ty
            d.init.elem_ty = ty.params[0]


def split_tuples(body: list) -> None:
    """``let p = (a, b);`` of which only ``p.0`` and ``p.1`` are used: a variable for each."""
    for d, stmts, rest, hidden in list(_after(body, lambda e: isinstance(e, N.TupleLit))):
        nodes = list(walk(rest))
        uses = [n for n in nodes if isinstance(n, N.Var) and n.name == d.name]
        parts = {id(n.receiver): n for n in nodes if isinstance(n, N.Index) and getattr(n, "tuple_part", False)}
        if hidden or any(id(u) not in parts for u in uses):
            continue   # rust_library finds it from the types of the parts, or refuses it
        found = {id(parts[id(u)]) for u in uses}
        names = [f"{d.name}_um_{k}" for k in range(len(d.init.items))]
        _rewrite(rest, lambda e: N.Var(names[e.index.value]) if id(e) in found else e)   # noqa: B023
        at = next(i for i, st in enumerate(stmts) if st is d)
        stmts[at:] = [*(N.Decl(n, v.ty, v) for n, v in zip(names, d.init.items, strict=True)), *rest]


def settle_tuples(mod: N.UIRModule, last: bool = True) -> None:
    """``p.0`` as a field, once the types are known."""
    if mod.source_lang != "rust":
        return

    in_order = {s.name for s in mod.structs if getattr(s, "in_order", False)}

    def change(e: Any) -> Any:
        if isinstance(e, N.Index) and getattr(e, "tuple_part", False):
            if is_tuple(e.receiver.ty) or e.receiver.ty.name in in_order:
                return N.FieldAccess(e.receiver, f"um_{e.index.value}", e.ty)
            if last and e.receiver.ty.kind != "struct":
                raise ValueError(f"{_FAIL}a part of a tuple whose type is not known")
        return e

    for area in (mod.constants, mod.structs, mod.functions, mod.main_body):
        _rewrite(area, change)
