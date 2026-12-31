"""Statements and expressions: the half of the builder that reads function bodies."""
from __future__ import annotations

import ast
from contextlib import contextmanager
import re
from typing import NoReturn

from .builder import (
    ANY_ORDER, COMPARISONS, MIRRORED, OPERATORS, Builder, Class, E, Function, S, _own_nodes,
)
from .library import CONSTANTS, METHODS, MODULES, RENAMED
from .types import BOOL, BYTES, FLOAT, INT, NONE, NUM, NUMERIC, ONE_ARGUMENT, STR, T, Unsupported, keys, res

LOW, HIGH = -(2**63), 2**63 - 1


def _const(value) -> E:
    kind = {bool: BOOL, int: INT, float: FLOAT, str: STR, bytes: BYTES, type(None): NONE}[type(value)]
    return E("const", kind, v=value)


def _simple(e: E) -> bool:
    return e.op in ("const", "var") or e.op in ("coerce", "unwrap") and _simple(e.a[0])


class Walker(Builder):
    def __init__(self, tree, target: str, source_name: str = "__main__", adapters=None):
        self.nested_functions: dict[str, Function] = {}
        self.lambdas: dict[int, ast.expr] = {}
        self.adapters = adapters
        super().__init__(tree, target, source_name)

    # ---- names ---------------------------------------------------------------------------------------------------

    def temp(self) -> str:
        self.fn.temps = getattr(self.fn, "temps", 0) + 1  # type: ignore[attr-defined]
        return f"_t{self.fn.temps}"  # type: ignore[attr-defined]

    def local(self, name: str, t: T) -> E:
        return E("var", t, v=(name, "local", ""))

    def mark(self, where: set[str], key: str) -> None:
        if key not in where:
            where.add(key)
            self.progress = True

    def variable(self, name: str, node, store: bool = False) -> E | None:
        fn, inner = self.fn, False
        while fn is not None:
            scopes = self.scopes if fn is self.fn else fn.scopes  # type: ignore[attr-defined]
            for scope in reversed(scopes):
                if name in scope:
                    if inner and not self.direct:
                        raise Unsupported(node, "a function that keeps a comprehension variable is not supported")
                    return self.local(*scope[name])
            if fn.parent is None and (fn is not self.main) and (name in fn.outer or name not in fn.slots and name not in fn.counts):
                break
            if name not in fn.outer and (name in fn.slots or name in fn.counts):
                if fn is self.main:
                    break
                key = f"{fn.name}|{name}"
                t = fn.slots.setdefault(name, self.slot(key) if name not in fn.slots else fn.slots[name])
                if inner:
                    self.mark(self.captured, key)
                    if fn.assigned is not None and name not in fn.assigned:  # type: ignore[attr-defined]
                        self.mark(self.early, key)
                elif not store and self.assigned is not None and name not in self.assigned:
                    self.mark(self.checked, key)
                count = fn.counts.get(name, 0)
                changes = count > (0 if name in dict(fn.params) else 1) or name in fn.looped  # type: ignore[attr-defined]
                cell = key in self.captured and (changes or key in self.early)
                return E("var", t, v=(name, "cell" if cell else "local", key))
            fn, inner = fn.parent, True
        if name not in self.global_names:
            return None
        key = f"g|{name}"
        if self.fn is not self.main:
            self.mark(self.used_globals, key)
            if key not in self.safe_globals:
                self.mark(self.checked, key)
        elif not store and self.assigned is not None and name not in self.assigned:
            self.mark(self.checked, key)
        return E("var", self.slot(key), v=(name, "global" if key in self.used_globals else "local", key))

    early: set[str]
    direct = False

    def _pass(self) -> None:
        self.early = getattr(self, "early", set())
        self.fixed_order = False
        # A global is safe to read from a function when it is set before anything of the program can be called.
        self.safe_globals: set[str] = set()
        for st in self.tree.body:
            if isinstance(st, (ast.FunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom)):
                continue
            if isinstance(st, (ast.Assign, ast.AnnAssign)):
                for t in st.targets if isinstance(st, ast.Assign) else [st.target]:
                    self.safe_globals.update(f"g|{n.id}" for n in ast.walk(t) if isinstance(n, ast.Name))
            if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in self.functions for n in ast.walk(st)):
                break
        super()._pass()

    def _run(self, fn: Function) -> None:
        fn.scopes, fn.assigned = [], set()  # type: ignore[attr-defined]
        fn.looped = {  # type: ignore[attr-defined]
            n.id for loop in _own_nodes(fn.node) if isinstance(loop, (ast.For, ast.While)) for n in ast.walk(loop)
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
        } | {n.name for loop in _own_nodes(fn.node) if isinstance(loop, (ast.For, ast.While)) for n in ast.walk(loop) if isinstance(n, ast.FunctionDef)}
        super()._run(fn)
        self._fields_set(fn)

    def _fields_set(self, fn: Function) -> None:
        if fn.cls is None or fn.node.name != "__init__":
            return
        have = getattr(fn, "sets", None)
        for name in self._assigned_fields(fn.cls):
            if have is not None and name not in have and name not in fn.cls.statics and not any(name in c.statics for c in fn.cls.mro):
                raise Unsupported(fn.node, f"{fn.cls.name}.{name} is not always set by __init__")

    @contextmanager
    def nested(self):
        kept = {k: getattr(self, k) for k in ("fn", "scopes", "facts", "loops", "handlers", "assigned")}
        self.fn.scopes, self.fn.assigned = self.scopes, self.assigned  # type: ignore[attr-defined]
        try:
            yield
        finally:
            for k, v in kept.items():
                setattr(self, k, v)

    # ---- statements ----------------------------------------------------------------------------------------------

    def block(self, body: list[ast.stmt]) -> list[S]:
        out: list[S] = []
        for st in body:
            if self.assigned is None:
                break
            handler = getattr(self, f"s_{type(st).__name__}", None)
            if handler is None:
                raise Unsupported(st, f"{type(st).__name__} statements are not supported")
            self.line = st
            got = handler(st)
            out.extend(got if isinstance(got, list) else [got])
        return out

    def s_Pass(self, st):  # noqa: N802
        return []

    s_Import = s_ImportFrom = s_Global = s_Nonlocal = s_Pass

    def s_Expr(self, st):  # noqa: N802
        if isinstance(st.value, ast.Constant):
            return []
        if isinstance(st.value, (ast.Yield, ast.YieldFrom)):
            return self.yields(st.value)
        e = self.expr(st.value)
        out = [S("expr", [e])]
        if e.op == "rt" and e.v == "sys_exit":
            self.assigned = None
        return out

    def yields(self, node) -> list[S]:
        self.pure_generator(node)
        slot = self.fn.ret.a[0]
        if isinstance(node, ast.Yield):
            return [S("yield", [self.to(self.expr(node.value) if node.value else _const(None), slot, node)])]
        t, it = self.iterate(self.expr(node.value), node)
        name = self.temp()
        return [S("for", [it], (name, t), [S("yield", [self.to(self.local(name, t), slot, node)])])]

    def pure_generator(self, node) -> None:
        """Without coroutines a generator runs to its end first; that must not be observable."""
        if self.target in ("javascript", "typescript", "csharp"):
            cleans_up = any(isinstance(n, ast.Try) and n.finalbody for n in _own_nodes(self.fn.node))
            held = [c for c in ast.walk(self.tree) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == self.fn.node.name and id(c) not in self.used_at_once | self.looped_over]
            if cleans_up and held:
                raise Unsupported(held[0], "a generator with a finally block can only be used directly in a for loop")
            return
        for n in _own_nodes(self.fn.node):
            endless = isinstance(n, ast.While) and isinstance(n.test, ast.Constant) and not any(isinstance(b, (ast.Break, ast.Return)) for b in ast.walk(n))
            effect = isinstance(n, (ast.Attribute, ast.Subscript)) and isinstance(n.ctx, ast.Store) or isinstance(n, (ast.Global, ast.Nonlocal))
            effect = effect or isinstance(n, ast.Call) and self._origin(n.func)[1] in ("print", "next", "input")
            if endless or effect:
                raise Unsupported(node, "a generator that never ends or has side effects is not supported for this target")
        raise Unsupported(node, "generators are not supported for this target")

    def s_FunctionDef(self, st):  # noqa: N802
        if self.fn is self.main and st.name in self.functions:
            return []
        if st.decorator_list:
            raise Unsupported(st, "decorators on nested functions are not supported")
        target = self.variable(st.name, st, store=True)
        e = self.closure(st, st.name)
        self.nested_functions[target.v[2]] = e.v
        value = self.to(e, target.t, st)
        self.assigned.add(st.name)
        return S("assign", [target, value])

    def closure(self, node, name: str) -> E:
        with self.nested():
            fn = self._function(f"{self.fn.name}.{name}#{self.order.get(id(node), 'x')}", name, node, None, self.fn)
            fn.parent = self.fn
            if fn.star:
                raise Unsupported(node, "*args on a nested function is not supported")
            if isinstance(node, ast.FunctionDef):
                self.nested_functions[f"{self.fn.name}|{node.name}"] = fn
                own = self.fn.slots.setdefault(node.name, self.slot(f"{self.fn.name}|{node.name}")) if self.fn is not self.main else self.slot(f"g|{node.name}")
                self.flow(T("func", *[t for _, t in fn.params], fn.ret), own, node)
            self._run(fn)
        return E("lambda", T("func", *[t for _, t in fn.params], fn.ret), v=fn)

    def s_ClassDef(self, st):  # noqa: N802
        if self.fn is not self.main:
            raise Unsupported(st, "classes inside functions are not supported")
        cls, out = self.classes[st.name], []
        for name, value in cls.statics.items():
            if name.endswith(":") or name in getattr(cls, "field_names", ()) or (hasattr(cls, "data") or cls.row is not None) and f"{name}:" in cls.statics:
                continue
            out.append(S("assign", [self.static(cls, name), self.to(self.expr(value), self.static(cls, name).t, st)]))
        if cls.members:
            t = T("list", T("class", n=cls.name))
            out.append(S("assign", [E("static", t, v=(cls.name, "_members")), E("list", t, [self.static(cls, m) for m in cls.members])]))
        return out

    def static(self, cls: Class, name: str) -> E:
        note = cls.statics.get(f"{name}:")
        return E("static", self.slot(f"{cls.name}.{name}:static", self.annotation(note)), v=(cls.name, name))

    def s_Return(self, st):  # noqa: N802
        if self.fn.generator:
            if st.value is not None:
                raise Unsupported(st, "a generator that returns a value is not supported")
            self.assigned = None
            return S("return")
        if st.value is None or isinstance(st.value, ast.Constant) and st.value.value is None and res(self.fn.ret).k == "none":
            returned = any(isinstance(n, ast.Return) and n.value is not None for n in _own_nodes(self.fn.node))
            out = S("return")
            if returned:
                self.flow(T("none"), self.fn.ret, st)
                out = S("return", [self.to(_const(None), self.fn.ret, st)])
        else:
            e = self.to(self.expr(st.value), self.fn.ret, st)
            out = S("return", [e])
        self.assigned = None
        return out

    def forget(self, name: str) -> None:
        """Facts about a variable (or anything reached through it) end when it is assigned."""
        self.facts = {f for f in self.facts if not re.search(rf"\b{re.escape(name)}\b", f)}

    def store(self, target: ast.expr, value: E, st) -> list[S]:
        if isinstance(target, ast.Name):
            place = self.variable(target.id, target, store=True)
            if place is None:
                raise Unsupported(target, f"{target.id} cannot be assigned here")
            out = S("assign", [place, self.to(value, place.t, st)])
            self.forget(target.id)
            if res(place.t).k == "opt" and res(value.t).k not in ("opt", "none", "var"):
                self.facts.add(target.id)
            self.assigned.add(target.id)
            return [out]
        if isinstance(target, ast.Attribute):
            # Python evaluates RHS before target object expression.
            lets: list[S] = []
            if not isinstance(target.value, ast.Name) and not _simple(value):
                name = self.temp()
                lets.append(S("let", [value], (name, value.t)))
                value = self.local(name, value.t)
            place = self.place(target)
            text = ast.unparse(target)
            self.facts = {f for f in self.facts if not f.endswith("." + target.attr) and f".{target.attr}." not in f}
            if res(place.t).k == "opt" and res(value.t).k not in ("opt", "none", "var"):
                self.facts.add(text)
            if isinstance(target.value, ast.Name):
                self.assigned.add(text)
            return [*lets, S("assign", [place, self.to(value, place.t, st)])]
        if isinstance(target, ast.Subscript):
            # Python evaluates RHS before target container and subscript expressions.
            lets = []
            if not _simple(value) and not (isinstance(target.value, ast.Name) and isinstance(target.slice, ast.Constant)):
                name = self.temp()
                lets.append(S("let", [value], (name, value.t)))
                value = self.local(name, value.t)
            box = self.expr(target.value)
            return [*lets, S("expr", [self.set_item(box, target.slice, value, st)])]
        if isinstance(target, (ast.Tuple, ast.List)):
            return self.unpack(target, value, st)
        raise Unsupported(target, "this assignment is not supported")

    _DYNAMIC_BUILTINS = frozenset({"eval", "exec", "compile", "__import__", "setattr", "delattr", "getattr", "globals", "locals", "vars"})

    def place(self, target: ast.Attribute) -> E:
        if isinstance(target.value, ast.Name) and target.value.id in self.classes and self.variable(target.value.id, target) is None:
            cls = self.classes[target.value.id]
            self._check_class_attr_store(cls, target.attr, target)
            return self.static(cls, target.attr)
        obj = self.unwrapped(self.expr(target.value))
        t = res(obj.t)
        if t.k == "var":
            self.pending(target)
            return E("pending", self.here(target))
        if t.k == "cls":
            cls = self.classes[t.n]
            self._check_class_attr_store(cls, target.attr, target)
            return self.static(cls, target.attr)
        if t.k != "class":
            raise Unsupported(target, f"{t!r} has no attribute that can be set")
        cls = self.classes[t.n]
        if cls.row is not None and self.fn.cls is not cls or cls.kinds.get(target.attr) == "property":
            raise Unsupported(target, f"{target.attr} cannot be set")
        ft = self.field_type(cls, target.attr)
        if ft is None:
            raise Unsupported(target, f"{t.n} has no attribute {target.attr} set in its own methods")
        return E("field", ft, [obj], target.attr)

    @staticmethod
    def _check_class_attr_store(cls: Class, attr: str, node) -> None:
        if any(attr in c.methods or attr in c.kinds for c in cls.mro):
            raise Unsupported(node, f"monkey-patching method {cls.name}.{attr} is not supported")
        if attr.startswith("__") and attr.endswith("__"):
            raise Unsupported(node, f"monkey-patching dunder attribute {cls.name}.{attr} is not supported")
        if not any(attr in c.statics for c in cls.mro):
            raise Unsupported(node, f"monkey-patching new class attribute {cls.name}.{attr} outside its class body is not supported")

    def set_item(self, box: E, index: ast.expr, value: E, st) -> E:
        box = self.unwrapped(box)
        t = res(box.t)
        if t.k == "var":
            self.pending(st, lambda: self.unify(t, T("list", T("var")), st))
            self.expr(index)
            return E("pending", NONE)
        if isinstance(index, ast.Slice):
            if t.k != "list" or index.step is not None:
                raise Unsupported(st, "this slice assignment is not supported")
            elem, it = self.iterate(value, st)
            self.unify(elem, t.a[0], st)
            return E("rt", NONE, [box, *self.bounds(index)[:2], it], "list_set_slice")
        key = self.expr(index)
        if t.k == "bytearray":
            return E("rt", NONE, [box, self.whole(key, st), self.whole(value, st)], "bytearray_set")
        if t.k in ("list", "deque"):
            return E("rt", NONE, [box, self.whole(key, st), self.to(value, t.a[0], st)], f"{t.k}_set")
        if t.k in ("dict", "counter"):
            return E("rt", NONE, [box, self.to(key, t.a[0], st), self.to(value, t.a[1], st)], "dict_set")
        if t.k == "class":
            return self.call_method(box, "__setitem__", [key, value], st)
        raise Unsupported(st, f"{t!r} does not support item assignment")

    def unpack(self, target, value: E, st) -> list[S]:
        out: list[S] = []
        value = self.unwrapped(value)
        if not _simple(value):
            name = self.temp()
            out.append(S("let", [value], (name, value.t)))
            value = self.local(name, value.t)
        t = res(value.t)
        star = next((i for i, x in enumerate(target.elts) if isinstance(x, ast.Starred)), None)
        if t.k == "var":
            self.pending(st, lambda: self.unify(t, T("tuple", *[T("var") for _ in target.elts]), st))
            for x in target.elts:
                out += self.store(x.value if isinstance(x, ast.Starred) else x, E("pending", self.here(x, "u")), st)
            return out
        if t.k == "class" and self.classes[t.n].row is not None:
            row = self.classes[t.n].row
            items = [E("field", self.field_type(self.classes[t.n], n), [value], n) for n in row]
        elif t.k == "tuple":
            items = [E("item", x, [value], i) for i, x in enumerate(t.a)]
        else:
            elem, it = self.iterate(value, st)
            name = self.temp()
            row_t = T("list", elem)
            fixed = len(target.elts) - (star is not None)
            out.append(S("let", [E("rt", row_t, [it, _const(fixed), _const(star is not None)], "unpack")], (name, row_t)))
            row = self.local(name, row_t)
            for i, x in enumerate(target.elts):
                if isinstance(x, ast.Starred):
                    stop = E("rt", INT, [E("rt", INT, [row], "len"), _const(fixed - i)], "int_sub")
                    out += self.store(x.value, E("rt", row_t, [row, self.some(_const(i)), self.some(stop), self.some(_const(1))], "list_slice"), st)
                else:
                    out += self.store(x, E("rt", elem, [row, _const(i if star is None or i < star else i - len(target.elts))], "list_get"), st)
            return out
        fixed = len(target.elts) - (star is not None)
        if len(items) != fixed if star is None else len(items) < fixed:
            raise Unsupported(st, "the number of values does not match the number of names")
        for i, x in enumerate(target.elts):
            if isinstance(x, ast.Starred):
                got = items[i:len(items) - (fixed - i)]
                elem_t = self.here(x, "e")
                out += self.store(x.value, E("list", T("list", elem_t), [self.to(g, elem_t, st) for g in got]), st)
            else:
                out += self.store(x, items[i if star is None or i < star else i - len(target.elts)], st)
        return out

    @staticmethod
    def some(e: E) -> E:
        return E("coerce", T("opt", e.t), [e])

    def s_Assign(self, st):  # noqa: N802
        first = st.targets[0]
        if isinstance(first, ast.Tuple) and isinstance(st.value, ast.Tuple) and len(st.targets) == 1 and len(first.elts) == len(st.value.elts) and not any(isinstance(x, ast.Starred) for x in [*first.elts, *st.value.elts]):
            out, values = [], []
            for x in st.value.elts:
                e = self.expr(x)
                if e.op != "const":
                    name = self.temp()
                    out.append(S("let", [e], (name, e.t)))
                    e = self.local(name, e.t)
                values.append(e)
            for x, e in zip(first.elts, values):
                out += self.store(x, e, st)
            return out
        value = self.expr(st.value, want=self.wanted(first))
        if len(st.targets) == 1:
            return self.store(first, value, st)
        name = self.temp()
        out = [S("let", [value], (name, value.t))]
        for target in st.targets:
            out += self.store(target, self.local(name, value.t), st)
        return out

    def wanted(self, target) -> T | None:
        """The type already known for a variable; helps only to read literals."""
        return None

    def s_AnnAssign(self, st):  # noqa: N802
        note = self.annotation(st.annotation)
        if isinstance(st.target, ast.Name):
            key = f"{self.fn.name}|{st.target.id}" if self.fn is not self.main else f"g|{st.target.id}"
            t = self.slot(key, note)
            if self.fn is not self.main and st.target.id not in self.fn.outer:
                self.fn.slots.setdefault(st.target.id, t)
        if st.value is None:
            return []
        old_hint = getattr(self, "_json_hint", None)
        self._json_hint = note
        try:
            val = self.expr(st.value)
        finally:
            self._json_hint = old_hint
        return self.store(st.target, val, st)

    def s_AugAssign(self, st):  # noqa: N802
        op = type(st.op)
        if op not in OPERATORS:
            raise Unsupported(st, "this operator is not supported")
        out: list[S] = []
        target = st.target
        if isinstance(target, ast.Name):
            place = self.variable(target.id, target)
            if place is None:
                raise Unsupported(target, f"{target.id} is not defined")
            current = place
        elif isinstance(target, ast.Attribute):
            place = self.place(target)
            if place.op == "field" and not _simple(place.a[0]):
                name = self.temp()
                out.append(S("let", [place.a[0]], (name, place.a[0].t)))
                place = E("field", place.t, [self.local(name, place.a[0].t)], place.v)
            current = place
        else:
            box = self.unwrapped(self.expr(target.value))
            if not _simple(box):
                name = self.temp()
                out.append(S("let", [box], (name, box.t)))
                box = self.local(name, box.t)
            if isinstance(target.slice, ast.Slice):
                raise Unsupported(st, "this assignment is not supported")
            key = self.expr(target.slice)
            if not _simple(key):
                name = self.temp()
                out.append(S("let", [key], (name, key.t)))
                key = self.local(name, key.t)
            current = self.get_item(box, key, target)
        kind = res(current.t).k
        if kind == "bytearray":
            if op is not ast.Add:
                raise Unsupported(st, "this operator is not supported on a bytearray")
            elem, it = self.iterate(self.expr(st.value), st)
            self.unify(elem, INT, st)
            return [*out, S("expr", [E("rt", NONE, [current, it], "bytearray_extend")])]
        if kind in ("list", "set", "deque", "counter", "dict") and not (op is ast.Mult):
            value = self.expr(st.value)
            if kind in ("list", "deque") and op is ast.Add:
                elem, it = self.iterate(value, st)
                self.flow(elem, res(current.t).a[0], st)
                return [*out, S("expr", [E("rt", NONE, [current, it], f"{kind}_extend")])]
            if kind == "set" and op is ast.BitOr:
                self.flow(value.t, current.t, st)
                return [*out, S("expr", [E("rt", NONE, [current, E("rt", value.t, [value], "iter_any_order")], "set_update")])]
            if kind == "dict" and op is ast.BitOr:
                self.flow(value.t, current.t, st)
                return [*out, S("expr", [E("rt", NONE, [current, value], "dict_update")])]
            if kind == "set" and op in (ast.BitAnd, ast.Sub, ast.BitXor):
                self.flow(value.t, current.t, st)
                return [*out, S("expr", [E("rt", NONE, [current, value], f"set_i{OPERATORS[op]}")])]
            raise Unsupported(st, "this operator is not supported here")
        if kind == "list":
            raise Unsupported(st, "*= on a list is not supported")
        value = self.binary(OPERATORS[op], current, self.expr(st.value), st)
        if isinstance(target, ast.Subscript):
            t = res(box.t)
            if t.k == "var":
                return out
            if t.k == "class":
                return [*out, S("expr", [self.call_method(box, "__setitem__", [key, value], st)])]
            name = "dict_set" if t.k in ("dict", "counter") else f"{t.k}_set"
            slot = t.a[-1]
            index = self.to(key, t.a[0], st) if name == "dict_set" else self.whole(key, st)
            return [*out, S("expr", [E("rt", NONE, [box, index, self.to(value, slot, st)], name)])]
        if isinstance(target, ast.Name):
            return [*out, *self.store(target, value, st)]
        return [*out, S("assign", [place, self.to(value, place.t, st)])]

    def branch(self, body, facts: set[str]) -> tuple[list[S], set[str] | None, set[str]]:
        kept = (None if self.assigned is None else set(self.assigned)), set(self.facts)
        self.facts |= facts
        out = self.block(body)
        after = self.assigned, self.facts
        self.assigned, self.facts = kept
        return out, *after

    @staticmethod
    def merge(a: set[str] | None, b: set[str] | None) -> set[str] | None:
        return b if a is None else a if b is None else a & b

    def s_If(self, st):  # noqa: N802
        known = self.static_test(st.test)
        if known is not None:
            return self.block(st.body if known else st.orelse)
        test = self.truth(st.test)
        yes, no = self.known(st.test)
        body, a1, f1 = self.branch(st.body, yes)
        other, a2, f2 = self.branch(st.orelse, no)
        self.assigned = self.merge(a1, a2)
        self.facts = f2 if a1 is None else f1 if a2 is None else f1 & f2
        return S("if", [test], None, body, other)

    def static_test(self, test: ast.expr) -> bool | None:
        if self._main_guard(test):
            return True
        if isinstance(test, ast.Name) and test.id == "TYPE_CHECKING":
            return False
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            inner = self.static_test(test.operand)
            return None if inner is None else not inner
        if isinstance(test, ast.Call) and isinstance(test.func, ast.Name) and test.func.id == "isinstance" and len(test.args) == 2:
            e = self.expr(test)
            return e.v if e.op == "const" else None
        return None

    def known(self, test: ast.expr) -> tuple[set[str], set[str]]:
        """Names and attributes that cannot be None when the test is true, and when it is false."""
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            yes, no = self.known(test.operand)
            return no, yes
        if isinstance(test, ast.BoolOp):
            parts = [self.known(v) for v in test.values]
            both = isinstance(test.op, ast.And)
            joined = set().union(*(p[0 if both else 1] for p in parts))
            return (joined, set()) if both else (set(), joined)
        if isinstance(test, (ast.Name, ast.Attribute)):
            return {ast.unparse(test)}, set()
        if isinstance(test, ast.NamedExpr):
            return {test.target.id}, set()
        if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.comparators[0], ast.Constant) and test.comparators[0].value is None:
            left = test.left.target if isinstance(test.left, ast.NamedExpr) else test.left
            if isinstance(left, (ast.Name, ast.Attribute)):
                name = {ast.unparse(left)}
                if isinstance(test.ops[0], (ast.IsNot, ast.NotEq)):
                    return name, set()
                return set(), name
        return set(), set()

    def loop(self, st, body, facts=frozenset()) -> tuple[list[S], list[S], str]:
        """The body of a loop, its ``else`` block and the name of the flag that says it was left by ``break``."""
        for n in ast.walk(st):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                self.forget(n.id)
            elif isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store):
                self.facts = {f for f in self.facts if not f.endswith("." + n.attr)}
        flag = self.temp() if st.orelse else ""
        self.loops.append({"flag": flag, "breaks": []})
        before = set(self.assigned)
        out, _, _ = self.branch(body, set(facts))
        breaks = self.loops.pop()["breaks"]
        endless = isinstance(st, ast.While) and isinstance(st.test, ast.Constant) and bool(st.test.value)
        self.assigned = None if endless else before
        other: list[S] = []
        if st.orelse:
            other = self.block(st.orelse)
        for b in breaks:
            self.assigned = self.merge(self.assigned, b)
        return out, other, flag

    def looped(self, main: S, other: list[S], flag: str) -> list[S]:
        if not flag:
            return [main]
        return [S("let", [_const(True)], (flag, BOOL)), main, S("if", [self.local(flag, BOOL)], None, other, [])]

    def s_While(self, st):  # noqa: N802
        for n in ast.walk(st):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                self.forget(n.id)
        test = _const(True) if isinstance(st.test, ast.Constant) and st.test.value else self.truth(st.test)
        body, other, flag = self.loop(st, st.body, self.known(st.test)[0])
        return self.looped(S("while", [test], None, body), other, flag)

    def s_For(self, st):  # noqa: N802
        call = st.iter
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "range" and self.variable("range", call) is None:
            a = [self.whole(self.expr(x), st) for x in call.args]
            a = [_const(0), a[0], _const(1)] if len(a) == 1 else [*a, _const(1)] if len(a) == 2 else a
            kind, t = "range", INT
        else:
            t, it = self.iterate(self.expr(call), st)
            a, kind = [it], "for"
        name = self.temp()
        before = set(self.assigned)
        first = self.store(st.target, self.local(name, t), st)
        inside = set(self.assigned)
        body, other, flag = self.loop(st, st.body)
        if self.assigned is not None and inside - before and not st.orelse:
            self.assigned -= inside - before
        return self.looped(S(kind, a, (name, t), [*first, *body]), other, flag)

    def s_Break(self, st):  # noqa: N802
        self.loops[-1]["breaks"].append(self.assigned)
        flag = self.loops[-1]["flag"]
        self.assigned = None
        return [*([S("assign", [self.local(flag, BOOL), _const(False)])] if flag else []), S("break")]

    def s_Continue(self, st):  # noqa: N802
        self.assigned = None
        return S("continue")

    def s_Raise(self, st):  # noqa: N802
        if st.exc is None:
            if not self.handlers:
                raise Unsupported(st, "raise without an exception is only supported inside except")
            out = S("raise", [self.local(self.handlers[-1], T("class", n="BaseException"))])
        else:
            node = st.exc
            if isinstance(node, ast.Name) and node.id in self.classes:
                node = ast.copy_location(ast.Call(node, [], []), node)
            e = self.unwrapped(self.expr(node))
            if res(e.t).k != "class" or not self.classes[res(e.t).n].is_error:
                raise Unsupported(st, "only exceptions can be raised")
            out = S("raise", [e])
        self.assigned = None
        return out

    def s_Try(self, st):  # noqa: N802
        before = set(self.assigned)
        if st.finalbody and any(isinstance(n, (ast.Return, ast.Break, ast.Continue)) for x in st.finalbody for n in ast.walk(x)):
            raise Unsupported(st, "leaving a finally block early is not supported")
        flag = self.temp() if st.orelse and st.handlers else ""
        body, after, facts = self.branch(st.body, set())
        self.facts &= facts
        other: list[S] = []
        if st.orelse:
            self.assigned = after
            if after is not None:
                other, after, _ = self.branch(st.orelse, set())
        handlers = []
        for h in st.handlers:
            types = [] if h.type is None else h.type.elts if isinstance(h.type, ast.Tuple) else [h.type]
            names = []
            for x in types:
                if not (isinstance(x, ast.Name) and x.id in self.classes and self.classes[x.id].is_error):
                    raise Unsupported(h, f"except {ast.unparse(x)} is not supported")
                if x.id == "RecursionError" and self.target in ("rust", "cpp"):
                    raise Unsupported(h, "the limit on nested calls does not exist in this target, so RecursionError cannot be caught")
                names.append(x.id)
            names = names or ["BaseException"]
            caught = self.temp()
            t = names[0]
            for n in names[1:]:
                t = self.common(t, n)
            self.assigned = set(before)
            first = []
            if h.name:
                first = self.store(ast.copy_location(ast.Name(h.name, ast.Store()), h), self.local(caught, T("class", n=t)), h)
            self.handlers.append(caught)
            kept = self.assigned
            got, done, _ = self.branch(h.body, set())
            self.handlers.pop()
            del kept
            after = self.merge(after, done - {h.name} if done is not None else None)
            handlers.append((names, caught, T("class", n=t), [*first, *got]))
        final: list[S] = []
        if st.finalbody:
            self.assigned = set(before)
            final = self.block(st.finalbody)
        self.assigned = after
        if after is not None and self.assigned is not None:
            self.assigned |= before
        if flag:
            body = [*body, S("assign", [self.local(flag, BOOL), _const(True)])]
        if not st.handlers and st.orelse:
            body, other = [*body, *other], []
        main = S("try", [], handlers, body, final if not flag else [])
        if not flag:
            return main
        out = [S("let", [_const(False)], (flag, BOOL)), main, S("if", [self.local(flag, BOOL)], None, other, [])]
        return S("try", [], [], out, final) if final else out

    def s_Assert(self, st):  # noqa: N802
        test = self.truth(st.test)
        made = ast.copy_location(ast.Call(ast.Name("AssertionError", ast.Load()), [st.msg] if st.msg else [], []), st)
        kept, facts = set(self.assigned), set(self.facts)
        error = self.expr(made)
        self.assigned, self.facts = kept, facts | self.known(st.test)[0]
        return S("if", [E("not", BOOL, [test])], None, [S("raise", [error])])

    def s_Delete(self, st):  # noqa: N802
        out = []
        for x in st.targets:
            if not isinstance(x, ast.Subscript):
                raise Unsupported(st, "del is only supported on items")
            box = self.unwrapped(self.expr(x.value))
            t = res(box.t)
            if t.k == "var":
                self.pending(st)
            elif t.k in ("dict", "counter"):
                out.append(S("expr", [E("rt", NONE, [box, self.to(self.expr(x.slice), t.a[0], st)], "dict_del")]))
            elif t.k == "list" and isinstance(x.slice, ast.Slice) and x.slice.step is None:
                out.append(S("expr", [E("rt", NONE, [box, *self.bounds(x.slice)[:2], E("rt", T("iter", t.a[0]), [E("list", t, [])], "iter")], "list_set_slice")]))
            elif t.k == "list" and not isinstance(x.slice, ast.Slice):
                out.append(S("expr", [E("rt", t.a[0], [box, self.whole(self.expr(x.slice), st)], "list_del")]))
            else:
                raise Unsupported(st, f"del on {t!r} is not supported")
        return out

    def s_Match(self, st):  # noqa: N802
        """``match`` becomes a chain of tests on a variable."""
        name = f"_match{self.order[id(st)][1:]}"
        subject = ast.Name(name, ast.Load())
        self.fn.counts[name] = 1  # type: ignore[attr-defined]
        if self.fn is self.main:
            self.global_names.add(name)
        out = self.store(ast.copy_location(ast.Name(name, ast.Store()), st), self.expr(st.subject), st)
        chain: list[ast.stmt] = []
        for number, case in reversed(list(enumerate(st.cases))):
            tests, binds = self.pattern(subject, case.pattern)
            test = ast.BoolOp(ast.And(), tests) if len(tests) > 1 else tests[0] if tests else ast.Constant(True)
            body = [*binds, *case.body]
            if case.guard is not None:
                if binds:
                    raise Unsupported(case.pattern, "a guard on a pattern that binds names is not supported")
                test = ast.BoolOp(ast.And(), [test, case.guard])
            if isinstance(test, ast.Constant):
                chain = body
            else:
                chain = [ast.If(test, body, chain)]
            for n, node in enumerate(x for s in chain for x in ast.walk(s)):
                self.order.setdefault(id(node), f"{name}.{number}.{n}")
                if isinstance(node, (ast.expr, ast.stmt)) and not hasattr(node, "lineno"):
                    node.lineno = st.lineno
            self.kept = getattr(self, "kept", [])
            self.kept.append(chain)
        return [*out, *self.block(chain)]

    def pattern(self, subject: ast.expr, p) -> tuple[list[ast.expr], list[ast.stmt]]:
        if isinstance(p, ast.MatchValue):
            return [ast.Compare(subject, [ast.Eq()], [p.value])], []
        if isinstance(p, ast.MatchSingleton):
            return [ast.Compare(subject, [ast.Is()], [ast.Constant(p.value)])], []
        if isinstance(p, ast.MatchOr):
            parts = [self.pattern(subject, x) for x in p.patterns]
            if any(b for _, b in parts) or any(not t for t, _ in parts):
                raise Unsupported(p, "this pattern is not supported")
            return [ast.BoolOp(ast.Or(), [ast.BoolOp(ast.And(), t) if len(t) > 1 else t[0] for t, _ in parts])], []
        if isinstance(p, ast.MatchAs):
            tests, binds = self.pattern(subject, p.pattern) if p.pattern else ([], [])
            return tests, [*binds, ast.Assign([ast.Name(p.name, ast.Store())], subject)] if p.name else binds
        if isinstance(p, ast.MatchSequence) and not any(isinstance(x, ast.MatchStar) for x in p.patterns):
            tests = [ast.Compare(ast.Call(ast.Name("len", ast.Load()), [subject], []), [ast.Eq()], [ast.Constant(len(p.patterns))])]
            binds: list[ast.stmt] = []
            for i, x in enumerate(p.patterns):
                t, b = self.pattern(ast.Subscript(subject, ast.Constant(i), ast.Load()), x)
                tests += t
                binds += b
            return tests, binds
        raise Unsupported(p, "this pattern is not supported")

    # ---- expressions ---------------------------------------------------------------------------------------------

    def expr(self, node: ast.expr, want: T | None = None) -> E:
        handler = getattr(self, f"x_{type(node).__name__}", None)
        if handler is None:
            raise Unsupported(node, f"{type(node).__name__} expressions are not supported")
        return handler(node)

    def raw(self, node: ast.expr) -> E:
        """The value as stored: ``None`` is still possible."""
        kept, self.facts = self.facts, set()
        try:
            return self.expr(node)
        finally:
            self.facts = kept

    def narrowed(self, e: E, node: ast.expr) -> E:
        t = res(e.t)
        return E("unwrap", t.a[0], [e]) if t.k == "opt" and self.facts and ast.unparse(node) in self.facts else e

    @staticmethod
    def unwrapped(e: E) -> E:
        t = res(e.t)
        return E("unwrap", t.a[0], [e]) if t.k == "opt" else e

    def whole(self, e: E, node) -> E:
        e = self.unwrapped(e)
        if res(e.t).k in ("float", "num"):
            raise Unsupported(node, "a float cannot be used here")
        self.flow(e.t, INT, node) if res(e.t).k != "bool" else None
        return E("coerce", INT, [e])

    def x_Constant(self, node):  # noqa: N802
        if node.value is Ellipsis or isinstance(node.value, complex):
            raise Unsupported(node, "this constant is not supported")
        if type(node.value) is int and not LOW <= node.value <= HIGH and self.target not in ("javascript", "typescript"):
            raise Unsupported(node, "integers beyond 64 bits are not supported for this target")
        if isinstance(node.value, str) and any(0xD800 <= ord(c) < 0xE000 for c in node.value):
            raise Unsupported(node, "lone surrogates are not supported")
        return _const(node.value)

    def x_Name(self, node):  # noqa: N802
        found = self.variable(node.id, node)
        if found is not None:
            return self.narrowed(found, node)
        if node.id == "__name__":
            return _const("__main__")
        if node.id in self.functions:
            fn = self.function(node.id, self.functions[node.id], node)
            return E("func", T("func", *[t for _, t in fn.params], fn.ret), v=fn)
        if node.id in self.classes:
            return E("cls", T("cls", n=node.id), v=node.id)
        module, name = self.imports.get(node.id, ("", ""))
        if name in CONSTANTS.get(module, {}):
            return _const(CONSTANTS[module][name])
        return self.as_function(node)

    def as_function(self, node) -> E:
        """A built-in function used as a value becomes a lambda of one argument."""
        text = ast.unparse(node)
        made = self.lambdas.get(id(node))
        if made is None:
            two = self._origin(node)[1] in ("max", "min", "pow", "gcd", "add", "mul", "sub")
            if self._origin(node)[0] == "operator":
                sign = {"add": "+", "mul": "*", "sub": "-", "xor": "^", "or_": "|", "and_": "&"}.get(self._origin(node)[1])
                if sign is None:
                    raise Unsupported(node, f"{text} is not supported")
                made = ast.parse(f"lambda x, y: x {sign} y", mode="eval").body
            else:
                made = ast.parse(f"lambda x, y: {text}(x, y)" if two else f"lambda x: {text}(x)", mode="eval").body
            for n, x in enumerate(ast.walk(made)):
                self.order[id(x)] = f"{self.order.get(id(node), 'x')}.f{n}"
                if hasattr(x, "lineno"):
                    x.lineno = node.lineno
            self.lambdas[id(node)] = made
        if isinstance(node, ast.Name) and not hasattr(self, f"b_{node.id}") and self._origin(node)[0] == "":
            raise Unsupported(node, f"{node.id} is not defined or not supported")
        return self.expr(made)

    def x_Lambda(self, node):  # noqa: N802
        return self.closure(node, "lambda")

    def x_JoinedStr(self, node):  # noqa: N802
        parts = []
        for x in node.values:
            if isinstance(x, ast.Constant):
                parts.append(_const(x.value))
                continue
            value = self.expr(x.value) if res(self.raw(x.value).t).k != "opt" else self.raw(x.value)
            if x.conversion == 114:
                value = self.show(value, "repr", x)
            elif x.conversion == 115:
                value = self.show(value, "str", x)
            elif x.conversion != -1:
                raise Unsupported(x, "!a is not supported")
            if x.format_spec is not None:
                spec = self.expr(x.format_spec)
                parts.append(self.formatted(value, spec, x))
            else:
                parts.append(self.show(value, "str", x))
        return E("join", STR, parts) if parts else _const("")

    def formatted(self, value: E, spec: E, node) -> E:
        value = self.unwrapped(value)
        k = res(value.t).k
        if k == "var":
            self.pending(node)
        elif k == "class":
            return self.show(value, "str", node) if spec.op == "join" and all(p.v == "" for p in spec.a) else self._no(node, "a format for this object")
        elif k not in ("int", "float", "num", "str", "bool"):
            self._no(node, f"a format for {k}")
        return E("rt", STR, [value, spec], "format")

    @staticmethod
    def _no(node, what: str) -> NoReturn:
        raise Unsupported(node, f"{what} is not supported")

    def show(self, e: E, how: str, node) -> E:
        """``str()`` or ``repr()`` of a value; the runtime knows how, except for objects without their own text."""
        self.showable(res(e.t), node)
        if res(e.t).k == "path":
            return e if how == "str" else E("rt", STR, [e], how)
        return e if how == "str" and res(e.t).k == "str" else E("rt", STR, [e], how)

    def showable(self, t: T, node, depth: int = 0) -> None:
        t = res(t)
        if t.k == "class":
            cls = self.classes[t.n]
            for c in [c for c in self.classes.values() if cls in c.mro and (c is cls or c.name in self.instantiated)]:
                found = [m for m in ("__str__", "__repr__") if c.find(m)]
                if not found and not c.is_error:
                    if c is cls and c.name not in self.instantiated:
                        continue
                    raise Unsupported(node, f"{c.name} has no __str__ or __repr__, so its text is a memory address")
                for m in found:
                    self.dunder(c, m, node)
        elif t.k in ("func", "iter", "cls", "bytearray"):
            raise Unsupported(node, f"the text of a {t.k} is not supported")
        elif t.k == "set" and depth == 0 and not self.any_order:
            raise Unsupported(node, "the order in which a set is printed is not supported")
        elif t.k == "var":
            self.pending(node, lambda: self.bind(t, T("none"), node) if depth else None)
        for x in t.a:
            if depth < 6:
                self.showable(x, node, depth + 1)

    any_order = False

    def dunder(self, cls: Class, name: str, node) -> Function:
        fn = self.method(cls, name)
        want = {"__str__": STR, "__repr__": STR, "__eq__": BOOL, "__lt__": BOOL, "__le__": BOOL, "__gt__": BOOL, "__ge__": BOOL,
                "__hash__": INT, "__len__": INT, "__bool__": BOOL, "__contains__": BOOL}.get(name)
        if want is not None:
            self.flow(fn.ret, want, node)
        return fn

    def x_BoolOp(self, node):  # noqa: N802
        parts = [self.raw(v) for v in node.values]
        if all(res(p.t).k == "bool" for p in parts):
            return self.truth(node)
        both = isinstance(node.op, ast.And)
        slot = self.here(node)
        kept = set(self.facts)
        values = []
        for i, v in enumerate(node.values):
            e = self.raw(v)
            last = i == len(node.values) - 1
            if not both and not last and res(e.t).k == "opt":
                self.flow(res(e.t).a[0], slot, node)  # None is false, so it is never the result here
            elif last or not (res(e.t).k == "none"):
                self.flow(self.expr(v).t if last else e.t, slot, node)
            values.append(self.expr(v) if last else e)
            yes, no = self.known(v)
            self.facts |= yes if both else no
        self.facts = kept
        out = self.expr_to(values[-1], slot)
        for e in reversed(values[:-1]):
            name = self.temp()
            held = self.local(name, e.t)
            test = E("rt", BOOL, [held], "truth")
            mine = self.expr_to(self.unwrapped(held) if not both and res(e.t).k == "opt" and res(slot).k != "opt" else held, slot)
            out = E("block", slot, v=([S("let", [e], (name, e.t))], E("cond", slot, [test, out, mine] if both else [test, mine, out])))
        return out

    @staticmethod
    def expr_to(e: E, t: T) -> E:
        return E("coerce", t, [e])

    def truth(self, node: ast.expr) -> E:
        if isinstance(node, ast.BoolOp):
            kept = set(self.facts)
            both = isinstance(node.op, ast.And)
            parts = []
            for v in node.values:
                parts.append(self.truth(v))
                yes, no = self.known(v)
                self.facts |= yes if both else no
            self.facts = kept
            return E("and" if both else "or", BOOL, parts)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return E("not", BOOL, [self.truth(node.operand)])
        return self.true(self.raw(node) if isinstance(node, (ast.Name, ast.Attribute)) else self.expr(node), node)

    def true(self, e: E, node) -> E:
        t = res(e.t)
        if t.k == "bool":
            return e
        if t.k == "var":
            self.pending(node, lambda: self.bind(t, BOOL, node))
        inner = res(t.a[0]) if t.k == "opt" else t
        if inner.k == "class":
            cls = self.classes[inner.n]
            for name in ("__bool__", "__len__"):
                if cls.find(name):
                    if t.k == "opt":
                        raise Unsupported(node, f"the truth of an object that has {name} or is None is not supported")
                    self.dunder(cls, name, node)
                    got = self.call_method(e, name, [], node)
                    return got if name == "__bool__" else E("rt", BOOL, [got], "truth")
            return E("rt", BOOL, [e], "is_some") if t.k == "opt" else E("rt", BOOL, [e], "always")
        if inner.k in ("func", "iter", "cls"):
            return E("rt", BOOL, [e], "is_some") if t.k == "opt" else E("rt", BOOL, [e], "always")
        return E("rt", BOOL, [e], "truth")

    def x_UnaryOp(self, node):  # noqa: N802
        if isinstance(node.op, ast.Not):
            return self.truth(node)
        if isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant) and type(node.operand.value) in (int, float):
            return _const(-node.operand.value)
        e = self.unwrapped(self.expr(node.operand))
        t = res(e.t)
        if t.k == "class" and isinstance(node.op, ast.USub):
            return self.call_method(e, "__neg__", [], node)
        if t.k == "var":
            self.pending(node, lambda: self.bind(t, INT, node))
            return E("pending", self.here(node))
        if t.k not in NUMERIC or isinstance(node.op, ast.Invert) and t.k not in ("int", "bool"):
            raise Unsupported(node, f"this operator on {t!r} is not supported")
        kind = INT if t.k == "bool" else e.t
        name = {ast.USub: "neg", ast.UAdd: "pos", ast.Invert: "invert"}[type(node.op)]
        value = E("coerce", kind, [e])
        return value if name == "pos" else E("rt", kind, [value], f"{res(kind).k}_{name}")

    def x_BinOp(self, node):  # noqa: N802
        if type(node.op) not in OPERATORS:
            raise Unsupported(node, "this operator is not supported")
        if isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
            return self.percent(node)
        return self.binary(OPERATORS[type(node.op)], self.expr(node.left), self.expr(node.right), node)

    def percent(self, node) -> E:
        args = node.right.elts if isinstance(node.right, ast.Tuple) else [node.right]
        values = [self.unwrapped(self.expr(a)) for a in args]
        parts, last, used = [], 0, 0
        text = node.left.value
        for m in re.finditer(r"%(?:(%)|([-+0 #]*)(\d*)(?:\.(\d+))?([a-zA-Z]))", text):
            parts.append(_const(text[last:m.start()]))
            last = m.end()
            if m[1]:
                parts.append(_const("%"))
                continue
            flags, width, precision, kind = m[2], m[3], m[4], m[5]
            if used >= len(values) or kind not in "disrfeEgGxXo" or set(flags) - set("-+0") or kind in "sr" and precision:
                raise Unsupported(node, "this % format is not supported")
            e = values[used]
            used += 1
            k = res(e.t).k
            if kind in "sr":
                e = self.show(e, "str" if kind == "s" else "repr", node)
                parts.append(E("rt", STR, [e, _const(("<" if "-" in flags else ">") + width)], "format") if width else e)
                continue
            if k == "var":
                self.pending(node)
            elif k == "float" and kind in "di":
                e = E("rt", INT, [e], "float_to_int")
            elif k not in ("int", "float", "bool") or k == "float" and kind in "xXo":
                raise Unsupported(node, "this % format is not supported")
            else:
                e = E("coerce", INT if k == "bool" else e.t, [e])
            spec = ("<" if "-" in flags else "") + ("+" if "+" in flags else "") + ("0" if "0" in flags and "-" not in flags else "") + width
            spec += (f".{precision}" if precision and kind in "feEgG" else "") + ("d" if kind in "di" else kind)
            if precision and kind not in "feEgG" or k == "int" and kind in "feEgG" and False:
                raise Unsupported(node, "this % format is not supported")
            parts.append(E("rt", STR, [e, _const(spec)], "format"))
        if used != len(values) or "%" in re.sub(r"%(?:%|[-+0 #]*\d*(?:\.\d+)?[a-zA-Z])", "", text):
            raise Unsupported(node, "this % format is not supported")
        parts.append(_const(text[last:]))
        return E("join", STR, [p for p in parts if p.op != "const" or p.v != ""] or [_const("")])

    def binary(self, op: str, a: E, b: E, node) -> E:
        a, b = self.unwrapped(a), self.unwrapped(b)
        s, t = res(a.t), res(b.t)
        if s.k == "class" or t.k == "class":
            name = {"truediv": "truediv", "floordiv": "floordiv"}.get(op, op)
            if s.k == "class" and self.classes[s.n].find(f"__{name}__"):
                return self.call_method(a, f"__{name}__", [b], node)
            if t.k == "class" and self.classes[t.n].find(f"__r{name}__") and s.k != "var":
                return self.call_method(b, f"__r{name}__", [a], node)
            if s.k != "var" and t.k != "var":
                raise Unsupported(node, f"{op} of {s!r} and {t!r} is not supported")
        if s.k == "var" or t.k == "var":
            other = t if s.k == "var" else s
            if other.k in NUMERIC or other.k == "var" or op == "add":
                self.pending(node, lambda: self.unify(s, T("int") if other.k == "bool" else t, node) if s is not t else self.bind(s, INT, node))
            else:
                self.pending(node)
            return E("pending", self.here(node))
        if s.k in NUMERIC and t.k in NUMERIC:
            return self.arithmetic(op, a, b, node)
        if op == "add" and s.k == t.k == "str":
            return E("join", STR, [*(a.a if a.op == "join" else [a]), b])
        if op == "truediv" and s.k == "path" and t.k in ("str", "path"):
            fn = self.function("_py_path_join", self.prelude["_py_path_join"], node)
            return E("call", T("path"), [E("coerce", STR, [a]), E("coerce", STR, [b])], fn)
        if op == "add" and s.k == t.k and s.k in ("list", "vtuple", "bytes"):
            if s.k != "bytes":
                self.unify(s, t, node)
            return E("rt", a.t, [a, b], f"{s.k}_concat")
        if op == "add" and s.k == t.k == "tuple":
            return E("tuplecat", T("tuple", *s.a, *t.a), [a, b])
        if op == "add" and {s.k, t.k} == {"tuple", "vtuple"}:
            elem = (s if s.k == "vtuple" else t).a[0]
            whole = T("vtuple", elem)
            return E("rt", whole, [self.to(a, whole, node), self.to(b, whole, node)], "vtuple_concat")
        if op == "mul" and (s.k in ("str", "list", "vtuple", "bytes", "tuple") and t.k in ("int", "bool") or t.k in ("str", "list") and s.k in ("int", "bool")):
            box, count = (a, b) if t.k in ("int", "bool") and s.k not in ("int", "bool") else (b, a)
            if res(box.t).k == "tuple":
                box = self.to(box, T("vtuple", self.here(node, "m")), node)
            return E("rt", box.t, [box, self.whole(count, node)], f"{res(box.t).k}_repeat")
        if s.k == t.k == "set" and op in ("or", "and", "sub", "xor"):
            self.unify(s, t, node)
            return E("rt", a.t, [a, b], f"set_{op}")
        if s.k == t.k == "counter" and op in ("add", "sub"):
            self.unify(s, t, node)
            return E("rt", a.t, [a, b], f"counter_{op}")
        if s.k == t.k == "dict" and op == "or":
            self.unify(s, t, node)
            return E("rt", a.t, [a, b], "dict_or")
        raise Unsupported(node, f"{op} of {s!r} and {t!r} is not supported")

    def arithmetic(self, op: str, a: E, b: E, node) -> E:
        ks, kt = res(a.t).k, res(b.t).k
        if op in ("and", "or", "xor") and ks == kt == "bool":
            return E("rt", BOOL, [a, b], f"bool_{op}")
        if op in ("and", "or", "xor", "lshift", "rshift"):
            if {ks, kt} & {"float", "num"}:
                raise Unsupported(node, "bit operations on floats are not supported")
            return E("rt", INT, [E("coerce", INT, [a]), E("coerce", INT, [b])], f"int_{op}")
        kind = NUM if "num" in (ks, kt) else FLOAT if "float" in (ks, kt) else INT
        if op == "pow" and kind is INT:
            literal = b.v if b.op == "const" else None
            if literal is not None and literal < 0:
                kind = FLOAT
            elif literal is None:
                kind = INT  # the runtime stops if the exponent turns out negative
        if op == "pow" and kind is NUM:
            raise Unsupported(node, "** on a value that is an int or a float is not supported")
        x, y = E("coerce", kind, [a]), E("coerce", kind, [b])
        return E("rt", FLOAT if op == "truediv" else kind, [x, y], f"{kind.k}_{op}")

    def x_Compare(self, node):  # noqa: N802
        items = [node.left, *node.comparators]
        out, parts = [], []
        left = self.raw(node.left)
        for number, (op, right) in enumerate(zip(node.ops, node.comparators)):
            r = self.raw(right)
            if number < len(node.ops) - 1 and not _simple(r):
                name = self.temp()
                if number:
                    raise Unsupported(node, "this chained comparison is not supported")
                if not _simple(left):
                    held = self.temp()
                    out.append(S("let", [left], (held, left.t)))
                    left = self.local(held, left.t)
                out.append(S("let", [r], (name, r.t)))
                r = self.local(name, r.t)
            parts.append(self.compare(op, left, r, node, items[number], right))
            left = r
        e = parts[0] if len(parts) == 1 else E("and", BOOL, parts)
        return E("block", BOOL, v=(out, e)) if out else e

    def compare(self, op: ast.cmpop, a: E, b: E, node, x: ast.expr, y: ast.expr) -> E:
        s, t = res(a.t), res(b.t)
        if isinstance(op, (ast.Is, ast.IsNot)):
            if t.k == "none" and b.op == "const":
                if s.k == "var":
                    self.pending(node, lambda: self.force(keys(a.t), "opt"))
                e = E("not", BOOL, [E("rt", BOOL, [a], "is_some")]) if s.k == "opt" else E("effect", BOOL, [a], s.k == "none")
            elif s.k == t.k == "bool":
                e = E("rt", BOOL, [a, b], "eq")
            elif {s.k, t.k} <= {"class", "opt", "var"}:
                if "var" in (s.k, t.k):
                    self.pending(node, lambda: self.unify(s, t, node))
                    return E("pending", BOOL)
                if any(res(z.a[0] if z.k == "opt" else z).k != "class" for z in (s, t)):
                    raise Unsupported(node, "is on these values is not supported")
                e = E("rt", BOOL, [a, b], "same")
            else:
                raise Unsupported(node, "is on these values is not supported")
            return E("not", BOOL, [e]) if isinstance(op, ast.IsNot) else e
        if isinstance(op, (ast.In, ast.NotIn)):
            e = self.contains(b, a, node)
            return E("not", BOOL, [e]) if isinstance(op, ast.NotIn) else e
        name = COMPARISONS[type(op)]
        if name in ("eq", "ne"):
            e = self.equal(a, b, node)
            return E("not", BOOL, [e]) if name == "ne" else e
        a, b = self.unwrapped(a), self.unwrapped(b)
        s, t = res(a.t), res(b.t)
        if s.k == "var" or t.k == "var":
            self.pending(node, lambda: self.unify(s, t, node) if s is not t else self.bind(s, INT, node))
            return E("pending", BOOL)
        if s.k == "class":
            return self.less(name, a, b, node)
        if s.k in NUMERIC and t.k in NUMERIC:
            a, b = self.balanced(a, b)
        elif s.k == "set" and t.k == "set":
            self.unify(s, t, node)
            return E("rt", BOOL, [a, b], f"set_{name}")
        else:
            a, b = self.alike(a, b, node)
            self.orderable(a.t, node)
        return E("rt", BOOL, [a, b], name)

    def less(self, name: str, a: E, b: E, node) -> E:
        cls = self.classes[res(a.t).n]
        if cls.find(f"__{name}__"):
            self.dunder(cls, f"__{name}__", node)
            return self.call_method(a, f"__{name}__", [b], node)
        back = MIRRORED[name]
        if cls.find(f"__{back}__") and res(b.t).k == "class":
            if not (_simple(a) and _simple(b)) and False:
                raise Unsupported(node, "this comparison is not supported")
            self.dunder(cls, f"__{back}__", node)
            return self.call_method(b, f"__{back}__", [a], node)
        if (cls.row is not None or cls.node is not None and "order=True" in "".join(map(ast.unparse, cls.node.decorator_list))) and name in ("le", "ge"):
            other = self.less("gt" if name == "le" else "lt", a, b, node)
            return E("not", BOOL, [other])
        raise Unsupported(node, f"{cls.name} has no __{name}__")

    def orderable(self, t: T, node) -> None:
        t = res(t)
        if t.k == "class":
            if not self.classes[t.n].find("__lt__"):
                raise Unsupported(node, f"{t.n} has no __lt__")
            self.dunder(self.classes[t.n], "__lt__", node)
        elif t.k in ("dict", "set", "func", "iter", "none", "counter", "cls"):
            raise Unsupported(node, f"{t!r} has no order")
        elif t.k == "opt":
            raise Unsupported(node, "comparing values that may be None is not supported")
        elif t.k == "var":
            self.pending(node, lambda: self.bind(t, INT, node))
        for x in t.a if t.k != "func" else ():
            self.orderable(x, node)

    @staticmethod
    def balanced(a: E, b: E) -> tuple[E, E]:
        ks, kt = res(a.t).k, res(b.t).k
        if ks == kt:
            return a, b
        kind = INT if {ks, kt} == {"int", "bool"} else NUM  # an int and a float are compared exactly
        return E("coerce", kind, [a]), E("coerce", kind, [b])

    def alike(self, a: E, b: E, node) -> tuple[E, E]:
        s, t = res(a.t), res(b.t)
        if {s.k, t.k} == {"tuple", "vtuple"}:
            whole = s if s.k == "vtuple" else t
            return self.to(a, whole, node), self.to(b, whole, node)
        if s.k == t.k == "tuple" and len(s.a) == len(t.a):
            for x, y in zip(s.a, t.a):
                if not {res(x).k, res(y).k} <= NUMERIC:
                    self.unify(x, y, node)
                elif res(x).k != res(y).k:
                    raise Unsupported(node, "comparing tuples of an int and a float is not supported")
            return a, b
        self.unify(s, t, node)
        return a, b

    def equal(self, a: E, b: E, node) -> E:
        s, t = res(a.t), res(b.t)
        if s.k == "var" or t.k == "var":
            other = t if s.k == "var" else s
            self.pending(node, lambda: self.unify(s, t.a[0] if t.k == "opt" else t, node) if other.k != "opt" or s.k == "var" else self.unify(t, s.a[0], node))
            return E("pending", BOOL)
        if s.k in NUMERIC and t.k in NUMERIC:
            return E("rt", BOOL, [*self.balanced(a, b)], "eq")
        if "opt" in (s.k, t.k) or "none" in (s.k, t.k):
            inner = s.a[0] if s.k == "opt" else t.a[0] if t.k == "opt" else None
            if inner is None:
                return E("effect", BOOL, [a, b], s.k == t.k)
            other = t if s.k == "opt" else s
            bare = res(other.a[0] if other.k == "opt" else other)
            if bare.k != "none" and {bare.k, res(inner).k} <= NUMERIC and bare.k != res(inner).k:
                raise Unsupported(node, "comparing an int with a float that may be None is not supported")
            whole = T("opt", inner)
            self.hashable_equal(inner, node)
            return E("rt", BOOL, [self.to(a, whole, node), self.to(b, whole, node)], "eq")
        if s.k == "class" and self.classes[s.n].find("__eq__"):
            return self.call_method(a, "__eq__", [b], node)
        if s.k == t.k == "class":
            self.hashable_equal(s, node)
            return E("rt", BOOL, [a, b], "eq")
        if s.k != t.k and not {s.k, t.k} <= {"tuple", "vtuple"}:
            return E("effect", BOOL, [a, b], False)
        if s.k == t.k == "tuple" and len(s.a) != len(t.a):
            return E("effect", BOOL, [a, b], False)
        a, b = self.alike(a, b, node)
        self.hashable_equal(a.t, node)
        return E("rt", BOOL, [a, b], "eq")

    def hashable_equal(self, t: T, node, hashed: bool = False) -> None:
        """Make sure equality (and the hash) of every object inside is generated."""
        t = res(t)
        if t.k == "class":
            for c in [c for c in self.classes.values() if self.classes[t.n] in c.mro]:
                if c.find("__eq__"):
                    self.dunder(c, "__eq__", node)
                    if hashed and not c.find("__hash__"):
                        raise Unsupported(node, f"{c.name} has __eq__ but no __hash__")
                if hashed and c.find("__hash__"):
                    self.dunder(c, "__hash__", node)
        elif hashed and t.k in ("list", "dict", "deque", "counter", "set"):
            raise Unsupported(node, f"{t!r} cannot be a key")
        elif t.k == "bytearray":
            raise Unsupported(node, "comparing a bytearray is not supported")
        if t.k != "func":
            for x in t.a:
                self.hashable_equal(x, node, hashed)

    def contains(self, box: E, item: E, node) -> E:
        box = self.unwrapped(box)
        t = res(box.t)
        if t.k == "var":
            self.pending(node)
            return E("pending", BOOL)
        if t.k == "str":
            return E("rt", BOOL, [box, self.to(self.unwrapped(item), STR, node)], "str_contains")
        if t.k == "class" and self.classes[t.n].find("__contains__"):
            self.dunder(self.classes[t.n], "__contains__", node)
            return self.call_method(box, "__contains__", [item], node)
        if t.k == "tuple":
            elem = self.here(node, "c")
            for x in t.a:
                self.flow(x, elem, node)
            box = self.to(box, T("vtuple", elem), node)
            t = res(box.t)
        if t.k not in ("list", "vtuple", "set", "dict", "deque", "counter", "iter"):
            raise Unsupported(node, f"in on {t!r} is not supported")
        elem = res(t.a[0])
        got = res(item.t)
        if got.k == "opt" and elem.k != "opt":
            name = self.temp()
            inner = self.contains(box, self.unwrapped(self.local(name, item.t)), node)
            return E("block", BOOL, v=([S("let", [item], (name, item.t))], E("and", BOOL, [E("rt", BOOL, [self.local(name, item.t)], "is_some"), inner])))
        if {got.k, elem.k} <= NUMERIC and got.k != elem.k:
            raise Unsupported(node, "looking for an int among floats, or the reverse, is not supported")
        self.hashable_equal(elem, node, t.k in ("set", "dict", "counter"))
        return E("rt", BOOL, [box, self.to(item, t.a[0], node)], f"{'dict' if t.k == 'counter' else t.k}_contains")

    def x_IfExp(self, node):  # noqa: N802
        known = self.static_test(node.test)
        if known is not None:
            return self.expr(node.body if known else node.orelse)
        slot = self.here(node)
        test = self.truth(node.test)
        yes, no = self.known(node.test)
        kept = set(self.facts)
        self.facts = kept | yes
        a = self.expr(node.body)
        self.facts = kept | no
        b = self.expr(node.orelse)
        self.facts = kept
        return E("cond", slot, [test, self.to(a, slot, node), self.to(b, slot, node)])

    def x_NamedExpr(self, node):  # noqa: N802
        kept, self.scopes = self.scopes, []
        value = self.expr(node.value) if not kept else None
        if value is None:
            raise Unsupported(node, ":= inside a comprehension is not supported")
        out = self.store(node.target, value, node)
        self.scopes = kept
        return E("block", out[0].a[0].t, v=(out, self.narrowed(out[0].a[0], node.target)))

    def x_Tuple(self, node):  # noqa: N802
        if any(isinstance(x, ast.Starred) for x in node.elts):
            whole = self.x_List(node)
            return E("rt", T("vtuple", whole.t.a[0]), [E("rt", T("iter", whole.t.a[0]), [whole], "iter")], "vtuple_from")
        items = [self.expr(x) for x in node.elts]
        return E("tuple", T("tuple", *[e.t for e in items]), items)

    def x_List(self, node):  # noqa: N802
        elem = self.here(node, "e")
        t = T("list", elem)
        if not any(isinstance(x, ast.Starred) for x in node.elts):
            return E("list", t, [self.to(self.expr(x), elem, node) for x in node.elts])
        name = self.temp()
        held = self.local(name, t)
        out = [S("let", [E("list", t, [])], (name, t))]
        for x in node.elts:
            if isinstance(x, ast.Starred):
                got, it = self.iterate(self.expr(x.value), node)
                self.unify(got, elem, node)
                out.append(S("expr", [E("rt", NONE, [held, it], "list_extend")]))
            else:
                out.append(S("expr", [E("rt", NONE, [held, self.to(self.expr(x), elem, node)], "list_append")]))
        return E("block", t, v=(out, held))

    def x_Set(self, node):  # noqa: N802
        elem = self.here(node, "e")
        self.hashable_equal(elem, node, True)
        return E("set", T("set", elem), [self.to(self.expr(x), elem, node) for x in node.elts])

    def x_Dict(self, node):  # noqa: N802
        k, v = self.here(node, "k"), self.here(node, "v")
        t = T("dict", k, v)
        self.hashable_equal(k, node, True)
        if None in node.keys:
            name = self.temp()
            held = self.local(name, t)
            out = [S("let", [E("dict", t, [])], (name, t))]
            for x, y in zip(node.keys, node.values):
                if x is None:
                    other = self.expr(y)
                    self.flow(other.t, t, node)
                    out.append(S("expr", [E("rt", NONE, [held, other], "dict_update")]))
                else:
                    out.append(S("expr", [E("rt", NONE, [held, self.to(self.expr(x), k, node), self.to(self.expr(y), v, node)], "dict_set")]))
            return E("block", t, v=(out, held))
        return E("dict", t, [z for x, y in zip(node.keys, node.values) for z in (self.to(self.expr(x), k, node), self.to(self.expr(y), v, node))])

    def comprehension(self, node, t: T, make, empty: E, unordered: bool = False) -> E:
        name = self.temp()
        held = self.local(name, t)
        depth = len(self.scopes)
        kept = set(self.facts)

        def level(i: int) -> list[S]:
            if i == len(node.generators):
                return make(held)
            g = node.generators[i]
            if g.is_async:
                raise Unsupported(node, "async is not supported")
            call = g.iter
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "range" and self.variable("range", call) is None:
                a = [self.whole(self.expr(x), node) for x in call.args]
                a = [_const(0), a[0], _const(1)] if len(a) == 1 else [*a, _const(1)] if len(a) == 2 else a
                kind, elem = "range", INT
            else:
                old, self.any_order = self.any_order, unordered
                elem, it = self.iterate(self.expr(call), node)
                self.any_order = old
                a, kind = [it], "for"
            item = self.temp()
            scope: dict[str, tuple[str, T]] = {}
            first: list[S] = []
            self.scopes.append(scope)
            self._bind_target(g.target, self.local(item, elem), scope, first, node)
            for s in scope:
                self.forget(s)
            tests = []
            for x in g.ifs:
                tests.append(self.truth(x))
                self.facts |= self.known(x)[0]
            inner = level(i + 1)
            if tests:
                inner = [S("if", [tests[0] if len(tests) == 1 else E("and", BOOL, tests)], None, inner)]
            return [S(kind, a, (item, elem), [*first, *inner])]

        body = level(0)
        del self.scopes[depth:]
        self.facts = kept
        return E("block", t, v=([S("let", [empty], (name, t)), *body], held))

    def _bind_target(self, target, value: E, scope, out: list[S], node) -> None:
        if isinstance(target, ast.Name):
            if value.op == "var":
                scope[target.id] = (value.v[0], value.t)
                return
            name = self.temp()
            out.append(S("let", [value], (name, value.t)))
            scope[target.id] = (name, value.t)
            return
        if not isinstance(target, (ast.Tuple, ast.List)) or any(isinstance(x, ast.Starred) for x in target.elts):
            raise Unsupported(node, "this comprehension target is not supported")
        value = self.unwrapped(value)
        t = res(value.t)
        if t.k == "var":
            self.pending(node, lambda: self.unify(t, T("tuple", *[T("var") for _ in target.elts]), node))
            for x in target.elts:
                self._bind_target(x, E("pending", self.here(x, "u")), scope, out, node)
        elif t.k == "tuple":
            if len(t.a) != len(target.elts):
                raise Unsupported(node, "the number of values does not match the number of names")
            for i, x in enumerate(target.elts):
                self._bind_target(x, E("item", t.a[i], [value], i), scope, out, node)
        else:
            elem, it = self.iterate(value, node)
            name, row = self.temp(), T("list", elem)
            out.append(S("let", [E("rt", row, [it, _const(len(target.elts)), _const(False)], "unpack")], (name, row)))
            for i, x in enumerate(target.elts):
                self._bind_target(x, E("rt", elem, [self.local(name, row), _const(i)], "list_get"), scope, out, node)

    def x_ListComp(self, node):  # noqa: N802
        elem = self.here(node, "e")
        t = T("list", elem)
        return self.comprehension(node, t, lambda held: [S("expr", [E("rt", NONE, [held, self.to(self.expr(node.elt), elem, node)], "list_append")])], E("list", t, []))

    def x_GeneratorExp(self, node):  # noqa: N802
        if id(node) not in self.used_at_once:
            raise Unsupported(node, "a generator expression that is not used up at once is not supported; write a list")
        whole = self.x_ListComp(node)
        for n in ast.walk(node):
            if isinstance(n, ast.Call) and self._origin(n.func)[1] in ("print", "input", "next", "count"):
                raise Unsupported(node, "a generator expression with side effects is not supported")
        return E("rt", T("iter", whole.t.a[0]), [whole], "iter")

    def x_SetComp(self, node):  # noqa: N802
        elem = self.here(node, "e")
        self.hashable_equal(elem, node, True)
        t = T("set", elem)
        return self.comprehension(node, t, lambda held: [S("expr", [E("rt", NONE, [held, self.to(self.expr(node.elt), elem, node)], "set_add")])], E("set", t, []), True)

    def x_DictComp(self, node):  # noqa: N802
        k, v = self.here(node, "k"), self.here(node, "v")
        self.hashable_equal(k, node, True)
        t = T("dict", k, v)
        return self.comprehension(node, t, lambda held: [S("expr", [E("rt", NONE, [held, self.to(self.expr(node.key), k, node), self.to(self.expr(node.value), v, node)], "dict_set")])], E("dict", t, []))

    # ---- items and attributes ------------------------------------------------------------------------------------

    def bounds(self, s: ast.Slice) -> list[E]:
        whole = T("opt", INT)
        return [self.expr_to(_const(None) if x is None else self.whole(self.expr(x), s), whole) for x in (s.lower, s.upper, s.step)]

    def x_Subscript(self, node):  # noqa: N802
        if isinstance(node.value, ast.Name) and node.value.id in self.classes and self.variable(node.value.id, node) is None:
            cls = self.classes[node.value.id]
            if cls.members:
                return E("rt", T("class", n=cls.name), [E("static", T("list", T("class", n=cls.name)), v=(cls.name, "_members")), self.to(self.expr(node.slice), STR, node), _const(cls.name)], "enum_by_name")
        box = self.unwrapped(self.expr(node.value))
        t = res(box.t)
        if isinstance(node.slice, ast.Slice):
            if t.k == "var":
                self.bounds(node.slice)
                self.pending(node)
                return E("pending", self.here(node))
            if t.k == "tuple":
                try:
                    low, high, step = (None if x is None else ast.literal_eval(x) for x in (node.slice.lower, node.slice.upper, node.slice.step))
                except ValueError:
                    box = self.to(box, T("vtuple", self.here(node, "h")), node)
                    t = res(box.t)
                else:
                    if not _simple(box):
                        raise Unsupported(node, "this slice of a tuple is not supported")
                    picked = range(len(t.a))[low:high:step]
                    return E("tuple", T("tuple", *[t.a[i] for i in picked]), [E("item", t.a[i], [box], i) for i in picked])
            if t.k not in ("list", "str", "vtuple", "bytes", "bytearray"):
                raise Unsupported(node, f"a slice of {t!r} is not supported")
            return E("rt", box.t, [box, *self.bounds(node.slice)], f"{t.k}_slice")
        return self.narrowed(self.get_item(box, self.expr(node.slice), node), node)

    def get_item(self, box: E, key: E, node) -> E:
        t = res(box.t)
        if t.k == "var":
            number = res(key.t).k == "int"
            self.pending(node, (lambda: self.unify(t, T("list", T("var")), node)) if number else None)
            return E("pending", self.here(node))
        if t.k == "class" and self.classes[t.n].row is not None and key.op == "const":
            row = self.classes[t.n].row
            return E("field", self.field_type(self.classes[t.n], row[key.v]), [box], row[key.v])
        if t.k == "class":
            return self.call_method(box, "__getitem__", [key], node)
        if t.k == "tuple":
            if key.op == "const" and type(key.v) is int and -len(t.a) <= key.v < len(t.a):
                i = key.v % len(t.a)
                return E("item", t.a[i], [box], i)
            box = self.to(box, T("vtuple", self.here(node, "h")), node)
            t = res(box.t)
        if t.k in ("dict", "counter"):
            return E("rt", t.a[1], [box, self.to(key, t.a[0], node)], "dict_get")
        if t.k not in ("list", "str", "vtuple", "deque", "bytes", "bytearray"):
            raise Unsupported(node, f"{t!r} cannot be indexed")
        elem = STR if t.k == "str" else INT if t.k in ("bytes", "bytearray") else t.a[0]
        return E("rt", elem, [box, self.whole(key, node)], f"{t.k}_get")

    def x_Attribute(self, node):  # noqa: N802
        module, name = self._origin(node)
        if module and name in CONSTANTS.get(module, {}):
            return _const(CONSTANTS[module][name])
        if (module, name) == ("sys", "argv"):
            return E("rt", T("list", STR), [], "argv")
        if module:
            return self.as_function(node)
        if isinstance(node.value, ast.Name) and self.variable(node.value.id, node) is None and node.value.id in self.classes:
            return self.of_class(self.classes[node.value.id], node)
        if node.attr == "__name__":
            inner = node.value
            obj = inner.args[0] if isinstance(inner, ast.Call) and isinstance(inner.func, ast.Name) and inner.func.id == "type" else inner.value if isinstance(inner, ast.Attribute) and inner.attr == "__class__" else None
            if obj is not None:
                e = self.unwrapped(self.expr(obj))
                t = res(e.t)
                if t.k == "var":
                    self.pending(node)
                elif t.k == "class":
                    return E("rt", STR, [e], "class_name")
                elif t.k not in ("num", "vtuple", "none", "iter", "func", "dict", "counter"):
                    return _const(t.k)
                else:
                    raise Unsupported(node, "the type name of this value is not supported")
        e = self.unwrapped(self.expr(node.value))
        t = res(e.t)
        if t.k == "var":
            self.pending(node)
            return E("pending", self.here(node))
        if t.k == "cls":
            if any(node.attr in c.statics for c in self.below(self.classes[t.n])):
                raise Unsupported(node, f"{node.attr} of a class that is only known when the program runs is not supported")
            if node.attr == "__name__":
                self.no_subclass(self.classes[t.n], node)
            return self.of_class(self.classes[t.n], node)
        if t.k == "path":
            if node.attr in ("name", "parent", "suffix", "stem", "parts"):
                fn = self.function(f"_py_path_{node.attr}", self.prelude[f"_py_path_{node.attr}"], node)
                ret_t = T("list", STR) if node.attr == "parts" else T("path") if node.attr == "parent" else STR
                return E("call", ret_t, [E("coerce", STR, [e])], fn)
            raise Unsupported(node, f"attribute {node.attr} of Path is not supported")
        if t.k != "class":
            raise Unsupported(node, f"attribute {node.attr} of {t!r} is not supported")
        cls = self.classes[t.n]
        if cls.find(node.attr):
            if cls.find(node.attr).kinds.get(node.attr) == "property":
                return self.narrowed(self.call_method(e, node.attr, [], node), node)
            if cls.find(node.attr).kinds.get(node.attr):
                raise Unsupported(node, "a static method used as a value is not supported")
            fn = self.method(cls, node.attr)
            return E("bound", T("func", *[p for _, p in fn.params[1:]], fn.ret), [e], fn)
        if cls.is_error and node.attr == "args":
            return E("tuple", T("tuple", STR), [E("rt", STR, [e], "error_message")])
        if cls.is_error and node.attr == "code":
            raise Unsupported(node, "SystemExit.code is not supported")
        ft = self.field_type(cls, node.attr)
        if ft is not None:
            return self.narrowed(E("field", ft, [e], node.attr), node)
        for c in cls.mro:
            if node.attr in c.statics:
                return self.of_instance(c, cls, e, node)
        below = [c for c in self.classes.values() if cls in c.mro and c.node is not None and (node.attr in self._assigned_fields(c) or node.attr in c.statics)]
        raise Unsupported(node, f"{cls.name} has no attribute {node.attr}" + (" (only a subclass has it)" if below else ""))

    def no_subclass(self, cls: Class, node) -> None:
        if self.below(cls):
            raise Unsupported(node, f"which subclass of {cls.name} this is, is only known when the program runs; that is not supported")

    def below(self, cls: Class) -> list[Class]:
        """The subclasses of a class, the most derived first."""
        return sorted((c for c in self.classes.values() if c is not cls and cls in c.mro), key=lambda c: -len(c.mro))

    def of_instance(self, owner: Class, cls: Class, e: E, node) -> E:
        """A class attribute read from an object: a subclass may have its own."""
        out = self.static(owner, node.attr)
        for c in reversed([c for c in self.below(cls) if node.attr in c.statics]):
            if not _simple(e):
                raise Unsupported(node, f"{node.attr}, which subclasses replace, can only be read from a variable")
            mine = self.static(c, node.attr)
            self.unify(mine.t, out.t, node)
            out = E("cond", out.t, [E("isinstance", BOOL, [e], [c.name]), mine, out])
        return out

    def of_class(self, cls: Class, node) -> E:
        for c in cls.mro:
            if node.attr in c.statics:
                return self.static(c, node.attr)
        if node.attr == "__name__":
            return _const(cls.name)
        raise Unsupported(node, f"{cls.name}.{node.attr} is not supported here")

    # ---- calls ---------------------------------------------------------------------------------------------------

    def arguments(self, fn: Function, node, given: list[ast.expr | E], named: list[ast.keyword], skip: int) -> list[E]:
        params = fn.params[skip:]
        plain = params[:-1] if fn.star else params
        values: dict[str, E] = {}
        extra: list[E] = []
        build = lambda x: x if isinstance(x, E) else self.expr(x)  # noqa: E731
        spread = next((x for x in given if isinstance(x, ast.Starred)), None)
        if spread is not None and not (fn.star and len(given) == 1 and not plain):
            e = self.expr(spread.value)
            if res(e.t).k == "tuple" and len(given) == 1:
                if not _simple(e):
                    raise Unsupported(node, "this * argument is not supported")
                given = [E("item", x, [e], i) for i, x in enumerate(res(e.t).a)]
            elif res(e.t).k == "var":
                self.pending(node)
                return [E("pending", t) for _, t in params]
            else:
                raise Unsupported(node, "a * argument is only supported for tuples of known length")
        elif spread is not None:
            elem, it = self.iterate(self.expr(spread.value), node)
            self.unify(elem, res(params[-1][1]).a[0], node)
            return [E("rt", params[-1][1], [it], "vtuple_from")]
        for i, x in enumerate(given):
            if i < len(plain):
                values[plain[i][0]] = self.to(build(x), plain[i][1], node)
            elif fn.star:
                extra.append(self.to(build(x), res(params[-1][1]).a[0], node))
            else:
                raise Unsupported(node, f"too many arguments for {fn.node.name if hasattr(fn.node, 'name') else 'lambda'}")
        for k in named:
            if k.arg is None or k.arg in values or k.arg not in dict(plain):
                raise Unsupported(node, f"argument {k.arg or '**'} is not supported here")
            values[k.arg] = self.to(self.expr(k.value), dict(plain)[k.arg], node)
        for name, t in plain:
            if name not in values:
                if name not in fn.defaults:
                    raise Unsupported(node, f"argument {name} is missing")
                values[name] = self.to(self.default(fn.defaults[name]), t, node)
        out = [values[name] for name, _ in plain]
        if fn.star:
            out.append(E("vtuple", params[-1][1], extra))
        return out

    def default(self, node: ast.expr) -> E:
        def fixed(x) -> bool:
            if isinstance(x, ast.Constant):
                return True
            if isinstance(x, ast.UnaryOp):
                return fixed(x.operand)
            if isinstance(x, ast.Tuple):
                return all(map(fixed, x.elts))
            if isinstance(x, ast.Attribute):
                return self._origin(x)[0] != "" or isinstance(x.value, ast.Name) and x.value.id in self.classes
            return isinstance(x, ast.Name) and (x.id in self.functions or f"g|{x.id}" in self.safe_globals and self.main_counts.get(x.id) == 1)
        if not fixed(node):
            raise Unsupported(node, "only constants are supported as default values")
        with self.nested():
            self.scopes, self.facts = [], set()
            return self.expr(node)

    @property
    def main_counts(self) -> dict[str, int]:
        return self.main.counts  # type: ignore[attr-defined]

    def call_method(self, obj: E, name: str, given: list, node, named=(), above: Class | None = None, known: bool = False) -> E:
        cls = above or self.classes[res(obj.t).n]
        if cls.find(name) is None:
            raise Unsupported(node, f"{cls.name} has no method {name}")
        fn = self.method(cls, name)
        if fn.static and not known and any(name in c.methods for c in self.below(cls)):
            raise Unsupported(node, f"{name}, which subclasses replace, can only be called on a class named here")
        args = self.arguments(fn, node, given, list(named), 0 if fn.cls.kinds.get(name) == "staticmethod" else 1)
        if fn.static:
            return E("call", fn.ret, args if fn.cls.kinds.get(name) == "staticmethod" else [E("cls", T("cls", n=cls.name), v=cls.name), *args], fn)
        return E("super" if above else "method", fn.ret, [obj, *args], fn)

    def x_Call(self, node):  # noqa: N802
        f = node.func
        module, name = self._origin(f)
        if isinstance(f, ast.Name) and self.variable(f.id, f) is None:
            if f.id in self.functions:
                fn = self.function(f.id, self.functions[f.id], node)
                return E("call", fn.ret, self.arguments(fn, node, node.args, node.keywords, 0), fn)
            if f.id in self.prelude:
                fn = self.function(f.id, self.prelude[f.id], node)
                return E("call", fn.ret, self.arguments(fn, node, node.args, node.keywords, 0), fn)
            if f.id in self.classes:
                return self.new(self.classes[f.id], node)
            if module == "" and hasattr(self, f"b_{f.id}"):
                return getattr(self, f"b_{f.id}")(node)
        if module and not (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and self.variable(f.value.id, f) is not None):
            return self.library(module, name, node)
        if isinstance(f, ast.Attribute):
            if isinstance(f.value, ast.Call) and isinstance(f.value.func, ast.Name) and f.value.func.id == "super":
                return self.super_call(f.attr, node)
            if isinstance(f.value, ast.Name) and self.variable(f.value.id, f) is None and f.value.id in self.classes:
                cls = self.classes[f.value.id]
                if cls.find(f.attr) and not cls.find(f.attr).kinds.get(f.attr):
                    if not (node.args and isinstance(node.args[0], ast.Name) and self.fn.cls and self.fn.params and node.args[0].id == self.fn.params[0][0] and cls in self.fn.cls.mro):
                        raise Unsupported(node, "calling a method through its class is only supported for a base class")
                    return self.call_method(self.expr(node.args[0]), f.attr, node.args[1:], node, node.keywords, above=cls)
                return self.call_method(E("cls", T("class", n=cls.name), v=cls.name), f.attr, node.args, node, node.keywords, known=True)
            return self.method_call(node)
        if isinstance(f, ast.Name) and module == "" and self.variable(f.id, f) is None:
            if f.id in self._DYNAMIC_BUILTINS:
                raise Unsupported(node, f"dynamic {f.id}() is not supported")
            raise Unsupported(node, f"{f.id} is not defined or not supported")
        target = self.unwrapped(self.expr(f))
        return self.invoke(target, node, f)

    def invoke(self, target: E, node, f=None) -> E:
        t = res(target.t)
        if t.k == "cls":
            self.no_subclass(self.classes[t.n], node)
            return self.new(self.classes[t.n], node)
        if t.k == "class":
            return self.call_method(target, "__call__", node.args, node, node.keywords)
        known = self.nested_functions.get(target.v[2]) if target.op == "var" and self.count_of(target.v[2]) == 1 else None
        if t.k == "func" and known is not None:
            return E("invoke", t.a[-1], [target, *self.arguments(known, node, node.args, node.keywords, 0)])
        if node.keywords or any(isinstance(a, ast.Starred) for a in node.args):
            raise Unsupported(node, "only plain arguments are supported when calling a value")
        args = [self.expr(a) for a in node.args]
        if t.k == "var":
            made = T("func", *[self.here(node, f"p{i}") for i in range(len(args))], self.here(node, "r"))
            self.bind(t, made, node)
            t = made
        if t.k != "func" or len(t.a) != len(args) + 1:
            raise Unsupported(node, "this value cannot be called with these arguments")
        return E("invoke", t.a[-1], [target, *[self.to(a, p, node) for a, p in zip(args, t.a)]])

    def count_of(self, key: str) -> int:
        owner, name = key.rsplit("|", 1) if "|" in key else ("", "")
        fn = self.main if owner == "g" else self.done.get(owner)
        return fn.counts.get(name, 0) if fn is not None else 0  # type: ignore[attr-defined]

    def super_call(self, name: str, node) -> E:
        cls = self.fn.cls
        if cls is None or cls.base is None and name != "__init__":
            raise Unsupported(node, "this use of super() is not supported")
        me = self.expr(ast.copy_location(ast.Name(self.fn.params[0][0], ast.Load()), node))
        if cls.base is None:
            return E("effect", NONE, [me], None)
        if name == "__init__":
            base = cls.base.find("__init__")
            for c in cls.base.mro:
                if c.node is not None and self.assigned is not None:
                    self.assigned.update(f"self.{f}" for f in self._assigned_fields(c))
            if base is None:
                return E("rt", NONE, [me, self.message(cls, node)], "set_message") if cls.is_error else E("effect", NONE, [me], None)
        if cls.base.find(name) is None and cls.is_error and name in ("__str__", "__repr__"):
            return E("rt", STR, [me], f"error{name.rstrip('_').lstrip('_').join('_ ').strip()}")
        return self.call_method(me, name, node.args, node, node.keywords, above=cls.base)

    def message(self, cls: Class, node) -> E:
        """The text of an exception made with these arguments."""
        if node.keywords or len(node.args) > 1:
            raise Unsupported(node, "exceptions with more than one argument are not supported")
        if not node.args:
            return _const("")
        e = self.expr(node.args[0])
        return self.show(e, "repr" if any(c.name == "KeyError" for c in cls.mro) else "str", node)

    def new(self, cls: Class, node) -> E:
        t = T("class", n=cls.name)
        if cls.members and not isinstance(getattr(node, "func", None), ast.Name):
            raise Unsupported(node, "this enum call is not supported")
        if cls.members and len(node.args) == 1:
            return E("rt", t, [E("static", T("list", t), v=(cls.name, "_members")), self.to(self.expr(node.args[0]), self.field_type(cls, "value"), node), _const(cls.name)], "enum_by_value")
        self.instantiated.add(cls.name)
        owner = cls.find("__init__")
        for name in ("__eq__", "__hash__", "__lt__", "__str__", "__repr__"):
            if cls.find(name) and cls.is_error:
                self.dunder(cls, name, node)
        if owner is None:
            if cls.is_error:
                return E("new", t, [self.message(cls, node)], (cls, None))
            if node.args or node.keywords:
                raise Unsupported(node, f"{cls.name}() takes no arguments")
            return E("new", t, [], (cls, None))
        if cls.is_error and cls.find("__str__") is None and not any(
            isinstance(n, ast.Attribute) and n.attr == "__init__" for n in ast.walk(owner.methods["__init__"])
        ):
            raise Unsupported(node, f"{cls.name}.__init__ does not call super().__init__")
        for c in cls.mro:
            if c.node is not None:
                for f in self._assigned_fields(c):
                    self.field_type(cls, f)
        fn = self.method(cls, "__init__")
        return E("new", t, self.arguments(fn, node, node.args, node.keywords, 1), (cls, fn))

    def signature(self, text: str, own: T) -> T:
        text = text.strip()
        head, _, rest = text.partition("[")
        if rest:
            parts, depth, start, inner = [], 0, 0, rest[:-1]
            for i, c in enumerate(inner):
                depth += (c == "[") - (c == "]")
                if c == "," and depth == 0:
                    parts.append(inner[start:i])
                    start = i + 1
            return T(head, *[self.signature(p, own) for p in [*parts, inner[start:]]])
        named = {"E": 0, "K": 0, "V": 1}
        return own if head == "S" else res(own).a[named[head]] if head in named else T(head)

    def fitted(self, text: str, own: T, args: list[E], node) -> list[E]:
        want = text.split()
        if len(args) > len(want) or len(args) < sum(not w.endswith("?") for w in want):
            raise Unsupported(node, "this number of arguments is not supported")
        out = []
        for e, w in zip(args, want):
            t = self.signature(w.rstrip("?"), own)
            if t.k == "iter":
                elem, it = self.iterate(e, node)
                self.flow(elem, t.a[0], node)
                if res(elem).k != "var" and res(t.a[0]).k != "var" and repr(res(elem)) != repr(res(t.a[0])) and "class" not in (res(elem).k,):
                    raise Unsupported(node, f"{elem!r} values cannot be used as {t.a[0]!r} here")
                out.append(E("rt", t, [it], "iter"))
            elif t.k == "float":
                out.append(self.real(e, node))
            elif t.k == "int":
                out.append(self.whole(e, node))
            else:
                e = e if res(t).k == "opt" or w.rstrip("?") in ("E", "K", "V") else self.unwrapped(e)
                out.append(self.to(e, t, node))
        return out

    def real(self, e: E, node) -> E:
        e = self.unwrapped(e)
        if res(e.t).k == "var":
            self.pending(node, lambda: self.bind(res(e.t), FLOAT, node))
        elif res(e.t).k not in NUMERIC:
            raise Unsupported(node, "a number is needed here")
        return E("coerce", FLOAT, [e])

    def method_call(self, node) -> E:
        f = node.func
        if isinstance(f.value, ast.Call):
            mod, name = self._origin(f.value.func)
            if mod == "hashlib" and name in ("sha256", "sha1", "md5"):
                if f.value.keywords or len(f.value.args) != 1 or node.args or node.keywords:
                    raise Unsupported(node, f"this use of hashlib.{name}() is not supported")
                if f.attr not in ("digest", "hexdigest"):
                    raise Unsupported(node, f"hashlib.{name}.{f.attr}() is not supported")
                digest = self.prelude_call(f"_py_hashlib_{name}_digest", f.value)
                return digest if f.attr == "digest" else E("rt", STR, [digest], "bytes_hex")
        any_set = f.attr in ("union", "update", "intersection", "difference", "issubset", "issuperset")
        obj = self.unwrapped(self.expr(f.value))
        t = res(obj.t)
        if t.k == "var":
            for a in node.args:
                self.expr(a.value if isinstance(a, ast.Starred) else a)
            guess = {"append": "list", "add": "set", "popleft": "deque", "appendleft": "deque", "items": "dict", "keys": "dict", "values": "dict",
                     "upper": "str", "lower": "str", "split": "str", "strip": "str", "join": "str"}.get(f.attr)
            made = None if guess is None else T("str") if guess == "str" else T(guess, *[T("var") for _ in range(2 if guess == "dict" else 1)])
            self.pending(node, None if made is None else lambda: self.bind(t, made, node))
            return E("pending", self.here(node))
        if t.k == "class":
            cls = self.classes[t.n]
            if cls.find(f.attr) is None and self.field_type(cls, f.attr) is not None:
                return self.invoke(self.narrowed_call(f), node)
            if cls.row is not None and f.attr == "_replace":
                raise Unsupported(node, "_replace is not supported")
            return self.call_method(obj, f.attr, node.args, node, node.keywords)
        if t.k == "cls":
            return self.call_method(E("cls", T("class", n=t.n), v=t.n), f.attr, node.args, node, node.keywords)
        if t.k in ("list",) and f.attr == "sort":
            key, back = self.sort_options(node, t.a[0])
            return E("rt", NONE, [obj, *key, back], "list_sort_by" if key else "list_sort")
        if t.k == "str" and f.attr == "format":
            return self.str_format(node)
        if t.k == "str" and f.attr in ("startswith", "endswith") and node.args and isinstance(node.args[0], ast.Tuple) and len(node.args) == 1:
            if not _simple(obj):
                raise Unsupported(node, "this call is not supported")
            return E("or", BOOL, [E("rt", BOOL, [obj, self.to(self.expr(x), STR, node)], f"str_{f.attr}") for x in node.args[0].elts])
        if t.k in ("str", "bytes", "bytearray") and f.attr in ("encode", "decode"):
            name = ast.literal_eval(node.args[0]) if node.args and isinstance(node.args[0], ast.Constant) else "utf-8" if not node.args else ""
            code = {"utf-8": "utf8", "utf8": "utf8", "ascii": "ascii", "latin-1": "latin1", "latin1": "latin1"}.get(name.lower() if isinstance(name, str) else "")
            if code is None or len(node.args) > 1 or node.keywords:
                raise Unsupported(node, "this encoding is not supported")
            if t.k == "bytearray":
                obj = E("rt", BYTES, [E("rt", T("iter", INT), [obj], "iter")], "bytes_from")
            return E("rt", BYTES if t.k == "str" else STR, [obj], f"{'str' if t.k == 'str' else 'bytes'}_{f.attr}_{code}")
        kind = "dict" if t.k == "counter" else t.k
        if kind == "tuple":
            obj = self.to(obj, T("vtuple", self.here(node, "h")), node)
            t, kind = res(obj.t), "vtuple"
        if node.keywords:
            if t.k == "str" and f.attr in ("split", "rsplit") and [k.arg for k in node.keywords] == ["maxsplit"] and len(node.args) == 1:
                node = ast.copy_location(ast.Call(f, [*node.args, node.keywords[0].value], []), node)
            else:
                raise Unsupported(node, f"keyword arguments of {f.attr} are not supported")
        if any(isinstance(a, ast.Starred) for a in node.args):
            raise Unsupported(node, "a * argument is not supported here")
        if kind != "path" and f"_py_{kind}_{f.attr}" in self.prelude and not node.args:
            fn = self.function(f"_py_{kind}_{f.attr}", self.prelude[f"_py_{kind}_{f.attr}"], node)
            return E("call", fn.ret, self.arguments(fn, node, [obj], [], 0), fn)
        old, self.any_order = self.any_order, any_set or self.any_order
        args = [self.raw(a) if f.attr in ("append", "add", "insert", "setdefault", "appendleft") else self.expr(a) for a in node.args]
        try:
            return self.builtin_method(obj, t, kind, f.attr, args, node)
        finally:
            self.any_order = old

    def narrowed_call(self, f: ast.Attribute) -> E:
        return self.unwrapped(self.expr(f))

    def builtin_method(self, obj: E, t: T, kind: str, name: str, args: list[E], node) -> E:
        if kind == "dict":
            if name == "get" and args:
                key = self.to(args[0], t.a[0], node)
                if len(args) == 1:
                    return E("rt", T("opt", t.a[1]) if res(t.a[1]).k != "opt" else t.a[1], [obj, key], "dict_find" if res(t.a[1]).k != "opt" else "dict_find_opt")
                slot = self.here(node, "d")
                self.flow(t.a[1], slot, node)
                other = self.to(args[1], slot, node)
                if res(slot).k == "opt" and res(t.a[1]).k != "opt":
                    if res(args[1].t).k == "none":
                        return E("rt", slot, [obj, key], "dict_find")
                    raise Unsupported(node, "this default is not supported")
                return E("rt", slot, [obj, key, other], "dict_get_or")
            if name == "pop":
                key = self.to(args[0], t.a[0], node)
                if len(args) == 1:
                    return E("rt", t.a[1], [obj, key], "dict_pop")
                if res(args[1].t).k == "none" and res(t.a[1]).k != "opt":
                    return E("rt", T("opt", t.a[1]), [obj, key], "dict_pop_opt")
                return E("rt", t.a[1], [obj, key, self.to(args[1], t.a[1], node)], "dict_pop")
            if t.k == "counter" and name == "most_common":
                return E("rt", T("list", T("tuple", t.a[0], INT)), [obj, *[self.whole(a, node) for a in args]], "counter_most_common")
            if t.k == "counter" and name == "total":
                return E("rt", INT, [obj], "counter_total")
            if t.k == "counter" and name == "update":
                if res(args[0].t).k in ("counter", "dict"):
                    raise Unsupported(node, "Counter.update with counts is not supported")
                elem, it = self.iterate(args[0], node)
                self.unify(elem, t.a[0], node)
                return E("rt", NONE, [obj, it], "counter_update")
            if t.k == "counter" and name == "elements":
                raise Unsupported(node, "Counter.elements is not supported")
        if kind == "match" and name == "group":
            if len(args) > 1:
                raise Unsupported(node, "Match.group() supports at most one argument")
            arg = args[0] if args else _const(0)
            at = res(arg.t)
            if at.k == "str":
                return E("rt", STR, [obj, arg], "match_group_name")
            if at.k in ("int", "bool"):
                return E("rt", STR, [obj, self.whole(arg, node)], "match_group")
            raise Unsupported(node, "Match.group() expects an int index or str name")
        if kind == "path":
            if name == "as_posix" and not args:
                return obj
            if name == "is_absolute" and not args:
                fn = self.function("_py_path_is_absolute", self.prelude["_py_path_is_absolute"], node)
                return E("call", BOOL, [E("coerce", STR, [obj])], fn)
            if name in ("joinpath", "with_name", "with_suffix") and len(args) == 1:
                pname = "_py_path_join" if name == "joinpath" else f"_py_path_{name}"
                fn = self.function(pname, self.prelude[pname], node)
                return E("call", T("path"), [E("coerce", STR, [obj]), self.to(args[0], STR, node)], fn)
            raise Unsupported(node, f"Path.{name} is not supported")
        table = METHODS.get(kind, {})
        if name not in table:
            raise Unsupported(node, f"{kind}.{name} is not supported")
        want, gives = table[name]
        if kind == "set" and name in ("issubset", "issuperset", "isdisjoint") and args and res(args[0].t).k != "set":
            elem, it = self.iterate(args[0], node)
            args = [E("rt", T("set", elem), [it], "set_from")]
        return E("rt", self.signature(gives, t), [obj, *self.fitted(want, t, args, node)], f"{kind}_{name}")

    def str_format(self, node) -> E:
        text = node.func.value
        if not (isinstance(text, ast.Constant) and isinstance(text.value, str)):
            raise Unsupported(node, "format() is only supported on a literal")
        import string

        named = {k.arg: k.value for k in node.keywords}
        parts, auto = [], 0
        for literal, name, spec, conversion in string.Formatter().parse(text.value):
            if literal:
                parts.append(ast.Constant(literal))
            if name is None:
                continue
            if name == "":
                name, auto = str(auto), auto + 1
            if "{" in (spec or "") or not (name.isdigit() and int(name) < len(node.args) or name in named):
                raise Unsupported(node, "this format() is not supported")
            value = node.args[int(name)] if name.isdigit() else named[name]
            parts.append(ast.FormattedValue(value, ord(conversion) if conversion else -1, ast.JoinedStr([ast.Constant(spec)]) if spec else None))
        for x in parts:
            x.lineno = node.lineno
        return self.x_JoinedStr(ast.copy_location(ast.JoinedStr(parts), node))

    def iterate(self, e: E, node) -> tuple[T, E]:
        """The element type and an iterator over a value."""
        e = self.unwrapped(e)
        t = res(e.t)
        if t.k == "var":
            self.pending(node, lambda: self.unify(t, T("list", T("var")), node))
            return self.here(node, "i"), E("pending", T("iter", self.here(node, "i")))
        if t.k == "iter":
            return t.a[0], e
        if t.k == "cls" and self.classes[t.n].members:
            t = T("list", T("class", n=t.n))
            e = E("static", t, v=(res(e.t).n, "_members"))
        if t.k == "tuple":
            elem = self.here(node, "t")
            for x in t.a:
                self.flow(x, elem, node)
            e = self.to(e, T("vtuple", elem), node)
            t = res(e.t)
        if t.k == "class":
            cls = self.classes[t.n]
            if cls.find("__iter__"):
                fn = self.method(cls, "__iter__")
                got = res(fn.ret)
                if got.k == "class" and self.classes[got.n].find("__next__"):
                    raise Unsupported(node, "iterators written as classes are not supported")
                return self.iterate(self.call_method(e, "__iter__", [], node), node)
            if cls.row is not None:
                elem = self.here(node, "t")
                parts = [self.to(E("field", self.field_type(cls, n), [e], n), elem, node) for n in cls.row]
                return self.iterate(E("list", T("list", elem), parts), node)
            raise Unsupported(node, f"{t.n} cannot be iterated")
        if t.k == "set" and not self.any_order:
            raise Unsupported(node, "the order in which a set is walked is not supported; use sorted()")
        if t.k not in ("list", "vtuple", "deque", "dict", "counter", "set", "str", "bytes", "bytearray"):
            raise Unsupported(node, f"{t!r} cannot be iterated")
        elem = STR if t.k == "str" else INT if t.k in ("bytes", "bytearray") else t.a[0]
        return elem, E("rt", T("iter", elem), [e], "iter_any_order" if t.k == "set" else "iter")

    def loose(self, node, name: str) -> list[E]:
        """Arguments of a function that does not care about the order of a set."""
        old, self.any_order = self.any_order, name in ANY_ORDER or self.any_order
        try:
            return [self.expr(a) for a in node.args]
        finally:
            self.any_order = old

    def loose_iterate(self, e: E, node) -> tuple[T, E]:
        old, self.any_order = self.any_order, True
        try:
            return self.iterate(e, node)
        finally:
            self.any_order = old

    def only(self, node, low: int, high: int, *names: str) -> dict[str, ast.expr]:
        if not low <= len(node.args) <= high or any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg not in names for k in node.keywords):
            raise Unsupported(node, f"this call of {ast.unparse(node.func)} is not supported")
        return {k.arg: k.value for k in node.keywords}

    def callback(self, node: ast.expr, params: list[T], where) -> E:
        old, self.direct = self.direct, True
        try:
            f = self.unwrapped(self.expr(node))
        finally:
            self.direct = old
        t = res(f.t)
        if t.k == "cls":
            raise Unsupported(where, "a class used as a function is not supported")
        if t.k == "var":
            self.bind(t, T("func", *params, self.here(where, "cb")), where)
            t = res(f.t)
        if t.k != "func" or len(t.a) != len(params) + 1:
            raise Unsupported(where, "this function does not take the right number of arguments")
        for p, q in zip(params, t.a):
            self.unify(p, q, where)
        return f

    def b_print(self, node):
        named = {k.arg: k.value for k in node.keywords}
        if set(named) - {"sep", "end", "file", "flush"}:
            raise Unsupported(node, "this print() is not supported")
        error = "file" in named and self._origin(named["file"]) == ("sys", "stderr")
        if "file" in named and not error and self._origin(named["file"]) != ("sys", "stdout"):
            raise Unsupported(node, "print() to a file is not supported")
        sep = self.to(self.expr(named["sep"]), STR, node) if "sep" in named else _const(" ")
        end = self.to(self.expr(named["end"]), STR, node) if "end" in named else _const("\n")
        if len(node.args) == 1 and isinstance(node.args[0], ast.Starred):
            elem, it = self.iterate(self.expr(node.args[0].value), node)
            self.showable(elem, node)
            return E("rt", NONE, [it, sep, end, _const(error)], "print_all")
        if any(isinstance(a, ast.Starred) for a in node.args):
            raise Unsupported(node, "print() with * and other arguments is not supported")
        # Evaluate all arguments before converting any of them to text, matching CPython.
        raws = [self.raw(a) for a in node.args]
        if len(raws) > 1 and any(not _simple(e) for e in raws):
            lets, held = [], []
            for e in raws:
                if _simple(e):
                    held.append(e)
                else:
                    name = self.temp()
                    lets.append(S("let", [e], (name, e.t)))
                    held.append(self.local(name, e.t))
            args = [self.show(h, "str", node) for h in held]
            return E("block", NONE, v=(lets, E("print", NONE, args, (sep, end, error))))
        args = [self.show(e, "str", node) for e in raws]
        return E("print", NONE, args, (sep, end, error))

    def b_len(self, node):
        self.only(node, 1, 1)
        e = self.unwrapped(self.loose(node, "len")[0])
        t = res(e.t)
        if t.k == "class":
            self.dunder(self.classes[t.n], "__len__", node)
            return self.call_method(e, "__len__", [], node)
        if t.k == "tuple":
            return E("effect", INT, [e], len(t.a))
        if t.k == "var":
            self.pending(node)
        elif t.k in ("iter", "func") or t.k in NUMERIC:
            raise Unsupported(node, f"len() of {t!r} is not supported")
        return E("rt", INT, [e], "len")

    def b_range(self, node):
        self.only(node, 1, 3)
        a = [self.whole(self.expr(x), node) for x in node.args]
        a = [_const(0), a[0], _const(1)] if len(a) == 1 else [*a, _const(1)] if len(a) == 2 else a
        return E("rt", T("iter", INT), a, "range")

    def b_enumerate(self, node):
        named = self.only(node, 1, 2, "start")
        start = node.args[1] if len(node.args) == 2 else named.get("start")
        elem, it = self.iterate(self.expr(node.args[0]), node)
        return E("rt", T("iter", T("tuple", INT, elem)), [it, self.whole(self.expr(start), node) if start else _const(0)], "enumerate")

    def b_zip(self, node):
        if len(node.args) == 1 and isinstance(node.args[0], ast.Starred):
            elem, it = self.iterate(self.expr(node.args[0].value), node)
            inner, _ = self.iterate(E("pending" if res(elem).k == "var" else "var", elem, v=("_", "local", "")), node)
            row = T("list", T("list", inner)) if res(elem).k == "list" else None
            if res(elem).k == "var":
                return E("pending", T("iter", T("vtuple", inner)))
            if row is None:
                raise Unsupported(node, "zip(*rows) is only supported for lists")
            return E("rt", T("iter", T("vtuple", inner)), [it], "zip_rows")
        self.only(node, 2, 3)
        parts = [self.iterate(self.expr(a), a) for a in node.args]
        return E("rt", T("iter", T("tuple", *[t for t, _ in parts])), [it for _, it in parts], f"zip{len(parts)}")

    def b_map(self, node):
        self.only(node, 2, 2)
        elem, it = self.iterate(self.expr(node.args[1]), node)
        f = self.callback(node.args[0], [elem], node)
        return E("rt", T("iter", res(f.t).a[-1]), [f, it], "map")

    def b_filter(self, node):
        self.only(node, 2, 2)
        elem, it = self.iterate(self.expr(node.args[1]), node)
        if isinstance(node.args[0], ast.Constant):
            raise Unsupported(node, "filter(None, ...) is not supported")
        f = self.callback(node.args[0], [elem], node)
        self.flow(res(f.t).a[-1], BOOL, node)
        return E("rt", T("iter", elem), [f, it], "filter")

    def b_reversed(self, node):
        self.only(node, 1, 1)
        e = self.unwrapped(self.expr(node.args[0]))
        elem, it = self.iterate(e, node)
        return E("rt", T("iter", elem), [it], "reversed")

    def sort_options(self, node, elem: T) -> tuple[list[E], E]:
        named = {k.arg: k.value for k in node.keywords}
        if set(named) - {"key", "reverse"}:
            raise Unsupported(node, "this sort is not supported")
        back = self.truth(named["reverse"]) if "reverse" in named else _const(False)
        if "key" in named and not (isinstance(named["key"], ast.Constant) and named["key"].value is None):
            f = self.callback(named["key"], [elem], node)
            self.orderable(res(f.t).a[-1], node)
            return [f], back
        self.orderable(elem, node)
        return [], back

    def b_sorted(self, node):
        if len(node.args) != 1:
            raise Unsupported(node, "this sort is not supported")
        elem, it = self.loose_iterate(self.loose(node, "sorted")[0], node)
        key, back = self.sort_options(node, elem)
        if key and res(self.raw(node.args[0]).t).k == "set":
            raise Unsupported(node, "sorting a set by a key can depend on its order, which is not supported")
        return E("rt", T("list", elem), [it, *key, back], "sorted_by" if key else "sorted")

    def extreme(self, node, name: str) -> E:
        named = {k.arg: k.value for k in node.keywords}
        if set(named) - {"key", "default"} or any(isinstance(a, ast.Starred) for a in node.args):
            raise Unsupported(node, f"this call of {name} is not supported")
        if len(node.args) == 1:
            elem, it = self.loose_iterate(self.loose(node, name)[0], node)
            if "key" in named and res(self.raw(node.args[0]).t).k == "set":
                raise Unsupported(node, f"{name} of a set by a key can depend on its order, which is not supported")
        else:
            elem = self.here(node, "e")
            parts = [self.to(self.expr(a), elem, node) for a in node.args]
            it = E("rt", T("iter", elem), [E("list", T("list", elem), parts)], "iter")
        key = self.callback(named["key"], [elem], node) if "key" in named else None
        self.orderable(res(key.t).a[-1] if key else elem, node)
        if "default" in named:
            slot = self.here(node, "d")
            other = self.expr(named["default"])
            self.flow(elem, slot, node)
            self.flow(other.t, slot, node)
            held = E("rt", T("opt", elem), [it, *([key] if key else [])], f"{name}_opt{'_by' if key else ''}")
            if res(slot).k == "opt":
                if res(other.t).k != "none":
                    raise Unsupported(node, "this default is not supported")
                return E("coerce", slot, [held])
            return E("rt", slot, [held, self.to(other, slot, node)], "or_else")
        return E("rt", elem, [it, *([key] if key else [])], f"{name}{'_by' if key else ''}")

    def b_min(self, node):
        return self.extreme(node, "min")

    def b_max(self, node):
        return self.extreme(node, "max")

    def b_sum(self, node):
        named = self.only(node, 1, 2, "start")
        elem, it = self.loose_iterate(self.loose(node, "sum")[0], node)
        start = node.args[1] if len(node.args) == 2 else named.get("start")
        k = res(elem).k
        first = self.expr(start) if start is not None else _const(0)
        if k == "var":
            self.pending(node, lambda: self.bind(res(elem), INT, node))
            return E("pending", self.here(node))
        if k == "bool":
            return E("rt", INT, [it, E("coerce", INT, [first])], "sum_bool")
        if k == "float" and self.raw(node.args[0]).t and res(self.raw(node.args[0]).t).k == "set":
            raise Unsupported(node, "the sum of a set of floats depends on its order")
        if k in ("float", "num"):
            # sum() of nothing is the int 0, and floats are added with a correction (Python 3.12 and later)
            kind = FLOAT if res(first.t).k == "float" else NUM
            return E("rt", kind, [it, E("coerce", kind, [first])], f"sum_{k}")
        if k == "int" and res(first.t).k == "int":
            return E("rt", INT, [it, first], "sum_int")
        raise Unsupported(node, "this sum() is not supported")

    def quantifier(self, node, name: str) -> E:
        """any() and all() stop early, so the loop is written out."""
        self.only(node, 1, 1)
        arg = node.args[0]
        want = name == "any"
        held = self.temp()
        flag = self.local(held, BOOL)

        def decide(test: E) -> list[S]:
            return [S("if", [test if want else E("not", BOOL, [test])], None, [S("assign", [flag, _const(want)]), S("leave", v=held)])]

        if isinstance(arg, ast.GeneratorExp):
            e = self.comprehension(arg, BOOL, lambda _h: decide(self.truth(arg.elt)), _const(not want), True)
            e.v[0][0].v = (held, BOOL)
            out = e.v[0]
        else:
            t, it = self.loose_iterate(self.loose(node, name)[0], node)
            item = self.temp()
            out = [S("let", [_const(not want)], (held, BOOL)), S("for", [it], (item, t), decide(self.true(self.local(item, t), node)))]
        return E("block", BOOL, v=([out[0], S("scope", [], held, out[1:])], flag))

    def b_any(self, node):
        return self.quantifier(node, "any")

    def b_all(self, node):
        return self.quantifier(node, "all")

    def b_abs(self, node):
        self.only(node, 1, 1)
        e = self.unwrapped(self.expr(node.args[0]))
        k = res(e.t).k
        if k == "class":
            return self.call_method(e, "__abs__", [], node)
        if k == "var":
            self.pending(node, lambda: self.bind(res(e.t), INT, node))
        elif k not in NUMERIC:
            raise Unsupported(node, "abs() of this value is not supported")
        t = INT if k == "bool" else e.t
        return E("rt", t, [E("coerce", t, [e])], "abs")

    def b_int(self, node):
        self.only(node, 0, 2)
        if not node.args:
            return _const(0)
        e = self.unwrapped(self.expr(node.args[0]))
        k = res(e.t).k
        if len(node.args) == 2:
            return E("rt", INT, [self.to(e, STR, node), self.whole(self.expr(node.args[1]), node)], "str_to_int")
        if k == "str":
            return E("rt", INT, [e, _const(10)], "str_to_int")
        if k in ("float", "num"):
            return E("rt", INT, [e], f"{k}_to_int")
        if k == "class":
            return self.call_method(e, "__int__", [], node)
        return self.whole(e, node)

    def b_float(self, node):
        self.only(node, 0, 1)
        if not node.args:
            return _const(0.0)
        e = self.unwrapped(self.expr(node.args[0]))
        if e.op == "const" and isinstance(e.v, str):
            text = e.v.strip().lower().lstrip("+")
            if text in ("inf", "-inf", "nan", "infinity", "-infinity"):
                return _const(float(text))
        return E("rt", FLOAT, [e], "str_to_float") if res(e.t).k == "str" else self.real(e, node)

    def b_str(self, node):
        self.only(node, 0, 1)
        return self.show(self.raw(node.args[0]), "str", node) if node.args else _const("")

    def b_repr(self, node):
        self.only(node, 1, 1)
        return self.show(self.raw(node.args[0]), "repr", node)

    def b_bool(self, node):
        self.only(node, 0, 1)
        return self.truth(node.args[0]) if node.args else _const(False)

    def b_ord(self, node):
        self.only(node, 1, 1)
        return E("rt", INT, self.fitted("str", NONE, [self.expr(node.args[0])], node), "ord")

    def b_chr(self, node):
        self.only(node, 1, 1)
        return E("rt", STR, [self.whole(self.expr(node.args[0]), node)], "chr")

    def based(self, node, name: str) -> E:
        self.only(node, 1, 1)
        return E("rt", STR, [self.whole(self.expr(node.args[0]), node)], name)

    def b_bin(self, node):
        return self.based(node, "bin")

    def b_hex(self, node):
        return self.based(node, "hex")

    def b_oct(self, node):
        return self.based(node, "oct")

    def b_hash(self, node):
        self.only(node, 1, 1)
        if not self.fn.cls or self.fn.node.name != "__hash__":
            raise Unsupported(node, "hash() is only supported inside __hash__")
        e = self.expr(node.args[0])
        self.hashable_equal(e.t, node, True)
        return E("rt", INT, [e], "hash")

    def b_input(self, node):
        self.only(node, 0, 1)
        return E("rt", STR, [self.show(self.expr(node.args[0]), "str", node) if node.args else _const("")], "input")

    def b_format(self, node):
        self.only(node, 1, 2)
        return self.formatted(self.expr(node.args[0]), self.to(self.expr(node.args[1]), STR, node) if len(node.args) == 2 else _const(""), node)

    def b_divmod(self, node):
        self.only(node, 2, 2)
        a, b = (self.unwrapped(self.expr(x)) for x in node.args)
        out, names = [], []
        for e in (a, b):
            name = self.temp()
            out.append(S("let", [e], (name, e.t)))
            names.append(self.local(name, e.t))
        q, r = self.binary("floordiv", *names, node), self.binary("mod", *names, node)
        t = T("tuple", q.t, r.t)
        return E("block", t, v=(out, E("tuple", t, [q, r])))

    def b_pow(self, node):
        self.only(node, 2, 3)
        if len(node.args) == 3:
            return E("rt", INT, [self.whole(self.expr(a), node) for a in node.args], "pow_mod")
        return self.binary("pow", self.expr(node.args[0]), self.expr(node.args[1]), node)

    def b_round(self, node):
        named = self.only(node, 1, 2, "ndigits")
        e = self.unwrapped(self.expr(node.args[0]))
        k = res(e.t).k
        digits = node.args[1] if len(node.args) == 2 else named.get("ndigits")
        if k == "var":
            self.pending(node, lambda: self.bind(res(e.t), FLOAT, node))
            return E("pending", self.here(node))
        if k in ("int", "bool") and digits is None:
            return self.whole(e, node)
        if k == "num":
            raise Unsupported(node, "round() of a value that is an int or a float is not supported")
        if k != "float":
            raise Unsupported(node, "this round() is not supported")
        if digits is None:
            return E("rt", INT, [e], "round_int")
        return E("rt", FLOAT, [e, self.whole(self.expr(digits), node)], "round_to")

    def collect(self, node, kind: str) -> E:
        self.only(node, 0, 1)
        elem = self.here(node, "e")
        t = T(kind, elem)
        if kind == "set":
            self.hashable_equal(elem, node, True)
        if not node.args:
            return E(kind, t, [])
        got, it = self.loose_iterate(self.loose(node, "set")[0], node) if kind == "set" else self.iterate(self.expr(node.args[0]), node)
        self.unify(got, elem, node)
        return E("rt", t, [it], f"{kind}_from")

    def b_list(self, node):
        return self.collect(node, "list")

    def b_tuple(self, node):
        if len(node.args) == 1 and res(self.raw(node.args[0]).t).k == "tuple":
            return self.expr(node.args[0])
        return self.collect(node, "vtuple")

    def b_set(self, node):
        return self.collect(node, "set")

    b_frozenset = b_set

    def b_bytearray(self, node):
        self.only(node, 0, 1)
        t = T("bytearray")
        if not node.args:
            return E("rt", t, [_const(0)], "bytearray_zero")
        e = self.unwrapped(self.expr(node.args[0]))
        if res(e.t).k in ("int", "bool"):
            return E("rt", t, [self.whole(e, node)], "bytearray_zero")
        elem, it = self.iterate(e, node)
        self.unify(elem, INT, node)
        return E("rt", t, [it], "bytearray_from")

    def b_bytes(self, node):
        self.only(node, 0, 1)
        if not node.args:
            return _const(b"")
        e = self.unwrapped(self.expr(node.args[0]))
        if res(e.t).k in ("bytes", "bytearray"):
            return E("rt", BYTES, [E("rt", T("iter", INT), [e], "iter")], "bytes_from")
        if res(e.t).k in ("int", "bool"):
            return E("rt", BYTES, [self.whole(e, node)], "bytes_zero")
        elem, it = self.iterate(e, node)
        self.unify(elem, INT, node)
        return E("rt", BYTES, [it], "bytes_from")

    def b_iter(self, node):
        self.only(node, 1, 1)
        elem, it = self.iterate(self.expr(node.args[0]), node)
        return it

    def first_of(self, node: ast.GeneratorExp) -> E:
        """An iterator over the first value only: the rest of the expression must not run."""
        elem = self.here(node, "e")
        t = T("list", elem)
        held = self.temp()
        e = self.comprehension(node, t, lambda out: [S("expr", [E("rt", NONE, [out, self.to(self.expr(node.elt), elem, node)], "list_append")]), S("leave", v=held)], E("list", t, []))
        lines, result = e.v
        return E("rt", T("iter", elem), [E("block", t, v=([lines[0], S("scope", [], held, lines[1:])], result))], "iter")

    def b_next(self, node):
        self.only(node, 1, 2)
        e = self.first_of(node.args[0]) if isinstance(node.args[0], ast.GeneratorExp) else self.unwrapped(self.expr(node.args[0]))
        t = res(e.t)
        if t.k == "var":
            self.pending(node)
            return E("pending", self.here(node))
        if t.k != "iter":
            raise Unsupported(node, "next() of this value is not supported")
        if len(node.args) == 1:
            return E("rt", t.a[0], [e], "next")
        other = self.expr(node.args[1])
        held = E("rt", T("opt", t.a[0]), [e], "next_opt")
        if res(other.t).k == "none" and res(t.a[0]).k != "opt":
            return held
        return E("rt", t.a[0], [held, self.to(other, t.a[0], node)], "or_else")

    def b_dict(self, node):
        if node.keywords and not node.args:
            made = ast.copy_location(ast.Dict([ast.Constant(k.arg) for k in node.keywords], [k.value for k in node.keywords]), node)
            self.order[id(made)] = self.order.get(id(node), "x")
            return self.x_Dict(made)
        self.only(node, 0, 1)
        k, v = self.here(node, "k"), self.here(node, "v")
        t = T("dict", k, v)
        self.hashable_equal(k, node, True)
        if not node.args:
            return E("dict", t, [])
        e = self.unwrapped(self.expr(node.args[0]))
        if res(e.t).k in ("dict", "counter"):
            self.unify(T("dict", *res(e.t).a), t, node)
            return E("rt", t, [e], "dict_plain")
        elem, it = self.iterate(e, node)
        self.unify(elem, T("tuple", k, v), node)
        return E("rt", t, [it], "dict_from")

    def b_isinstance(self, node):
        self.only(node, 2, 2)
        e = self.raw(node.args[0])
        wanted = node.args[1].elts if isinstance(node.args[1], ast.Tuple) else [node.args[1]]
        t = res(e.t)
        if t.k == "var":
            self.pending(node)
            return E("pending", BOOL)
        names = [ast.unparse(w) for w in wanted]
        if t.k == "class" and all(n in self.classes for n in names):
            if any(self.classes[n] in self.classes[t.n].mro for n in names):
                return _const(True)
            if not any(self.classes[t.n] in self.classes[n].mro for n in names):
                return _const(False)
            return E("isinstance", BOOL, [e], names)
        if t.k in ("opt", "num"):
            raise Unsupported(node, "isinstance() on this value is not supported")
        kind = {"vtuple": "tuple", "counter": "dict"}.get(t.k, t.k)
        return _const(any(n == kind or n == "int" and kind == "bool" or n == "object" for n in names))

    def b_type(self, node) -> NoReturn:
        raise Unsupported(node, "type() is only supported as type(x).__name__")

    def b_super(self, node) -> NoReturn:
        raise Unsupported(node, "this use of super() is not supported")

    def b_exit(self, node):
        return self.library("sys", "exit", node)

    def library(self, module: str, name: str, node) -> E:
        name = RENAMED.get(module, {}).get(name, name)
        if module == "sys" and name == "exit":
            self.only(node, 0, 1)
            e = self.unwrapped(self.expr(node.args[0])) if node.args else _const(0)
            if res(e.t).k == "str":
                return E("rt", NONE, [e], "sys_exit_message")
            return E("rt", NONE, [_const(0) if res(e.t).k == "none" else self.whole(e, node)], "sys_exit")
        if (module, name) in (("sys", "stdout.write"), ("sys", "stderr.write")):
            return E("rt", INT, [self.to(self.expr(node.args[0]), STR, node), _const("err" in name)], "write")
        if (module, name) in (("sys", "stdout.flush"), ("sys", "setrecursionlimit")):
            return E("effect", NONE, [self.expr(a) for a in node.args], None)
        if module == "collections":
            return self.collections(name, node)
        if module == "functools" and name == "reduce":
            return self.prelude_call("_py_functools_reduce" if len(node.args) == 3 else "_py_functools_reduce1", node)
        if module == "itertools":
            if name == "product" and node.keywords:
                name = "product_repeat"
            elif name == "product" and len(node.args) != 2:
                raise Unsupported(node, "product() of this number of arguments is not supported")
            elif name == "permutations" and len(node.args) == 2:
                name = "permutations2"
            elif name == "chain" and len(node.args) != 2:
                raise Unsupported(node, "chain() of this number of arguments is not supported")
            name = name.replace(".", "_")
        if f"_py_{module}_{name}" in self.prelude:
            e = self.prelude_call(f"_py_{module}_{name}", node)
            return self.iterate(e, node)[1] if module == "itertools" else e
        if module in MODULES and name in MODULES[module]:
            want, gives = MODULES[module][name]
            if node.keywords:
                raise Unsupported(node, f"keyword arguments of {name} are not supported")
            if name in ("floor", "ceil", "trunc") and res(self.unwrapped(self.expr(node.args[0])).t).k == "int":
                return self.unwrapped(self.expr(node.args[0]))
            if name in ("gcd", "lcm") and len(node.args) != 2:
                raise Unsupported(node, f"{name}() of this number of arguments is not supported")
            return E("rt", T(gives), self.fitted(want, NONE, [self.expr(a) for a in node.args], node), f"math_{name}")
        if module == "re" and name == "escape":
            if node.keywords or len(node.args) != 1:
                raise Unsupported(node, "this use of re.escape() is not supported")
            arg = self.to(self.expr(node.args[0]), STR, node)
            fn = self.function("_py_re_escape", self.prelude["_py_re_escape"], node)
            return E("call", STR, [arg], fn)
        if module == "re" and name in ("compile", "match", "search", "fullmatch", "findall", "sub", "split"):
            return self._re_call(name, node)
        if module == "pathlib" and name in ("Path", "PurePosixPath"):
            if node.keywords or len(node.args) != 1:
                raise Unsupported(node, "Path() currently supports one string argument")
            arg = self.to(self.expr(node.args[0]), STR, node)
            fn = self.function("_py_path_norm", self.prelude["_py_path_norm"], node)
            return E("call", T("path"), [arg], fn)
        if module == "json" and name == "dumps":
            return self._json_dumps(node)
        if module == "json" and name == "loads":
            return self._json_loads(node)
        if module == "base64" and name in ("b64encode", "b64decode", "urlsafe_b64encode", "urlsafe_b64decode"):
            if node.keywords or len(node.args) != 1:
                raise Unsupported(node, f"this use of base64.{name}() is not supported")
            arg = self.unwrapped(self.expr(node.args[0]))
            if name in ("b64decode", "urlsafe_b64decode") and res(arg.t).k == "str":
                arg = E("rt", BYTES, [arg], "str_encode_ascii")
            elif res(arg.t).k != "bytes":
                raise Unsupported(node, f"base64.{name}() expects bytes")
            fn = self.function(f"_py_base64_{name}", self.prelude[f"_py_base64_{name}"], node)
            return E("call", BYTES, [arg], fn)
        if module == "dataclasses":
            raise Unsupported(node, f"dataclasses.{name} is not supported")
        if self.adapters is not None:
            from compiler_pipeline.routes.stdlib_bridge import lookup_stdlib_op
            hit = lookup_stdlib_op("python", self.target, f"{module}.{name}", adapters=self.adapters)
            if hit is not None:
                raise Unsupported(
                    node,
                    f"{module}.{name} matched adapter rule ({hit.get('target_template', '')}); "
                    f"source-level adapter expansion is handled by the route driver",
                )
        raise Unsupported(node, f"{module}.{name} is not supported")

    def _re_call(self, name: str, node) -> E:
        kw = {k.arg: k.value for k in node.keywords}
        if None in kw:
            raise Unsupported(node, f"**kwargs in re.{name}() is not supported")
        if name == "compile":
            pat = self.to(self.expr(node.args[0]), STR, node)
            fl = self.whole(self.expr(node.args[1] if len(node.args) > 1 else kw["flags"]), node) if (len(node.args) > 1 or "flags" in kw) else _const(0)
            return E("rt", T("pattern"), [pat, fl], "re_compile")
        if name in ("match", "search", "fullmatch", "findall"):
            pat = self.to(self.expr(node.args[0]), STR, node)
            txt = self.to(self.expr(node.args[1]), STR, node)
            fl = self.whole(self.expr(node.args[2] if len(node.args) > 2 else kw["flags"]), node) if (len(node.args) > 2 or "flags" in kw) else _const(0)
            ret = T("list", STR) if name == "findall" else T("opt", T("match"))
            return E("rt", ret, [pat, txt, fl], f"re_{name}")
        if name == "sub":
            pat = self.to(self.expr(node.args[0]), STR, node)
            rep = self.to(self.expr(node.args[1]), STR, node)
            txt = self.to(self.expr(node.args[2]), STR, node)
            cnt = self.whole(self.expr(node.args[3] if len(node.args) > 3 else kw["count"]), node) if (len(node.args) > 3 or "count" in kw) else _const(0)
            fl = self.whole(self.expr(node.args[4] if len(node.args) > 4 else kw["flags"]), node) if (len(node.args) > 4 or "flags" in kw) else _const(0)
            return E("rt", STR, [pat, rep, txt, cnt, fl], "re_sub")
        if name == "split":
            pat = self.to(self.expr(node.args[0]), STR, node)
            txt = self.to(self.expr(node.args[1]), STR, node)
            ms = self.whole(self.expr(node.args[2] if len(node.args) > 2 else kw["maxsplit"]), node) if (len(node.args) > 2 or "maxsplit" in kw) else _const(0)
            fl = self.whole(self.expr(node.args[3] if len(node.args) > 3 else kw["flags"]), node) if (len(node.args) > 3 or "flags" in kw) else _const(0)
            return E("rt", T("list", STR), [pat, txt, ms, fl], "re_split")
        raise Unsupported(node, f"re.{name} is not supported")

    def _json_loads(self, node) -> E:
        if node.keywords or len(node.args) != 1:
            raise Unsupported(node, "json.loads() supports a single positional string argument")
        arg = self.to(self.expr(node.args[0]), STR, node)
        hint = getattr(self, "_json_hint", None)
        if hint is not None:
            ht = res(hint)
            if ht.k == "str":
                return E("rt", STR, [arg], "json_loads_str")
            if ht.k == "list" and res(ht.a[0]).k == "str":
                return E("rt", T("list", STR), [arg], "json_loads_list_str")
            if ht.k == "list" and res(ht.a[0]).k == "int":
                return E("rt", T("list", INT), [arg], "json_loads_list_int")
            if ht.k == "dict" and res(ht.a[0]).k == "str" and res(ht.a[1]).k == "str":
                return E("rt", T("dict", STR, STR), [arg], "json_loads_dict_str")
            if ht.k == "dict" and res(ht.a[0]).k == "str" and res(ht.a[1]).k == "int":
                return E("rt", T("dict", STR, INT), [arg], "json_loads_dict_int")
        raise Unsupported(node, "json.loads() requires a type annotation (str, list[str], list[int], dict[str, str], or dict[str, int])")

    def _json_dumps(self, node) -> E:
        if node.keywords or len(node.args) != 1:
            raise Unsupported(node, "json.dumps() currently supports a single positional argument")
        return self._json_value(self.expr(node.args[0]), node)

    def _json_value(self, e: E, node) -> E:
        t = res(e.t)
        if t.k == "none":
            return _const("null")
        if t.k == "bool":
            return E("cond", STR, [e, _const("true"), _const("false")])
        if t.k == "int":
            return self.show(e, "str", node)
        if t.k == "float":
            return self.show(e, "repr", node)
        if t.k == "str":
            fn = self.function("_py_json_escape", self.prelude["_py_json_escape"], node)
            return E("call", STR, [e], fn)
        if t.k == "opt":
            held = self.temp()
            inner = self._json_value(E("unwrap", t.a[0], [self.local(held, t)]), node)
            return E("block", STR, v=([S("let", [e], (held, t))], E("cond", STR, [E("rt", BOOL, [self.local(held, t)], "is_some"), inner, _const("null")])))
        if t.k in ("list", "vtuple"):
            idx = self.temp()
            parts = self.temp()
            parts_t = T("list", STR)
            elem = self.local(idx, t.a[0])
            _, it = self.iterate(e, node)
            loop = S("for", [it], (idx, t.a[0]), [S("expr", [E("rt", NONE, [self.local(parts, parts_t), self._json_value(elem, node)], "list_append")])])
            joined = E("rt", STR, [_const(", "), E("rt", T("iter", STR), [self.local(parts, parts_t)], "iter")], "str_join")
            return E("block", STR, v=([S("let", [E("list", parts_t, [])], (parts, parts_t)), loop], E("join", STR, [_const("["), joined, _const("]")])))
        if t.k == "tuple":
            items: list[E] = [_const("[")]
            held = self.temp()
            lets = [S("let", [e], (held, t))]
            for i, et in enumerate(t.a):
                if i:
                    items.append(_const(", "))
                items.append(self._json_value(E("item", et, [self.local(held, t)], i), node))
            items.append(_const("]"))
            return E("block", STR, v=(lets, E("join", STR, items)))
        if t.k == "dict" and res(t.a[0]).k == "str":
            pair = self.temp()
            parts = self.temp()
            parts_t = T("list", STR)
            pair_t = T("tuple", STR, t.a[1])
            kt = self._json_value(E("item", STR, [self.local(pair, pair_t)], 0), node)
            vt = self._json_value(E("item", t.a[1], [self.local(pair, pair_t)], 1), node)
            entry = E("join", STR, [kt, _const(": "), vt])
            it = E("rt", T("iter", pair_t), [e], "dict_items")
            loop = S("for", [it], (pair, pair_t), [S("expr", [E("rt", NONE, [self.local(parts, parts_t), entry], "list_append")])])
            joined = E("rt", STR, [_const(", "), E("rt", T("iter", STR), [self.local(parts, parts_t)], "iter")], "str_join")
            return E("block", STR, v=([S("let", [E("list", parts_t, [])], (parts, parts_t)), loop], E("join", STR, [_const("{"), joined, _const("}")])))
        raise Unsupported(node, f"json.dumps() does not support {t!r}")

    def prelude_call(self, name: str, node) -> E:
        fn = self.function(name, self.prelude[name], node)
        return E("call", fn.ret, self.arguments(fn, node, node.args, node.keywords, 0), fn)

    def collections(self, name: str, node) -> E:
        if name == "deque":
            if node.keywords or len(node.args) > 1:
                raise Unsupported(node, "deque with a maximum length is not supported")
            return self.collect(node, "deque")
        k, v = self.here(node, "k"), self.here(node, "v")
        self.hashable_equal(k, node, True)
        if name == "OrderedDict" and not node.args:
            return E("dict", T("dict", k, v), [])
        if name == "defaultdict" and len(node.args) == 1:
            maker = node.args[0]
            if isinstance(maker, ast.Name) and maker.id in ("int", "float", "str", "list", "set", "dict", "bool") or isinstance(maker, ast.Name) and maker.id in self.classes:
                made = self.lambdas.get(id(maker)) or ast.parse(f"lambda: {maker.id}()", mode="eval").body
                self.lambdas[id(maker)] = made
                for n, x in enumerate(ast.walk(made)):
                    self.order[id(x)] = f"{self.order.get(id(maker), 'x')}.d{n}"
                    if hasattr(x, "lineno"):
                        x.lineno = node.lineno
                maker = made
            f = self.expr(maker)
            if res(f.t).k != "func" or len(res(f.t).a) != 1:
                raise Unsupported(node, "this default factory is not supported")
            self.unify(res(f.t).a[0], v, node)
            return E("rt", T("dict", k, v), [f], "defaultdict")
        if name == "Counter" and not node.keywords and len(node.args) <= 1:
            t = T("counter", k, INT)
            if not node.args:
                return E("counter", t, [])
            e = self.unwrapped(self.expr(node.args[0]))
            if res(e.t).k in ("dict", "counter"):
                raise Unsupported(node, "Counter of a dict is not supported")
            elem, it = self.iterate(e, node)
            self.unify(elem, k, node)
            return E("rt", t, [it], "counter_from")
        raise Unsupported(node, f"collections.{name} is not supported")


__all__ = ["ONE_ARGUMENT", "Walker"]
