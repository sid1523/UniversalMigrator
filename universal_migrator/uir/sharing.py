"""Lists, maps and objects that two names share, for the targets that copy them.

Java, Python, C# and JavaScript hand on a reference; C, C++ and Rust hand on the value. The program does the same there as
long as every value has one owner. So a function that changes what it is given takes it by reference, a value may move to a new
owner when nothing uses the old name again, and a copy is fine where nobody can change either of the two. Anything else is refused.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field, fields, is_dataclass
from typing import Any, NoReturn

from universal_migrator.uir import nodes as N
from universal_migrator.uir.closed import _rewrite, walk
from universal_migrator.uir.contracts import _MUTATIONS

SHARED = frozenset({"list", "dict", "struct", "bytes"})
SOURCES = frozenset({"python", "java", "csharp", "javascript", "typescript"})
TARGETS = frozenset({"c", "cpp", "rust"})
_CHANGES = (_MUTATIONS | {"list_insert", "list_remove", "dict_clear", "dict_pop"}) - {"bytes_copy"}
_PARTS = frozenset({"list_get", "dict_get", "dict_get_or"})   # these give out what the container holds
_COPIES = frozenset({"list_copy", "list_slice", "list_concat", "list_fill", "dict_copy", "dict_values", "dict_items", "sorted"})
_STORES = frozenset({"list_push", "list_set", "dict_set", "list_insert", "list_extend"})


@dataclass
class _Use:
    order: int
    loops: tuple[int, ...]
    rest: tuple[list, int]   # the statements it stands in, and which of them


@dataclass
class _Function:
    func: N.UIRFunc
    owner: str = ""
    changed: set[str] = field(default_factory=set)   # what the caller sees change, "this" among them
    kept: set[str] = field(default_factory=set)      # what gets a new owner
    types: set[str] = field(default_factory=set)     # what is changed in here or below
    shown: set[str] = field(default_factory=set)     # the same without the values that are made in there, which no caller knows
    names: set[str] = field(default_factory=set)     # what it uses that is not its own
    gives: bool = False   # returns something that has an owner already
    uses: dict[int, _Use] = field(default_factory=dict)
    seen: dict[str, list[N.Var]] = field(default_factory=dict)
    set_by: dict[str, list[tuple[Any, _Use]]] = field(default_factory=dict)
    loops_of: dict[str, tuple[int, ...]] = field(default_factory=dict)

    @property
    def params(self) -> list[N.UIRParam]:
        return [p for p in self.func.params if p.name not in ("self", "this")]


def _me(name: str) -> str:
    return "this" if name == "self" else name


class _Sharing:
    def __init__(self, mod: N.UIRModule, target: str) -> None:
        self.mod, self.target = mod, target
        self.structs = {s.name: s for s in mod.structs}
        self.values = {s.name for s in mod.structs if s.is_value}
        self.functions = {f.name: _Function(f) for f in mod.functions}
        self.methods: dict[str, list[_Function]] = {}
        self.makers: dict[str, _Function] = {}
        for s in mod.structs:
            for m in [*s.methods, *s.static_methods]:
                made = _Function(m, s.name)
                if m.is_ctor or m.name == "__init__":
                    self.makers[s.name] = made
                else:
                    self.methods.setdefault(m.name, []).append(made)
        self.main = _Function(N.UIRFunc("", [], N.T_VOID, mod.main_body))
        self.all = [*self.functions.values(), *(m for ms in self.methods.values() for m in ms), *self.makers.values(), self.main]
        self._reach: dict[Any, frozenset[str]] = {}
        for fn in self.all:
            self._place(fn)

    # -- types ---------------------------------------------------------------------------------------------------------------

    def shared(self, ty: N.UIRType) -> bool:
        return (ty.kind in SHARED and ty.name not in self.values) or (ty.kind == "tuple" and any(self.shared(p) for p in ty.params))

    def _family(self, name: str) -> str:
        while (s := self.structs.get(name)) is not None and s.base in self.structs and s.base is not None:
            name = s.base
        return name

    def key(self, ty: N.UIRType) -> str:
        return f"struct:{self._family(ty.name)}" if ty.kind == "struct" else str(ty)

    def reach(self, ty: N.UIRType) -> frozenset[str]:
        """The types of everything that can be got at from a value of this one."""
        if ty in self._reach:
            return self._reach[ty]
        found: set[str] = set()
        todo, done = [ty], set()
        while todo:
            t = todo.pop()
            if t in done:
                continue
            done.add(t)
            if t.kind in SHARED:
                found.add(self.key(t))
            todo.extend(t.params)
            if t.kind == "struct":
                family = self._family(t.name)
                todo.extend(f.ty for s in self.mod.structs if self._family(s.name) == family for f in s.fields)
        self._reach[ty] = frozenset(found)
        return self._reach[ty]

    @staticmethod
    def _meet(some, others) -> bool:
        return any(a == b or (a.split("[")[0] == b.split("[")[0] and ("any" in a or "any" in b)) for a in some for b in others)

    def frozen(self, ty: N.UIRType) -> bool:
        return not self._meet(self.reach(ty), {t for f in self.all for t in f.types})

    # -- where each name stands ----------------------------------------------------------------------------------------------

    def _place(self, fn: _Function) -> None:
        count = 0
        declared = {_me(p.name) for p in fn.func.params} | {"this"}

        def expr(e: Any, loops, rest) -> None:
            nonlocal count
            for node in walk(e):
                if isinstance(node, N.Var):
                    count += 1
                    fn.uses[id(node)] = _Use(count, loops, rest)
                    fn.seen.setdefault(_me(node.name), []).append(node)

        def body(stmts: list, loops) -> None:
            nonlocal count
            for i, st in enumerate(stmts):
                rest = (stmts, i)
                if isinstance(st, N.Decl):
                    expr(st.init, loops, rest)
                    count += 1
                    declared.add(st.name)
                    fn.loops_of[st.name] = loops
                    if st.init is not None:
                        fn.set_by.setdefault(st.name, []).append((st.init, _Use(count, loops, rest)))
                    continue
                if isinstance(st, N.Assign):
                    expr(st.value, loops, rest)
                    expr(st.target, loops, rest)
                    if isinstance(st.target, N.Var):
                        fn.set_by.setdefault(_me(st.target.name), []).append((st.value, _Use(count, loops, rest)))
                    continue
                inner = (*loops, id(st)) if isinstance(st, (N.While, N.DoWhile, N.ForRange, N.ForEach)) else loops
                if isinstance(st, (N.ForRange, N.ForEach)):
                    declared.add(st.var)
                    fn.loops_of[st.var] = inner
                    if isinstance(st, N.ForEach) and st.index_var:
                        declared.add(st.index_var)
                    if isinstance(st, N.ForEach):
                        fn.set_by.setdefault(st.var, []).append((N.Index(st.iterable, N.Var("um_each", N.T_I64), st.var_ty), _Use(count, inner, rest)))
                for f in fields(st):
                    value = getattr(st, f.name)
                    self._parts(value, lambda b, inner=inner: body(b, inner), lambda e, inner=inner, st=st, rest=rest: expr(e, loops if isinstance(st, (N.ForEach, N.ForRange)) else inner, rest))

        body(fn.func.body, ())
        fn.names = set(fn.seen) - declared

    @staticmethod
    def _parts(value: Any, body, expr) -> None:
        if isinstance(value, list) and value and all(isinstance(v, N.UIRStmt) for v in value):
            body(value)
        elif isinstance(value, N.UIRExpr):
            expr(value)
        elif isinstance(value, (list, tuple)):
            for v in value:
                _Sharing._parts(v, body, expr)
        elif is_dataclass(value) and not isinstance(value, N.UIRType):   # a case of a switch
            for f in fields(value):
                _Sharing._parts(getattr(value, f.name), body, expr)

    # -- values --------------------------------------------------------------------------------------------------------------

    def called(self, e: Any) -> list[_Function]:
        if isinstance(e, N.Call):
            made = self.functions.get(e.callee) or self.makers.get(e.callee)
            return [made] if made else []
        if isinstance(e, N.NewStruct):
            return [self.makers[e.struct_name]] if e.struct_name in self.makers else []
        if isinstance(e, (N.MethodCall, N.StaticCall)):
            return self.methods.get(e.method, [])
        return []

    def held(self, e: Any) -> list[Any]:
        """The parts of an expression whose value has an owner already. None are left of a new value."""
        if e is None or not self.shared(e.ty):
            return []
        if isinstance(e, (N.Var, N.FieldAccess, N.Index)) or (isinstance(e, N.Intrinsic) and e.name in _PARTS):
            return [e]
        if isinstance(e, N.Ternary):
            return [*self.held(e.then_expr), *self.held(e.else_expr)]
        if isinstance(e, N.Cast):
            return self.held(e.expr)
        if isinstance(e, (N.Call, N.MethodCall, N.StaticCall)) and any(f.gives for f in self.called(e)):
            return [e]
        return []

    def path(self, e: Any) -> tuple[N.Var | None, list[N.UIRType], bool]:
        """The variable something hangs from, the types on the way, and whether an element of a container is one of them."""
        types, element = [], False
        while True:
            types.append(e.ty)
            if isinstance(e, (N.FieldAccess, N.Index, N.MethodCall)):
                element = element or isinstance(e, N.Index)
                e = e.receiver
            elif isinstance(e, N.Intrinsic) and e.name in _PARTS:
                element, e = True, e.args[0]
            elif isinstance(e, N.Cast):
                e = e.expr
            else:
                return e if isinstance(e, N.Var) else None, types, element

    def moves(self, fn: _Function, e: Any, seen: frozenset = frozenset()) -> bool:
        """Whether this is the last use of a name that is the only one for its value."""
        if isinstance(e, N.Index) and isinstance(e.receiver, N.Var) and e.receiver.ty.kind == "tuple" and isinstance(e.index, N.Lit):
            parts = [n for n in walk(fn.func.body) if isinstance(n, N.Index) and isinstance(n.receiver, N.Var) and n.receiver.name == e.receiver.name]
            return len(parts) == len(fn.seen.get(e.receiver.name, ())) == len({n.index.value for n in parts if isinstance(n.index, N.Lit)}) and self.owned(fn, e.receiver.name, seen)
        if not isinstance(e, N.Var):
            return False
        name = _me(e.name)
        if name == "this" or (name in fn.names and fn is not self.main) or (fn is self.main and any(name in f.names for f in self.all if f is not fn)):
            return False
        here = fn.uses.get(id(e))
        if here is None or not self.owned(fn, name, seen):
            return False
        stmts, at = here.rest
        for later in stmts[at + 1:]:   # it gets a new value before anything reads it
            if any(isinstance(n, N.Var) and n.name == e.name for n in walk(later)):
                if isinstance(later, N.Assign) and isinstance(later.target, N.Var) and later.target.name == e.name and not any(isinstance(n, N.Var) and n.name == e.name for n in walk(later.value)):
                    return sum(isinstance(n, N.Var) and n.name == e.name for n in walk(stmts[at])) == 1
                break
        return here.loops == fn.loops_of.get(name, ()) and all(fn.uses[id(n)].order <= here.order for n in fn.seen.get(name, ()))

    def owned(self, fn: _Function, name: str, seen: frozenset = frozenset()) -> bool:
        if name in seen:
            return True
        seen |= {name}
        return all(self.frozen(h.ty) or self.moves(fn, h, seen) for value, _ in fn.set_by.get(name, ()) for h in self.held(value))

    # -- what each function does ---------------------------------------------------------------------------------------------

    def changes(self, fn: _Function) -> list[tuple[Any, Any]]:
        """Every value that is changed in a function, with the node that does it."""
        found: list[tuple[Any, Any]] = []
        for node in walk(fn.func.body):
            if isinstance(node, (N.Assign, N.AugAssign)):
                if isinstance(node.target, (N.Index, N.FieldAccess)):
                    found.append((node.target.receiver, node))
                elif isinstance(node, N.AugAssign) and self.shared(node.target.ty):
                    found.append((node.target, node))
            elif isinstance(node, N.Intrinsic) and node.name in _CHANGES and node.args:
                found.append((node.args[0], node))
            elif isinstance(node, N.MethodCall) and node.receiver.ty.kind in ("list", "dict", "bytes", "any"):
                found.append((node.receiver, node))
            if isinstance(node, (N.Call, N.NewStruct, N.MethodCall, N.StaticCall)):
                for f in self.called(node):
                    if isinstance(node, N.MethodCall) and "this" in f.changed:
                        found.append((node.receiver, node))
                    found += [(arg, node) for arg, p in zip(node.args, f.params) if p.name in f.changed and self.shared(arg.ty)]
        return found

    def stores(self, fn: _Function) -> list[Any]:
        """Every value that gets another owner in a function."""
        found: list[Any] = []
        for node in walk(fn.func.body):
            if isinstance(node, N.Assign) and not isinstance(node.target, N.Var):
                found += self.held(node.value)
            elif isinstance(node, N.Intrinsic) and node.name in _STORES:
                found += [h for a in node.args[1:] for h in self.held(a)]
            elif isinstance(node, (N.ListLit, N.TupleLit)):
                found += [h for a in node.items for h in self.held(a)]
            elif isinstance(node, N.DictLit):
                found += [h for pair in node.pairs for a in pair for h in self.held(a)]
            elif isinstance(node, (N.Call, N.NewStruct, N.MethodCall, N.StaticCall)):
                known = self.called(node)
                if (isinstance(node, N.NewStruct) and not known) or (isinstance(node, N.Call) and node.callee in self.structs and not known):
                    found += [h for a in [*node.args, *getattr(node, "named_args", {}).values()] for h in self.held(a)]
                for f in known:
                    found += [h for arg, p in zip(node.args, f.params) if p.name in f.kept for h in self.held(arg)]
        return found

    def _made_here(self, fn: _Function, value: Any, mine: set[str]) -> bool:
        """Whether this is a name of the function's own for a value that it made."""
        if isinstance(value, N.Index) and isinstance(value.receiver, N.Var):   # a row of what new int[2][3] made
            name = value.receiver.name
            made = fn.set_by.get(name, ())
            kept = any((isinstance(n, N.Assign) and isinstance(n.target, N.Index) and isinstance(n.target.receiver, N.Var) and n.target.receiver.name == name)
                       or (isinstance(n, N.MethodCall) and isinstance(n.receiver, N.Var) and n.receiver.name == name)
                       or (isinstance(n, N.Intrinsic) and n.name.startswith("list_") and n.name not in ("list_len", "list_get") and any(isinstance(a, N.Var) and a.name == name for a in n.args))
                       for n in walk(fn.func.body))
            return bool(made) and fn is not self.main and not kept and all(isinstance(v, N.Call) and v.callee.startswith("_um_grid_") for v, _ in made)
        if not isinstance(value, N.Var) or _me(value.name) in mine or _me(value.name) in fn.names or fn is self.main:
            return False
        given = fn.set_by.get(value.name, ())
        return bool(given) and not any(self.held(v) for v, _ in given)

    def settle(self) -> None:
        moving = True
        while moving:
            moving = False
            for fn in self.all:
                before = (len(fn.changed), len(fn.kept), len(fn.types), len(fn.shown), len(fn.names), fn.gives)
                mine = {_me(p.name) for p in fn.func.params} | ({"this"} if fn.owner else set())
                for value, node in self.changes(fn):
                    root, types, _ = self.path(value)
                    if root is not None and _me(root.name) in mine:
                        fn.changed.add(_me(root.name))
                    making = (fn.func.is_ctor or fn.func.making) and root is not None and _me(root.name) == "this" and value is root and isinstance(node, N.Assign)
                    making = making or (isinstance(node, N.MethodCall) and value is node.receiver and value is root and bool(known := self.called(node)) and all(f.func.making for f in known))
                    if not making:
                        fn.types |= {self.key(t) for t in types if t.kind in SHARED}
                        if not self._made_here(fn, value, mine):
                            fn.shown |= {self.key(t) for t in types if t.kind in SHARED}
                for node in walk(fn.func.body):
                    if isinstance(node, (N.Call, N.NewStruct, N.MethodCall, N.StaticCall)):
                        for f in self.called(node):
                            fn.types |= f.shown
                            fn.shown |= f.shown
                            fn.names |= f.names
                    elif isinstance(node, N.Return) and any(not (isinstance(h, N.Var) and _me(h.name) not in mine and self.moves(fn, h)) and not self.frozen(h.ty) for h in self.held(node.value)):
                        fn.gives = True
                fn.kept |= {_me(e.name) for e in self.stores(fn) if isinstance(e, N.Var) and _me(e.name) in mine}
                moving = moving or before != (len(fn.changed), len(fn.kept), len(fn.types), len(fn.shown), len(fn.names), fn.gives)

    # -- what is refused -----------------------------------------------------------------------------------------------------

    def refuse(self, fn: _Function, what: str) -> NoReturn:
        name = f"{fn.owner}.{fn.func.name}" if fn.owner else fn.func.name or "main"
        raise ValueError(f"source uses constructs this engine does not model: {name}: {what}, which {self.target} would copy")

    @staticmethod
    def spell(e: Any) -> str:
        if isinstance(e, N.Var):
            return e.name
        if isinstance(e, N.FieldAccess):
            return f"{_Sharing.spell(e.receiver)}.{e.field_name}"
        return "an element" if isinstance(e, (N.Index, N.Intrinsic)) else "a result"

    def check(self) -> None:
        for fn in self.all:
            mine = {_me(p.name) for p in fn.func.params}
            for e in self.stores(fn):
                if not self.frozen(e.ty) and not self.moves(fn, e):
                    self.refuse(fn, f"{self.spell(e)} is kept in a second place")
            for name, values in fn.set_by.items():
                for value, use in values:
                    if name in mine and name in fn.changed:
                        self.refuse(fn, f"the parameter {name} is changed and also set to something else")
                    for e in self.held(value):
                        if not (self.frozen(e.ty) or self.moves(fn, e) or not self._meet(self.reach(e.ty), fn.types) or self._only_looks(fn, name, e, use)):
                            self.refuse(fn, f"{name} is another name for {self.spell(e)}")
            for value, node in self.changes(fn):
                root, _, element = self.path(value)
                if (root is None and self.held(value)) or (isinstance(value, (N.MethodCall, N.Call)) and self.held(value)):
                    self.refuse(fn, "the result of a call is changed")
                direct = isinstance(node, (N.Assign, N.AugAssign)) and not any(isinstance(n, N.Intrinsic) and n.name in _PARTS for n in walk(value))
                if self.target == "rust" and element and not direct:
                    self.refuse(fn, "an element of a list or map is changed in place")
            for node in walk(fn.func.body):
                self._check_call(fn, node)
                self._check_copy(fn, node)

    def _only_looks(self, fn: _Function, name: str, e: Any, use: _Use) -> bool:
        """Whether nothing like it is changed as long as a name for an element is in use, so that a copy is as good."""
        stmts, at = use.rest
        st = stmts[at]
        if len(fn.set_by[name]) != 1 or name in fn.names or (fn is self.main and any(name in f.names for f in self.all if f is not fn)):
            return False
        if isinstance(st, N.ForEach) and st.var == name:
            region = list(walk(st.body))
        elif isinstance(st, N.Decl) and st.name == name:
            region = list(walk(stmts[at + 1:]))
        else:
            return False
        inside = {id(n) for n in region}
        if any(id(n) not in inside for n in fn.seen.get(name, ())):
            return False
        types = self.reach(e.ty)
        return not any(id(node) in inside and self._meet(self.reach(value.ty), types) for value, node in self.changes(fn)) and not any(
            self._meet(f.types, types) for n in region for f in self.called(n))

    def _check_call(self, fn: _Function, node: Any) -> None:
        for f in self.called(node):
            given = [(arg, _me(p.name) in f.changed) for arg, p in zip(node.args, f.params) if self.shared(arg.ty)]
            if isinstance(node, N.MethodCall):
                given.append((node.receiver, "this" in f.changed))
            roots = [(root.name, changed) for arg, changed in given if (root := self.path(arg)[0]) is not None and self.held(arg)]
            for i, (name, changed) in enumerate(roots):
                if any(name == other and (changed or also) for other, also in roots[i + 1:]):
                    self.refuse(fn, f"{name} is given to {f.func.name} twice and changed there")
            for arg, p in zip(node.args, f.params):
                if not self.shared(arg.ty):
                    continue
                if p.name in f.changed and not self.held(arg):
                    self.refuse(fn, f"{f.func.name} changes a value that has no name")
                root = self.path(arg)[0]
                if root is not None and root.name in f.names and self._meet(self.reach(arg.ty), f.types):
                    self.refuse(fn, f"{root.name} is given to {f.func.name}, which also uses it by name")

    def _check_copy(self, fn: _Function, node: Any) -> None:
        whole = node if isinstance(node, N.Slice) or (isinstance(node, N.Binary) and node.op in ("+", "*")) or (isinstance(node, N.Intrinsic) and node.name in _COPIES) else None
        if whole is None or whole.ty.kind not in ("list", "dict"):
            return
        for inner in whole.ty.params:
            if self.shared(inner) and not self.frozen(inner):
                self.refuse(fn, "a copy of a list shares what the list holds")


def _by_place(sharing: _Sharing, fn: _Function, body: list, count: list[int]) -> bool:
    """``for p in points: p.move()`` changes ``points[i]``, which a target that copies can only reach by its place."""
    for at, st in enumerate(body):
        if isinstance(st, N.ForEach) and not st.index_var and st.iterable.ty.kind == "list" and sharing.shared(st.var_ty):
            of, name, region = st.iterable, st.var, list(walk(st.body))
        elif (isinstance(st, N.Decl) and isinstance(st.init, N.Index) and st.init.receiver.ty.kind == "list" and sharing.shared(st.ty)
              and (isinstance(st.init.index, N.Lit) or (isinstance(st.init.index, N.Var) and not any(
                  isinstance(n, (N.Assign, N.AugAssign)) and isinstance(n.target, N.Var) and n.target.name == st.init.index.name for n in walk(body[at + 1:]))))):
            of, name, region = st.init.receiver, st.name, list(walk(body[at + 1:]))
        else:
            continue
        inside = {id(n) for n in region}
        path = of
        while isinstance(path, N.FieldAccess):
            path = path.receiver
        if (not isinstance(path, N.Var) or path.ty.kind == "any" or name in fn.names or len(fn.set_by.get(name, ())) != 1 or any(id(n) not in inside for n in fn.seen.get(name, ()))
                or (fn is sharing.main and any(name in f.names for f in sharing.all if f is not fn))):
            continue
        # neither the list nor anything on the way to it may become another one
        way, step = {sharing.key(of.ty)}, of
        while isinstance(step, N.FieldAccess):
            step = step.receiver
            way.add(sharing.key(step.ty))
        if any(id(node) in inside and sharing.key(value.ty) in way for value, node in sharing.changes(fn)) or any(
                sharing._meet(f.types, way) for n in region for f in sharing.called(n)) or any(
                isinstance(n, (N.Assign, N.Decl)) and (n.target.name if isinstance(n, N.Assign) and isinstance(n.target, N.Var) else getattr(n, "name", None)) == path.name for n in region):
            continue
        if not any(id(node) in inside and isinstance(root := sharing.path(value)[0], N.Var) and root.name == name for value, node in sharing.changes(fn)):
            continue
        if isinstance(st, N.ForEach):
            count[0] += 1
            index = N.Var(f"um_place{count[0]}", N.T_I64)
            loop = N.ForRange(index.name, N.T_I64, N.Lit(N.T_I64, 0), N.Intrinsic("list_len", [deepcopy(of)], N.T_I64), None, st.body)
            body[at], inner, ty = loop, st.body, st.var_ty
        else:
            index, inner, ty = st.init.index, body[at + 1:], st.ty
            del body[at]
        for part in inner:
            _rewrite(part, lambda e, of=of, name=name, index=index, ty=ty: N.Index(deepcopy(of), deepcopy(index), ty) if isinstance(e, N.Var) and e.name == name else e)
        return True
    return any(_by_place(sharing, fn, v, count) for st in body for v in vars(st).values() if isinstance(v, list) and v and isinstance(v[0], N.UIRStmt))


def settle_sharing(mod: N.UIRModule, target: str) -> None:
    """Pass what a function changes by reference, and refuse what would need two names for one value."""
    if mod.source_lang not in SOURCES or target not in TARGETS:
        return
    count = [0]
    for _ in range(200):
        sharing = _Sharing(mod, target)
        sharing.settle()
        if target == "rust" or not any(_by_place(sharing, fn, fn.func.body, count) for fn in sharing.all):
            break
    sharing = _Sharing(mod, target)
    sharing.settle()
    sharing.check()
    for fn in sharing.all:
        for p in fn.params:
            if p.name in fn.changed and sharing.shared(p.ty):
                p.is_ref = True


__all__ = ["settle_sharing"]
