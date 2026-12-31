"""Typed lowering of C++17 to C#: names, classes, templates, functions and statements.

Scalars and strings are C# values. Containers and classes are C# objects that are cloned where C++ copies
and assigned in place where C++ assigns, so a C# reference to one means what a C++ reference or pointer means.
"""
from __future__ import annotations

from collections import namedtuple
import re
from typing import NoReturn

from .expressions import Expressions, X
from .library import Library
from .parser import N, Ty, Unsupported, reject
from .types import (
    ALIASES, BOOL, CSTR, ERRORS, FLOATS, INT, INTS, NULL, OBJECTS, POINTERS, SEQUENCES, STREAMS, STRING, TREES, VOID,
    by_reference, int_info, is_int, is_object, long_bits, plain, same,
)

KEYWORDS = set("""abstract as base bool break byte case catch char checked class const continue decimal default delegate do double else enum event
explicit extern false finally fixed float for foreach goto if implicit in int interface internal is lock long namespace new null object operator out
override params private protected public readonly ref return sbyte sealed short sizeof stackalloc static string struct switch this throw true try
typeof uint ulong unchecked unsafe ushort using virtual void volatile while var""".split())
RUNTIME = {"Less", "RefAction", "Trap", "Thrown", "IValue", "Vec", "It", "Pair", "Opt", "Node", "Tree", "TreeIt", "Map", "Set", "Heap", "Str", "Decimal",
           "Stream", "Cpp", "Std", "Program", "Main", "Tup3", "Tup4", "Literal", "Func", "Action", "Math", "Array", "Exception", "Console", "List",
           "Environment", "Convert", "Object", "String", "StringBuilder", "Type", "Delegate", "System", "Enumerable", "Random", "Buffer", "Lazy", "Tuple",
           "Queue", "Stack", "Version", "Char", "Double", "Int32", "Int64", "Boolean", "Byte", "Attribute", "Enum", "Nullable", "Index", "Range", *ERRORS}
MEMBERS = {"Clone", "Assign", "Take", "Shallow", "Destroy", "Equals", "ToString", "GetType", "GetHashCode", "MemberwiseClone", "Finalize"}
OPERATORS = {"()": "Call", "[]": "At", "==": "Eq", "!=": "NotEq", "<": "LessThan", ">": "MoreThan", "<=": "AtMost", ">=": "AtLeast", "+": "Plus", "-": "Minus",
             "*": "Times", "/": "Over", "%": "Mod", "+=": "AddAssign", "-=": "SubAssign", "*=": "MulAssign", "/=": "DivAssign", "%=": "ModAssign",
             "<<": "ShiftLeft", ">>": "ShiftRight", "=": "CopyFrom", "++": "Increment", "--": "Decrement", "!": "Not", "~": "Invert", "&": "And", "|": "Or",
             "^": "Xor", "->": "Arrow", "&&": "Both", "||": "Either", "<<=": "ShlAssign", ">>=": "ShrAssign", "|=": "OrAssign", "&=": "AndAssign", "^=": "XorAssign"}

Param = namedtuple("Param", "name ty how const node")
Need = type("Need", (Exception,), {})   # a variable needs another form: start again


class Var:
    def __init__(self, code, ty, *, const=False, node=None, byref=None, owned=False, make=None, value=None):
        self.code, self.ty, self.const, self.node = code, ty, const, node
        self.byref = byref      # a C# ref or in: a lambda cannot hold it
        self.owned = owned      # a local that can be handed over when it is returned
        self.make = make        # builds the expression, for names that are not C# variables
        self.value = value


class Scope:
    def __init__(self, parent=None, lam=None):
        self.vars, self.parent, self.lam, self.closed = {}, parent, lam, set()


class Enum:
    def __init__(self, name, cs, base, scoped):
        self.name, self.cs, self.base, self.scoped, self.members = name, cs, base, scoped, {}


class Entry:
    def __init__(self, kind, node, ns, **more):
        self.kind, self.node, self.ns = kind, node, ns
        self.__dict__.update(more)


class Class:
    """A class, or one instance of a class template."""

    def __init__(self, entry, tmap, cs):
        self.node, self.ns, self.outer, self.tmap, self.cs = entry.node, entry.ns, entry.outer, tmap, cs
        self.name = entry.node.name
        self.base, self.error = None, None
        self.fields, self.methods, self.ctors, self.nested, self.statics = [], {}, [], {}, {}
        self.dtor, self.wants, self.lines, self.done = None, set(), [], False

    def chain(self):
        return [*(self.base.chain() if self.base else []), self]

    def all_fields(self):
        return [f for c in self.chain() for f in c.fields]

    def derives(self, other):
        return other in self.chain()


Field = namedtuple("Field", "name cs ty node ref const")


class Fn:
    def __init__(self, node, cls, tmap, ns, cs, static, virtual):
        self.node, self.cls, self.tmap, self.ns, self.cs, self.static, self.virtual = node, cls, tmap, ns, cs, static, virtual
        self.params, self.ret, self.how, self.text, self.busy = [], None, "", None, False


class Translator(Expressions, Library):
    Var = Var

    def __init__(self, items, library=False):
        self.items, self.library = items, library
        self.boxed, self.looking = set(), []
        self.owner = False   # whether the object being built next has something that will destroy it

    def translate(self):
        while True:
            try:
                return self.program()
            except Need:
                continue

    def box(self, node) -> NoReturn:
        self.boxed.add(id(node))
        raise Need

    # -- names -----------------------------------------------------------------------------------------------------

    def program(self):
        self.spaces, self.usings, self.classes, self.functions, self.delegates = {(): {}}, [()], {}, {}, {}
        self.taken = set(KEYWORDS) | RUNTIME
        self.statics, self.enums, self.all_enums, self.order = [], [], [], []
        self.fn = self.cls = None
        self.ns, self.tmap, self.scope, self.lines, self.depth, self.hidden = (), {}, Scope(), [], 0, 0
        self.mutable = _any_mutable(self.items)
        self.register(self.items, (), None)
        self.link_members()
        for name in self.spaces[()]:
            if any(e.kind == "class" for e in self.spaces[()][name]):
                self.taken.add(name)
        for entry in self.entries("class"):
            if entry.node.template is None:
                self.class_of(entry, ())
        for entry in self.entries("var"):
            self.global_var(entry)
        for entry in self.entries("func"):
            if entry.node.template is None and entry.node.body is not None:
                self.function(entry, None, {})
        for cls in self.order:
            for entry in cls.statics.values():
                self.global_var(entry)
        self.drain()
        return self.assemble()

    def drain(self):
        """Emit every function that is waiting; one body can ask for more. A member of a template waits until it is called."""
        while True:
            waiting = [f for f in self.functions.values() if f.text is None and not f.busy and f.node.body is not None
                       and (f.cls is None or not f.cls.tmap or f.virtual or f.node.name == "~" or getattr(f, "needed", False))]
            if not waiting:
                break
            for fn in waiting:
                self.emit_function(fn)

    def entries(self, kind):
        return [e for space in list(self.spaces.values()) for group in list(space.values()) for e in group if e.kind == kind]

    def register(self, items, ns, outer):
        space = self.spaces.setdefault(ns, {}) if outer is None else outer
        for node in items:
            kind = node.kind
            if kind == "namespace":
                inner = ns + tuple(node.path)
                if not node.path:
                    self.register(node.items, ns, outer)
                    continue
                self.register(node.items, inner, None)
            elif kind == "using":
                self.usings += [k for k in {(node.name,), ns + (node.name,)} if k != ("std",)]
            elif kind == "usename":
                if node.path[0] != "std":
                    space.setdefault(node.path[-1], []).append(Entry("usename", node, ns, outer=outer))
            elif kind == "enum":
                self.add_enum(node, space, ns, outer)
            elif kind == "var":
                space.setdefault(node.name, []).append(Entry("var", node, ns, outer=None, var=None))
            elif kind in ("class", "alias", "func"):
                if kind == "func" and node.scope:
                    self.outside = getattr(self, "outside", [])
                    self.outside.append((node, ns))
                    continue
                space.setdefault(node.name, []).append(Entry(kind, node, ns, outer=outer))

    def link_members(self):
        """Give functions defined outside their class back to it, and join prototypes with their definitions."""
        for node, ns in getattr(self, "outside", []):
            names = [part[0] for part in node.scope]
            entry = None
            for start in (ns, *self.usings):
                space = self.spaces.get(tuple(start) + tuple(names[:-1]), {}) if entry is None else {}
                entry = next((e for e in space.get(names[-1], []) if e.kind == "class"), entry)
            if entry is None:
                entry = next((e for e in self.spaces.get(ns, {}).get(names[0], []) if e.kind == "class"), None)
                for name in names[1:] if entry else []:
                    entry = next((Entry("class", m, entry.ns, outer=None) for m in entry.node.members if m.kind == "class" and m.name == name), None)
            if entry is None:
                reject(node, f"definition of a member of unknown class {'::'.join(names)}")
            found = [m for m in entry.node.members if m.kind == "func" and m.name == node.name and m.const == node.const
                     and len(m.params) == len(node.params) and m.body in (None, node.body)]
            if len(found) > 1:
                found = [m for m in found if [_shape(p.type) for p in m.params] == [_shape(p.type) for p in node.params]]
            if len(found) != 1:
                reject(node, f"cannot match the definition of {node.name} with one declaration")
            target = found[0]
            target.body, target.inits, target.at = node.body, node.inits, node.at
            for mine, theirs in zip(target.params, node.params):
                mine.name = theirs.name
            if node.template and entry.node.template:
                target.renamed = [(a.name, b.name) for a, b in zip(node.template, entry.node.template)]
        self.outside = []
        for space in self.spaces.values():
            for name, group in space.items():
                for kind in ("var", "class"):
                    twice = [e for e in group if e.kind == kind and not ("extern" in getattr(e.node, "flags", ()) and e.node.init is None) and not getattr(e.node, "scope", None)]
                    if len(twice) > 1:
                        reject(twice[1].node, f"two files each have their own {name}; that is not supported")
                funcs = [e for e in group if e.kind == "func"]
                for proto in [e for e in funcs if e.node.body is None]:
                    match = [e for e in funcs if e.node.body is not None and [_shape(p.type) for p in e.node.params] == [_shape(p.type) for p in proto.node.params]]
                    if match:
                        for mine, theirs in zip(match[0].node.params, proto.node.params):
                            mine.default = mine.default or theirs.default
                        group.remove(proto)

    def add_enum(self, node, space, ns, outer):
        cs = self.unique(node.name) if node.name else None
        enum = Enum(node.name, cs, self.resolve(node.base) if node.base else INT, node.scoped)
        if node.name:
            space.setdefault(node.name, []).append(Entry("enum", node, ns, outer=outer, enum=enum))
            self.all_enums.append(enum)
        value = -1
        for member in node.members:
            value = value + 1 if member.value is None else self.constant(member.value, enum)
            enum.members[member.name] = value
            if not node.scoped:
                space.setdefault(member.name, []).append(Entry("enumerator", member, ns, outer=outer, enum=enum, value=value))

    def constant(self, node, enum=None):
        saved = self.scope
        if enum:
            self.scope = Scope(saved)
            for name, value in enum.members.items():
                self.scope.vars[name] = Var(str(value), INT, value=value)
        value = self.lower(node).value
        self.scope = saved
        if value is None:
            reject(node, "a constant is needed here")
        return value

    def unique(self, name):
        base, n = name, 2
        while name in self.taken:
            name, n = f"{base}_{n}", n + 1
        self.taken.add(name)
        return name

    def look(self, name):
        """Entries for a name that no local variable has, nearest first."""
        cls = self.cls
        while cls is not None:
            for c in reversed(cls.chain()):
                if name in c.nested:
                    return c.nested[name]
            if name == cls.name:
                return [Entry("this class", cls.node, cls.ns, cls=cls)]
            cls = cls.outer if isinstance(cls.outer, Class) else None
        for n in range(len(self.ns), -1, -1):
            if found := self.spaces.get(self.ns[:n], {}).get(name):
                return self.follow(found)
        for space in self.usings:
            if found := self.spaces.get(space, {}).get(name):
                return self.follow(found)
        return []

    def follow(self, found):
        if found[0].kind == "usename":
            path = tuple(found[0].node.path)
            return self.spaces.get(path[:-1], {}).get(path[-1], [])
        return found

    # -- types -----------------------------------------------------------------------------------------------------

    def resolve(self, ty):
        name, args = ty.name, ty.args
        if name == "decltype":
            found = self.lower(args[0])
            found = self.lambda_type(found) if found.ty.name == "lambda" else plain(found.ty)
            if found is None or found.name in ("fnset", "method", "void") or args[0].kind != "name":
                reject(args[0], "this use of decltype is not supported")
            return found
        if name == "?":
            out = self.named_type(*args)
            return Ty(out.name, out.args, True) if ty.const else out
        if name in ("ref", "rref"):
            inner = self.resolve(args[0])
            return inner if inner.name in ("ref", "rref") else Ty(name, (inner,))
        if name == "ptr":
            inner = self.resolve(args[0])
            if inner.name == "char" and inner.const:
                return Ty("cstr", (), ty.const)
            if inner.name == "fn":
                return inner
            return Ty("ptr", (inner,), ty.const)
        if name == "carray":
            return Ty("carray", (self.resolve(args[0]), self.constant(args[1]) if isinstance(args[1], N) else args[1]), ty.const)
        if name == "fn":
            return Ty("fn", tuple(self.resolve(a) for a in args))
        return ty

    def named_type(self, path, at):
        name, args = path[-1]
        if len(path) == 1 and name in self.tmap:
            return self.tmap[name]
        if name in ("iterator", "const_iterator", "size_type", "value_type", "difference_type") and len(path) > 1:
            if name.endswith("size_type") or name == "difference_type":
                return Ty(ALIASES[name])
            owner = self.named_type(path[:-1], at)
            if name == "value_type":
                return owner.args[0]
            return self.iterator(owner, at)
        if path[0][0] == "std" and len(path) == 2:
            return self.std_type(name, args, at)
        entries = self.look(path[0][0])
        for part, _ in path[1:]:
            entry = entries[0] if entries else None
            if entry is None:
                entries = self.spaces.get(tuple(p for p, _ in path[:-1]), {}).get(name, [])
                break
            owner = entry.cls if entry.kind == "this class" else self.class_of(entry, ()) if entry.kind == "class" else None
            entries = owner.nested.get(part, []) if owner else []
        if not entries and len(path) > 1:
            spaces = [self.ns[:n] + tuple(p for p, _ in path[:-1]) for n in range(len(self.ns), -1, -1)]
            entries = next((self.spaces[s][name] for s in spaces if name in self.spaces.get(s, {})), [])
        for entry in entries:
            if entry.kind == "this class" and args is None:
                return Ty("class", (entry.cls,))
            if entry.kind in ("class", "this class"):
                if entry.kind == "this class":
                    entry = self.origin[id(entry.node)]
                values = tuple(self.template_arg(a) for a in args or ())
                return Ty("class", (self.class_of(entry, values, at),))
            if entry.kind == "enum":
                return Ty("enum", (entry.enum,))
            if entry.kind == "alias":
                saved = self.ns, self.cls
                self.ns = entry.ns
                if isinstance(entry.outer, Class):
                    self.cls = entry.outer
                out = self.resolve(entry.node.type)
                self.ns, self.cls = saved
                return out
        if len(path) == 1:
            return self.std_type(name, args, at)
        reject(at, f"unknown type {'::'.join(p for p, _ in path)}")

    def template_arg(self, arg):
        return self.resolve(arg) if isinstance(arg, Ty) else self.constant(arg) if isinstance(arg, N) else arg

    def std_type(self, name, args, at):
        if name in ALIASES:
            return Ty(ALIASES[name])
        values = [self.template_arg(a) for a in args or ()]
        if name == "function":
            return values[0]
        if name == "initializer_list":
            return Ty("vector", (values[0],))
        if name in ("greater", "less", "equal_to", "plus", "multiplies"):
            return Ty("functor", (name,))
        if name == "string" or name in STREAMS:
            return Ty(name)
        if name in ERRORS:
            return Ty("error", (name,))
        if name in ("vector", "deque", "stack", "queue", "optional"):
            return Ty(name, (plain(values[0]),))
        if name == "array":
            return Ty(name, (values[0], values[1]))
        if name in ("map", "unordered_map", "multimap"):
            if name == "unordered_map" and len(values) > 2:
                reject(at, "unordered_map with its own hash is not supported")
            return Ty(name, (plain(values[0]), values[1], *values[2:3]))
        if name in ("set", "unordered_set", "multiset"):
            if name == "unordered_set" and len(values) > 1:
                reject(at, "unordered_set with its own hash is not supported")
            return Ty(name, (plain(values[0]), *values[1:2]))
        if name in ("pair", "tuple"):
            if name == "tuple" and len(values) not in (2, 3, 4):
                reject(at, "only tuples of 2 to 4 values are supported")
            return Ty("pair" if len(values) == 2 else "tuple", tuple(plain(v) for v in values))
        if name in ("unique_ptr", "shared_ptr"):
            inner = values[0]
            if inner.name == "carray":
                inner = inner.args[0]
                if by_reference(inner):
                    reject(at, "an array of objects behind a pointer is not supported")
            if name == "shared_ptr" and self.effect(inner):
                reject(at, "shared_ptr to a class whose destructor does something is not supported")
            return Ty(name, (inner,))
        if name == "priority_queue":
            return Ty(name, (values[0], *values[2:3]))
        reject(at, f"std::{name} is not supported")

    def iterator(self, owner, at):
        if owner.name in SEQUENCES - {"stack", "queue"}:
            return Ty("iter", (owner.args[0],))
        if owner.name in TREES:
            return Ty("titer", (self.element(owner), owner.args[0], "unordered" in owner.name))
        reject(at, f"iterators of {owner.name} are not supported here")

    @staticmethod
    def element(ty):
        if ty.name in ("map", "unordered_map", "multimap"):
            return Ty("pair", ty.args[:2])
        return Ty("char") if ty.name in ("string", "cstr") else ty.args[0]

    def cs(self, ty):
        """The C# type."""
        name, args = ty.name, ty.args
        if name in INTS:
            return int_info(ty)[0]
        if name in FLOATS or name == "void":
            return name
        if name in ("string", "cstr"):
            return "string"
        if name in SEQUENCES:
            return f"Vec<{self.cs(args[0])}>"
        if name in ("map", "unordered_map", "multimap"):
            return f"Map<{self.cs(args[0])}, {self.cs(args[1])}>"
        if name in ("set", "unordered_set", "multiset"):
            return f"Set<{self.cs(args[0])}>"
        if name == "pair":
            return f"Pair<{self.cs(args[0])}, {self.cs(args[1])}>"
        if name == "tuple":
            return f"Tup{len(args)}<{', '.join(map(self.cs, args))}>"
        if name == "optional":
            return f"Opt<{self.cs(args[0])}>"
        if name == "priority_queue":
            return f"Heap<{self.cs(args[0])}>"
        if name in STREAMS:
            return "Stream"
        if name in POINTERS:
            return self.cs(args[0]) if by_reference(args[0]) else f"It<{self.cs(args[0])}>"
        if name == "iter":
            return f"It<{self.cs(args[0])}>"
        if name == "titer":
            return f"TreeIt<{self.cs(args[0])}, {self.cs(args[1])}>"
        if name == "functor":
            return "object"
        if name in ("class", "enum"):
            return args[0].cs
        if name == "error":
            return args[0]
        if name == "fn":
            return self.delegate(ty)
        if name in ("ref", "rref"):
            return self.cs(args[0])
        raise Unsupported(f"no C# type for {name}")

    def delegate(self, ty):
        ret = self.cs(ty.args[0])
        params = ", ".join(f"{self.fn_word(a)}{self.cs(a)} a{i}" for i, a in enumerate(ty.args[1:]))
        key = f"{ret} ({params})"
        if key not in self.delegates:
            self.delegates[key] = self.unique(f"Fn{len(self.delegates) + 1}")
        return self.delegates[key]

    @staticmethod
    def fn_param(ty):
        return "ref" if ty.name == "ref" and not is_object(ty.args[0]) and not ty.args[0].const else ""

    @staticmethod
    def fn_word(ty):
        """How a function object takes an argument: a const reference still sees changes made elsewhere."""
        return ("in " if ty.args[0].const else "ref ") if ty.name == "ref" and not is_object(ty.args[0]) else ""

    def effect(self, ty):
        """Whether the end of a value's life does something visible."""
        if ty.name == "unique_ptr":
            return self.effect(ty.args[0])
        if ty.name != "class":
            return ty.name in SEQUENCES | {"optional", "pair", "map", "unordered_map"} and any(self.effect(a) for a in ty.args if isinstance(a, Ty))
        cls = ty.args[0]
        if cls in self.looking:   # a class that holds pointers to its own kind
            return False
        self.looking.append(cls)
        try:
            return self.class_effect(cls)
        finally:
            self.looking.pop()

    def class_effect(self, cls):
        return any(c.dtor is not None and c.dtor.node.body is not None and c.dtor.node.body.items or any(self.effect(f.ty) for f in c.fields if not f.ref)
                   for c in cls.chain()) or any(c.base is cls and self.effect(Ty("class", (c,))) for c in self.classes.values())

    # -- classes ---------------------------------------------------------------------------------------------------

    def class_of(self, entry, args, at=None):
        node = entry.node
        params = node.template or []
        self.origin = getattr(self, "origin", {})
        self.origin[id(node)] = entry
        if len(args) < len(params):
            args = (*args, *(self.template_arg(p.default) if p.default is not None else reject(at or node, f"missing template argument for {node.name}")
                             for p in params[len(args):]))
        args = tuple(plain(a) if isinstance(a, Ty) else a for a in args)
        key = id(node), id(entry.outer) if isinstance(entry.outer, Class) else 0, args
        if key in self.classes:
            return self.classes[key]
        base = f"{entry.outer.cs}_{node.name}" if isinstance(entry.outer, Class) else node.name
        text = "_".join([base, *(re.sub(r"\W+", "_", self.cs(a) if isinstance(a, Ty) else str(a)).strip("_") for a in args)])
        if text == node.name and node.name not in RUNTIME | KEYWORDS:
            self.taken.add(text)
        else:
            text = self.unique(text)
        tmap = {**(entry.outer.tmap if isinstance(entry.outer, Class) else {}), **{p.name: a for p, a in zip(params, args)}}
        cls = self.classes[key] = Class(entry, tmap, text)
        cls.targs = args
        self.order.append(cls)
        saved = self.save(cls=cls, tmap=tmap, ns=entry.ns, scope=Scope(), fn=None)
        for i, b in enumerate(node.bases):
            ty = self.resolve(b)
            if i:
                reject(node, "multiple inheritance is not supported")
            if ty.name == "error":
                cls.error = ty.args[0]
            elif ty.name == "class":
                cls.base, cls.error = ty.args[0], ty.args[0].error
            else:
                reject(node, "unsupported base class")
        names = {}
        self.register_members(cls)
        for m in node.members:
            if m.kind == "var" and not m.static:
                ty = self.resolve(m.type)
                ref = ty.name in ("ref", "rref")
                inner = ty.args[0] if ref else ty
                if inner.name in STREAMS and not ref:
                    reject(m, "a stream as a member is not supported")
                if self.effect(inner) and inner.name not in ("class", "unique_ptr"):
                    reject(m, "a container of objects whose destructor does something is not supported")
                cls.fields.append(Field(m.name, self.member_name(cls, m.name, names), inner, m, ref, inner.const))
        for m in node.members:
            if m.kind == "func" and m.gone != "delete" and m.template is None:
                self.add_method(cls, m, names)
        self.restore(saved)
        return cls

    def register_members(self, cls):
        for m in cls.node.members:
            if m.kind in ("class", "alias"):
                cls.nested.setdefault(m.name, []).append(Entry(m.kind, m, cls.ns, outer=cls))
            elif m.kind == "enum":
                self.add_enum(m, cls.nested, cls.ns, cls)
            elif m.kind == "var" and m.static:
                cls.statics[m.name] = Entry("var", m, cls.ns, outer=cls, var=None)
            elif m.kind == "func" and "friend" in m.flags:
                if id(m) not in {id(e.node) for e in self.spaces[cls.ns].get(m.name, [])}:
                    if cls.tmap:
                        reject(m, "a friend function of a class template is not supported")
                    if m.body is not None:
                        self.spaces[cls.ns].setdefault(m.name, []).append(Entry("func", m, cls.ns, outer=None, friend=cls))

    def member_name(self, cls, name, names):
        cs = name
        while cs in MEMBERS or cs == cls.cs or cs in names or any(cs in getattr(c, "used_names", ()) for c in cls.chain()[:-1]):
            cs += "_"
        names[cs] = True
        cls.used_names = names
        return "@" + cs if cs in KEYWORDS else cs

    def add_method(self, cls, m, names):
        if "friend" in m.flags:
            return
        static = "static" in m.flags
        if m.name in ("()", "~"):
            fn = Fn(m, cls, cls.tmap, cls.ns, cls.cs if m.name == "()" else "Destroy", False, "virtual" in m.flags or "override" in m.flags)
            if m.name == "~":
                cls.dtor = fn
                fn.ret = VOID
                if m.body is not None:
                    self.functions[id(m), id(cls), ()] = fn
                return
            if m.gone == "default":
                others = any(o.kind == "func" and o.name == "()" and o.gone is None for o in cls.node.members)
                if m.params or not others:
                    return
                m.gone, m.body, m.inits = None, N("block", m.at, items=[]), []
            self.signature(fn)
            first = fn.params[0].ty if fn.params else None
            if first is not None and first.name == "class" and first.args[0] is cls and len(fn.params) == 1:
                if m.params[0].type.name == "rref":
                    reject(m, "a hand-written move constructor is not supported")
                cls.wants.add("copy constructor")
            cls.ctors.append(fn)
            self.functions[id(m), id(cls), ()] = fn
            return
        if m.gone == "default":
            return
        above = next((f for c in reversed(cls.chain()[:-1]) for f in c.methods.get(m.name, []) if f.virtual and f.node.const == m.const
                      and len(f.node.params) == len(m.params)), None)
        virtual = "virtual" in m.flags or above is not None
        fn = Fn(m, cls, cls.tmap, cls.ns, "", static, virtual)
        self.signature(fn)
        if above is not None and [p.ty for p in above.params] == [p.ty for p in fn.params]:
            fn.cs, fn.over = above.cs, above
            names[above.cs] = True
        elif cls.error and m.name == "what":
            fn.cs, fn.virtual, fn.over = "what", True, True
        else:
            fn.virtual = "virtual" in m.flags
            word = m.name[8:] if m.name.startswith("operator") and m.name[8:] in OPERATORS else None
            fn.cs, fn.over = self.member_name(cls, OPERATORS[word] if word else m.name, names), None
        if m.name == "operator=" and m.params[0].type.name == "rref":
            reject(m, "a hand-written move assignment is not supported")
        cls.methods.setdefault(m.name, []).append(fn)
        self.functions[id(m), id(cls), ()] = fn
        if m.body is None and not m.pure:
            reject(m, f"{cls.name}::{m.name} has no definition here")

    # -- functions -------------------------------------------------------------------------------------------------

    def function(self, entry, cls, tmap):
        """The C# function for a declaration, or for an instance of a template."""
        node = entry.node
        key = id(node), id(cls), tuple(sorted((k, v) for k, v in tmap.items())) if tmap else ()
        if key in self.functions:
            return self.functions[key]
        if node.body is None:
            reject(node, f"{node.name} has no definition here")
        friend = getattr(entry, "friend", None)
        word = node.name[8:] if node.name.startswith("operator") else None
        base = OPERATORS[word] if word in OPERATORS else node.name
        fn = Fn(node, None, tmap, entry.ns, self.unique("main_" if base == "main" else base), True, False)
        fn.friend = friend
        self.functions[key] = fn
        self.signature(fn)
        return fn

    def signature(self, fn):
        saved = self.save(cls=fn.cls or getattr(fn, "friend", None), tmap=self.names_of(fn), ns=fn.ns, scope=Scope(), fn=None)
        for p in fn.node.params:
            ty = self.resolve(p.type)
            how, const = "value", ty.const
            if ty.name in ("ref", "rref"):
                inner = ty.args[0]
                const = inner.const
                if is_object(inner):
                    how = "object"
                elif ty.name == "rref":
                    how = "value"
                else:
                    how = "box" if id(p) in self.boxed else "in" if const else "ref"
                    if how == "box" and fn.virtual:
                        reject(p, "a virtual function that keeps a reference to a number or string is not supported")
                ty = inner
            elif self.effect(ty) and ty.name != "unique_ptr":
                reject(p, "passing an object whose destructor does something by value is not supported")
            fn.params.append(Param(p.name, plain(ty), how, const, p))
        if fn.node.ret is not None:
            ret = self.resolve(fn.node.ret)
            if ret.name in ("ref", "rref"):
                inner = ret.args[0]
                if not is_object(inner):
                    fn.how = "ref readonly" if inner.const else "ref"
                fn.ret, fn.ret_const = ret, inner.const
            else:
                if self.effect(ret) and ret.name != "unique_ptr":
                    reject(fn.node, "returning an object whose destructor does something is not supported")
                fn.ret, fn.ret_const = plain(ret), False
        else:
            fn.ret, fn.ret_const = VOID, False
        if _has_auto(fn.ret):
            fn.auto, fn.ret = fn.ret, None
        self.restore(saved)

    @staticmethod
    def names_of(fn):
        tmap = dict(fn.tmap)
        for mine, theirs in getattr(fn.node, "renamed", ()):
            tmap[mine] = tmap[theirs]
        return tmap

    def returns(self, fn, at):
        if fn.ret is None:
            if fn.busy:
                reject(at, f"the return type of {fn.node.name} depends on itself")
            self.emit_function(fn)
        return fn.ret

    def save(self, **new):
        saved = {k: getattr(self, k) for k in ("cls", "tmap", "ns", "scope", "fn", "lines", "depth", "names")if hasattr(self, k)}
        for k, v in new.items():
            setattr(self, k, v)
        return saved

    def restore(self, saved):
        for k, v in saved.items():
            setattr(self, k, v)

    def emit_function(self, fn):
        node = fn.node
        fn.busy = True
        saved = self.save(cls=fn.cls or getattr(fn, "friend", None), tmap=self.names_of(fn), ns=fn.ns, scope=Scope(), fn=fn, lines=[],
                          depth=2, names=set())
        self.instance = fn.cls is not None and not fn.static
        params, start = [], []
        for p in fn.params:
            if p.name is None:
                params.append(f"{ {'ref': 'ref ', 'in': 'in '}.get(p.how, '') }{self.param_type(p)} unused{len(params)}")
                continue
            boxed = p.how == "value" and id(p.node) in self.boxed
            cs = self.name(p.name)
            outside = cs
            if boxed:
                outside = self.name(p.name + "_in")
                start.append(f"It<{self.cs(p.ty)}> {cs} = It<{self.cs(p.ty)}>.Box({outside});")
            params.append(f"{ {'ref': 'ref ', 'in': 'in '}.get(p.how, '') }{self.param_type(p)} {outside}")
            code = f"{cs}.V" if boxed or p.how == "box" else cs
            self.scope.vars[p.name] = Var(code, p.ty, const=p.const, node=p.node, byref=p.how if p.how in ("ref", "in") else None,
                                          owned=p.how == "value")
        for line in start:
            self.line(line)
        if node.name == "()":
            head = self.constructor(fn, params)
        else:
            head = None
        self.block(node.body)
        if node.name == "~":
            self.destroy_members(fn)
        if fn.ret is None:
            fn.ret = VOID
        if fn.ret != VOID and not _leaves(node.body):
            self.line("return 0;" if node.name == "main" else 'throw new Trap("function ended without returning a value");')
        if head is None:
            self.check_hidden(fn)
            word = "static" if fn.static else "override" if getattr(fn, "over", None) else "virtual" if fn.virtual else ""
            if node.name == "~":
                word = self.destroy_word(fn.cls)
            ret = f"{fn.how} {self.cs(fn.ret)}".strip()
            head = f"public {word} {ret} {fn.cs}({', '.join(params)})".replace("  ", " ")
        fn.text = self.wrap(head, self.lines)
        fn.busy = False
        self.restore(saved)

    def check_hidden(self, fn):
        if fn.cls and fn.virtual and not getattr(fn, "over", None):
            return

    def param_type(self, p):
        return f"It<{self.cs(p.ty)}>" if p.how == "box" else self.cs(p.ty)

    def wrap(self, head, lines, depth=1):
        pad = "    " * depth
        return "\n".join([pad + head, pad + "{", *lines, pad + "}"])

    # -- constructors, copies and destructors ----------------------------------------------------------------------

    def constructor(self, fn, params):
        cls, node = fn.cls, fn.node
        inits = {}
        base = ""
        for init in node.inits:
            args = init.args.items if init.brace else init.args
            if init.name == cls.name:
                self_args = self.pick(cls.ctors, args, node)
                fn.head = f"public {cls.cs}({', '.join(params)}) : this({', '.join(self.bind_all(self_args, args))})"
                return fn.head
            if cls.base and init.name == cls.base.name:
                base = f" : base({', '.join(self.construct_args(cls.base, init.args, init.brace, init))})"
            elif cls.error and init.name in ERRORS:
                base = f" : base({', '.join(self.init(self.lower(a), STRING, a) for a in args)})"
            else:
                inits[init.name] = init
        if cls.base and not base:
            args = self.construct_args(cls.base, [], False, node)
            base = f" : base({', '.join(args)})" if args else ""
        for field in cls.fields:
            self.init_field(field, inits.pop(field.name, None))
        if inits:
            reject(node, f"unknown member {next(iter(inits))} in the initializer list")
        return f"public {cls.cs}({', '.join(params)}){base}"

    def init_field(self, field, init, target=None):
        target = target or self.field_code(field)
        node = field.node
        self.owner = True
        if field.ref:
            given = (init.args.items if init.brace else init.args)[0] if init else node.init
            x = self.lower(given)
            self.line(f"{target} = {x.code if is_object(field.ty) else self.address(x, node)};")
            return
        if init is not None:
            args = init.args.items if init.brace else init.args
            if init.brace and (len(args) != 1 or args[0].kind == "list" or field.ty.name in SEQUENCES):
                code = self.init(X("", VOID, node=init.args), field.ty, init)
            elif len(args) == 1 and field.ty.name not in SEQUENCES:
                code = self.init(self.lower(args[0]), field.ty, init, explicit=True)
            else:
                code = self.construct(field.ty, args, init).code
        elif node.init is not None:
            code = self.initial(field.ty, node)
        elif is_object(field.ty) or field.ty.name == "string":
            code = self.default(field.ty, node)
        elif id(node) in self.boxed:
            code = self.default(field.ty, node)
        else:
            return
        self.line(f"{target} = {self.boxing(field, code)};")

    def boxing(self, field, code):
        return f"It<{self.cs(field.ty)}>.Box({code})" if id(field.node) in self.boxed and not field.ref else code

    def field_code(self, field):
        if self.fn is None and not getattr(self, "names", None):
            return field.cs
        return f"this.{field.cs}" if self.shadowed(field.cs) else field.cs

    def shadowed(self, cs):
        return cs in self.names or cs in self.hidden_names()

    def field_type(self, field):
        wrapped = (field.ref and not is_object(field.ty)) or id(field.node) in self.boxed
        return f"It<{self.cs(field.ty)}>" if wrapped else self.cs(field.ty)

    def destroy_word(self, cls):
        if cls.base and self.effect(Ty("class", (cls.base,))):
            return "override"
        return "virtual"

    def destroy_members(self, fn):
        cls = fn.cls
        for field in reversed(cls.fields):
            if not field.ref and self.effect(field.ty):
                self.line(f"{field.cs}{'?' if field.ty.name == 'unique_ptr' else ''}.Destroy();")
        if cls.base and self.effect(Ty("class", (cls.base,))):
            self.line("base.Destroy();")

    def class_text(self, cls):
        self.cls, self.tmap, self.ns, self.scope, self.names = cls, cls.tmap, cls.ns, Scope(), set()
        me = Ty("class", (cls,))
        parts = []
        for f in cls.fields:
            parts.append(f"    public {self.field_type(f)} {f.cs};")
        for entry in cls.statics.values():
            parts.append("    public " + self.static_text(entry))
        body = ["\n".join(parts)] if parts else []
        made = [f.text for f in cls.ctors]
        if not cls.ctors and cls.fields and not cls.error:
            fn = Fn(N("func", cls.node.at, name="()", params=[], inits=[], body=N("block", cls.node.at, items=[])), cls, cls.tmap, cls.ns, cls.cs, False, False)
            self.lines, self.depth, self.fn = [], 2, fn
            head = self.constructor(fn, [])
            made.append(self.wrap(head, self.lines))
            if "aggregate" in cls.wants:
                self.names = {f.cs for f in cls.fields}
                params = ", ".join(f"{self.cs(f.ty)} {f.cs}" for f in cls.fields)
                self.lines = []
                for f in cls.fields:
                    self.line(f"this.{f.cs} = {self.boxing(f, f.cs)};")
                made.append(self.wrap(f"public {cls.cs}({params})", self.lines))
        body += made
        fields = [f for f in cls.all_fields() if not f.ref]
        pad = "        "
        hide = lambda what: "new " if any(what in c.wants for c in cls.chain()[:-1]) or (what == "Clone" and cls.error) else ""  # noqa: E731
        if "Clone" in cls.wants:
            lines = [f"{pad}var copy = ({cls.cs})Cpp.Same(this, typeof({cls.cs})).MemberwiseClone();"]
            for f in fields:
                boxed = id(f.node) in self.boxed
                if is_object(f.ty) or boxed:
                    lines.append(f"{pad}copy.{f.cs} = {self.boxing(f, self.clone(f.cs + ('.V' if boxed else ''), f.ty))};")
            lines.append(f"{pad}return copy;")
            body.append(self.wrap(f"public {hide('Clone')}{cls.cs} Clone()", lines))
        if "Take" in cls.wants:
            lines = [f"{pad}var moved = ({cls.cs})Cpp.Same(this, typeof({cls.cs})).MemberwiseClone();"]
            for f in fields:
                if is_object(f.ty) or f.ty.name in ("string", "unique_ptr", "shared_ptr"):
                    lines.append(f"{pad}moved.{f.cs} = {self.take(X(f.cs, f.ty, lv=True), f.node)};")
            lines.append(f"{pad}return moved;")
            body.append(self.wrap(f"public {hide('Take')}{cls.cs} Take()", lines))
        interface = []
        if "Assign" in cls.wants:
            lines = []
            for f in fields:
                boxed = ".V" if id(f.node) in self.boxed else ""
                lines.append(f"{pad}{f.cs}.Assign(other.{f.cs});" if is_object(f.ty) else f"{pad}{f.cs}{boxed} = other.{f.cs}{boxed};")
            body.append(self.wrap(f"public void Assign({cls.cs} other)", lines))
        if "Shallow" in cls.wants:
            lines = [f"{pad}var copy = ({cls.cs})MemberwiseClone();"]
            lines += [f"{pad}copy.{f.cs} = {f.cs}.Shallow();" for f in fields if is_object(f.ty)]
            body.append(self.wrap(f"public {hide('Shallow')}{cls.cs} Shallow()", [*lines, f"{pad}return copy;"]))
            interface = [f"IValue<{cls.cs}>"]
        if self.effect(me) and (cls.dtor is None or cls.dtor.node.body is None):
            self.lines, self.depth = [], 2
            self.destroy_members(Fn(None, cls, {}, (), "", False, True))
            body.append(self.wrap(f"public {self.destroy_word(cls)} void Destroy()", self.lines))
        seen = set()
        for group in cls.methods.values():
            for fn in group:
                if fn.node.pure:
                    params = ", ".join(f"{ {'ref': 'ref ', 'in': 'in '}.get(p.how, '') }{self.param_type(p)} {p.name or 'unused' + str(i)}" for i, p in enumerate(fn.params))
                    word = "abstract override" if getattr(fn, "over", None) else "abstract"
                    body.append(f"    public {word} {(fn.how + ' ' + self.cs(fn.ret)).strip()} {fn.cs}({params});")
                elif fn.text:
                    body.append(fn.text)
                seen.add(id(fn))
        body += [f.text for f in self.functions.values() if f.cls is cls and f.text and f.node.template]
        if cls.dtor is not None and cls.dtor.text and self.effect(me):
            body.append(cls.dtor.text)
        abstract = self.abstract(cls)
        parent = cls.base.cs if cls.base else cls.error
        heads = [*([parent] if parent else []), *interface]
        return "\n".join([f"public {'abstract ' if abstract else ''}class {cls.cs}{' : ' + ', '.join(heads) if heads else ''}", "{", "\n\n".join(b for b in body if b), "}"])

    def abstract(self, cls):
        final = {}
        for c in cls.chain():
            for group in c.methods.values():
                for fn in group:
                    if fn.virtual:
                        final[fn.cs] = fn.node.pure
        return any(final.values())

    def want(self, cls, what):
        """Ask for a generated member of a class, and of the classes of its fields."""
        if what in cls.wants:
            return
        cls.wants.add(what)
        for f in cls.all_fields():
            if f.ref:
                if what == "Assign":
                    raise Unsupported(f"{f.node.at}: assigning an object that has a reference as a member")
                continue
            if what in ("Clone", "Take"):
                self.clone("x", f.ty) if what == "Clone" and is_object(f.ty) else None
                if what == "Take" and f.ty.name == "class":
                    self.want(f.ty.args[0], "Take")
            elif what in ("Assign", "Shallow") and f.ty.name == "class":
                self.want(f.ty.args[0], what)

    # -- variables outside functions -------------------------------------------------------------------------------

    def global_var(self, entry):
        if entry.var is not None:
            return entry.var
        node = entry.node
        if getattr(node, "scope", None):
            saved = self.save(cls=None, tmap={}, ns=entry.ns)
            owner = self.named_type(tuple((n, None) for n, _ in node.scope), node.at)
            self.restore(saved)
            if owner.name != "class":
                reject(node, "definition of a member of an unknown class")
            target = owner.args[0].statics.get(node.name)
            if target is None:
                reject(node, "definition of an unknown static member")
            if node.init is not None:
                target.node.init, target.node.how = node.init, node.how
            entry.var = target.var = target.var or self.global_var(target)
            return entry.var
        if "extern" in node.flags and node.init is None:
            real = next((e for e in self.spaces[entry.ns][node.name] if e is not entry and e.kind == "var"), None)
            if real is None:
                reject(node, "an external variable without a definition")
            entry.var = self.global_var(real)
            return entry.var
        outer = entry.outer if isinstance(entry.outer, Class) else None
        saved = self.save(cls=outer, tmap=outer.tmap if outer else {}, ns=entry.ns, scope=Scope(), fn=None, lines=[], depth=1, names=set())
        ty = self.declared(node)
        if ty.name in ("ref", "rref"):
            reject(node, "a reference at file scope is not supported")
        if self.effect(ty):
            reject(node, "an object at file scope whose destructor does something is not supported")
        cs = self.member_name(outer, node.name, outer.used_names if hasattr(outer, "used_names") else {}) if outer else self.unique(node.name)
        code = self.initial(ty, node)
        value = self.value_of(node, ty)
        boxed = id(node) in self.boxed
        entry.text = f"static {f'It<{self.cs(ty)}>' if boxed else self.cs(ty)} {cs} = {f'It<{self.cs(ty)}>.Box({code})' if boxed else code};"
        full = f"{outer.cs}.{cs}" if outer else cs
        entry.var = Var(full + (".V" if boxed else ""), plain(ty), const=ty.const, node=node, value=value)
        if not outer:
            self.statics.append(entry.text)
        self.restore(saved)
        return entry.var

    def static_text(self, entry):
        self.global_var(entry)
        return entry.text

    def value_of(self, node, ty):
        """The number a constant has while compiling."""
        if not ty.const or not is_int(ty) or node.init is None:
            return None
        init = node.init
        if isinstance(init, list):
            init = init[0]
        elif init.kind == "list":
            init = init.items[0] if init.items else None
        value = self.lower(init).value if init is not None else 0
        return None if value is None else self.fit(value, ty)

    # -- the C# file -----------------------------------------------------------------------------------------------

    def assemble(self):
        for cls in self.order:
            for entry in cls.statics.values():
                self.global_var(entry)
        texts, count = {}, None
        while count != (now := (sum(len(c.wants) for c in self.order), len(self.functions))):   # one class can ask another for a copy
            count = now
            self.drain()
            for cls in list(self.order):
                texts[cls.cs] = self.class_text(cls)
        self.lines = []
        out = []
        for enum in self.all_enums:
            members = ", ".join(f"{self.safe(n)} = {v}" for n, v in enum.members.items())
            out.append(f"public enum {enum.cs} : {self.cs(enum.base)} {{ {members} }}")
        out += [f"public delegate {key.replace(' (', f' {name}(', 1)};" for key, name in self.delegates.items()]
        out += list(texts.values())
        free = [f for f in self.functions.values() if f.cls is None and f.text]
        body = [*(["\n".join("    public " + s for s in self.statics)] if self.statics else []), *(f.text for f in free)]
        main = next((f for f in free if f.node.name == "main"), None)
        if main and not self.library:
            if main.params:
                reject(main.node, "main with arguments is not supported")
            body.append(f"    public static int Main() => Cpp.Run({main.cs});")
        elif not self.library:
            raise Unsupported("C++ input: no main function (use --library)")
        out.append("\n".join(["public static class Program", "{", "    static Program() { }\n", "\n\n".join(body), "}"]))
        return "\n\n".join(out) + "\n"

    @staticmethod
    def safe(name):
        return "@" + name if name in KEYWORDS else name

    # -- statements ------------------------------------------------------------------------------------------------

    def line(self, text):
        self.lines.append("    " * self.depth + text)

    def name(self, name):
        """A C# local for a C++ one. C# does not let an inner variable hide an outer one, or an earlier inner one."""
        base, n, scope = name, 2, self.scope
        live = set(scope.closed)
        while scope is not None:
            live |= {v.root for v in scope.vars.values() if hasattr(v, "root")}
            live |= getattr(scope, "own", set())
            scope = scope.parent
        while name in live or name in RUNTIME:
            name, n = f"{base}_{n}", n + 1
        self.scope.own = getattr(self.scope, "own", set()) | {name}
        self.names.add(name)
        return "@" + name if name in KEYWORDS else name

    def enter(self):
        self.scope = Scope(self.scope)

    def leave(self):
        inner, self.scope = self.scope, self.scope.parent
        self.scope.closed |= inner.closed | getattr(inner, "own", set())

    def block(self, node):
        self.enter()
        self.sequence(node.items if node.kind == "block" else [node])
        self.leave()

    def sequence(self, items):
        for i, item in enumerate(items):
            kept = self.statement(item)
            if kept:   # the rest of the block runs with objects that must be destroyed after it
                self.line("try")
                self.line("{")
                self.depth += 1
                self.sequence(items[i + 1:])
                self.depth -= 1
                self.line("}")
                self.line("finally")
                self.line("{")
                for code in reversed(kept):
                    self.line(f"    {code}")
                self.line("}")
                return

    def braces(self, node):
        self.line("{")
        self.depth += 1
        self.block(node)
        self.depth -= 1
        self.line("}")

    def statement(self, node):
        try:
            return getattr(self, "do_" + node.kind)(node)
        except Unsupported as exc:
            if str(exc).startswith("no C# type"):   # raised where the source is no longer known
                reject(node, str(exc).replace("no C# type for riter", "keeping a reverse iterator is not supported"))
            raise

    def do_block(self, node):
        if node.items:
            self.braces(node)

    def do_local(self, node):
        for item in node.items:
            if item.kind == "using" or item.kind == "usename":
                self.register([item], self.ns, None)
            elif item.kind in ("alias", "enum", "class"):
                if item.kind == "class" and self.tmap:
                    reject(item, "a class inside a function template is not supported")
                self.register([item], self.ns, None)
            else:
                reject(item, "unsupported declaration inside a function")

    def do_expr(self, node):
        e = node.e
        while e.kind == "paren":
            e = e.e
        if e.kind == "comma":
            for part in e.parts:
                self.do_expr(N("expr", part.at, e=part))
            return
        if e.kind == "assign":
            return self.assign_statement(e)
        if e.kind in ("un", "post") and e.op in ("++", "--") and e.e.kind == "idx" and (x := self.lower(e.e)).place:
            return self.compound(x, e.op[0], self.lit(1, INT), e, statement=True)
        if e.kind == "cond" and self.lower_type(e) == VOID:
            return self.do_if(N("if", e.at, init=None, cond=e.c, yes=N("expr", e.at, e=e.a), no=N("expr", e.at, e=e.b)))
        if e.kind == "make":
            ty = self.resolve(e.type)
            if self.effect(ty):
                self.owner = True
                self.line(f"{self.construct(ty, e.args, e).code}.Destroy();")
                return
        if e.kind == "delete":
            return self.delete(e)
        self.discard(self.lower(e), e)

    def discard(self, x, e):
        code = x.code
        if not code or x.ty.name in ("fnset",):
            return
        if e.kind in ("throw", "assign") or e.kind in ("un", "post") and e.op in ("++", "--") or x.ty == VOID or _is_call(code) or re.match(r"[\w.@]+ \+?= ", code):
            self.line(code + ";")
        else:
            self.line(f"_ = {code};")

    def delete(self, e):
        x = self.lower(e.e)
        if x.ty.name != "ptr":
            reject(e, "delete of something that is not a pointer")
        if self.effect(x.ty.args[0]):
            self.line(f"{x.code}?.Destroy();")

    def do_vars(self, node):
        kept = []
        for var in node.vars:
            kept += self.declare(var) or []
        return kept

    def declared(self, node):
        """The type of a variable, with ``auto`` filled in. A lambda becomes a delegate."""
        if not _has_auto(node.type):
            return self.sized(self.resolve(node.type), node)
        init = node.init[0] if isinstance(node.init, list) else node.init
        if init is None:
            reject(node, "auto without an initializer")
        if init.kind == "list":
            if node.how == "brace" and len(init.items) == 1:
                init = init.items[0]
            else:
                items = [self.lower(i).ty for i in init.items]
                return Ty("vector", (plain(items[0]),))
        return self.fill_auto(node.type, self.lower(init), node)

    def fill_auto(self, ty, x, at):
        found = x.ty
        if found.name == "lambda":
            found = self.lambda_type(x) or found
        if found.name in ("fnset", "null", "void", "list"):
            reject(at, "cannot tell the type of this variable")
        found = Ty(found.name, found.args, x.const and ty.name in ("ref", "rref"))

        def fill(t):
            if t.name == "auto":
                return Ty(found.name, found.args, found.const or t.const)
            if t.name in ("ref", "rref"):
                return Ty("ref", (fill(t.args[0]),))
            if t.name == "ptr" and found.name in ("ptr", "cstr"):
                return found
            reject(at, "unsupported use of auto")
        return fill(ty)

    def sized(self, ty, node):
        if ty.name == "carray" and ty.args[1] is None:
            init = node.init
            if init is None or isinstance(init, list):
                reject(node, "an array without a size")
            count = len(init.items) if init.kind == "list" else len(init.value) + 1
            ty = Ty("carray", (ty.args[0], count), ty.const)
        return ty

    def initial(self, ty, node):
        """Code for the starting value of a variable of type ``ty``."""
        init = node.init
        self.owner = init is None or isinstance(init, list) or init.kind in ("list", "make")
        if init is None:
            return self.default(ty, node)
        if isinstance(init, list):
            return self.construct(ty, init, node).code
        if init.kind == "list":
            return self.init(X("", VOID, node=init), ty, node, explicit=node.how == "brace")
        return self.init(self.lower(init), ty, node)

    def declare(self, node):
        if node.names:
            return self.bind_names(node)
        ty = self.declared(node)
        ref, inner = ty.name in ("ref", "rref"), ty.args[0] if ty.name in ("ref", "rref") else ty
        if node.static:
            return self.static_local(node, ty)
        if inner.name in STREAMS and not ref and inner.name in ("ostream", "istream"):
            reject(node, "unsupported stream variable")
        if ref:
            return self.declare_ref(node, inner)
        if self.effect(ty) and ty.name not in ("class", "unique_ptr"):
            reject(node, "a container of objects whose destructor does something is not supported")
        if inner.name == "lambda":
            x = self.lower(node.init)
            self.scope.vars[node.name] = Var("", inner, make=lambda: x, node=node)
            return None
        cs_type = self.cs(ty)
        recursive = ty.name == "fn" and node.init is not None and _mentions(node.init, node.name)
        if recursive:
            cs = self.name(node.name)
            self.scope.vars[node.name] = Var(cs, plain(ty), node=node)
            self.line(f"{cs_type} {cs} = null;")
            self.line(f"{cs} = {self.initial(ty, node)};")
            return None
        code = self.initial(ty, node)
        value = self.value_of(node, ty)
        cs = self.name(node.name)
        if id(node) in self.boxed:
            self.line(f"It<{cs_type}> {cs} = It<{cs_type}>.Box({code});")
            self.scope.vars[node.name] = Var(cs + ".V", plain(ty), const=ty.const, node=node)
            return None
        self.line(f"{cs_type} {cs} = {code};")
        self.scope.vars[node.name] = Var(cs, plain(ty), const=ty.const, node=node, owned=True, value=value)
        if self.effect(ty):
            return [f"{cs}{'?' if ty.name == 'unique_ptr' else ''}.Destroy();"]
        return None

    def declare_ref(self, node, ty):
        init = node.init[0] if isinstance(node.init, list) else node.init.items[0] if node.init is not None and node.init.kind == "list" else node.init
        x = self.lower(init)
        const = ty.const or (x.const and x.lv)
        if self.effect(ty) and not x.lv:
            reject(node, "a reference that keeps a temporary alive is not supported when its destructor does something")
        if x.place and not const:
            base, index = x.place
            at = self.name(node.name + "_at")
            self.line(f"ulong {at} = {index};")
            self.scope.vars[node.name] = Var("", ty, node=node, make=lambda: self.text_element(base, at))
            return None
        if is_object(ty):
            code = x.code if x.lv and self.fits(x.ty, ty) else self.init(x, ty, node)
            cs = self.name(node.name)
            self.line(f"{self.cs(ty)} {cs} = {code};")
            self.scope.vars[node.name] = Var(cs, plain(ty), const=const, node=node)
            return None
        cs_type = self.cs(ty)
        if x.ref and same(x.ty, ty) and id(node) not in self.boxed:
            x = x.replace(lv=True, code=x.ref)
        if not x.lv or x.place or not same(x.ty, ty):
            if not const and x.lv:
                reject(node, "a reference to a value of another type")
            code = self.init(x, ty, node)
            cs = self.name(node.name)
            self.line(f"{cs_type} {cs} = {code};")
            self.scope.vars[node.name] = Var(cs, plain(ty), const=const, node=node)
            return None
        if id(node) in self.boxed:
            code = self.address(x, node)
            cs = self.name(node.name)
            self.line(f"It<{cs_type}> {cs} = {code};")
            self.scope.vars[node.name] = Var(cs + ".V", plain(ty), const=const, node=node)
            return None
        cs = self.name(node.name)
        self.line(f"ref {'readonly ' if const else ''}{cs_type} {cs} = ref {x.code};")
        self.scope.vars[node.name] = Var(cs, plain(ty), const=const, node=node, byref="local")
        return None

    def static_local(self, node, ty):
        cs = self.unique(f"{self.fn.cs}_{node.name}")
        if ty.name in ("ref", "rref") or self.effect(ty):
            reject(node, "unsupported static variable")
        code = self.initial(ty, node)
        if id(node) in self.boxed:
            self.statics.append(f"static It<{self.cs(ty)}> {cs} = It<{self.cs(ty)}>.Box({self.default(ty, node)});")
            target = cs + ".V"
        else:
            self.statics.append(f"static {self.cs(ty)} {cs}" + (f" = {code};" if _constant_code(code) else ";"))
            target = cs
        if not _constant_code(code) or id(node) in self.boxed:   # C++ starts it when control first gets here
            self.statics.append(f"static bool {cs}_ready;")
            ready = f"{'Program.' if self.cls else ''}{cs}_ready"
            self.line(f"if (!{ready}) {{ {ready} = true; {'Program.' if self.cls else ''}{target} = {code}; }}")
        self.scope.vars[node.name] = Var(f"{'Program.' if self.cls else ''}{target}", plain(ty), const=ty.const, node=node)

    def bind_names(self, node):
        """auto [a, b] = pair, struct or array."""
        x = self.lower(node.init[0] if isinstance(node.init, list) else node.init)
        ref = node.type.name in ("ref", "rref")
        const = node.type.const or (ref and node.type.args[0].const) or (ref and x.const)
        code = x.code if ref and x.lv else self.init(x, x.ty, node)
        whole = self.name("_".join(node.names))
        self.line(f"{self.cs(x.ty)} {whole} = {code};")
        self.name_parts(node, X(whole, x.ty, lv=True, const=const))

    def name_parts(self, node, x):
        parts = self.parts(x, node)
        if len(parts) != len(node.names):
            reject(node, "wrong number of names for this value")
        for name, part in zip(node.names, parts):
            self.scope.vars[name] = Var(part.code, part.ty, const=part.const, make=lambda part=part: part, node=node)

    def parts(self, x, at):
        ty = x.ty
        if ty.name == "pair":
            return [X(f"{x.p}.{n}", t, lv=True, const=x.const) for n, t in zip(("First", "Second"), ty.args)]
        if ty.name == "tuple":
            return [X(f"{x.p}.I{i}", t, lv=True, const=x.const) for i, t in enumerate(ty.args)]
        if ty.name == "class":
            return [self.field(x, f) for f in ty.args[0].all_fields()]
        if ty.name in ("array", "carray"):
            return [X(f"{x.p}[{i}]", ty.args[0], lv=True, const=x.const) for i in range(ty.args[1])]
        reject(at, "unsupported structured binding")

    def condition(self, node):
        return self.cond(self.lower(node))

    def do_if(self, node):
        if node.init is not None or node.cond.kind == "vars":
            self.line("{")
            self.depth += 1
            self.enter()
            if node.init is not None and self.statement(node.init) or node.cond.kind == "vars" and self.do_vars(node.cond):
                reject(node, "an object with a destructor in a condition is not supported")
            cond = N("name", node.at, path=[(node.cond.vars[-1].name, None)]) if node.cond.kind == "vars" else node.cond
            self.do_if(N("if", node.at, init=None, cond=cond, yes=node.yes, no=node.no))
            self.leave()
            self.depth -= 1
            self.line("}")
            return
        self.line(f"if ({self.condition(node.cond)})")
        self.braces(node.yes)
        while node.no is not None:
            node = node.no
            if node.kind == "if" and node.init is None and node.cond.kind != "vars":
                self.line(f"else if ({self.condition(node.cond)})")
                self.braces(node.yes)
            else:
                self.line("else")
                self.braces(node)
                break

    def do_while(self, node):
        if node.cond.kind == "vars":
            self.line("while (true)")
            self.line("{")
            self.depth += 1
            self.enter()
            if self.do_vars(node.cond):
                reject(node, "an object with a destructor in a condition is not supported")
            self.line(f"if (!({self.condition(N('name', node.at, path=[(node.cond.vars[-1].name, None)]))})) break;")
            self.block(node.body)
            self.leave()
            self.depth -= 1
            self.line("}")
            return
        self.line(f"while ({self.condition(node.cond)})")
        self.braces(node.body)

    def do_do(self, node):
        self.line("do")
        self.braces(node.body)
        self.line(f"while ({self.condition(node.cond)});")

    def do_for(self, node):
        self.enter()
        init = ""
        outside = False
        if node.init is not None:
            keep, self.lines = self.lines, []
            if node.init.kind == "vars":
                if self.do_vars(node.init):
                    reject(node, "an object with a destructor in a for statement is not supported")
            else:
                self.statement(node.init)
            made, self.lines = [x.strip() for x in self.lines], keep
            if len(made) == 1 and not made[0].startswith("ref "):
                init = made[0][:-1]
            elif made and all(re.match(r"(\w+) \w+ = ", m) and m.split(" ")[0] == made[0].split(" ")[0] for m in made) and node.init.kind == "vars":
                init = ", ".join([made[0][:-1], *(m.split(" ", 1)[1][:-1] for m in made[1:])])
            elif made:
                outside = True
                self.line("{")
                self.depth += 1
                for m in made:
                    self.line(m)
        cond = self.condition(node.cond) if node.cond is not None else ""
        keep, self.lines = self.lines, []
        if node.step is not None:
            self.do_expr(N("expr", node.at, e=node.step))
        steps, self.lines = [x.strip().rstrip(";") for x in self.lines], keep
        if any("\n" in s or s.startswith(("{", "ref ", "if ")) or s.endswith("}") for s in steps):
            reject(node, "the step of this for statement is too complex")
        self.line(f"for ({init}; {cond}; {', '.join(steps)})")
        self.braces(node.body)
        if outside:
            self.depth -= 1
            self.line("}")
        self.leave()

    def do_each(self, node):
        self.enter()
        var = node.var.vars[0]
        over = self.lower(node.over)
        if over.node is not None and over.node.kind == "list":
            items = [self.lower(i) for i in over.node.items]
            over = X(self.init(over, Ty("vector", (plain(items[0].ty) if items[0].ty != CSTR else STRING,)), node), Ty("vector", (plain(items[0].ty) if items[0].ty != CSTR else STRING,)))
        if over.ty.name.startswith("unordered"):
            reject(node, "the order of an unordered container is not defined, so looping over it is not supported")
        ty = over.ty
        if ty.name not in SEQUENCES - {"stack", "queue"} | TREES | {"string"}:
            reject(node, "unsupported range in a for statement")
        elem = self.element(ty)
        ref = var.type.name in ("ref", "rref")
        shape = var.type.args[0] if ref else var.type
        want = elem if _has_auto(shape) else self.resolve(shape)
        const = shape.const or over.const and ref or (ty.name in TREES and "map" not in ty.name)
        assigned = not ref and not shape.const and (var.names is not None or _writes(node.body, var.name))
        if ty.name == "string":
            self.each_char(node, var, over, want, ref and not const, assigned)
        else:
            self.each_element(node, var, over, elem, want, ref, const, assigned)
        self.leave()

    def each_char(self, node, var, over, want, ref, assigned):
        if ref:
            if not over.lv:
                reject(node, "changing the characters of a temporary")
            at = self.name(var.name + "_at")
            self.line(f"for (ulong {at} = 0; {at} < (ulong){over.p}.Length; {at}++)")
            self.scope.vars[var.name] = Var("", want, node=var, make=lambda: self.text_element(over, at))
            self.braces(node.body)
            return
        raw = self.name(var.name + "_ch")
        cs = self.name(var.name)
        self.line(f"foreach (char {raw} in {over.code})")
        self.each_body(node, [f"{self.cs(want)} {cs} = {self.conv(X(f'(sbyte){raw}', Ty('char'), atom=False), want)};"], {var.name: Var(cs, plain(want), node=var, owned=True)})

    def each_body(self, node, start, names):
        self.line("{")
        self.depth += 1
        for line in start:
            self.line(line)
        self.scope.vars.update(names)
        self.block(node.body)
        self.depth -= 1
        self.line("}")

    def each_element(self, node, var, over, elem, want, ref, const, assigned):
        name = var.name or "_".join(var.names)
        cs = self.name(name)
        cs_elem = self.cs(elem)
        source = X(cs, elem, lv=True, const=const)
        if not self.fits(elem, want):
            raw = self.name(name + "_item")
            self.line(f"foreach ({cs_elem} {raw} in {over.code})")
            code = self.init(X(raw, elem, lv=True, const=True), want, node)
            self.each_body(node, [f"{self.cs(want)} {cs} = {code};"], {var.name: Var(cs, plain(want), const=const, node=var, owned=True)})
            return
        if is_object(elem):
            if ref:
                self.line(f"foreach ({cs_elem} {cs} in {over.code})")
                start = []
            else:
                raw = self.name(name + "_item")
                self.line(f"foreach ({cs_elem} {raw} in {over.code})")
                start = [f"{cs_elem} {cs} = {self.clone(raw, elem)};"]
                source = X(cs, elem, lv=True)
            if var.names:
                self.line("{")
                self.depth += 1
                for line in start:
                    self.line(line)
                self.name_parts(var, source)
                self.block(node.body)
                self.depth -= 1
                self.line("}")
                return
            self.each_body(node, start, {var.name: Var(cs, plain(want), const=const and ref, node=var, owned=not ref)})
            return
        if var.names:
            reject(node, "unsupported structured binding")
        boxed = id(var) in self.boxed
        if ref and not const and not boxed:
            self.line(f"foreach (ref {cs_elem} {cs} in {over.code})")
            self.each_body(node, [], {var.name: Var(cs, plain(want), node=var, byref="local")})
            return
        if boxed and ref and not const:
            if elem.name in TREES or not over.lv or over.ty.name in TREES:
                reject(node, "unsupported reference to an element")
            at = self.name(name + "_at")
            self.line(f"for (It<{cs_elem}> {at} = {over.p}.Begin; {at} != {over.p}.End; {at}++)")
            self.each_body(node, [f"It<{cs_elem}> {cs} = {at};"], {var.name: Var(cs + ".V", plain(want), node=var)})
            return
        if assigned or boxed:
            raw = self.name(name + "_item")
            self.line(f"foreach ({cs_elem} {raw} in {over.code})")
            start = f"It<{cs_elem}> {cs} = It<{cs_elem}>.Box({raw});" if boxed else f"{cs_elem} {cs} = {raw};"
            self.each_body(node, [start], {var.name: Var(cs + (".V" if boxed else ""), plain(want), node=var)})
            return
        self.line(f"foreach ({cs_elem} {cs} in {over.code})")
        self.each_body(node, [], {var.name: Var(cs, plain(want), const=const, node=var)})

    def do_switch(self, node):
        if node.init is not None:
            self.line("{")
            self.depth += 1
            self.enter()
            self.statement(node.init)
            self.do_switch(N("switch", node.at, init=None, cond=node.cond, sections=node.sections))
            self.leave()
            self.depth -= 1
            self.line("}")
            return
        x = self.lower(node.cond)
        if not (is_int(x.ty) or x.ty.name == "enum"):
            reject(node, "unsupported switch value")
        self.line(f"switch ({x.code})")
        self.line("{")
        self.depth += 1
        self.enter()
        labels = [[self.label(v, x.ty) for v in s.labels] for s in node.sections]
        for i, section in enumerate(node.sections):
            for label in labels[i]:
                self.line(label)
            self.line("{")
            self.depth += 1
            for item in section.body:
                if item.kind == "vars" and i + 1 < len(node.sections) and any(_mentions(s, v.name) for s in node.sections[i + 1:] for v in item.vars if v.name):
                    reject(item, "a variable shared between cases is not supported")
            self.enter()
            self.sequence(section.body)
            self.leave()
            if not section.body or not _leaves(N("block", section.at, items=section.body), switch=True):
                self.line(f"goto {labels[i + 1][0][:-1]};" if i + 1 < len(labels) else "break;")
            self.depth -= 1
            self.line("}")
        self.leave()
        self.depth -= 1
        self.line("}")

    def label(self, node, ty):
        if node is None:
            return "default:"
        x = self.lower(node)
        if ty.name == "enum":
            return f"case {x.code}:"
        if x.value is None:
            reject(node, "a case needs a constant")
        return f"case {self.number(self.fit(x.value, ty), ty)}:"

    def do_return(self, node):
        lam = self.inside_lambda()
        fn = lam or self.fn
        if fn.node.name == "~" if lam is None else False:
            reject(node, "return inside a destructor is not supported")
        if node.e is None:
            fn.ret = fn.ret or VOID
            self.line("return;")
            return
        x = self.lower(node.e)
        if fn.ret is None:
            auto = getattr(fn, "auto", Ty("auto"))
            fn.ret = plain(self.fill_auto(auto, x, node)) if x.ty != VOID else VOID
            fn.ret_const = False
            if fn.ret.name == "ref":
                fn.how = "" if is_object(fn.ret.args[0]) else "ref readonly" if x.const else "ref"
                fn.ret_const = x.const
        if fn.ret == VOID:
            if x.code:
                self.discard(x, node.e)
            self.line("return;")
            return
        if fn.ret.name in ("ref", "rref"):
            inner = fn.ret.args[0]
            if is_object(inner):
                self.line(f"return {x.code};")
            elif not (x.lv or x.ref) or x.place or not same(x.ty, inner):
                reject(node, "unsupported reference as a result")
            else:
                self.line(f"return ref {x.ref or x.code};")
            return
        if x.owned and same(x.ty, fn.ret):   # a local leaves as it is
            self.line(f"return {x.code};")
            return
        self.line(f"return {self.init(x, fn.ret, node)};")

    def inside_lambda(self):
        scope = self.scope
        while scope is not None:
            if scope.lam is not None:
                return scope.lam
            scope = scope.parent
        return None

    def do_break(self, node):
        self.line("break;")

    def do_continue(self, node):
        self.line("continue;")

    def do_try(self, node):
        self.line("try")
        self.braces(node.body)
        for handler in node.handlers:
            self.enter()
            if handler.type is None:
                self.line("catch (Thrown)")
                self.braces(handler.body)
                self.leave()
                continue
            ty = self.resolve(handler.type)
            ty = plain(ty.args[0]) if ty.name in ("ref", "rref") else plain(ty)
            thrown, cs = self.name("thrown"), self.name(handler.name or "e")
            kind = "Literal" if ty == CSTR else self.cs(ty)
            self.line(f"catch (Thrown {thrown}) when ({thrown}.Value is {kind} {cs})")
            if handler.name:
                self.scope.vars[handler.name] = Var(cs + (".Text" if ty == CSTR else ""), ty, node=handler)
            self.braces(handler.body)
            self.leave()


def _shape(ty):
    """A written type without its place, to compare two spellings."""
    if isinstance(ty, Ty):
        if ty.name == "?":
            return tuple((n, tuple(map(_shape, a)) if a else None) for n, a in ty.args[0][-1:]), ty.const
        return ty.name, tuple(map(_shape, ty.args)), ty.const and ty.name not in INTS
    return None if ty is None else getattr(ty, "text", str(type(ty)))


def _has_auto(ty):
    return isinstance(ty, Ty) and (ty.name == "auto" or (ty.name in ("ref", "rref", "ptr") and _has_auto(ty.args[0])))


def walk(node):
    if isinstance(node, N):
        yield node
        for value in list(node.__dict__.values()):
            yield from walk(value)
    elif isinstance(node, (list, tuple)):
        for item in node:
            yield from walk(item)


def _any_mutable(items):
    return any(n.kind == "lambda" and n.mutable for n in walk(items))


def _mentions(node, name):
    return any(n.kind == "name" and n.path[0][0] == name for n in walk(node))


def _root(node):
    while node.kind in ("mem", "idx", "paren", "call"):
        node = node.f if node.kind == "call" else node.e
    return node.path[0][0] if node.kind == "name" and len(node.path) == 1 else None


def _writes(body, name):
    """Whether a loop body may change its own copy of an element. Passing it on counts, since that can be by reference."""
    for n in walk(body):
        if n.kind == "assign" and _root(n.a) == name or n.kind in ("un", "post") and n.op in ("++", "--", "&") and _root(n.e) == name:
            return True
        if n.kind == "call" and any(_root(a) == name for a in n.args) or n.kind == "bin" and n.op == ">>" and _root(n.b) == name:
            return True
    return False


def _leaves(node, switch=False):
    """Whether control cannot fall out of the end of a statement."""
    if node is None:
        return False
    if node.kind in ("return",) or (node.kind == "expr" and node.e.kind == "throw"):
        return True
    if node.kind in ("break", "continue"):
        return switch
    if node.kind == "block":
        return bool(node.items) and _leaves(node.items[-1], switch)
    if node.kind == "if":
        return node.no is not None and _leaves(node.yes, switch) and _leaves(node.no, switch)
    return False


def _is_call(code):
    """A C# expression that can stand as a statement: a call, not a cast or an operator."""
    if not code.endswith(")") or not re.match(r"(new )?[\w@]", code) or code.startswith(("checked(", "typeof(")):
        return False
    depth = 0
    for i, ch in enumerate(code):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif depth == 0 and ch in "+*/%<>=!&|^?: " and not re.match(r"new [\w.<>, ]+\(", code):
            if not re.fullmatch(r"[\w.@<>, ()\[\]]*", re.sub(r"\([^()]*\)", "", code[:i])) or ch not in "<>, ":
                return False
    return True


def _constant_code(code):
    return re.fullmatch(r"-?[\d.]+(E[+-]?\d+)?\w*|\"[^\"]*\"|true|false|null|new [\w<>, ]+\(\)", code) is not None


assert OBJECTS and NULL and BOOL and long_bits  # re-exported for the other parts
