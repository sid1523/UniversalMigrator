"""Python ``ast`` to a small typed tree, with types inferred for the whole program.

The program is walked again and again until no pass learns anything new; type variables keep what they learned by
name. When two uses disagree in a way a wider type can hold (``None`` and ``int``, ``int`` and ``float``, two
subclasses), the slot is widened and everything starts over. Anything else is refused.
"""
from __future__ import annotations

import ast
import copy
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import NoReturn

from .library import EXCEPTIONS, IGNORED_IMPORTS, PRELUDE
from .types import NONE, T, Unsupported, keys, res


@dataclass
class E:
    op: str
    t: T
    a: list = field(default_factory=list)
    v: object = None


@dataclass
class S:
    op: str
    a: list = field(default_factory=list)
    v: object = None
    body: list = field(default_factory=list)
    other: list = field(default_factory=list)


@dataclass
class Function:
    name: str
    node: ast.AST
    cls: Class | None = None
    parent: Function | None = None
    params: list[tuple[str, T]] = field(default_factory=list)
    defaults: dict[str, ast.expr] = field(default_factory=dict)
    star: str = ""
    ret: T = NONE
    slots: dict[str, T] = field(default_factory=dict)
    body: list[S] = field(default_factory=list)
    module: str = ""
    static: bool = False
    generator: bool = False
    outer: set[str] = field(default_factory=set)  # names declared global or nonlocal


@dataclass
class Class:
    name: str
    node: ast.ClassDef | None
    base: Class | None = None
    methods: dict[str, ast.FunctionDef] = field(default_factory=dict)
    fields: dict[str, T] = field(default_factory=dict)
    statics: dict[str, ast.expr] = field(default_factory=dict)
    built: dict[str, Function] = field(default_factory=dict)
    kinds: dict[str, str] = field(default_factory=dict)  # method -> property / static / class
    members: list[str] = field(default_factory=list)  # of an Enum
    row: list[str] | None = None  # fields of a named tuple

    @property
    def mro(self) -> list[Class]:
        return [self, *(self.base.mro if self.base else [])]

    @property
    def is_error(self) -> bool:
        return self.mro[-1].name == "BaseException"

    def find(self, method: str) -> Class | None:
        return next((c for c in self.mro if method in c.methods), None)


class _Again(Exception):
    """A slot was widened; start over."""


OPERATORS = {
    ast.Add: "add", ast.Sub: "sub", ast.Mult: "mul", ast.Div: "truediv", ast.FloorDiv: "floordiv", ast.Mod: "mod",
    ast.Pow: "pow", ast.BitAnd: "and", ast.BitOr: "or", ast.BitXor: "xor", ast.LShift: "lshift", ast.RShift: "rshift",
}
COMPARISONS = {ast.Eq: "eq", ast.NotEq: "ne", ast.Lt: "lt", ast.LtE: "le", ast.Gt: "gt", ast.GtE: "ge"}
MIRRORED = {"lt": "gt", "gt": "lt", "le": "ge", "ge": "le", "eq": "eq", "ne": "ne"}
# Calls that read a generator expression to its end before anything else happens.
USES_ALL = {"list", "tuple", "set", "frozenset", "dict", "sorted", "sum", "min", "max", "any", "all", "join", "extend", "update", "fsum", "prod", "Counter", "deque", "bytes", "bytearray", "reduce", "len"}
ANY_ORDER = {"sorted", "sum", "len", "min", "max", "set", "frozenset", "any", "all"}
_LIST_NAMES = {"list", "List", "MutableSequence"}
_OPEN_NAMES = {"Iterable", "Iterator", "Sequence", "Collection", "Any", "Generator", "Mapping", "object", "Hashable"}


def _terminates(body: list[ast.stmt]) -> bool:
    last = body[-1] if body else None
    if isinstance(last, (ast.Return, ast.Raise, ast.Continue, ast.Break)):
        return True
    return isinstance(last, ast.If) and _terminates(last.body) and _terminates(last.orelse)


def _own_nodes(node: ast.AST) -> Iterable[ast.AST]:
    """Nodes of this scope, without the insides of nested functions, lambdas and classes."""
    for child in ast.iter_child_nodes(node):
        yield child
        if not isinstance(child, (ast.FunctionDef, ast.Lambda, ast.ClassDef, ast.AsyncFunctionDef)):
            yield from _own_nodes(child)


def _bound_names(node: ast.AST) -> list[str]:
    """Names this scope assigns, once per binding; comprehension targets belong to the comprehension."""
    inner = {
        id(name) for comp in _own_nodes(node) if isinstance(comp, ast.comprehension)
        for name in ast.walk(comp.target)
    }
    out = []
    for child in _own_nodes(node):
        if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store) and id(child) not in inner:
            out.append(child.name if hasattr(child, "name") else child.id)
        elif isinstance(child, (ast.FunctionDef, ast.ClassDef)) or isinstance(child, ast.ExceptHandler) and child.name:
            out.append(child.name)
    return out


class Builder:
    def __init__(self, tree: ast.Module, target: str, source_name: str = "__main__"):
        self.target = target
        self.tree = tree
        self.vars: dict[str, T] = {}
        self.forced: dict[str, set] = {}
        self.poly: set[str] = set()
        self.owner: dict[str, str] = {}
        self.captured: set[str] = set()
        self.checked: set[str] = set()
        self.used_globals: set[str] = set()
        self.imports: dict[str, tuple[str, str]] = {}
        self.functions: dict[str, ast.FunctionDef] = {}
        self.classes: dict[str, Class] = {}
        self.prelude = {f.name: f for f in ast.parse(PRELUDE).body}
        self.order: dict[int, str] = {}
        for name, base in EXCEPTIONS.items():
            self.classes[name] = Class(name, None, self.classes.get(base))
        self._declare()

    @staticmethod
    def _memoized(body: list[ast.stmt]) -> list[ast.stmt]:
        """Write out ``functools.cache`` and ``lru_cache`` as a dict and two functions."""
        direct = {a.asname or a.name for st in body if isinstance(st, ast.ImportFrom) and st.module == "functools" for a in st.names if a.name in ("cache", "lru_cache")}
        modules = {a.asname or a.name for st in body if isinstance(st, ast.Import) for a in st.names if a.name == "functools"}

        def caches(d: ast.expr) -> bool:
            f = d.func if isinstance(d, ast.Call) else d
            return isinstance(f, ast.Name) and f.id in direct or isinstance(f, ast.Attribute) and f.attr in ("cache", "lru_cache") and isinstance(f.value, ast.Name) and f.value.id in modules

        out: list[ast.stmt] = []
        for st in body:
            if not isinstance(st, ast.FunctionDef) or len(st.decorator_list) != 1 or not caches(st.decorator_list[0]):
                out.append(st)
                continue
            a = st.args
            if a.vararg or a.kwarg or a.kwonlyargs or a.posonlyargs:
                raise Unsupported(st, "a cached function with such parameters is not supported")
            names = [p.arg for p in a.args]
            memo, plain = f"{st.name}_memo", f"{st.name}_uncached"
            taken = {n.id for x in body for n in ast.walk(x) if isinstance(n, ast.Name)} | {x.name for x in body if isinstance(x, (ast.FunctionDef, ast.ClassDef))}
            if {memo, plain} & taken or {"memo_key", "memo_value"} & set(names):
                raise Unsupported(st, f"the name {memo} or {plain} is needed for the cache")
            key = names[0] if len(names) == 1 else f"({', '.join(names)})" if names else "0"
            lines = ast.parse(f"{memo} = {{}}\ndef {st.name}():\n    memo_key = {key}\n    if memo_key in {memo}:\n        return {memo}[memo_key]\n"
                              f"    memo_value = {plain}({', '.join(names)})\n    {memo}[memo_key] = memo_value\n    return memo_value\n").body
            for x in (y for line in lines for y in ast.walk(line)):
                if hasattr(x, "lineno"):
                    x.lineno = x.end_lineno = st.lineno
            wrapper = lines[1]
            wrapper.args, wrapper.returns = copy.deepcopy(a), copy.deepcopy(st.returns)
            st.decorator_list, st.name = [], plain
            a.defaults = []
            out += [lines[0], st, wrapper]
        return out

    # ---- declarations --------------------------------------------------------------------------------------------

    def _declare(self) -> None:
        body = []
        for st in self.tree.body:
            if isinstance(st, ast.If) and self._main_guard(st.test):
                body.extend(st.body)
            else:
                body.append(st)
        self.tree.body = self._memoized(body)
        self.used_at_once = {
            id(a) for c in ast.walk(self.tree) if isinstance(c, ast.Call) for a in c.args
            if (c.func.id if isinstance(c.func, ast.Name) else c.func.attr if isinstance(c.func, ast.Attribute) else "") in USES_ALL
        }
        self.looped_over = {id(n.iter) for n in ast.walk(self.tree) if isinstance(n, (ast.For, ast.comprehension))}
        for number, node in enumerate(ast.walk(self.tree)):
            self.order[id(node)] = f"n{number}"
        for name, fn in self.prelude.items():
            for number, node in enumerate(ast.walk(fn)):
                self.order[id(node)] = f"pre.{name}.{number}"
        for st in ast.walk(self.tree):
            if isinstance(st, ast.Import):
                for a in st.names:
                    self._module(st, a.name)
                    self.imports[a.asname or a.name.split(".")[0]] = (a.name, "")
            elif isinstance(st, ast.ImportFrom):
                self._module(st, st.module or "")
                for a in st.names:
                    self.imports[a.asname or a.name] = (st.module or "", a.name)
        for st in body:
            if isinstance(st, ast.FunctionDef):
                if st.name in self.functions:
                    raise Unsupported(st, f"function {st.name} is defined twice")
                if any(self._origin(d) != ("functools", "lru_cache") and self._origin(d) != ("functools", "cache") for d in st.decorator_list):
                    raise Unsupported(st, "decorators other than functools.cache are not supported")
                self.functions[st.name] = st
            elif isinstance(st, ast.ClassDef):
                self._declare_class(st)
            elif isinstance(st, ast.Assign) and isinstance(st.value, ast.Call) and self._origin(st.value.func) == ("collections", "namedtuple"):
                self._declare_named_tuple(st)
        rebound = set(_bound_names(self.tree))
        counts: dict[str, int] = {}
        for name in _bound_names(self.tree):
            counts[name] = counts.get(name, 0) + 1
        for name in rebound:
            if counts[name] > 1 and (name in self.functions or name in self.classes and self.classes[name].node):
                raise Unsupported(self.tree, f"{name} is a function or class and also a variable")

    @staticmethod
    def _main_guard(test: ast.expr) -> bool:
        return (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name) and test.left.id == "__name__"
                and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)
                and isinstance(test.comparators[0], ast.Constant) and test.comparators[0].value == "__main__")

    @staticmethod
    def _module(node: ast.AST, name: str) -> None:
        if name not in IGNORED_IMPORTS:
            raise Unsupported(node, f"module {name or '.'} is not supported")

    def _origin(self, node: ast.expr) -> tuple[str, str]:
        """``(module, name)`` of an imported function, however it was imported."""
        if isinstance(node, ast.Call):
            node = node.func
        if isinstance(node, ast.Name):
            return self.imports.get(node.id, ("", node.id))
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and self.imports.get(node.value.id, ("", "x"))[1] == "":
                return self.imports[node.value.id][0], node.attr
            if isinstance(node.value, ast.Attribute) or isinstance(node.value, ast.Name):
                module, name = self._origin(node.value)
                if module and name:
                    return module, f"{name}.{node.attr}"
        return "", ""

    def _methods(self, cls: Class, source: str) -> None:
        for fn in ast.parse(source).body:
            for number, node in enumerate(ast.walk(fn)):
                self.order[id(node)] = f"{cls.name}.{fn.name}.{number}"
                if hasattr(node, "lineno") and cls.node is not None:
                    node.lineno = cls.node.lineno
            cls.methods.setdefault(fn.name, fn)

    def _declare_class(self, st: ast.ClassDef) -> None:
        if st.name in self.classes:
            raise Unsupported(st, f"class {st.name} is defined twice or hides a built-in one")
        bases = [b for b in st.bases if self._origin(b)[1] not in ("object", "ABC") and not isinstance(b, ast.Subscript)]
        if any(k.arg != "metaclass" or self._origin(k.value)[1] != "ABCMeta" for k in st.keywords):
            raise Unsupported(st, "class keywords are not supported")
        cls = Class(st.name, st)
        kind = self._origin(bases[0])[1] if len(bases) == 1 else ""
        if len(bases) > 1:
            raise Unsupported(st, "multiple inheritance is not supported")
        enum = kind in ("Enum", "IntEnum")
        if kind == "NamedTuple":
            cls.row = []
        elif bases and not enum:
            if not (isinstance(bases[0], ast.Name) and bases[0].id in self.classes):
                raise Unsupported(st, f"base class {ast.unparse(bases[0])} is not supported")
            cls.base = self.classes[bases[0].id]
            if cls.base.row is not None or cls.base.members:
                raise Unsupported(st, "a subclass of a named tuple or an enum is not supported")
        self.classes[st.name] = cls
        fields: list[tuple[str, ast.expr | None]] = []
        for item in st.body:
            if isinstance(item, ast.FunctionDef):
                if item.name in cls.methods and not any(isinstance(d, ast.Attribute) and d.attr == "setter" for d in item.decorator_list):
                    raise Unsupported(item, f"method {item.name} is defined twice")
                for d in item.decorator_list:
                    name = d.id if isinstance(d, ast.Name) else ""
                    if name in ("staticmethod", "classmethod", "property"):
                        cls.kinds[item.name] = name
                    elif self._origin(d)[1] not in ("abstractmethod", "override"):
                        raise Unsupported(item, f"decorator {ast.unparse(d)} is not supported")
                cls.methods[item.name] = item
            elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                if "ClassVar" in ast.unparse(item.annotation):
                    cls.statics[item.target.id] = item.value
                else:
                    fields.append((item.target.id, item.value))
                    cls.statics[f"{item.target.id}:"] = item.annotation
            elif isinstance(item, ast.Assign) and all(isinstance(t, ast.Name) for t in item.targets):
                for t in item.targets:
                    if t.id != "__slots__":
                        cls.statics[t.id] = item.value
            elif not (isinstance(item, ast.Pass) or isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant)):
                raise Unsupported(item, "this statement in a class body is not supported")
        data = next((d for d in st.decorator_list if self._origin(d)[1] == "dataclass"), None)
        total = next((d for d in st.decorator_list if self._origin(d)[1] == "total_ordering"), None)
        rest = [d for d in st.decorator_list if d is not data and d is not total and self._origin(d)[1] not in ("final", "unique")]
        if rest:
            raise Unsupported(st, f"class decorator {ast.unparse(rest[0])} is not supported")
        if enum:
            self._enum(cls, kind == "IntEnum")
        elif data is not None or cls.row is not None:
            options = {k.arg: ast.unparse(k.value) for k in data.keywords} if isinstance(data, ast.Call) else {}
            self._data_methods(cls, fields, options)
        else:
            for name, value in fields:
                if value is not None:
                    cls.statics[name] = value
        if total is not None:
            if cls.find("__lt__") is not None:
                if cls.find("__le__") is None:
                    self._methods(cls, "def __le__(self, other):\n    return self.__lt__(other) or self.__eq__(other)")
                if cls.find("__gt__") is None:
                    self._methods(cls, "def __gt__(self, other):\n    return other.__lt__(self)")
                if cls.find("__ge__") is None:
                    self._methods(cls, "def __ge__(self, other):\n    return not self.__lt__(other)")
            else:
                raise Unsupported(st, "@total_ordering requires __lt__")

    def _declare_named_tuple(self, st: ast.Assign) -> None:
        name = st.targets[0].id if isinstance(st.targets[0], ast.Name) else ""
        args = st.value.args
        if len(args) != 2 or st.value.keywords:
            raise Unsupported(st, "this use of namedtuple is not supported")
        try:
            names = ast.literal_eval(args[1])
        except ValueError:
            raise Unsupported(st, "the fields of a namedtuple must be written out") from None
        names = names.replace(",", " ").split() if isinstance(names, str) else list(names)
        cls = Class(name, ast.ClassDef(name=ast.literal_eval(args[0]), bases=[], keywords=[], body=[], decorator_list=[], type_params=[], lineno=st.lineno), row=[])
        self.classes[name] = cls
        self._data_methods(cls, [(n, None) for n in names], {})
        self.tree.body.remove(st)

    def _data_methods(self, cls: Class, fields: list[tuple[str, ast.expr | None]], options: dict[str, str]) -> None:
        if set(options) - {"frozen", "order", "eq", "slots"}:
            raise Unsupported(cls.node, "these dataclass options are not supported")
        inherited = getattr(cls.base, "data", []) if cls.base else []
        every = [*[f for f in inherited if f[0] not in dict(fields)], *fields]
        cls.data = every  # type: ignore[attr-defined]
        params, lines = [], []
        for name, value in every:
            made = None
            if isinstance(value, ast.Call) and self._origin(value)[1] == "field":
                given = {k.arg: k.value for k in value.keywords}
                if value.args or set(given) - {"default", "default_factory"}:
                    raise Unsupported(value, "this use of field() is not supported")
                made, value = given.get("default_factory"), given.get("default")
            if made is not None:
                make = ast.unparse(made.body) if isinstance(made, ast.Lambda) else f"{ast.unparse(made)}()"
                params.append(f"{name}=None")
                lines.append(f"    self.{name} = {make} if {name} is None else {name}")
            else:
                params.append(f"{name}={ast.unparse(value)}" if value is not None else name)
                lines.append(f"    self.{name} = {name}")
        names = [n for n, _ in every]
        shown = ", ".join(f"{n}={{self.{n}!r}}" for n in names)
        row = ", ".join(f"self.{n}" for n in names) + ("," if names else "")
        other = row.replace("self.", "other.")
        code = [f"def __init__({', '.join(['self', *params])}):", *(lines or ["    pass"])]
        if "__post_init__" in cls.methods:
            code.append("    self.__post_init__()")
        self._methods(cls, "\n".join(code))
        self._methods(cls, f"def __repr__(self):\n    return f\"{cls.node.name}({shown})\"")
        if names and options.get("eq") != "False":
            self._methods(cls, f"def __eq__(self, other):\n    return ({row}) == ({other})")
            if options.get("frozen") == "True" or cls.row is not None:
                self._methods(cls, f"def __hash__(self):\n    return hash(({row}))")
        if options.get("order") == "True" or cls.row is not None and names:
            self._methods(cls, f"def __lt__(self, other):\n    return ({row}) < ({other})")
        if cls.row is not None:
            cls.row = names

    def _enum(self, cls: Class, whole: bool) -> None:
        cls.members = [n for n in cls.statics if not n.endswith(":")]
        for number, name in enumerate(cls.members, 1):
            value = cls.statics[name]
            if isinstance(value, ast.Call) and self._origin(value)[1] == "auto":
                value = ast.Constant(number)
            call = ast.Call(ast.Name(cls.name, ast.Load()), [ast.Constant(name), value], [])
            for n, node in enumerate(ast.walk(call)):
                self.order[id(node)] = f"{cls.name}.{name}.{n}"
                node.lineno = cls.node.lineno
            cls.statics[name] = call
        self._methods(cls, "def __init__(self, name, value):\n    self.name = name\n    self.value = value")
        if whole:
            self._methods(cls, "def __str__(self):\n    return str(self.value)")
            self._methods(cls, "def __lt__(self, other):\n    return self.value < other.value")
            self._methods(cls, "def __eq__(self, other):\n    return self.value == other.value")
            self._methods(cls, "def __hash__(self):\n    return hash(self.value)")
        else:
            self._methods(cls, f"def __str__(self):\n    return '{cls.name}.' + self.name")
        self._methods(cls, f"def __repr__(self):\n    return f'<{cls.name}.{{self.name}}: {{self.value!r}}>'")

    # ---- slots and unification -----------------------------------------------------------------------------------

    def slot(self, key: str, declared: T | None = None) -> T:
        if key not in self.vars:
            force = self.forced.get(key, set())
            base = next((T("class", n=f[1]) for f in force if isinstance(f, tuple)), None)
            if base is None and "num" in force:
                base = T("num")
            if base is None and "vtuple" in force:
                base = T("vtuple", T("var", key=key + "*"))
            if base is None:
                base = T(declared.k, *declared.a, n=declared.n, key=key) if declared is not None else T("var", key=key)
            if "opt" in force and base.k != "opt":
                if base.k == "var":
                    base.key = key + "?"
                base = T("opt", base)
            self.vars[key] = base
        return self.vars[key]

    def here(self, node: ast.AST, part: str = "") -> T:
        """The slot of one expression in the function being built."""
        return self.slot(f"{self.fn.name}|{self.order.get(id(node), 'x')}{part}")

    def force(self, places: list[str], how) -> bool:
        changed = False
        for key in places:
            if how not in self.forced.setdefault(key, set()):
                if isinstance(how, tuple):
                    self.forced[key] = {f for f in self.forced[key] if not isinstance(f, tuple)}
                self.forced[key].add(how)
                changed = True
        if changed:
            raise _Again
        return False

    def bind(self, var: T, to: T, node) -> None:
        stack = [to]
        while stack:
            t = res(stack.pop())
            if t is var:
                raise Unsupported(node, "a type that contains itself is not supported")
            stack.extend(t.a)
        var.ref = to
        self.progress = True

    def conflict(self, places: list[str], a: T, b: T, node) -> NoReturn:
        for key in places:
            name = self.owner.get(key.rstrip("*?"), "")
            if name and name not in self.poly:
                self.poly.add(name)
                raise _Again
        raise Unsupported(node, f"a value is used both as {a!r} and as {b!r}")

    def common(self, a: str, b: str) -> str:
        names = [c.name for c in self.classes[a].mro]
        return next((c.name for c in self.classes[b].mro if c.name in names), "")

    def unify(self, a: T, b: T, node) -> None:
        ka, kb = keys(a), keys(b)
        a, b = res(a), res(b)
        if a is b:
            return
        if a.k == "var" or b.k == "var":
            self.bind(a, b, node) if a.k == "var" else self.bind(b, a, node)
        elif a.k == b.k and a.n == b.n and len(a.a) == len(b.a):
            for x, y in zip(a.a, b.a):
                self.unify(x, y, node)
        elif a.k in ("opt", "none") or b.k in ("opt", "none"):
            self.force((kb if a.k in ("opt", "none") else ka) or (ka if a.k == "none" else kb), "opt")
            self.conflict(ka + kb, a, b, node)
        elif {a.k, b.k} <= {"int", "float", "num"}:
            self.force(ka + kb, "num")
            self.conflict(ka + kb, a, b, node)
        elif a.k == b.k == "class" and self.common(a.n, b.n):
            self.force(ka + kb, ("class", self.common(a.n, b.n)))
            self.conflict(ka + kb, a, b, node)
        elif {a.k, b.k} <= {"tuple", "vtuple"}:
            self.force((ka if a.k == "tuple" else []) + (kb if b.k == "tuple" else []), "vtuple")
            self.conflict(ka + kb, a, b, node)
        else:
            self.conflict(ka + kb, a, b, node)

    def flow(self, s: T, d: T, node) -> None:
        """A value of type ``s`` is stored in a place of type ``d``."""
        kd, ks = keys(d), keys(s)
        s, d = res(s), res(d)
        if s is d:
            return
        if d.k == "var":
            if s.k == "none":
                self.force(kd, "opt")
            self.bind(d, s, node)
        elif s.k == "var":
            if d.k == "opt":
                self.pending(node, lambda: self.unify(s, d.a[0], node))
            else:
                self.bind(s, d, node)
        elif d.k == "opt":
            if s.k != "none":
                self.flow(s.a[0] if s.k == "opt" else s, d.a[0], node)
        elif s.k == "none" and d.k != "none":
            self.force(kd, "opt")
            self.conflict(kd, s, d, node)
        elif s.k == "opt":
            self.force(kd, "opt")
            self.flow(s.a[0], d, node)
        elif s.k in ("int", "float", "num") and d.k in ("int", "float", "num"):
            if s.k != d.k and d.k != "num":
                self.force(kd, "num")
                if s.k != "int":
                    self.conflict(kd, s, d, node)
        elif s.k == d.k == "class":
            if s.n != d.n and self.common(s.n, d.n) != d.n:
                if self.common(s.n, d.n):
                    self.force(kd, ("class", self.common(s.n, d.n)))
                self.conflict(kd, s, d, node)
        elif s.k == d.k == "tuple" and len(s.a) == len(d.a):
            for x, y in zip(s.a, d.a):
                self.flow(x, y, node)
        elif s.k == "tuple" and d.k == "vtuple":
            for x in s.a:
                self.flow(x, d.a[0], node)
        elif s.k in ("tuple", "vtuple") and d.k == "tuple":
            self.force(kd, "vtuple")
            self.conflict(kd, s, d, node)
        elif s.k == d.k == "func" and len(s.a) == len(d.a):
            for x, y in zip(s.a[:-1], d.a[:-1]):
                self.unify(x, y, node)
            if res(d.a[-1]).k != "none":
                self.unify(s.a[-1], d.a[-1], node)
        elif s.k == d.k and s.n == d.n and len(s.a) == len(d.a):
            for x, y in zip(s.a, d.a):
                self.unify(x, y, node)
        else:
            self.conflict(kd + ks, s, d, node)

    def pending(self, node, default=None) -> None:
        self.waiting.append((node, default))

    def to(self, e: E, t: T, node) -> E:
        """Store ``e`` in a place of type ``t``; emitters work out the conversion once all types are known."""
        self.flow(e.t, t, node)
        return E("coerce", t, [e])

    # ---- annotations ---------------------------------------------------------------------------------------------

    def annotation(self, node: ast.expr | None) -> T | None:
        if node is None:
            return None
        if isinstance(node, ast.Constant):
            if node.value is None:
                return T("none")
            if isinstance(node.value, str):
                return self.annotation(ast.parse(node.value, mode="eval").body)
            return None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return self._union([node.left, node.right])
        name = self._origin(node.value if isinstance(node, ast.Subscript) else node)[1]
        if isinstance(node, ast.Name | ast.Attribute):
            if name in ("int", "float", "bool", "str", "bytes"):
                return T(name)
            if name in self.classes:
                return T("class", n=name)
            if name in _LIST_NAMES or name in ("set", "deque"):
                return T("list" if name in _LIST_NAMES else name, T("var"))
            if name in ("dict", "defaultdict", "Dict"):
                return T("dict", T("var"), T("var"))
            return None
        if not isinstance(node, ast.Subscript):
            return None
        parts = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        if name == "Optional":
            inner = self.annotation(parts[0])
            return T("opt", inner or T("var"))
        if name == "Union":
            return self._union(parts)
        if name in ("Final", "Annotated"):
            return self.annotation(parts[0])
        args = [self.annotation(p) or T("var") for p in parts if not (isinstance(p, ast.Constant) and p.value is Ellipsis)]
        if name in _LIST_NAMES:
            return T("list", args[0])
        if name in ("set", "Set", "frozenset", "FrozenSet"):
            return T("set", args[0])
        if name in ("deque", "Deque"):
            return T("deque", args[0])
        if name in ("dict", "Dict", "defaultdict", "DefaultDict", "OrderedDict"):
            return T("dict", *args)
        if name == "Counter":
            return T("counter", args[0], T("int"))
        if name in ("tuple", "Tuple"):
            return T("vtuple", args[0]) if len(args) != len(parts) else T("tuple", *args)
        return None

    def _union(self, parts: list[ast.expr]) -> T | None:
        plain = [p for p in parts if not (isinstance(p, ast.Constant) and p.value is None)]
        if len(plain) != 1:
            kinds = {t.k for t in map(self.annotation, plain) if t}
            return T("num") if kinds == {"int", "float"} and len(plain) == len(parts) else None
        inner = self.annotation(plain[0]) or T("var")
        return inner if len(plain) == len(parts) or inner.k == "opt" else T("opt", inner)

    # ---- program -------------------------------------------------------------------------------------------------

    def build(self) -> Builder:
        for _ in range(400):
            try:
                self._fixpoint()
                return self
            except _Again:
                self.vars.clear()
                continue
        raise Unsupported(self.tree, "the types of this program could not be worked out")

    def _fixpoint(self) -> None:
        while True:
            self.progress = False
            self.waiting: list = []
            self._pass()
            if self.progress:
                continue
            if not self.waiting:
                return
            for _node, default in self.waiting:
                if default is not None:
                    default()
                    if self.progress:
                        break
            if not self.progress:
                raise Unsupported(self.waiting[0][0], "the type of this expression could not be worked out")

    def _pass(self) -> None:
        self.done: dict[str, Function] = {}
        self.todo: list[Function] = []
        for cls in self.classes.values():
            cls.built = {}
            cls.fields = {}
        self.instantiated: set[str] = set()
        main = Function("<module>", self.tree)
        self.main = main
        self._run(main)
        while self.todo:
            self._run(self.todo.pop(0))
            for cls in list(self.classes.values()):  # overrides of a method that is called
                for name in [m for c in cls.mro[1:] for m in c.built]:
                    if name in cls.methods and name not in cls.built and cls.name in self.instantiated:
                        self.method(cls, name)
        self._check_overrides()

    def _check_overrides(self) -> None:
        for cls in self.classes.values():
            for name, fn in cls.built.items():
                above = next((c.built[name] for c in cls.mro[1:] if name in c.built), None)
                if above is None or name == "__init__" or fn.static:
                    continue
                if len(above.params) != len(fn.params):
                    raise Unsupported(fn.node, f"{cls.name}.{name} does not take the same parameters as the method it overrides")
                for (_, a), (_, b) in list(zip(above.params, fn.params))[1:]:
                    self.unify(a, b, fn.node)
                self.unify(above.ret, fn.ret, fn.node)

    def _run(self, fn: Function) -> None:
        self.fn = fn
        self.scopes: list[dict[str, tuple[str, T]]] = []
        self.facts: set[str] = set()
        self.loops: list[dict] = []
        self.handlers: list[str] = []
        self.assigned: set[str] | None = {n for n, _ in fn.params}
        node = fn.node
        counts: dict[str, int] = {}
        for name in _bound_names(node):
            counts[name] = counts.get(name, 0) + 1
        fn.counts = counts  # type: ignore[attr-defined]
        for child in _own_nodes(node):
            if isinstance(child, (ast.Global, ast.Nonlocal)):
                fn.outer.update(child.names)
        body = node.body if not isinstance(node, ast.Lambda) else [ast.Return(node.body, lineno=node.lineno)]
        if isinstance(node, ast.Module):
            self.global_names = set(counts) - set(self.functions) - set(self.classes)
        fn.body = self.block(body)
        falls = self.assigned is not None
        if isinstance(node, ast.FunctionDef) and falls and not fn.generator:
            returned = any(isinstance(n, ast.Return) and n.value is not None for n in _own_nodes(node))
            if returned:
                self.flow(T("none"), fn.ret, node)
                fn.body.append(S("return", [self.to(E("const", T("none")), fn.ret, node)]))
            elif res(fn.ret).k == "var":
                self.bind(res(fn.ret), T("none"), node)
        elif res(fn.ret).k == "var" and not isinstance(node, (ast.Module, ast.Lambda)) and not any(isinstance(n, (ast.Return, ast.Yield, ast.YieldFrom)) and getattr(n, "value", None) for n in _own_nodes(node)):
            self.bind(res(fn.ret), T("none"), node)
        if fn.cls and node.name == "__init__" and fn.cls.node is not None and falls:
            fn.sets = {n[5:] for n in self.assigned if n.startswith("self.")}  # type: ignore[attr-defined]

    def function(self, name: str, node: ast.FunctionDef, call: ast.AST) -> Function:
        """The version of a top-level function that this call uses."""
        tag = ""
        if name in self.poly or name in self.prelude:
            here = self.fn
            while here.parent:
                here = here.parent
            if here.node is node:
                return here
            tag = f"@{here.name}/{self.order.get(id(call), 'x')}"
            if tag.count("@") > 8:
                raise Unsupported(call, f"{name} calls itself with ever new types")
        return self._function(name + tag, name, node, None)

    def _function(self, key: str, name: str, node, cls: Class | None, parent: Function | None = None) -> Function:
        if key in self.done:
            return self.done[key]
        fn = Function(key, node, cls, parent)
        self.done[key] = fn
        args = node.args
        if args.kwarg or args.posonlyargs and False:
            raise Unsupported(node, "**kwargs is not supported")
        every = [*args.posonlyargs, *args.args, *args.kwonlyargs]
        defaults = dict(zip([a.arg for a in [*args.posonlyargs, *args.args]][len(args.posonlyargs) + len(args.args) - len(args.defaults):], args.defaults))
        defaults.update({a.arg: d for a, d in zip(args.kwonlyargs, args.kw_defaults) if d is not None})
        fn.defaults = defaults
        kind = cls.kinds.get(node.name, "") if cls is not None and hasattr(node, "name") else ""
        fn.static = kind in ("staticmethod", "classmethod")
        for number, a in enumerate(every):
            slot = f"{key}|{a.arg}"
            if cls is not None and number == 0 and kind != "staticmethod":
                t = T("cls", n=cls.name) if kind == "classmethod" else T("class", n=cls.name)
            else:
                if "@" not in key and cls is None and parent is None:
                    self.owner[slot] = name
                t = self.slot(slot, self.annotation(a.annotation))
                if cls is not None and number == 1 and node.name in ("__eq__", "__lt__", "__le__", "__gt__", "__ge__") and res(t).k == "var":
                    top = [c for c in cls.mro if c.node is not None and node.name in c.methods][-1]
                    self.bind(res(t), T("class", n=top.name), node)
            fn.params.append((a.arg, t))
            fn.slots[a.arg] = t
        if args.vararg:
            fn.star = args.vararg.arg
            t = T("vtuple", self.slot(f"{key}|{fn.star}"))
            fn.params.append((fn.star, t))
            fn.slots[fn.star] = t
        declared = self.annotation(getattr(node, "returns", None))
        fn.generator = not isinstance(node, ast.Lambda) and any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in _own_nodes(node))
        if fn.generator:
            fn.ret = T("iter", self.slot(f"{key}|yield"))
        else:
            fn.ret = T("none") if declared is not None and declared.k == "none" else self.slot(f"{key}|return", declared)
        if parent is None:
            self.todo.append(fn)
        return fn

    def method(self, cls: Class, name: str) -> Function:
        owner = cls.find(name)
        if name not in owner.built:
            owner.built[name] = self._function(f"{owner.name}.{name}", name, owner.methods[name], owner)
        for other in self.classes.values():
            if owner in other.mro and name in other.methods and other.name in self.instantiated and name not in other.built:
                other.built[name] = self._function(f"{other.name}.{name}", name, other.methods[name], other)
        return owner.built[name]

    def field_type(self, cls: Class, name: str) -> T | None:
        owner = None
        for c in cls.mro:
            if c.node is not None and name in self._assigned_fields(c):
                owner = c
        if owner is None:
            return None
        if name not in owner.fields:
            note = owner.statics.get(name + ":")
            for m in owner.methods.values():
                for n in ast.walk(m):
                    if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Attribute) and n.target.attr == name:
                        note = note or n.annotation
            owner.fields[name] = self.slot(f"{owner.name}.{name}", self.annotation(note))
        return owner.fields[name]

    def _assigned_fields(self, cls: Class) -> list[str]:
        if not hasattr(cls, "stored"):
            out: list[str] = []
            for m in cls.methods.values():
                first = m.args.args[0].arg if m.args.args and cls.kinds.get(m.name) not in ("staticmethod", "classmethod") else ""
                for n in ast.walk(m):
                    if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store) and isinstance(n.value, ast.Name) and n.value.id == first and n.attr not in out:
                        out.append(n.attr)
            cls.stored = out  # type: ignore[attr-defined]
        return cls.stored  # type: ignore[attr-defined]
