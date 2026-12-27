"""Give every ``void *`` the type of what it points to.

Safe Rust has no untyped pointer. A ``void *`` is only ever used by turning it into another pointer, so the casts,
assignments, calls and returns it takes part in say what it points to. All ``void *`` that flow into each other form one
group; a group with one type becomes a pointer to that type, a group with two is refused.
"""
import copy

from pycparser import c_ast as c

from .program import replace_nodes, unwrap, walk
from .types import _TYPE, reject

_BYTES = {"i8", "u8"}
_SAME_AS_FIRST = {"memcpy", "memmove", "memset", "memchr", "strcpy", "strncpy", "strcat", "strncat", "strchr", "strrchr", "strstr", "strpbrk", "realloc"}


def _char_pointer():
    return c.PtrDecl([], c.TypeDecl(None, [], None, c.IdentifierType(["char"])))


class _Types:
    def __init__(self, units):
        self.units = units
        self.typedefs, self.fields, self.functions, self.globals = {}, {}, {}, {}
        self.parent, self.slots, self.found, self.pairs, self.deep = {}, {}, {}, [], set()
        self.changed = False

    # -- groups ----------------------------------------------------------------------------------------------------

    def root(self, key):
        while self.parent[key] != key:
            key = self.parent[key]
        return key

    def slot(self, node):
        if id(node) not in self.parent:
            self.parent[id(node)] = id(node)
            self.slots[id(node)] = node
        return id(node)

    def union(self, a, b):
        a, b = self.root(a), self.root(b)
        if a != b:
            self.parent[b] = a
            self.found.setdefault(a, []).extend(self.found.pop(b, []))

    @staticmethod
    def void(node):
        return isinstance(node, c.TypeDecl) and isinstance(node.type, c.IdentifierType) and node.type.names == ["void"]

    def resolve(self, node):
        seen = 0
        while isinstance(node, c.TypeDecl) and isinstance(node.type, c.IdentifierType) and len(node.type.names) == 1:
            other = self.typedefs.get(node.type.names[0])
            if other is None or other is node or seen > 32:
                break
            node, seen = other, seen + 1
        return node

    def pointee(self, node):
        node = self.resolve(node)
        return node.type if isinstance(node, (c.PtrDecl, c.ArrayDecl)) else None

    def key(self, node):
        """A name for a type that is the same for equal types."""
        node = self.resolve(node)
        if isinstance(node, (c.PtrDecl, c.ArrayDecl)):
            return self.key(node.type) + "*"
        if isinstance(node, c.FuncDecl):
            return "function"
        inner = node.type
        if isinstance(inner, c.IdentifierType):
            name = " ".join(inner.names)
            return _TYPE.get(name, name)
        if isinstance(inner, c.Enum):
            return "i32"
        name = inner.name or next((n for n, t in self.typedefs.items() if getattr(t, "type", None) is inner), f"at {inner.coord}")
        return f"{type(inner).__name__.lower()} {name}"

    def relate(self, a, b, where):
        """Values of the types ``a`` and ``b`` meet: pointers to the same thing."""
        if a is None or b is None:
            return
        a, b = self.resolve(a), self.resolve(b)
        if isinstance(a, c.FuncDecl) or isinstance(b, c.FuncDecl):
            a, b = (x if isinstance(x, c.FuncDecl) else self.pointee(x) for x in (a, b))
            a, b = (self.resolve(x) if x is not None else None for x in (a, b))
            if isinstance(a, c.FuncDecl) and isinstance(b, c.FuncDecl) and a is not b:
                self.relate(a.type, b.type, where)
                for p, q in zip(self.params(a), self.params(b)):
                    self.relate(p.type, q.type, where)
            return
        p, q = self.pointee(a), self.pointee(b)
        if p is None or q is None or p is q:
            return
        whole_p, whole_q = self.resolve(p), self.resolve(q)
        if self.void(whole_p) and self.void(whole_q):
            self.union(self.slot(whole_p), self.slot(whole_q))
        elif self.void(whole_p):
            self.found.setdefault(self.root(self.slot(whole_p)), []).append((q, where))
        elif self.void(whole_q):
            self.found.setdefault(self.root(self.slot(whole_q)), []).append((p, where))
        else:
            self.relate(p, q, where)

    @staticmethod
    def params(func):
        return [p for p in (func.args.params if func.args else []) if isinstance(p, (c.Decl, c.Typename))]

    # -- declarations ----------------------------------------------------------------------------------------------

    def collect(self):
        def structs(node):
            if isinstance(node, (c.Struct, c.Union)) and node.decls:
                fields = {d.name: d.type for d in node.decls if isinstance(d, c.Decl) and d.name}
                if node.name in self.fields:   # the same header in two files
                    for name, ty in fields.items():
                        self.relate(self.fields[node.name].get(name), ty, node)
                elif node.name:
                    self.fields[node.name] = fields
                self.fields[id(node)] = fields
            for child in node:
                structs(child)

        for unit in self.units:
            for entry in unit.ext:
                if isinstance(entry, c.Typedef):
                    if entry.name in self.typedefs:
                        self.relate(self.typedefs[entry.name], entry.type, entry)
                    elif not (self.void(entry.type)):
                        self.typedefs[entry.name] = entry.type
        for unit in self.units:
            structs(unit)
            for entry in unit.ext:
                decl = entry.decl if isinstance(entry, c.FuncDef) else entry
                if isinstance(decl, c.Decl) and decl.name:
                    table = self.functions if isinstance(decl.type, c.FuncDecl) else self.globals
                    if decl.name in table:
                        self.relate(table[decl.name], decl.type, decl)
                    if decl.name not in table or isinstance(entry, c.FuncDef):
                        table[decl.name] = decl.type

    # -- uses ------------------------------------------------------------------------------------------------------

    def of(self, node, scope):
        """The C type of an expression, or None where it does not matter here."""
        if isinstance(node, c.ID):
            for level in reversed(scope):
                if node.name in level:
                    return level[node.name]
            return self.globals.get(node.name) or self.functions.get(node.name)
        if isinstance(node, c.Constant):
            return _char_pointer() if node.type == "string" else None
        if isinstance(node, (c.Cast, c.CompoundLiteral)):
            return node.to_type.type if isinstance(node, c.Cast) else node.type.type
        if isinstance(node, c.UnaryOp):
            inner = self.of(node.expr, scope) if node.op != "sizeof" else None
            if inner is None:
                return None
            if node.op == "&":
                return inner if isinstance(self.resolve(inner), c.FuncDecl) else c.PtrDecl([], inner)
            if node.op == "*":
                return inner if isinstance(self.resolve(inner), c.FuncDecl) else self.pointee(inner)
            return inner if node.op in ("++", "--", "p++", "p--") else None
        if isinstance(node, c.ArrayRef):
            ty = self.of(node.name, scope)
            return self.pointee(ty) if ty is not None else None
        if isinstance(node, c.StructRef):
            ty = self.of(node.name, scope)
            if ty is not None and node.type == "->":
                ty = self.pointee(ty)
            ty = self.resolve(ty) if ty is not None else None
            inner = getattr(ty, "type", None)
            if not isinstance(inner, (c.Struct, c.Union)):
                return None
            return (self.fields.get(inner.name) or self.fields.get(id(inner)) or {}).get(node.field.name)
        if isinstance(node, c.FuncCall):
            args = node.args.exprs if node.args else []
            if isinstance(node.name, c.ID) and node.name.name in _SAME_AS_FIRST and args and node.name.name not in self.functions:
                return self.of(args[0], scope)
            if isinstance(node.name, c.ID) and node.name.name == "strdup":
                return _char_pointer()
            if isinstance(node.name, c.ID) and node.name.name == "bsearch" and len(args) == 5:
                return self.of(args[1], scope)
            func = self.function(node.name, scope)
            return func.type if func is not None else None
        if isinstance(node, c.BinaryOp):
            if node.op not in ("+", "-"):
                return None
            for side in (node.left, node.right):
                ty = self.of(side, scope)
                if ty is not None and self.pointee(ty) is not None:
                    return ty
            return None
        if isinstance(node, c.Assignment):
            return self.of(node.lvalue, scope)
        if isinstance(node, c.TernaryOp):
            return self.of(node.iftrue, scope) or self.of(node.iffalse, scope)
        if isinstance(node, c.ExprList) and node.exprs:
            return self.of(node.exprs[-1], scope)
        return None

    def function(self, node, scope):
        ty = self.of(node, scope)
        ty = self.resolve(ty) if ty is not None else None
        if isinstance(ty, c.PtrDecl):
            ty = self.resolve(ty.type)
        return ty if isinstance(ty, c.FuncDecl) else None

    def initial(self, ty, init, scope):
        """``ty x = init;`` with braces taken apart."""
        ty = self.resolve(ty)
        if not isinstance(init, c.InitList):
            self.relate(ty, self.of(init, scope), init)
            return
        inner = getattr(ty, "type", None)
        fields = (self.fields.get(inner.name) or self.fields.get(id(inner)) or {}) if isinstance(inner, c.Struct) else None
        order, at = list(fields) if fields is not None else [], 0
        for item in init.exprs:
            if isinstance(item, c.NamedInitializer):
                if fields is not None and isinstance(item.name[0], c.ID) and item.name[0].name in order:
                    at = order.index(item.name[0].name)
                item = item.expr
            if fields is None:
                target = self.pointee(ty)
            else:
                target = fields[order[at]] if at < len(order) else None
            if target is not None:
                self.initial(target, item, scope)
            at += 1

    def visit(self, node, scope, ret):
        if isinstance(node, (c.Typedef, c.Struct, c.Union, c.Enum, c.FuncDecl)):
            return
        if isinstance(node, c.Decl):
            if node.name:
                scope[-1][node.name] = node.type
            if node.init is not None:
                self.visit(node.init, scope, ret)
                self.initial(node.type, node.init, scope)
            return
        if isinstance(node, (c.Compound, c.For)):
            scope = [*scope, {}]
        for child in node:
            self.visit(child, scope, ret)
        if isinstance(node, c.Assignment) and node.op == "=":
            self.relate(self.of(node.lvalue, scope), self.of(node.rvalue, scope), node)
        elif isinstance(node, c.Cast):
            self.relate(node.to_type.type, self.of(node.expr, scope), node)
        elif isinstance(node, c.Return) and node.expr is not None:
            self.relate(ret, self.of(node.expr, scope), node)
        elif isinstance(node, c.TernaryOp):
            self.relate(self.of(node.iftrue, scope), self.of(node.iffalse, scope), node)
        elif isinstance(node, c.BinaryOp) and node.op in ("==", "!=", "<", ">", "<=", ">=", "-"):
            self.relate(self.of(node.left, scope), self.of(node.right, scope), node)
        elif isinstance(node, c.FuncCall):
            args = node.args.exprs if node.args else []
            name = node.name.name if isinstance(node.name, c.ID) else None
            func = self.function(node.name, scope)
            if func is not None:
                for param, arg in zip(self.params(func), args):
                    self.relate(param.type, self.of(arg, scope), arg)
            elif name in ("memcpy", "memmove", "memcmp") and len(args) == 3:
                self.pairs.append((self.of(args[0], scope), self.of(args[1], scope), node))
            elif (name == "qsort" and len(args) == 4) or (name == "bsearch" and len(args) == 5):
                compare, base = self.function(args[-1], scope), self.of(args[-4], scope)
                if compare is not None:
                    params = self.params(compare)
                    for param in params:
                        self.relate(param.type, base, node)
                    if name == "bsearch" and params:
                        self.relate(params[0].type, self.of(args[0], scope), node)

    # -- result ----------------------------------------------------------------------------------------------------

    def settle(self):
        self.collect()
        every = []

        def voids(node):
            if isinstance(node, (c.PtrDecl, c.ArrayDecl)) and self.void(node.type):
                every.append((node, node.type))
                self.slot(node.type)
            for child in node:
                voids(child)

        for unit in self.units:
            for entry in unit.ext:
                voids(entry)
        if not every:
            return []
        for unit in self.units:
            for entry in unit.ext:
                if isinstance(entry, c.FuncDef):
                    func = entry.decl.type
                    self.visit(entry.body, [{p.name: p.type for p in self.params(func) if getattr(p, "name", None)}], func.type)
                elif isinstance(entry, c.Decl) and entry.init is not None:
                    self.visit(entry.init, [{}], None)
                    self.initial(entry.type, entry.init, [{}])
        for _ in range(4):   # copying bytes says that both sides hold the same, unless something else says more
            for a, b, where in self.pairs:
                p, q = (self.resolve(self.pointee(x)) if x is not None and self.pointee(x) is not None else None for x in (a, b))
                known = [x is not None and (not self.void(x) or bool(self.found.get(self.root(self.slot(x))))) for x in (p, q)]
                if p is not None and q is not None and not all(known):
                    self.relate(a, b, where)
        self.changed = True
        opaque = []
        for parent, node in every:
            uses = self.found.get(self.root(id(node)), [])
            kinds = {}
            for target, where in uses:
                key = self.key(target)
                kinds.setdefault("bytes" if key in _BYTES else key, (target, where))
            if len(kinds) > 1:
                names = " and as ".join(sorted(("char" if k == "bytes" else k) + " *" for k in kinds))
                where = [w for _, w in kinds.values() if getattr(w, "coord", None)]
                reject(where[-1] if where else node, f"a void pointer is used as {names}; it needs one type")
            if kinds:
                target = next(iter(kinds.values()))[0]
                if isinstance(target, c.FuncDecl) or self.key(target) == "function":
                    reject(node, "a void pointer to a function is not supported")
                self.replace(parent, node, target)
            else:
                node.type = c.IdentifierType(["unsigned", "char"], node.coord)
                opaque.append(str(node.coord))
        for unit in self.units:
            for entry in unit.ext:
                if isinstance(entry, c.FuncDef) and self.deep:
                    names = {n.name for n in walk(entry) if isinstance(n, c.Decl) and id(n.type) in self.deep}

                    def element(n, names=names):   # *(const char **)a, where a points to a table of strings
                        if isinstance(n, c.UnaryOp) and n.op == "*" and isinstance(unwrap(n.expr), c.ID) and unwrap(n.expr).name in names:
                            return c.ArrayRef(unwrap(n.expr), c.Constant("int", "0", n.coord), n.coord)
                        return n

                    if names:
                        entry.body = replace_nodes(entry.body, element)
        return opaque

    def replace(self, parent, node, target):
        if any(self.void(n) for n in walk(target)):
            reject(node, "a void pointer to a void pointer is not supported")
        if isinstance(target, c.TypeDecl):
            inner = target.type
            node.type = c.Struct(inner.name, None, inner.coord) if isinstance(inner, c.Struct) and inner.name else copy.deepcopy(inner)
        else:
            parent.type = copy.deepcopy(target)
            next(n for n in walk(parent.type) if isinstance(n, c.TypeDecl)).declname = node.declname
            self.deep.add(id(parent))


def _in_order(unit):
    """Put a type before what now names it: a callback may be declared above the struct its ``void *`` stands for."""
    defines = {}
    for entry in unit.ext:
        if isinstance(entry, c.FuncDef) or isinstance(getattr(entry, "type", None), c.FuncDecl):
            continue
        if isinstance(entry, c.Typedef):
            defines.setdefault(entry.name, entry)
        for n in walk(entry):
            if isinstance(n, c.Struct) and n.decls and n.name:
                defines.setdefault("struct " + n.name, entry)
            elif isinstance(n, c.Enumerator):
                defines.setdefault(n.name, entry)
            elif isinstance(n, c.Decl) and "const" in n.quals and n is entry and n.name:
                defines.setdefault(n.name, entry)
    out, seen = [], set()

    def visit(entry):
        if id(entry) in seen:
            return
        seen.add(id(entry))
        for n in walk(entry.decl if isinstance(entry, c.FuncDef) else entry):
            names = n.names if isinstance(n, c.IdentifierType) else [n.name] if isinstance(n, c.ID) else [
                "struct " + n.name] if isinstance(n, c.Struct) and n.name else []
            for name in names:
                if name in defines:
                    visit(defines[name])
        out.append(entry)

    for entry in unit.ext:
        visit(entry)
    unit.ext = out


def settle_void_pointers(units):
    """Rewrite the types in place. Returns where a ``void *`` is only passed around, and so became bytes."""
    types = _Types(units)
    opaque = types.settle()
    if types.changed:
        for unit in units:
            _in_order(unit)
    return opaque
