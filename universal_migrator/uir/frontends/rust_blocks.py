"""Labels on loops, loops that give a value, and closures with a body of statements, for the Rust frontend.

``break 'outer`` out of an inner loop sets a flag, leaves the inner loop, and the flag is asked right after it. A closure with statements becomes a
function of its own. What it uses from outside is passed in, so one that changes something outside is refused.
"""
from __future__ import annotations

from copy import copy
from typing import Any

from universal_migrator.uir import nodes as N
from universal_migrator.uir.closed import walk
from universal_migrator.uir.steps import _inner

_FAIL = "source uses constructs this engine does not model: "
_LOOPS = (N.While, N.DoWhile, N.ForEach, N.ForRange)
_CHANGING = {"push", "push_str", "push_back", "push_front", "pop", "pop_back", "pop_front", "insert", "remove", "clear", "extend", "append", "truncate", "retain", "sort", "sort_by", "sort_unstable", "reverse", "drain",
             "swap", "dedup", "entry", "iter_mut", "get_mut", "values_mut", "as_mut", "take", "replace", "sort_by_key", "resize", "fill"}


def _names(p: Any) -> list[str]:
    return [n for x in p for n in _names(x)] if isinstance(p, list) else [p]


def leave_loops(loop: N.UIRStmt, label: str, fresh: Any) -> list:
    """The labelled loop, with its ``break 'label`` and ``continue 'label`` written without labels."""
    flags: dict[type, str] = {}

    def settle(body: list, inside: bool) -> set:
        used: set = set()
        i = 0
        while i < len(body):
            st = body[i]
            if isinstance(st, (N.Break, N.Continue)) and getattr(st, "label", None) == label:
                kind = type(st)
                if inside:
                    flags.setdefault(kind, fresh("leave" if kind is N.Break else "again"))
                    left = N.Break()
                    body[i:i + 1] = [N.Assign(N.Var(flags[kind], N.T_BOOL), N.Lit(N.T_BOOL, True)), left]
                    used.add(kind)
                    i += 1
                else:
                    st.label = None
            elif isinstance(st, _LOOPS):
                below = set().union(*(settle(part, True) for part in _inner(st)))
                for kind in sorted(below, key=lambda k: k.__name__):
                    flag = N.Var(flags[kind], N.T_BOOL)
                    then = [N.Break()] if inside or kind is N.Break else [N.Assign(copy(flag), N.Lit(N.T_BOOL, False)), N.Continue()]
                    body.insert(i + 1, N.If(flag, then, []))
                    i += 1
                used |= below
            else:
                used |= set().union(*(settle(part, inside) for part in _inner(st)))
            i += 1
        return used

    for part in _inner(loop):
        settle(part, False)
    return [*(N.Decl(name, N.T_BOOL, N.Lit(N.T_BOOL, False)) for name in flags.values()), loop]


def give_values(loop: N.UIRStmt, name: str, ty: N.UIRType) -> None:
    """``break value`` of ``let name = loop { .. };``"""
    def settle(body: list) -> None:
        i = 0
        while i < len(body):
            st = body[i]
            if isinstance(st, N.Break) and (value := getattr(st, "value", None)) is not None:
                body.insert(i, N.Assign(N.Var(name, ty), value))
                st.value = None
                i += 1
            elif not isinstance(st, _LOOPS):
                for part in _inner(st):
                    settle(part)
            i += 1

    for part in _inner(loop):
        settle(part)


class Blocks:
    """Part of the parser of Rust."""

    def settle_blocks(self, mod: N.UIRModule) -> None:
        """Add the functions that closures became: a closure that was read more than once has only one that is called."""
        waiting = {f.name: f for f in self.lifted}
        search: list = [mod.functions, mod.structs, mod.main_body, mod.constants]
        while search:
            for n in walk(search.pop()):
                if isinstance(n, N.Break) and getattr(n, "label", None):
                    raise ValueError(f"{_FAIL}a break out of a block that is not a loop")
                if isinstance(n, N.Break) and getattr(n, "value", None) is not None:
                    raise ValueError(f"{_FAIL}a loop whose value is used where it stands")
                if isinstance(n, N.Call) and n.callee in waiting:
                    f = waiting.pop(n.callee)
                    mod.functions.append(f)
                    search.append(f.body)

    def ordered(self, st: N.UIRStruct, fn: N.UIRFunc) -> None:
        """``impl Ord``: the fields that ``cmp`` compares, each with whether it is turned round."""
        from universal_migrator.uir.frontends.rust_chains import _compared

        value = fn.body[0].value if len(fn.body) == 1 and isinstance(fn.body[0], N.Return) else None
        if isinstance(value, N.Call) and value.callee == "Some" and len(value.args) == 1:
            value = value.args[0]
        if isinstance(value, N.MethodCall) and value.method == "cmp" and isinstance(value.receiver, N.Var) and value.receiver.name == "self":
            return   # partial_cmp by cmp
        keys = _compared([p.name for p in fn.params], value, "um_one") if value is not None and len(fn.params) == 2 else None

        def path(e: Any) -> str:
            if isinstance(e, N.Var):
                return ""
            if not isinstance(e, N.FieldAccess):
                raise ValueError(f"{_FAIL}a cmp of something else than fields")
            return f"{path(e.receiver)}.{e.field_name}"

        if keys is None:
            st.disordered = True
        elif fn.name == "cmp" or getattr(st, "ordered", None) is None:
            st.ordered = [(path(k), down) for k, down in keys]

    def labelled(self) -> list:
        """``'outer: for ..``, or ``loop``"""
        label = None
        if self.peek_kind() == "LIFETIME":
            label = self.pop().text
            self.need(":")
        tok = self.peek()
        if tok == "for":
            made = self._parse_rust_for()
        elif tok == "loop":
            self.pop()
            made = [N.While(N.Lit(N.T_BOOL, True), self._parse_rust_block())]
        elif tok == "while":
            made = self.parse_stmt()
        else:
            raise ValueError(f"{_FAIL}a label on something that is not a loop")
        if label is None:
            return made
        out = []
        for st in made:
            out += leave_loops(st, label, self._fresh) if isinstance(st, _LOOPS) else [st]
        return out

    def leaving(self, made: Any) -> list:
        """What follows ``break`` and ``continue``."""
        if self.peek_kind() == "LIFETIME":
            made.label = self.pop().text
        before: list = []
        if isinstance(made, N.Break) and self.peek() not in (";", "}", ","):
            made.value = self.parse_expr()
            before = self._drain_pending()
        self.take(";")
        return [*before, made]

    def loop_value(self, name: str, ty: N.UIRType) -> list:
        """``let x = loop { .. break value; };``"""
        made = self.labelled()
        self.take(";")
        for st in made:
            if isinstance(st, _LOOPS):
                give_values(st, name, ty)
        return [N.Decl(name, ty, None), *made]

    def closure_block(self, params: list, kinds: dict) -> N.UIRExpr | None:
        """``|x| { .. }`` as a call of a function."""
        waiting, self._pending_stmts = self._pending_stmts, []
        kept = {k: getattr(self, k, None) for k in ("_let_ty", "_let_all", "_fish", "_fn_ty")}
        self._let_ty = self._let_all = self._fish = self._fn_ty = None
        body = self._parse_rust_block(implicit_return=True)
        self._pending_stmts = waiting
        for k, v in kept.items():
            setattr(self, k, v)
        return self.lift(params, kinds, body)

    def lift(self, params: list, kinds: dict, body: list) -> N.UIRExpr | None:
        """These statements as a function, or None where it would change something outside."""
        own = {n for p in params for n in _names(p)}
        nodes = list(walk(body))
        own |= {n.name for n in nodes if isinstance(n, N.Decl)} | {n.var for n in nodes if isinstance(n, (N.ForEach, N.ForRange))} | {n.index_var for n in nodes if isinstance(n, N.ForEach) and n.index_var}
        for n in nodes:   # the parameters of closures in it
            own |= {x for p in (getattr(n, "closure", None) or ((), None))[0] for x in _names(p)}
        texts = self._texts
        shared = {b for a, b in zip(texts, texts[1:], strict=False) if a in ("fn", "const", "static", "struct", "enum", "mod")} | {"None", "Some", "Ok", "Err", "std", "f64", "i32", "i64", "u8", "u32", "u64", "usize", "char", "String", "str"}
        outside: list[str] = []
        for n in nodes:
            if isinstance(n, N.Var) and n.name not in own | shared and n.name not in outside:
                outside.append(n.name)
        changers = {b for k, (a, b) in enumerate(zip(texts, texts[1:], strict=False)) if a == "fn" and texts[k + 3:k + 6] == ["&", "mut", "self"]} | _CHANGING

        def root(e: Any) -> str | None:
            while isinstance(e, (N.FieldAccess, N.Index)):
                e = e.receiver
            return e.name if isinstance(e, N.Var) else None

        for n in nodes:
            if (isinstance(n, (N.Assign, N.AugAssign)) and root(n.target) in outside) or (isinstance(n, N.MethodCall) and n.method in changers and root(n.receiver) in outside) or (
                    getattr(n, "borrowed", "") == "mut" and root(n) in outside):
                return None
        if "self" in outside or not any(isinstance(n, N.Return) and n.value is not None for n in nodes):
            return None
        name = self._fresh("closure")
        held = [n for p in params for n in _names(p) if n != "_"]
        made = N.UIRFunc(name, [N.UIRParam(p, kinds.get(p, N.T_ANY)) for p in held] + [N.UIRParam(o, N.T_ANY, is_ref=True) for o in outside], N.T_ANY, body)
        made.told = any(isinstance(n, N.Print) for n in nodes)
        self.lifted.append(made)
        return N.Call(name, [N.Var(p) for p in [*held, *outside]])
