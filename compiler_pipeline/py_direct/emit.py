"""What the emitters of the curly-brace languages share: statements, control flow, classes and conversions."""
from __future__ import annotations

import re

from .builder import Class, E, Function, S
from .types import BOOL, FLOAT, INT, NUM, T, Unsupported, final, same
from .walker import Walker

HOOKS = ("__str__", "__repr__", "__eq__", "__hash__", "__lt__")


def bare(text: str) -> str:
    """Drop one pair of parentheses around a whole expression."""
    if not (text.startswith("(") and text.endswith(")")) or '"' in text or "'" in text:
        return text
    depth = 0
    for i, c in enumerate(text):
        depth += (c == "(") - (c == ")")
        if depth == 0 and i < len(text) - 1:
            return text
    return text[1:-1]


def always_leaves(body: list[S]) -> bool:
    if not body:
        return False
    last = body[-1]
    if last.op in ("return", "raise", "break", "continue"):
        return True
    if last.op == "if":
        return always_leaves(last.body) and always_leaves(last.other)
    if last.op == "while":
        return last.a[0].op == "const" and last.a[0].v is True and not _breaks(last.body)
    if last.op == "try":
        return always_leaves(last.body) and all(always_leaves(h[3]) for h in last.v) or always_leaves(last.other)
    return last.op == "expr" and last.a[0].op == "rt" and str(last.a[0].v).startswith("sys_exit")


def _breaks(body: list[S]) -> bool:
    for s in body:
        if s.op == "break":
            return True
        if s.op in ("if", "try", "scope") and (_breaks(s.body) or _breaks(s.other) or any(_breaks(h[3]) for h in (s.v or []) if s.op == "try")):
            return True
    return False


def walk(x):
    """Every expression and statement below ``x``, nested functions included."""
    if isinstance(x, (E, S)):
        yield x
        for part in (x.a, x.v if isinstance(x.v, (tuple, list)) else (), getattr(x, "body", ()), getattr(x, "other", ())):
            for y in part:
                yield from walk(y)
        if isinstance(x, E) and x.op == "lambda":
            yield from walk(x.v.body)
    elif isinstance(x, (tuple, list)):
        for y in x:
            yield from walk(y)


class Emitter:
    target = ""
    reserved: frozenset[str] = frozenset()
    indent = "    "
    self_name = "this"
    const = "const"
    let = "let"

    def __init__(self, program: Walker):
        self.p = program
        self.names: dict[str, str] = {}
        self.taken: set[str] = set()
        self.fn: Function = program.main
        self.used: set[str] = set()

    # ---- names ---------------------------------------------------------------------------------------------------

    def safe(self, name: str) -> str:
        if name.startswith("__") and name.endswith("__"):
            return name.strip("_") + "_"
        if not name.isascii():
            name = "".join(c if c.isascii() else f"u{ord(c):x}" for c in name)
        return name + "_" if name in self.reserved or name.startswith("py_") or name.startswith("Py") else name

    def function_name(self, fn: Function) -> str:
        if fn.name not in self.names:
            base = self.safe(fn.node.name if hasattr(fn.node, "name") else "lambda").replace("_py_", "")
            name, n = base, 2
            while name in self.taken or name in self.p.classes or f"g|{name}" in self.p.vars:
                name, n = f"{base}{n}", n + 1
            self.taken.add(name)
            self.names[fn.name] = name
        return self.names[fn.name]

    def var(self, e: E) -> str:
        name, kind, key = e.v
        if name == self.receiver:
            return self.self_name
        return self.cell(self.safe(name)) if kind == "cell" and key not in self.plain_cells else self.safe(name)

    receiver = ""
    plain_cells: set[str] = set()

    def cell(self, name: str) -> str:
        return f"{name}.v"

    # ---- hooks for the targets -----------------------------------------------------------------------------------

    def type(self, t: T) -> str:
        raise NotImplementedError

    def constant(self, value, t: T) -> str:
        raise NotImplementedError

    def runtime(self, name: str) -> str:
        self.used.add(name)
        return f"py_{name}"

    def call_rt(self, name: str, args: list[str], e: E | None = None) -> str:
        return f"{self.runtime(name)}({', '.join(args)})"

    # ---- expressions ---------------------------------------------------------------------------------------------

    def x(self, e: E) -> str:
        return getattr(self, f"e_{e.op}")(e)

    def e_const(self, e: E) -> str:
        return self.constant(e.v, final(e.t))

    def e_var(self, e: E) -> str:
        text = self.var(e)
        if e.v[2] in self.p.checked:
            return self.bound(e, text)
        return text

    def bound(self, e: E, text: str) -> str:
        return text

    def e_coerce(self, e: E) -> str:
        return self.convert(e.a[0], final(e.a[0].t), final(e.t))

    def convert(self, e: E, s: T, d: T) -> str:
        if s.k == "none" and d.k == "opt":
            return self.nothing(d)
        if e.op == "coerce" and not same(s, d):
            pass
        if same(s, d) or {s.k, d.k} == {"path", "str"} or s.k in ("func", "list", "dict", "set", "deque", "iter", "counter", "vtuple", "none", "cls") and d.k == s.k:
            return self.x(e)
        if d.k == "opt":
            if s.k == "opt":
                return self.x(e) if same(s.a[0], d.a[0]) or s.a[0].k == d.a[0].k == "class" else self.map_some(e, s, d)
            return self.wrap(self.convert(e, s, d.a[0]), d)
        if s.k == "opt":
            inner = E("unwrap", s.a[0], [e])
            return self.convert(inner, s.a[0], d)
        if s.k == d.k == "class":
            return self.upcast(self.x(e), s, d)
        if s.k == "tuple" and d.k in ("tuple", "vtuple"):
            wants = d.a if d.k == "tuple" else [d.a[0]] * len(s.a)
            if e.op == "tuple":
                items = [self.convert(x, a, b) for x, a, b in zip(e.a, s.a, wants)]
            elif e.op == "var":
                items = [self.convert(E("item", a, [e], i), a, b) for i, (a, b) in enumerate(zip(s.a, wants))]
            else:
                held = E("var", s, v=("_c", "local", ""))
                return self.e_block(E("block", d, v=([S("let", [e], ("_c", s))], E("coerce", d, [held]))))
            return self.tuple(items, d) if d.k == "tuple" else self.vtuple(items, d)
        if s.k in ("bool", "int", "float", "num") and d.k in ("int", "float", "num"):
            if e.op == "const" and s.k == "int" and d.k == "float" and abs(e.v) <= 2**53:
                return self.constant(float(e.v), FLOAT)
            return self.number(self.x(e), s.k, d.k)
        raise Unsupported(self.fn.node, f"a {s!r} cannot be used as a {d!r}")

    def number(self, text: str, s: str, d: str) -> str:
        return self.call_rt(f"{s}_as_{d}", [bare(text)])

    def map_some(self, e: E, s: T, d: T) -> str:
        held = E("var", s, v=("_o", "local", ""))
        some = E("cond", d, [E("rt", BOOL, [held], "is_some"), E("coerce", d, [E("unwrap", s.a[0], [held])]), E("coerce", d, [E("const", T("none"))])])
        return self.e_block(E("block", d, v=([S("let", [e], ("_o", s))], some)))

    def nothing(self, t: T) -> str:
        return "null"

    def wrap(self, text: str, t: T) -> str:
        return text

    def upcast(self, text: str, s: T, d: T) -> str:
        return text

    def e_unwrap(self, e: E) -> str:
        return self.call_rt("unwrap", [bare(self.x(e.a[0]))])

    def e_rt(self, e: E) -> str:
        if e.v in ("bytearray_get", "bytearray_slice", "bytearray_clear", "bytearray_pop", "bytearray_reverse"):
            e = E("rt", e.t, e.a, e.v.replace("bytearray", "list"))  # the same as on a list of ints
        return self.call_rt(e.v, [bare(self.x(a)) for a in e.a], e)

    def e_and(self, e: E) -> str:
        return f"({' && '.join(map(self.x, e.a))})"

    def e_or(self, e: E) -> str:
        return f"({' || '.join(map(self.x, e.a))})"

    def e_not(self, e: E) -> str:
        return f"!{self.x(e.a[0])}"

    def e_cond(self, e: E) -> str:
        a, b, c = (E("coerce", e.t, [x]) if i else x for i, x in enumerate(e.a))
        return f"({self.x(a)} ? {self.x(b)} : {self.x(c)})"

    def e_call(self, e: E) -> str:
        fn = e.v
        args = [bare(self.x(a)) for a in e.a if a.op != "cls"]
        if fn.cls is not None:
            return self.static_call(fn, args)
        return f"{self.function_name(fn)}({', '.join(args)})"

    def static_call(self, fn: Function, args: list[str]) -> str:
        return f"{fn.cls.name}.{self.safe(fn.node.name)}({', '.join(args)})"

    arrow = "."

    def e_method(self, e: E) -> str:
        return f"{self.x(e.a[0])}{self.arrow}{self.safe(e.v.node.name)}({', '.join(bare(self.x(a)) for a in e.a[1:])})"

    def e_field(self, e: E) -> str:
        return f"{self.x(e.a[0])}{self.arrow}{self.field(e.v)}"

    def field(self, name: str) -> str:
        return self.safe(name)

    def e_new(self, e: E) -> str:
        cls, _ = e.v
        return self.create(cls, [bare(self.x(a)) for a in e.a])

    def create(self, cls: Class, args: list[str]) -> str:
        return f"{self.class_name(cls.name)}.create({', '.join(args)})"

    def class_name(self, name: str) -> str:
        if self.p.classes[name].node is None:
            self.used.add(name)
        return self.safe(name)

    def e_tuple(self, e: E) -> str:
        return self.tuple([bare(self.x(a)) for a in e.a], final(e.t))

    def e_vtuple(self, e: E) -> str:
        return self.vtuple([bare(self.x(a)) for a in e.a], final(e.t))

    def e_static(self, e: E) -> str:
        return self.static_name(*e.v)

    def static_name(self, cls: str, name: str) -> str:
        return f"{cls}.{self.safe(name)}"

    def e_pending(self, e: E) -> str:
        raise Unsupported(self.fn.node, "a type in this function could not be worked out")

    e_cls = e_pending

    # ---- statements ----------------------------------------------------------------------------------------------

    def block(self, body: list[S], depth: int) -> list[str]:
        out: list[str] = []
        for s in body:
            out += [self.indent * depth + line if line else "" for line in getattr(self, f"s_{s.op}")(s)]
        return out

    def braces(self, head: str, body: list[S], tail: str = "}") -> list[str]:
        return [f"{head} {{", *self.block(body, 1), tail]

    def s_expr(self, s: S) -> list[str]:
        return [self.statement(s.a[0])]

    def statement(self, e: E) -> str:
        return bare(self.x(e)) + ";"

    def s_let(self, s: S) -> list[str]:
        name, t = s.v
        return [f"{self.declare(name, final(t), s)} = {bare(self.x(E('coerce', t, [s.a[0]])))};"]

    def declare(self, name: str, t: T, s: S | None = None) -> str:
        return f"{self.type(t)} {name}"

    def s_assign(self, s: S) -> list[str]:
        place, value = s.a
        text = bare(self.x(value))
        if place.op == "var" and id(s) in self.first:
            return [f"{self.declare(self.safe(place.v[0]), final(place.t))} = {text};"]
        out = [f"{self.var(place) if place.op == 'var' else self.x(place)} = {text};"]
        if place.op == "var" and place.v[2] in self.p.checked and place.v[2]:
            out += self.now_bound(place)
        return out

    def now_bound(self, place: E) -> list[str]:
        return []

    first: set[int] = set()

    def s_if(self, s: S) -> list[str]:
        if not s.body and not s.other:
            return [self.statement(s.a[0])] if s.a[0].op not in ("var", "const") else []
        out = self.braces(f"if ({bare(self.x(s.a[0]))})", s.body)
        while len(s.other) == 1 and s.other[0].op == "if" and s.other[0].body:
            s = s.other[0]
            out[-1] = f"}} else if ({bare(self.x(s.a[0]))}) {{"
            out += [*self.block(s.body, 1), "}"]
        if s.other:
            out[-1] = "} else {"
            out += [*self.block(s.other, 1), "}"]
        return out

    def s_while(self, s: S) -> list[str]:
        return self.braces(f"while ({bare(self.x(s.a[0]))})", s.body)

    def s_break(self, s: S) -> list[str]:
        return ["break;"]

    def s_continue(self, s: S) -> list[str]:
        return ["continue;"]

    def s_return(self, s: S) -> list[str]:
        return [f"return {bare(self.x(s.a[0]))};" if s.a and final(s.a[0].t).k != "none" else "return;"]

    def s_raise(self, s: S) -> list[str]:
        return [f"throw {self.x(s.a[0])};"]

    def s_scope(self, s: S) -> list[str]:
        return self.braces(f"{s.v}_end:", s.body)

    def s_leave(self, s: S) -> list[str]:
        return [f"break {s.v}_end;"]

    # ---- where locals are declared -------------------------------------------------------------------------------

    def locals_of(self, fn: Function) -> list[tuple[str, T, str, str]]:
        """``(name, type, kind, key)`` of the locals to declare at the top; the rest at their first assignment."""
        found: dict[str, tuple[str, T, str, str]] = {}
        params = {n for n, _ in fn.params}
        counts: dict[str, int] = {}
        listed = False

        def note(e: E) -> None:
            name, kind, key = e.v
            if key and kind != "global" and self.home(fn, key) and name not in params:
                if not listed:
                    found.setdefault(name, (name, e.t, kind, key))
                counts[name] = counts.get(name, 0) + 1

        def every(x) -> None:
            for y in walk(x):
                if isinstance(y, E) and y.op == "var":
                    note(y)

        every(fn.body)
        listed = True
        self.first = set(self.first)

        def search(body: list[S]) -> None:
            for i, s in enumerate(body):
                if s.op == "assign" and s.a[0].op == "var":
                    name, kind, key = s.a[0].v
                    if name in found and kind == "local" and key not in self.p.checked:
                        before = dict(counts)
                        counts.clear()
                        every(body[i:])
                        inside = counts.get(name, 0)
                        every([s.a[1]])
                        uses_itself = counts.get(name, 0) != inside
                        counts.clear()
                        counts.update(before)
                        if inside == before[name] and not uses_itself:
                            self.first.add(id(s))
                            del found[name]
                for part in (s.body, s.other, *([h[3] for h in s.v] if s.op == "try" else ())):
                    search(part)

        search(fn.body)
        return list(found.values())

    @staticmethod
    def home(fn: Function, key: str) -> bool:
        return key.rsplit("|", 1)[0] == (fn.name if fn.name != "<module>" else "g")

    def classes(self) -> list[Class]:
        """User classes in definition order that the program really uses."""
        return [c for c in self.p.classes.values() if c.node is not None and (c.built or c.name in self.p.instantiated or c.statics or any(c in d.mro and d is not c and d.name in self.p.instantiated for d in self.p.classes.values()))]

    def functions(self) -> list[Function]:
        return [f for f in self.p.done.values() if f.cls is None and f.parent is None]

    def fields(self, cls: Class) -> list[tuple[str, T]]:
        return [(n, final(t)) for n, t in cls.fields.items()]

    def globals(self) -> list[tuple[str, T, str]]:
        return [(self.safe(k[2:]), final(self.p.vars[k]), k) for k in sorted(self.p.used_globals) if k in self.p.vars and final(self.p.vars[k]).k != "none"]

    def statics(self) -> list[tuple[str, str, T]]:
        """``(class, name, type)`` of every class attribute the program sets or reads."""
        out: dict[tuple[str, str], T] = {}
        bodies = [self.p.main.body, *[f.body for f in self.p.done.values()]]
        for body in bodies:
            for x in walk(body):
                if isinstance(x, E) and x.op == "static":
                    out.setdefault(x.v, x.t)
        return [(c, n, final(t)) for (c, n), t in out.items()]


def used_in(text: str, name: str) -> bool:
    return re.search(rf"\b{re.escape(name)}\b", text) is not None


__all__ = ["BOOL", "HOOKS", "INT", "NUM", "Emitter", "always_leaves", "bare", "used_in", "walk"]
