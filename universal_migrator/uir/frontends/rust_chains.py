"""Iterator chains of Rust with closures, written out as loops before the statement they stand in."""
from __future__ import annotations

from copy import deepcopy

from universal_migrator.uir.closed import walk
from universal_migrator.uir.nodes import (
    T_ANY,
    T_BOOL,
    T_I64,
    T_STR,
    T_U32,
    T_VOID,
    Assign,
    AugAssign,
    Binary,
    Break,
    Call,
    Cast,
    Decl,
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
    StaticCall,
    TupleLit,
    UIRExpr,
    UIRFunc,
    UIRParam,
    UIRStmt,
    Unary,
    Var,
    While,
    t_list,
)


class Chains:
    """Part of the parser of Rust."""

    def _closure(self) -> UIRExpr:
        """``|x| x.area()``. It stays an unparsed part unless a chain takes it."""
        if self.peek() == "move":
            self.pop()
        params: list = []
        if self.pop().text == "|":
            while not self.take("|") and self.peek_kind() != "EOF":
                while self.peek() in ("&", "mut", "ref"):
                    self.pop()
                if self.take("("):
                    names = []
                    while not self.take(")") and self.peek_kind() != "EOF":
                        if (tok := self.pop()).kind == "IDENT" and tok.text != "mut":
                            names.append(tok.text)
                    params.append(names)
                else:
                    params.append(self.pop().text)
                if self.take(":"):
                    self.try_parse_type()
                self.take(",")
        plain = self.peek() not in ("{", "->")
        before = len(self._pending_stmts)
        if self.take("->"):
            self.try_parse_type()
        if self.peek() == "{":
            self.skip_balanced("{", "}")
            body = None
        else:
            body = self.parse_expr()
        made = self.unparsed("closure")
        if plain and len(self._pending_stmts) == before:
            made.closure = (params, body)
        return made

    def _fresh(self, what: str) -> str:
        self._count = getattr(self, "_count", 0) + 1
        return f"um_{what}_{self._count}"

    def _stages(self, e: UIRExpr):
        """What a chain goes over, and what is done to each item, or None."""
        stages = []
        while isinstance(e, MethodCall):
            if e.method in ("map", "filter") and len(e.args) == 1 and hasattr(e.args[0], "closure") and len(e.args[0].closure[0]) == 1:
                stages.insert(0, (e.method, *e.args[0].closure))
            elif e.method in ("iter", "into_iter") and not e.args:
                return e.receiver, stages
            elif e.method == "bytes" and not e.args:
                return Intrinsic("str_to_bytes", [e.receiver], T_ANY), stages
            elif e.method in ("chars", "keys", "values", "split_whitespace") and not e.args:
                return e, stages
            elif e.method == "enumerate" and not e.args:
                stages.insert(0, ("enumerate", None, None))
            elif e.method not in ("copied", "cloned") or e.args:
                return None
            e = e.receiver
        return None

    @staticmethod
    def _bind(param, item) -> list[UIRStmt] | None:
        if isinstance(param, list):
            return [Decl(n, T_ANY, i) for n, i in zip(param, item) if n != "_"] if isinstance(item, tuple) and len(item) == len(param) else None
        return None if isinstance(item, tuple) else [Decl(param, T_ANY, item)] if param != "_" else []

    def _through(self, item, stages: list, last) -> list[UIRStmt] | None:
        """The statements for one item. ``last`` gets what comes out of the stages."""
        if not stages:
            return last(item)
        (kind, params, body), rest = stages[0], stages[1:]
        if (bound := self._bind(params[0], item)) is None:
            return None
        if kind == "filter":
            inner = self._through(item, rest, last)
            return None if inner is None else [*bound, If(deepcopy(body), inner, [])]
        name = self._fresh("item")
        inner = self._through(Var(name), rest, last)
        return None if inner is None else [*bound, Decl(name, T_ANY, deepcopy(body)), *inner]

    def _over(self, chain, last) -> list[UIRStmt] | None:
        source, stages = chain
        name, index = self._fresh("each"), None
        item = Var(name)
        if stages and stages[0][0] == "enumerate":
            index, stages = self._fresh("at"), stages[1:]
            item = (Var(index), item)
        if any(s[0] == "enumerate" for s in stages):
            return None
        body = self._through(item, stages, last)
        return None if body is None else [ForEach(name, T_ANY, deepcopy(source), body, index_var=index)]

    def _hoist(self, stmts: list[UIRStmt], value: UIRExpr) -> UIRExpr:
        self._pending_stmts.extend(stmts)
        self._chained = True
        return value

    def chain_call(self, recv: UIRExpr, method: str, args: list[UIRExpr], fish) -> UIRExpr | None:
        """A method that ends a chain."""
        closure = getattr(args[-1], "closure", None) if args else None
        if method in ("unwrap", "unwrap_or") and hasattr(recv, "best") and len(args) == (method == "unwrap_or"):
            return self._best(*recv.best, args)
        if method == "trim_matches" and len(args) == 1:
            if isinstance(args[0], Lit) and (getattr(args[0], "is_char", False) or (isinstance(args[0].value, str) and len(args[0].value) == 1)):
                return Call("_um_trim_letters", [recv, Lit(T_STR, args[0].value if isinstance(args[0].value, str) else chr(args[0].value))], T_STR)
            return self._trimmed(recv, *closure) if closure and len(closure[0]) == 1 else None
        if method == "is_alphabetic" and not args:
            return Call("_um_plain_letter", [Cast(Cast(recv, T_U32), T_I64)], T_BOOL)
        if method == "sort_by_key" and len(args) == 1 and closure and len(closure[0]) == 1 and isinstance(closure[0][0], str) and isinstance(recv, Var) and self.peek() == ";":
            return self._sorted_by(recv, closure[0][0], closure[1])
        if (chain := self._stages(recv)) is None:
            return None
        out = self._fresh("out")
        if method == "sum" and fish is None:   # the type of the function or of the variable
            fish = self._fn_ty if self.peek() == "}" else self._let_ty if self.peek() == ";" else None
        if method == "sum" and not args and fish is not None and fish.is_numeric:
            zero = Lit(fish, 0.0 if fish.kind == "f64" else 0)
            loop = self._over(chain, lambda item: None if isinstance(item, tuple) else [AugAssign(Var(out), "+", item)])
            return loop and self._hoist([Decl(out, fish, zero), *loop], Var(out, fish))
        if method == "count" and not args and chain[1]:
            loop = self._over(chain, lambda item: [AugAssign(Var(out), "+", Lit(T_I64, 1))])
            return loop and self._hoist([Decl(out, T_I64, Lit(T_I64, 0)), *loop], Var(out, T_I64))
        if method == "fold" and len(args) == 2 and closure and len(closure[0]) == 2 and isinstance(closure[0][0], str):
            def step(item):
                bound = self._bind(closure[0][1], item)
                return None if bound is None else [Decl(closure[0][0], T_ANY, Var(out)), *bound, Assign(Var(out), deepcopy(closure[1]))]

            loop = self._over(chain, step)
            return loop and self._hoist([Decl(out, args[0].ty, args[0]), *loop], Var(out, args[0].ty))
        if method in ("any", "all") and closure and len(closure[0]) == 1:
            def test(item):
                bound = self._bind(closure[0][0], item)
                asked = deepcopy(closure[1]) if method == "any" else Unary("!", deepcopy(closure[1]))
                return None if bound is None else [*bound, If(asked, [Assign(Var(out), Lit(T_BOOL, method == "any")), Break()], [])]

            loop = self._over(chain, test)
            return loop and self._hoist([Decl(out, T_BOOL, Lit(T_BOOL, method != "any")), *loop], Var(out, T_BOOL))
        if method == "collect" and not args and chain[1] and (fish is None or fish.kind == "list"):
            loop = self._over(chain, lambda item: None if isinstance(item, tuple) else [ExprStmt(MethodCall(Var(out), "push", [item]))])
            return loop and self._hoist([Decl(out, T_ANY, ListLit(T_ANY, [])), *loop], Var(out))
        if method in ("max", "min") and not args and all(s[0] == "map" for s in chain[1]):
            made = self.unparsed(f"{method} of an iterator")
            made.best = (chain, method)
            return made
        return None

    def _sorted_by(self, items: Var, param: str, key: UIRExpr) -> UIRExpr:
        """The keys in lists of their own, the order that they give, and the items put back in that order."""
        parts = key.items if isinstance(key, TupleLit) else [key]
        keys = [self._fresh("keys") for _ in parts]
        order, old, at = self._fresh("order"), self._fresh("old"), self._fresh("at")
        size = Intrinsic("list_len", [Var(order, t_list(T_I64))], T_I64)
        self._hoist([
            *(Decl(k, T_ANY, ListLit(T_ANY, [])) for k in keys), Decl(old, T_ANY, ListLit(T_ANY, [])),
            ForEach(param, T_ANY, deepcopy(items), [ExprStmt(MethodCall(Var(old), "push", [Var(param)])),
                                                   *(ExprStmt(MethodCall(Var(k), "push", [deepcopy(p)])) for k, p in zip(keys, parts))]),
            Decl(order, t_list(T_I64), Call("_um_rust_order", [Var(k) for k in keys], t_list(T_I64))),
            Decl(at, T_I64, Lit(T_I64, 0)),
            While(Binary("<", Var(at, T_I64), size, T_BOOL), [
                Assign(Index(deepcopy(items), Var(at, T_I64)), Index(Var(old), Index(Var(order, t_list(T_I64)), Var(at, T_I64), T_I64))),
                Assign(Var(at, T_I64), Binary("+", Var(at, T_I64), Lit(T_I64, 1), T_I64))]),
        ], items)
        return Lit(T_I64, 0)   # the statement itself has nothing left to do

    def _best(self, chain, method: str, other: list[UIRExpr]) -> UIRExpr | None:
        """The first item, and then each that is better. An empty list stops at the first item, as unwrap does."""
        source, stages = chain
        if isinstance(source, MethodCall) or isinstance(source, Intrinsic) or other:
            return None
        items, best, at = self._fresh("items"), self._fresh("best"), self._fresh("at")
        if not isinstance(source, Var):
            return None
        first = self._through(Index(deepcopy(source), Lit(T_I64, 0)), stages, lambda item: [Decl(best, T_ANY, item)])
        if first is None or len({type(s) for s in first}) != 1:
            return None
        each = self._through(Index(deepcopy(source), Var(at, T_I64)), stages, lambda item: [If(Binary(">" if method == "max" else "<", item, Var(best)), [Assign(Var(best), deepcopy(item))], [])])
        renamed = {d.name: self._fresh("first") for d in first if d.name != best}   # they stand beside the loop, which has its own
        for n in walk(first):
            if isinstance(n, (Decl, Var)) and n.name in renamed:
                n.name = renamed[n.name]
        size = Decl(items, T_I64, Cast(MethodCall(deepcopy(source), "len", []), T_I64))
        return self._hoist([*first, size, ForRange(at, T_I64, Lit(T_I64, 1), Var(items, T_I64), None, each)], Var(best))

    def _trimmed(self, recv: UIRExpr, params, body) -> UIRExpr | None:
        """``word.trim_matches(|c| ...)``: what fits is held back until something follows that does not."""
        kept, held, each = self._fresh("kept"), self._fresh("held"), self._fresh("each")
        if (bound := self._bind(params[0], Var(each))) is None:
            return None

        def put(name, what):
            return ExprStmt(MethodCall(Var(name), *what))

        begun = Unary("!", MethodCall(Var(kept), "is_empty", []))
        loop = ForEach(each, T_ANY, MethodCall(recv, "chars", []), [
            *bound, If(deepcopy(body), [If(begun, [put(held, ("push", [Var(each)]))], [])],
                       [put(kept, ("push_str", [Var(held)])), Assign(Var(held), Lit(T_STR, "")), put(kept, ("push", [Var(each)]))])])
        return self._hoist([Decl(kept, T_STR, Lit(T_STR, "")), Decl(held, T_STR, Lit(T_STR, "")), loop], Var(kept, T_STR))

    def _in_order(self, stmts: list[UIRStmt]) -> None:
        """A loop put before its statement runs before everything else in it. That must not matter."""
        own = {b.text for a, b in zip(self.tokens, self.tokens[1:]) if a.text == "fn"}
        for st in stmts:
            whole = getattr(st, "expr", None) or getattr(st, "value", None) or getattr(st, "init", None)
            for n in walk(st):
                name = n.callee if isinstance(n, Call) else n.method if isinstance(n, (MethodCall, StaticCall)) else ""
                if (name in own and n is not whole) or (isinstance(n, Binary) and n.op in ("&&", "||")):
                    stmts.append(ExprStmt(self.unparsed("a chain of iterators beside other calls")))
                    return

    def add_or_insert(self, target: UIRExpr, op: str, value: UIRExpr) -> list[UIRStmt] | None:
        """``*counts.entry(key).or_insert(0) += 1``"""
        while isinstance(target, Unary) and target.op == "*":
            target = target.operand
        if not (isinstance(target, MethodCall) and target.method in ("or_insert", "or_default") and isinstance(target.receiver, MethodCall) and target.receiver.method == "entry"):
            return None
        at, key = target.receiver.receiver, target.receiver.args[0]
        before = []
        if not isinstance(key, (Var, Lit)):
            before = [Decl(self._fresh("key"), T_ANY, key)]
            key = Var(before[0].name)
        first = target.args[0] if target.args else MethodCall(deepcopy(at), "value_or_zero", [deepcopy(key)])
        missing = Unary("!", MethodCall(deepcopy(at), "contains_key", [deepcopy(key)]))
        return [*before, If(missing, [ExprStmt(MethodCall(deepcopy(at), "insert", [deepcopy(key), first]))], []), AugAssign(Index(at, key), op, value)]


def parse_trait(parser, mod) -> bool:
    """``trait Shape { fn area(&self) -> i32; }`` is a class without fields."""
    from universal_migrator.uir.nodes import UIRStruct

    start = parser.i
    parser.need("trait")
    name, bases = parser.pop().text, []
    if parser.take(":"):
        while parser.peek_kind() == "IDENT":
            bases.append(parser.pop().text)
            parser.take("+")
    if not parser.take("{"):
        parser.i = start
        return False
    made = UIRStruct(name, [], interface=True, bases=bases)
    while not parser.take("}"):
        parser._skip_attributes()
        if parser.peek() != "fn":
            parser.i = start
            return False
        fn = parser._parse_fn(owner_name=name)
        if not any(p.name == "self" for p in fn.params):
            parser.i = start
            return False
        made.methods.append(fn)
    mod.structs.append(made)
    return True


def add_constructors(mod) -> None:
    """A struct of a family is made like an object of a class: from its fields, in their order."""
    for s in mod.structs:
        if s.bases or s.interface:
            for m in s.methods:
                m.params = [p for p in m.params if p.name != "self"]
        if s.bases and not s.interface and not any(m.is_ctor for m in s.methods):
            fill = [Assign(FieldAccess(Var("self", T_ANY), f.name, f.ty), Var(f.name, f.ty)) for f in s.fields]
            s.methods.append(UIRFunc(s.name, [UIRParam(f.name, f.ty) for f in s.fields], T_VOID, fill, is_ctor=True))
