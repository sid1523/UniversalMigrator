"""Queues, stacks and the list calls that need a loop, for every source but Python, which has ``python_library``.

A queue or a stack is a list whose type remembers which end its methods mean. What no target has as one operation becomes a small
function for that type of item. A queue that is empty stops the program where Java gives ``null``: that is loud, never another value.
"""
from __future__ import annotations

from copy import copy, deepcopy
from typing import Any

from universal_migrator.uir import nodes as N
from universal_migrator.uir.closed import _rewrite, walk
from universal_migrator.uir.library import item_type
from universal_migrator.uir.steps import bodies

DEQUE, STACK, QUEUE = -2, -3, -4   # ``bits`` of the type of a list, which no comparison of types sees
_FAIL = "source uses constructs this engine does not model: "
_I64, _VOID = N.T_I64, N.T_VOID
_ORDERED = {"i32", "i64", "u8", "u16", "u32", "u64", "f64"}


_KINDS = {"deque": DEQUE, "stack": STACK, "queue": QUEUE}
_MEANT = {   # the methods whose end depends on what the list was declared as
    DEQUE: {"push", "pop", "peek", "poll", "offer", "remove"}, STACK: {"push", "pop", "peek", "empty", "emplace", "top", "Push", "Pop", "Peek"},
    QUEUE: {"push", "emplace", "pop", "Enqueue", "Dequeue", "Peek"},
}


def _fresh(x: Any) -> Any:
    """The same tree with no node in two places, since later passes tell nodes apart by identity."""
    if isinstance(x, (N.UIRExpr, N.UIRStmt, N.UIRFunc)):
        made = copy(x)
        for key, value in vars(x).items():
            setattr(made, key, _fresh(value))
        return made
    return [_fresh(v) for v in x] if type(x) is list else tuple(_fresh(v) for v in x) if type(x) is tuple else x


def mark_ends(mod: N.UIRModule) -> None:
    """``q.pop()`` becomes ``q.deque pop()``, by what ``q`` was declared as. Inference may give ``q`` the type of its first value."""
    if mod.source_lang not in ("java", "csharp", "cpp", "rust"):
        return
    names = {kind: name for name, kind in _KINDS.items()}
    fields: dict[str, int] = {}
    for s in mod.structs:
        for f in s.fields:
            if fields.setdefault(f.name, f.ty.bits if f.ty.kind == "list" else 0) != (f.ty.bits if f.ty.kind == "list" else 0) and (fields[f.name] < 0 or f.ty.bits < 0):
                raise ValueError(f"{_FAIL}two fields {f.name}, one of which is a queue or a stack")
    outside = {d.name: d.ty.bits for d in mod.constants if d.ty.kind == "list"}
    for f, body in bodies(mod):
        known = dict(outside)
        for p in f.params if f else ():
            known[p.name] = p.ty.bits if p.ty.kind == "list" else 0
        for d in walk(body):
            if isinstance(d, N.Decl):
                ty = d.init.ty if d.ty == N.T_ANY and d.init is not None else d.ty
                bits = ty.bits if ty.kind == "list" else 0
                if known.get(d.name, bits) != bits and min(known[d.name], bits) < 0:
                    raise ValueError(f"{_FAIL}two variables {d.name}, one of which is a queue or a stack")
                known[d.name] = bits
        for n in walk(body):
            if isinstance(n, N.ForEach) and mod.source_lang == "csharp" and _kind(n.iterable, known, fields) == STACK:
                raise ValueError(f"{_FAIL}a loop over a Stack, which starts at its top")
            if isinstance(n, N.MethodCall) and (kind := _kind(n.receiver, known, fields)) in names and n.method in _MEANT[kind]:
                n.method = f"{names[kind]} {n.method}"


def _kind(e: Any, known: dict, fields: dict) -> int:
    return known.get(e.name, fields.get(e.name, 0)) if isinstance(e, N.Var) else fields.get(e.field_name, 0) if isinstance(e, N.FieldAccess) else 0


def ends(item: N.UIRType, kind: int) -> N.UIRType:
    return N.UIRType("list", (item,), bits=kind)


def _lit(value: int) -> N.Lit:
    return N.Lit(_I64, value)


def _len(of: Any) -> N.Intrinsic:
    return N.Intrinsic("list_len", [of], _I64)


def _bin(op: str, a: Any, b: Any, ty: N.UIRType = _I64) -> N.Binary:
    return N.Binary(op, a, b, ty)


def _fixed(e: Any) -> bool:
    return isinstance(e, (N.Var, N.Lit)) or (isinstance(e, N.FieldAccess) and _fixed(e.receiver)) or (isinstance(e, N.Index) and _fixed(e.receiver) and _fixed(e.index))


class _Sequences:
    def __init__(self, lang: str) -> None:
        self.lang = lang
        self.made: dict[str, N.UIRFunc] = {}

    # -- the functions ---------------------------------------------------------------------------------------------------------

    def _call(self, what: str, of: Any, args: list, build, ty: N.UIRType) -> N.Call:
        item = item_type(of.ty)
        name = f"um_{what}_" + "".join(c if c.isalnum() else "_" for c in str(item)) + (f"_{ty.kind}" if what == "sum" and ty != item else "")
        if name not in self.made:
            self.made[name] = _fresh(build(name, item))
        return N.Call(name, [of, *args], ty)

    def take(self, of: Any, at: Any) -> N.Call:
        def build(name, item):
            items, place, i = N.Var("items", N.t_list(item)), N.Var("at", _I64), N.Var("i", _I64)
            return N.UIRFunc(name, [N.UIRParam("items", N.t_list(item), None, is_ref=True), N.UIRParam("at", _I64)], item, [
                N.If(_bin("||", _bin("<", place, _lit(0), N.T_BOOL), _bin(">=", place, _len(items), N.T_BOOL), N.T_BOOL), [N.Throw("IndexError", N.Lit(N.T_STR, "index out of range"))], []),
                N.Decl("value", item, N.Index(items, place, item)),
                N.ForRange("i", _I64, place, _bin("-", _len(items), _lit(1)), None, [N.Assign(N.Index(items, i, item), N.Index(items, _bin("+", i, _lit(1)), item))]),
                N.ExprStmt(N.Intrinsic("list_pop", [items], item)),
                N.Return(N.Var("value", item))])
        return self._call("take", of, [_wide(at)], build, item_type(of.ty))

    def insert(self, of: Any, at: Any, value: Any) -> N.Call:
        def build(name, item):
            items, place, i = N.Var("items", N.t_list(item)), N.Var("at", _I64), N.Var("i", _I64)
            return N.UIRFunc(name, [N.UIRParam("items", N.t_list(item), None, is_ref=True), N.UIRParam("at", _I64), N.UIRParam("value", item)], _VOID, [
                N.If(_bin("||", _bin("<", place, _lit(0), N.T_BOOL), _bin(">", place, _len(items), N.T_BOOL), N.T_BOOL), [N.Throw("IndexError", N.Lit(N.T_STR, "index out of range"))], []),
                N.ExprStmt(N.Intrinsic("list_push", [items, N.Var("value", item)], _VOID)),
                N.Decl("i", _I64, _bin("-", _len(items), _lit(1))),
                N.While(_bin(">", i, place, N.T_BOOL), [N.Assign(N.Index(items, i, item), N.Index(items, _bin("-", i, _lit(1)), item)), N.AugAssign(i, "-", _lit(1))]),
                N.Assign(N.Index(items, place, item), N.Var("value", item))])
        return self._call("insert", of, [_wide(at), value], build, _VOID)

    def total(self, of: Any, start: Any) -> N.Call | None:
        item, ty = item_type(of.ty), start.ty
        if item.kind not in _ORDERED or ty.kind not in _ORDERED or (item.kind == "f64") != (ty.kind == "f64"):
            return None   # C++ cuts each fraction off here

        def build(name, item):
            items, value = N.Var("items", N.t_list(item)), N.Index(N.Var("items", N.t_list(item)), N.Var("i", _I64), item)
            return N.UIRFunc(name, [N.UIRParam("items", N.t_list(item)), N.UIRParam("total", ty)], ty, [
                N.ForRange("i", _I64, _lit(0), _len(items), None, [N.AugAssign(N.Var("total", ty), "+", value if item == ty else N.Cast(value, ty))]), N.Return(N.Var("total", ty))])
        return self._call("sum", of, [start], build, ty)

    def best(self, of: Any, op: str) -> N.Call | None:
        if item_type(of.ty).kind not in _ORDERED - {"f64"}:
            return None

        def build(name, item):
            items = N.Var("items", N.t_list(item))
            value, best = N.Index(items, N.Var("i", _I64), item), N.Var("best", item)
            return N.UIRFunc(name, [N.UIRParam("items", N.t_list(item))], item, [
                N.If(_bin("==", _len(items), _lit(0), N.T_BOOL), [N.Throw("ValueError", N.Lit(N.T_STR, "an empty list has no largest or smallest item"))], []),
                N.Decl("best", item, N.Index(items, _lit(0), item)),
                N.ForRange("i", _I64, _lit(1), _len(items), None, [N.If(_bin(op, value, best, N.T_BOOL), [N.Assign(best, deepcopy(value))], [])]), N.Return(best)])
        return self._call("largest" if op == ">" else "smallest", of, [], build, item_type(of.ty))

    def fill(self, of: Any, value: Any) -> N.Call | None:
        if item_type(of.ty).kind not in _ORDERED | {"bool", "str"}:
            return None

        def build(name, item):
            items = N.Var("items", N.t_list(item))
            return N.UIRFunc(name, [N.UIRParam("items", N.t_list(item), None, is_ref=True), N.UIRParam("value", item)], _VOID, [
                N.ForRange("i", _I64, _lit(0), _len(items), None, [N.Assign(N.Index(items, N.Var("i", _I64), item), N.Var("value", item))])])
        return self._call("fill", of, [_as(value, item_type(of.ty))], build, _VOID)

    # -- what a call means -------------------------------------------------------------------------------------------------------

    def meaning(self, e: Any, alone: bool) -> Any:
        """The expression for a call, where ``alone`` says that nothing uses its result."""
        made = self._meaning(e, alone)
        return None if made is None else _fresh(made)

    def _meaning(self, e: Any, alone: bool) -> Any:
        if isinstance(e, N.MethodCall) and e.receiver.ty.kind == "list" and e.receiver.ty.params:
            build = getattr(self, f"_{'ecma' if self.lang in ('javascript', 'typescript') else self.lang}", None)
            kind, _, method = e.method.partition(" ")
            if kind not in _KINDS:
                kind, method = "", e.method
            return build(e.receiver, method, e.args, _KINDS.get(kind, 0), alone) if build else None
        owner = e.owner if isinstance(e, N.StaticCall) else getattr(e.receiver, "name", "") if isinstance(e, N.MethodCall) else ""
        if self.lang == "cpp" and owner == "std":
            return self._std(e.method, e.args, getattr(e, "starred", False), alone)
        if self.lang in ("java", "csharp") and owner in ("Arrays", "Collections", "Array") and e.args and e.args[0].ty.kind == "list":
            return self._class(owner, e.method, e.args, alone)
        return None

    def _ends(self, of: Any, what: str, args: list, alone: bool) -> Any:
        item = item_type(of.ty)
        if what == "push" and alone:
            return N.Intrinsic("list_push", [of, *args], _VOID)
        if what == "push first" and alone:
            return self.insert(of, _lit(0), args[0])
        if what == "take first":
            return self.take(of, _lit(0))
        if what == "take last":
            return N.Intrinsic("list_pop", [of], item)
        if what == "first":
            return N.Index(of, _lit(0), item)
        if what == "last" and _fixed(of):
            return N.Index(of, _bin("-", _len(of), _lit(1)), item)
        if what == "empty":
            return _bin("==", _len(of), _lit(0), N.T_BOOL)
        if what == "length":
            return _len(of)
        return None

    def _java(self, of, method, args, kind, alone):
        first = {"addFirst": "push first", "offerFirst": "push first", "removeFirst": "take first", "pollFirst": "take first", "peekFirst": "first", "getFirst": "first", "element": "first",
                 "addLast": "push", "offerLast": "push", "removeLast": "take last", "pollLast": "take last", "peekLast": "last", "getLast": "last"}
        if kind == DEQUE:
            first |= {"push": "push first", "pop": "take first", "peek": "first", "poll": "take first", "offer": "push"}
            if not args:
                first["remove"] = "take first"
        elif kind == STACK:
            first |= {"push": "push", "pop": "take last", "peek": "last", "empty": "empty"}
        if method in first and len(args) == (1 if first[method].startswith("push") else 0):
            return self._ends(of, first[method], args, alone)
        if method == "add" and len(args) == 2 and alone:
            return self.insert(of, *args)
        if method == "remove" and len(args) == 1 and args[0].ty.is_int and not (item_type(of.ty).is_int and isinstance(args[0], N.Var)) and kind != DEQUE:
            return self.take(of, args[0])   # an Integer in a variable would be looked for
        return None

    def _csharp(self, of, method, args, kind, alone):
        first = {QUEUE: {"Enqueue": "push", "Dequeue": "take first", "Peek": "first"}, STACK: {"Push": "push", "Pop": "take last", "Peek": "last"}}.get(kind, {})
        if method in first and len(args) == (1 if first[method] == "push" else 0):
            return self._ends(of, first[method], args, alone)
        if kind in (QUEUE, STACK):
            return None
        if method == "RemoveAt" and len(args) == 1 and alone:
            return self.take(of, args[0])
        if method == "Insert" and len(args) == 2 and alone:
            return self.insert(of, *args)
        if method == "Sum" and not args and item_type(of.ty).kind in ("i32", "i64", "f64"):
            return self.total(of, N.Lit(item_type(of.ty), 0.0 if item_type(of.ty).kind == "f64" else 0))
        if method in ("Max", "Min") and not args:
            return self.best(of, ">" if method == "Max" else "<")
        return None

    def _cpp(self, of, method, args, kind, alone):
        first = {"push_front": "push first", "pop_front": "take first"}
        if kind == QUEUE:
            first |= {"push": "push", "emplace": "push", "pop": "take first"}
        elif kind == STACK:
            first |= {"push": "push", "emplace": "push", "pop": "take last", "top": "last"}
        if method in first and len(args) == (1 if first[method].startswith("push") else 0):
            return self._ends(of, first[method], args, alone or first[method] in ("take first", "take last"))
        if method in ("erase", "insert") and args and alone and (at := _position(args[0], of)) is not None:
            if method == "erase" and len(args) == 1:
                return self.take(of, at)
            if method == "insert" and len(args) == 2:
                return N.Intrinsic("list_push", [of, args[1]], _VOID) if _way(args[0]) == ("end", str(of)) else self.insert(of, at, args[1])
            if method == "insert" and len(args) == 3 and _way(args[0]) == ("end", str(of)) and (whole := _whole(args[1:])) is not None and str(whole) != str(of):
                return N.Intrinsic("list_extend", [of, whole], _VOID)
        return None

    def _rust(self, of, method, args, kind, alone):
        if method in ("pop there", "pop_front there"):
            return self._ends(of, "take last" if method == "pop there" else "take first", args, alone)
        if method == "push_back" and len(args) == 1:
            return self._ends(of, "push", args, alone)
        if method == "push_front" and len(args) == 1:
            return self._ends(of, "push first", args, alone)
        if method == "insert" and len(args) == 2 and alone:
            return self.insert(of, *args)
        if method == "remove" and len(args) == 1 and kind != DEQUE:   # that of VecDeque gives an Option
            return self.take(of, args[0])
        if method == "fill" and len(args) == 1 and alone:
            return self.fill(of, args[0])
        return None

    def _ecma(self, of, method, args, kind, alone):
        if method == "shift" and not args:
            return self._ends(of, "take first", args, alone)
        if method == "pop there" and not args:   # items.pop()!, which stops at an empty one
            return self._ends(of, "take last", args, alone)
        if method == "unshift" and len(args) == 1:
            return self._ends(of, "push first", args, alone)
        if method == "fill" and len(args) == 1 and alone:
            return self.fill(of, args[0])
        return None

    def _class(self, owner, method, args, alone):
        of, rest = args[0], args[1:]
        simple = item_type(of.ty).kind in _ORDERED - {"f64"}
        if method in ("fill", "Fill") and len(rest) == 1 and alone:
            return self.fill(of, rest[0])
        if method in ("sort", "Sort") and not rest and alone and (simple or (owner in ("Arrays", "Collections") and item_type(of.ty) == N.T_STR)):
            return N.Intrinsic("list_sort", [of], _VOID)
        if method == "Reverse" and not rest and alone:
            return N.Intrinsic("list_reverse", [of], _VOID)
        if owner == "Collections" and method in ("max", "min") and not rest:
            return self.best(of, ">" if method == "max" else "<")
        if owner == "Arrays" and method == "toString" and not rest and simple:
            from universal_migrator.uir.library import joined
            inside = joined(of, N.Lit(N.T_STR, ", "))
            return None if inside is None else _bin("+", _bin("+", N.Lit(N.T_STR, "["), inside, N.T_STR), N.Lit(N.T_STR, "]"), N.T_STR)
        return None

    def _std(self, method, args, starred, alone):
        of = _whole(args[:2])
        if of is None:
            return None
        rest = args[2:]
        if method == "accumulate" and len(rest) == 1:
            start = rest[0]
            return self.total(of, N.Lit(N.T_I32, start.value) if isinstance(start, N.Lit) and start.ty == _I64 and not getattr(start, "long", False) and -(1 << 31) <= start.value < 1 << 31 else start)
        if method == "reverse" and not rest and alone:
            return N.Intrinsic("list_reverse", [of], _VOID)
        if method == "fill" and len(rest) == 1 and alone:
            return self.fill(of, rest[0])
        if method in ("max_element", "min_element") and not rest and starred:
            return self.best(of, ">" if method == "max_element" else "<")
        return None


def _wide(e: Any) -> Any:
    return e if e.ty == _I64 else N.Cast(e, _I64)


def _as(e: Any, ty: N.UIRType) -> Any:
    return e if e.ty == ty else N.Lit(ty, float(e.value) if ty.kind == "f64" else e.value) if isinstance(e, N.Lit) and ty.is_numeric else N.Cast(e, ty)


def _way(e: Any) -> tuple[str, str] | None:
    """``v.begin()``, and whose it is."""
    return (e.method.removeprefix("c"), str(e.receiver)) if isinstance(e, N.MethodCall) and not e.args and e.method in ("begin", "end", "cbegin", "cend") else None


def _whole(args: list) -> Any:
    """The list that ``v.begin(), v.end()`` goes through."""
    if len(args) == 2 and (a := _way(args[0])) and (b := _way(args[1])) and a[0] == "begin" and b[0] == "end" and a[1] == b[1] and args[0].receiver.ty.kind == "list" and _fixed(args[0].receiver):
        return args[0].receiver
    return None


def _position(e: Any, of: Any) -> Any:
    """The index that ``v.begin() + i`` stands for."""
    if _way(e) == ("begin", str(of)):
        return _lit(0)
    if _way(e) == ("end", str(of)):
        return _len(of)
    if isinstance(e, N.Binary) and e.op in ("+", "-") and _way(e.left) is not None and (start := _position(e.left, of)) is not None:
        right = _wide(e.right)
        return right if e.op == "+" and isinstance(start, N.Lit) else _bin(e.op, start, right)
    return None


def looked_up(e: Any, lang: str) -> Any:
    """What a call will be, for its type."""
    return _Sequences(lang).meaning(e, False) if lang != "python" else None


def settle_sequences(mod: N.UIRModule) -> None:
    """Runs once the types are known, and before the library."""
    if mod.source_lang not in ("java", "csharp", "cpp", "rust", "javascript", "typescript"):
        return
    parts = (mod.constants, mod.structs, mod.functions, mod.main_body)
    work = _Sequences(mod.source_lang)
    for part in parts:
        for st in walk(part):
            if isinstance(st, N.ExprStmt) and (made := work.meaning(st.expr, True)) is not None:
                st.expr = made
            elif isinstance(st, (N.Decl, N.UIRConst)) or isinstance(st, N.Assign):
                key = "init" if isinstance(st, N.Decl) else "value"
                e, ty = getattr(st, key), st.target.ty if isinstance(st, N.Assign) else st.ty
                if ty.kind == "list" and isinstance(e, N.Intrinsic) and e.name == "list_fill" and mod.source_lang == "cpp":
                    if e.args[0].ty.kind == "list":   # vector<int> b(a);
                        setattr(st, key, N.Intrinsic("list_copy", [e.args[0]], ty))
                    elif (of := _whole(e.args)) is not None and of.ty == ty:   # vector<int> b(a.begin(), a.end());
                        setattr(st, key, N.Intrinsic("list_copy", [of], ty))

    def change(e: Any) -> Any:
        return work.meaning(e, False) or e

    for part in parts:
        _rewrite(part, change)
    taken = {f.name for f in mod.functions}
    if taken & work.made.keys():
        raise ValueError(f"{_FAIL}a function with the name {sorted(taken & work.made.keys())[0]}")
    mod.functions[:0] = list(work.made.values())
