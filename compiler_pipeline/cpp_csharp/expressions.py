"""C++ expressions with their types: conversions, overloads, operators, lambdas, copies and moves."""
from __future__ import annotations

import re

from .parser import N, Ty, reject
from .types import (
    BOOL, CHAR, CSTR, DOUBLE, ERRORS, FLOATS, INT, LLONG, NULL, POINTERS, SEQUENCES, SIZE, STREAMS, STRING, TREES, VOID,
    by_reference, common, int_info, is_int, is_num, is_object, is_text, plain, promoted, same,
)

NEVER, NOPT = Ty("never"), Ty("nullopt")
LEVEL = {"*": 12, "/": 12, "%": 12, "+": 11, "-": 11, "<<": 10, ">>": 10, "<": 9, ">": 9, "<=": 9, ">=": 9, "==": 8, "!=": 8, "&": 7, "^": 6, "|": 5, "&&": 4, "||": 3}
PURE = {"size", "length", "empty", "front", "back", "at", "count", "substr", "find", "c_str", "begin", "end", "value", "has_value", "value_or", "get", "top",
        "to_string", "max", "min", "abs", "sqrt", "floor", "ceil", "pow", "fabs", "move", "make_pair", "string", "what"}


def level_of(code):
    """How tightly a piece of C# holds together: 14 can take a dot after it."""
    if not code:
        return 14
    if code[0] in "-!~+":
        return min(13, level_of(code.lstrip("-!~+")))
    depth, quote, i, group = 0, None, 0, False
    text = code[4:] if code.startswith("new ") else code
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0 and ch == ")" and i + 1 < len(text) and (text[i + 1].isalnum() or text[i + 1] in "_@\"'(") and text[0] == "(" and not group:
                return 13 if " " not in _outside(text[i + 1:]) else 1
            group = group or depth == 0
        elif depth == 0 and ch == " " and text[i - 1] != ",":
            return 1
        elif depth == 0 and text[i:i + 2] in ("++", "--"):
            return 13
        i += 1
    return 14


def _outside(text):
    """The part of the code that is not inside brackets or quotes."""
    out, depth = "", 0
    for ch in re.sub(r'"(\\.|[^"\\])*"', "s", text):
        depth -= ch in ")]}"
        if depth == 0:
            out += ch
        depth += ch in "([{"
    return out.replace(", ", ",")


class X:
    """A translated expression."""

    def __init__(self, code, ty, *, lv=False, const=False, value=None, node=None, place=None, owned=False, level=None, addr=None, boxnode=None,
                 moved=False, raw=None, wrap=None, literal=False, name=None, obj=None, atom=None):
        self.code, self.ty, self.lv, self.const, self.value, self.node = code, ty, lv, const, value, node
        self.place, self.owned, self.addr, self.boxnode, self.moved = place, owned, addr, boxnode, moved
        self.raw, self.wrap, self.literal, self.name, self.obj = raw, wrap, literal, name, obj
        self.ref = None   # code that names the place of a scalar, when it differs from the code of its value
        self.level = level if level is not None else 1 if atom is False else level_of(code)

    def lvl(self, level):
        return self.code if self.level >= level else f"({self.code})"

    @property
    def p(self):
        return self.lvl(14)

    @property
    def is_list(self):
        return self.node is not None and self.node.kind == "list"

    def inside(self, wrap, level):
        """The code as an operand within checked(...) or unchecked(...)."""
        if self.raw and self.wrap == wrap:
            return self.raw if LEVEL[self.wrap_op] >= level else f"({self.raw})"
        return self.lvl(level)

    def replace(self, **new):
        out = X.__new__(X)
        out.__dict__.update(self.__dict__)
        out.__dict__.update(new)
        return out


class Lambda:
    """A lambda expression and where it stands."""

    def __init__(self, node, scope):
        self.node, self.scope, self.ret, self.how, self.ret_const, self.fn_params = node, scope, None, "", False, []


def quote(text):
    out = []
    for ch in text:
        n = ord(ch)
        out.append({'"': '\\"', "\\": "\\\\", "\n": "\\n", "\t": "\\t", "\r": "\\r", "\0": "\\0"}.get(ch) or (ch if 32 <= n < 127 else f"\\u{n:04x}"))
    return '"' + "".join(out) + '"'


def simple(code):
    return re.fullmatch(r"[\w.@]+", code) is not None


class Expressions:
    # -- numbers ---------------------------------------------------------------------------------------------------

    @staticmethod
    def fit(value, ty):
        if ty.name == "bool":
            return int(bool(value))
        if not is_int(ty):
            return value
        value = int(value)
        _, bits, signed, _ = int_info(ty)
        value &= (1 << bits) - 1
        return value - (1 << bits) if signed and value >> (bits - 1) else value

    def number(self, value, ty):
        if ty.name == "bool":
            return "true" if value else "false"
        if ty.name in FLOATS:
            if value != value or value in (float("inf"), float("-inf")):
                return f"{self.cs(ty)}.{'NaN' if value != value else 'PositiveInfinity' if value > 0 else 'NegativeInfinity'}"
            text = repr(float(value)).replace("e", "E")
            return text + ("f" if ty.name == "float" else "")
        cs = self.cs(ty)
        if ty.name == "char" and 32 <= value < 127:
            return f"(sbyte)'{chr(value) if value not in (39, 92) else chr(92) + chr(value)}'"
        if cs in ("sbyte", "byte", "short", "ushort"):
            return f"({cs}){value}" if value >= 0 else f"({cs})({value})"
        return str(value) + {"int": "", "uint": "u", "long": "L", "ulong": "UL"}[cs]

    def lit(self, value, ty):
        return X(self.number(value, ty), ty, value=value, literal=True)

    def conv(self, x, ty, node=None, explicit=False):
        """Code for a number, bool or enum as another one."""
        ty = plain(ty)
        if x.ty == NEVER:
            return x.code
        if ty.name == "enum":
            if x.ty.name == "enum" and x.ty.args[0] is ty.args[0]:
                return x.code
            if explicit and is_num(x.ty):
                return f"({self.cs(ty)}){self.as_(x, INT if int_info(ty.args[0].base)[0] == 'int' else ty.args[0].base).lvl(13)}"
            reject(node or x.node, "unsupported conversion to an enum")
        if ty == BOOL:
            return self.cond(x)
        if x.ty.name == "enum":
            base = x.ty.args[0].base
            x = X(f"({self.cs(base)}){x.lvl(13)}", base, value=x.value)
        if not is_num(x.ty) or not is_num(ty):
            reject(node or x.node, f"unsupported conversion from {self.say(x.ty)} to {self.say(ty)}")
        if x.literal and (is_int(x.ty) or ty.name in FLOATS):
            return self.number(self.fit(x.value, ty), ty)
        if x.ty == BOOL:
            one, zero = self.number(1, ty), self.number(0, ty)
            return f"({x.lvl(3)} ? {one} : {zero})"
        a, b = self.cs(x.ty), self.cs(ty)
        if a == b:
            return x.code
        if ty.name in FLOATS:
            return x.code if ty == DOUBLE else f"({b}){x.lvl(13)}"
        if x.ty.name in FLOATS:
            return f"checked(({b}){x.lvl(13)})"
        _, abits, asigned, _ = int_info(x.ty)
        _, bbits, bsigned, _ = int_info(ty)
        if (asigned == bsigned and abits < bbits) or (not asigned and abits < bbits):
            return x.code
        return f"unchecked(({b}){x.lvl(13)})"

    def as_(self, x, ty):
        """The same value as an expression of exactly this C# type."""
        ty = plain(ty)
        if same(x.ty, ty):
            return x
        code = self.conv(x, ty)
        value = self.fit(x.value, ty) if x.value is not None and is_int(ty) else None
        if code == x.code and self.cs(x.ty) != self.cs(ty):   # C# would convert it when it is assigned; here the type must show
            code = f"({self.cs(ty)}){x.lvl(13)}"
        return X(code, ty, value=value, literal=x.literal)

    @staticmethod
    def say(ty):
        return ty.args[0].name if ty.name in ("class", "enum") and ty.args[0].name else "a list" if ty.name == "list" else ty.name

    def cond(self, x):
        """Code for a C++ condition."""
        name = x.ty.name
        if name == "bool" or x.ty == NEVER:
            return x.code
        if x.literal:
            return "true" if x.value else "false"
        if is_num(x.ty):
            return f"{x.lvl(9)} != 0"
        if name == "enum":
            return f"{x.lvl(9)} != 0"
        if name in POINTERS and not by_reference(x.ty.args[0]):
            return f"!{x.p}.Null"
        if name in POINTERS or name in ("cstr", "fn"):
            return f"{x.lvl(9)} != null"
        if name == "optional":
            return f"{x.p}.Has"
        if name in STREAMS:
            return f"{x.p}.Ok"
        reject(x.node, f"{self.say(x.ty)} is not a condition")

    def arithmetic(self, op, a, b, node):
        a, b = self.plain_number(a, node), self.plain_number(b, node)
        if op in ("<<", ">>"):
            ty = promoted(a.ty)
            if a.literal and b.literal and 0 <= b.value < 64:
                return self.lit(self.fit(a.value << b.value if op == "<<" else a.value >> b.value, ty), ty)
            left, count = self.operand(a, ty), self.as_(b, INT)
            value = None if a.value is None or b.value is None else self.fit(a.value << b.value if op == "<<" else a.value >> b.value, ty)
            return X(f"{left.lvl(10)} {op} {count.lvl(11)}", ty, level=10, value=value)
        ty = common(a.ty, b.ty)
        value = None
        if a.value is not None and b.value is not None and is_int(ty):
            value = self.fold(op, self.fit(a.value, ty), self.fit(b.value, ty))
            if value is not None and int_info(ty)[2] and self.fit(value, ty) != value:
                reject(node, "this constant does not fit its type")
            value = None if value is None else self.fit(value, ty)
            if a.literal and b.literal and value is not None:
                return self.lit(value, ty)
        a, b = self.operand(a, ty, b), self.operand(b, ty, a)
        level = LEVEL[op]
        if op in ("&", "|", "^", "/", "%") or ty.name in FLOATS:
            if ty.name == "float":
                return X(f"(float)({a.lvl(level)} {op} {b.lvl(level + 1)})", ty)
            return X(f"{a.lvl(level)} {op} {b.lvl(level + 1)}", ty, level=level, value=value)
        wrap = "checked" if int_info(ty)[2] else "unchecked"
        raw = f"{a.inside(wrap, level)} {op} {b.inside(wrap, level + 1)}"
        out = X(f"{wrap}({raw})", ty, raw=raw, wrap=wrap, value=value)
        out.wrap_op = op
        return out

    def plain_number(self, x, node):
        if x.ty.name == "enum" and not x.ty.args[0].scoped:
            return self.as_(x, x.ty.args[0].base)
        if not is_num(x.ty):
            reject(node, f"unsupported operand of type {self.say(x.ty)}")
        return x

    def operand(self, x, ty, other=None):
        """``x`` as an operand of an operation on ``ty``; C# promotes small types by itself."""
        cs, have = self.cs(ty), self.cs(x.ty)
        if x.literal and is_int(x.ty) and ty.name not in FLOATS or have == cs:
            return x if have == cs and not x.literal or x.literal and same(x.ty, ty) else self.lit(self.fit(x.value, ty), ty) if x.literal else x
        if x.ty == BOOL:
            return self.as_(x, ty)
        if cs == "int" and int_info(x.ty)[1] < 32:
            return x
        if other is not None and self.cs(other.ty) == cs and cs in ("long", "double") and self.conv(x, ty) == x.code:
            return x
        return self.as_(x, ty)

    @staticmethod
    def fold(op, a, b):
        if op in "/%":
            if b == 0:
                return None
            q = abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)
            return q if op == "/" else a - q * b
        return {"+": a + b, "-": a - b, "*": a * b, "&": a & b, "|": a | b, "^": a ^ b}[op]

    # -- expressions -----------------------------------------------------------------------------------------------

    def lower(self, node):
        x = getattr(self, "x_" + node.kind)(node)
        if x.node is None:
            x.node = node
        return x

    def lower_type(self, node):
        lines, self.lines = self.lines, []
        ty = self.lower(node).ty
        self.lines = lines
        return ty

    def xs(self, args):
        return [a if isinstance(a, X) else self.lower(a) for a in args]

    def x_num(self, node):
        text = node.text.lower()
        if re.fullmatch(r"(0x[0-9a-f]+|0b[01]+|\d+)[ul]*", text):
            body = text.rstrip("ul")
            suffix = text[len(body):]
            decimal = not body.startswith("0") or body == "0"
            value = int(body, 0) if not (body.startswith("0") and body.isdigit() and body != "0") else int(body, 8)
            names = ["int", "uint", "long", "ulong", "llong", "ullong"]
            if "u" in suffix:
                names = names[1::2]
            elif decimal:
                names = names[0::2]
            if "l" in suffix:
                names = [n for n in names if "long" in n and ("ll" not in suffix or n.endswith("llong"))]
            for name in names:
                if self.fit(value, Ty(name)) == value:
                    return self.lit(value, Ty(name))
            reject(node, "this number is too large")
        if text.startswith("0x"):
            return self.lit(float.fromhex(text.rstrip("fl")), DOUBLE)
        if text.endswith("l"):
            reject(node, "long double is not supported")
        return self.lit(float(text.rstrip("f")), Ty("float") if text.endswith("f") else DOUBLE)

    def x_str(self, node):
        return X(quote(node.value), CSTR)

    def x_chr(self, node):
        return self.lit(self.fit(node.value, CHAR), CHAR)

    def x_bool(self, node):
        return X("true" if node.value else "false", BOOL, value=int(node.value), literal=True)

    def x_null(self, node):
        return X("null", NULL)

    def x_paren(self, node):
        return self.lower(node.e)

    def x_comma(self, node):
        reject(node, "the comma operator is not supported here")

    def x_list(self, node):
        return X("", Ty("list"), node=node)

    def x_field(self, node):
        return self.lower(node.e)

    def x_this(self, node):
        if self.cls is None:
            reject(node, "this outside a class")
        return X("this", Ty("ptr", (Ty("class", (self.cls,)),)), const=self.const_this(), obj=X("this", Ty("class", (self.cls,)), lv=True, const=self.const_this()))

    def const_this(self):
        return bool(self.fn is not None and getattr(self.fn.node, "const", False))

    def x_sizeof(self, node):
        ty = self.resolve(node.type) if hasattr(node, "type") else self.lower_type(node.e)
        if ty.name == "carray" and is_num(ty.args[0]):
            size = ty.args[1] * self.size_of(ty.args[0], node)
        else:
            size = self.size_of(ty, node)
        return self.lit(size, SIZE)

    @staticmethod
    def size_of(ty, node):
        if is_int(ty):
            return max(1, int_info(ty)[1] // 8)
        if ty.name in FLOATS:
            return 8 if ty == DOUBLE else 4
        reject(node, "sizeof of this type is not supported")

    def x_throw(self, node):
        if node.e is None:
            return X("throw", NEVER, level=1)
        x = self.lower(node.e)
        value = f"new Literal({x.code})" if x.ty == CSTR else self.init(x, x.ty, node)
        return X(f"throw new Thrown({value})", NEVER, level=1)

    # names

    def local(self, name, node):
        scope, crossed = self.scope, False
        while scope is not None:
            var = scope.vars.get(name)
            if var is not None:
                if crossed and var.byref:   # C# lambdas cannot hold a reference: keep the variable in a box
                    self.box(var.node)
                if var.make:
                    return var.make()
                boxed = var.code.endswith(".V")
                return X(var.code, var.ty, lv=True, const=var.const, value=var.value, addr=var.code[:-2] if boxed else None, boxnode=var.node,
                         owned=var.owned and not crossed and not boxed, name=name, node=node)
            crossed |= scope.lam is not None
            scope = scope.parent
        return None

    def find_entries(self, path, node):
        """What a name with qualifiers stands for: functions, variables or enumerators."""
        name = path[-1][0]
        if len(path) == 1:
            return self.look(name)
        names = tuple(p for p, _ in path[:-1])
        for n in range(len(self.ns), -1, -1):
            if found := self.spaces.get(self.ns[:n] + names, {}).get(name):
                return self.follow(found)
        return []

    def member(self, name, node, cls=None, obj=None):
        """A member of a class by its simple name, or None."""
        for c in reversed((cls or self.cls).chain()):
            for f in c.fields:
                if f.name == name:
                    return self.field(obj, f)
            if name in c.statics:
                entry = c.statics[name]
                var = self.global_var(entry)
                return X(var.code, var.ty, lv=True, const=var.const, value=var.value, boxnode=var.node, addr=var.code[:-2] if var.code.endswith(".V") else None)
            found = [e for e in self.members_named(c, name)]
            if found:
                return X("", Ty("fnset", (tuple(found),)), obj=obj, name=name, node=node)
        return None

    def members_named(self, c, name):
        out = list(c.methods.get(name, []))
        out += [(c, m) for m in c.node.members if m.kind == "func" and m.name == name and m.template]
        return out

    def field(self, obj, f):
        """A field of ``obj``, or of this object."""
        code = self.field_code(f) if obj is None else f"{obj.p}.{f.cs}"
        flags = getattr(f.node, "flags", ())
        const = f.const or not f.ref and "mutable" not in flags and (self.const_this() if obj is None else obj.const)
        if f.ref and not is_object(f.ty) or id(f.node) in self.boxed:
            return X(code + ".V", f.ty, lv=True, const=const, addr=code)
        return X(code, plain(f.ty), lv=True, const=const, boxnode=f.node)

    def hidden_names(self):
        fn = self.fn
        if fn is None or fn.node is None:
            return set()
        if not hasattr(fn, "own_names"):
            fn.own_names = {n.name for n in _walk(fn.node) if n.kind in ("var", "param", "handler") and getattr(n, "name", None)}
            fn.own_names |= {x for n in _walk(fn.node) if n.kind == "var" and n.names for x in n.names}
        return fn.own_names

    def x_name(self, node):
        path = node.path
        name = path[-1][0]
        if len(path) == 1 and getattr(node, "outermost", False):
            cls = None
        elif len(path) == 1:
            if (x := self.local(name, node)) is not None:
                return x
            if name in self.tmap and isinstance(self.tmap[name], int):
                return self.lit(self.tmap[name], INT)
            if self.cls is not None:
                cls = self.cls
                while isinstance(cls, type(self.cls)):
                    if (x := self.member(name, node, cls)) is not None:
                        return x
                    cls = cls.outer
        elif path[0][0] == "std":
            return self.std_name([p for p in path[1:]], node)
        entries = self.find_entries(path, node)
        if getattr(node, "outermost", False):
            entries = self.spaces.get(tuple(p for p, _ in path[:-1]), {}).get(name, [])
        for entry in entries:
            if entry.kind == "enumerator":
                return self.enumerator(entry.enum, name)
            if entry.kind == "var":
                var = self.global_var(entry)
                code = self.outside_name(var.code)
                return X(code, var.ty, lv=True, const=var.const, value=var.value, boxnode=var.node, addr=code[:-2] if code.endswith(".V") else None)
            if entry.kind == "func":
                found = tuple(e for e in entries if e.kind == "func")
                return X("", Ty("fnset", (found,)), name=name, node=node)
        if len(path) > 1:
            owner = self.named_type(path[:-1], node.at)
            if owner.name == "enum":
                return self.enumerator(owner.args[0], name)
            if owner.name == "class":
                x = self.member(name, node, owner.args[0])
                if x is None and (found := owner.args[0].nested.get(name)) and found[0].kind == "enumerator":
                    return self.enumerator(found[0].enum, name)
                if x is not None:
                    x.owner = owner.args[0]
                    return x
            return self.type_member(owner, name, node)
        return self.std_name(path, node)

    def enumerator(self, enum, name):
        value = enum.members[name]
        if enum.cs is None:
            return self.lit(value, enum.base)
        return X(f"{enum.cs}.{self.safe(name)}", Ty("enum", (enum,)), value=value)

    # members, elements and pointers

    def deref(self, x, node):
        name = x.ty.name
        if x.obj is not None and name == "ptr":
            return x.obj
        if name in POINTERS:
            inner = x.ty.args[0]
            if by_reference(inner):
                return X(x.code, plain(inner), lv=True, const=inner.const, level=x.level)
            return X(f"{x.p}.V", plain(inner), lv=True, const=inner.const, addr=x.code)
        if name == "iter":
            return X(f"{x.p}.V", x.ty.args[0], lv=True, addr=x.code)
        if name == "titer":
            return X(f"{x.p}.V", x.ty.args[0], lv=True, const=x.ty.args[0].name != "pair")
        if name == "optional":
            return X(f"{x.p}.V", x.ty.args[0], lv=True, const=x.const)
        if name == "fn":
            return x
        if name in ("carray",):
            return self.element_at(x, self.lit(0, INT), node)
        if name == "citer":
            return self.text_element(x.obj, x.code)
        if name == "class":
            return self.user_op("operator*", [x], node) or reject(node, "this class has no operator*")
        reject(node, f"cannot follow a {self.say(x.ty)}")

    def x_mem(self, node):
        x = self.lower(node.e)
        if node.arrow:
            if x.ty.name == "class" and (y := self.user_op("operator->", [x], node)):
                x = y
            x = self.deref(x, node)
        name, ty = node.name, x.ty
        if ty.name == "pair" and name in ("first", "second"):
            i = name == "second"
            return X(f"{x.p}.{'Second' if i else 'First'}", plain(ty.args[i]), lv=True, const=x.const)
        if ty.name == "class":
            found = self.member(name, node, ty.args[0], x)
            if found is None and ty.args[0].error:
                return X("", Ty("method", (name,)), obj=x, node=node)
            return found or reject(node, f"{self.say(ty)} has no member {name}")
        return X("", Ty("method", (name,)), obj=x, node=node)

    def x_idx(self, node):
        x = self.lower(node.e)
        return self.element_at(x, self.lower(node.i), node)

    def element_at(self, x, i, node):
        name = x.ty.name
        if name == "class":
            return self.user_op("operator[]", [x, i], node) or reject(node, "this class has no operator[]")
        if name in ("map", "unordered_map"):
            key, value = x.ty.args[:2]
            return X(f"{x.p}.Get({self.init(i, key, node)}, () => {self.default(value, node)})", plain(value), lv=True)
        if name in ("string", "cstr"):
            i = self.plain_number(i, node)
            return self.text_element(x, self.as_(i, SIZE).code)
        i = self.plain_number(i, node)
        code = i.code if not (i.ty == BOOL or i.ty.name in ("char", "schar", "uchar", "short", "ushort")) else self.as_(i, INT).code
        if name in SEQUENCES:
            inner = x.ty.args[0]
            return X(f"{x.p}[{code}]", plain(inner), lv=True, const=x.const or inner.const, addr=f"{x.p}.Begin + {self.as_(i, LLONG).lvl(12)}", level=14)
        if name in ("ptr", "unique_ptr", "iter") and (name == "iter" or not by_reference(x.ty.args[0])):
            inner = x.ty.args[0]
            return X(f"{x.p}[{self.as_(i, LLONG).code}]", plain(inner), lv=True, const=inner.const, addr=f"{x.lvl(11)} + {self.as_(i, LLONG).lvl(12)}")
        reject(node, "arithmetic on a pointer to an object is not supported" if name in POINTERS else f"cannot index a {self.say(x.ty)}")

    @staticmethod
    def text_element(base, index):
        return X(f"Str.Get({base.code}, {index})", CHAR, lv=True, const=base.const, place=(base, index))

    def address(self, x, node):
        """Code for an ``It<T>`` that refers to a scalar variable or element."""
        if x.addr is not None:
            return x.addr
        if not x.lv or x.place or x.boxnode is None:
            reject(node, "taking the address of this is not supported")
        self.box(x.boxnode)

    def x_un(self, node):
        op, e = node.op, node.e
        if op == "&":
            x = self.lower(e)
            if x.ty.name == "fnset":
                return x
            if not x.lv:
                reject(node, "taking the address of a temporary")
            ty = Ty("ptr", (Ty(x.ty.name, x.ty.args, x.const),))
            if by_reference(x.ty):
                return X(x.code, ty, level=x.level)
            return X(self.address(x, node), ty)
        x = self.lower(e)
        if x.ty.name in ("class", "enum") and (y := self.user_op("operator" + op, [x], node)):
            return y
        if op == "*":
            return self.deref(x, node)
        if op in ("++", "--"):
            return self.step(x, op, node, before=True)
        if op == "!":
            code = self.cond(x)
            if re.fullmatch(r"![\w.@()]+\.Null", code) and level_of(code[1:]) == 14:
                return X(code[1:], BOOL)
            m = re.fullmatch(r"([\w.@]+) != (null|0)", code)
            return X(f"{m[1]} == {m[2]}", BOOL, level=8) if m else X("!" + X(code, BOOL).lvl(13), BOOL, level=13)
        x = self.plain_number(x, node)
        ty = promoted(x.ty)
        x = self.operand(x, ty)
        if op == "+":
            return x if same(x.ty, ty) else X(f"(int){x.lvl(13)}", ty)
        if op == "~":
            return self.lit(self.fit(~x.value, ty), ty) if x.literal else X("~" + x.lvl(13), ty, level=13)
        if x.literal:
            return self.lit(self.fit(-x.value, ty), ty)
        if ty.name in FLOATS:
            return X("-" + x.lvl(14), ty, level=13)
        return self.arithmetic("-", self.lit(0, ty), x, node) if not int_info(ty)[2] else X(f"checked(-{x.lvl(14)})", ty, value=None if x.value is None else -x.value)

    def x_post(self, node):
        x = self.lower(node.e)
        if x.ty.name == "class":
            return self.user_op("operator" + node.op, [x, self.lit(0, INT)], node) or reject(node, "this class has no such operator")
        return self.step(x, node.op, node, before=False)

    def step(self, x, op, node, before):
        if x.ty.name == "titer" and x.ty.args[2]:
            reject(node, "the order of an unordered container is not defined, so stepping through it is not supported")
        if x.ty.name == "ptr" and by_reference(x.ty.args[0]) or x.ty.name in ("cstr", "citer"):
            reject(node, "stepping this pointer is not supported")
        if not (is_num(x.ty) or x.ty.name in ("iter", "titer", "ptr")) or x.ty == BOOL:
            reject(node, f"cannot step a {self.say(x.ty)}")
        if x.place:
            reject(node, "stepping a character of a string inside an expression is not supported")
        return X(op + x.p if before else x.p + op, x.ty, level=13, value=None)

    def x_bin(self, node):
        op = node.op
        if op in ("&&", "||"):
            a, b = self.lower(node.a), self.lower(node.b)
            value = None
            if a.value is not None and b.value is not None:
                value = int(bool(a.value and b.value if op == "&&" else a.value or b.value))
            left, right = X(self.cond(a), BOOL), X(self.cond(b), BOOL)
            left.level, right.level = _level(left.code), _level(right.code)
            return X(f"{left.lvl(LEVEL[op])} {op} {right.lvl(LEVEL[op] + 1)}", BOOL, level=LEVEL[op], value=value)
        a = self.lower(node.a)
        b = self.lower(node.b)
        return self.binary(op, a, b, node)

    def binary(self, op, a, b, node):
        an, bn = a.ty.name, b.ty.name
        if op in ("<<", ">>") and (an in STREAMS):
            return self.stream(op, a, b, node)
        if "class" in (an, bn) or "enum" in (an, bn):
            if x := self.user_op("operator" + op, [a, b], node):
                return x
        if op in ("==", "!=", "<", ">", "<=", ">="):
            return self.compare(op, a, b, node)
        if op == "+" and "string" in (an, bn):
            return X(f"{self.text_of(a, node).lvl(11)} + {self.text_of(b, node).lvl(12)}", STRING, level=11)
        if an in ("iter", "ptr", "carray", "unique_ptr") or bn in ("iter", "ptr", "carray"):
            return self.pointer_math(op, a, b, node)
        if an == "citer" and op in "+-" and is_num(b.ty):
            i = self.as_(b, SIZE)
            return X(f"unchecked({a.code} {op} {i.lvl(12)})", a.ty, obj=a.obj)
        if op == "-" and an == bn == "citer":
            return X(f"(long)unchecked({a.code} - {b.code})", LLONG)
        return self.arithmetic(op, a, b, node)

    def text_of(self, x, node):
        if is_text(x.ty):
            return x
        if x.ty.name in ("char", "schar", "uchar"):
            return X(quote(chr(x.value & 255)), STRING) if x.literal else X(f"Str.Of({x.code})", STRING)
        reject(node, f"cannot add a {self.say(x.ty)} to a string")

    def decay(self, x):
        if x.ty.name == "carray":
            if by_reference(x.ty.args[0]):
                reject(x.node, "a pointer into an array of objects is not supported")
            return X(f"{x.p}.Begin", Ty("ptr", (Ty(x.ty.args[0].name, x.ty.args[0].args, x.const or x.ty.args[0].const),)))
        return x

    def pointer_math(self, op, a, b, node):
        a, b = self.decay(a), self.decay(b)
        for x in (a, b):
            if x.ty.name in POINTERS and by_reference(x.ty.args[0]):
                reject(node, "arithmetic on a pointer to an object is not supported")
        if op == "-" and a.ty.name == b.ty.name:
            return X(f"{a.lvl(11)} - {b.lvl(12)}", LLONG, level=11)
        if op == "+" and is_num(a.ty):
            a, b = b, a
        if op not in "+-" or not is_num(b.ty):
            reject(node, "unsupported pointer operation")
        i = X(self.conv(b, LLONG), LLONG)
        return X(f"{a.lvl(11)} {op} {i.lvl(12)}", a.ty, level=11)

    def compare(self, op, a, b, node):
        an, bn = a.ty.name, b.ty.name
        level = LEVEL[op]
        if "null" in (an, bn) or "nullopt" in (an, bn):
            x = b if an in ("null", "nullopt") else a
            if x.ty == NULL:
                return X("true" if op == "==" else "false", BOOL)
            yes = X(self.cond(x), BOOL)
            if op == "!=":
                return X(yes.code, BOOL, level=_level(yes.code))
            if x.ty.name in POINTERS and not by_reference(x.ty.args[0]):
                return X(f"{x.p}.Null", BOOL)
            if x.ty.name == "optional":
                return X(f"!{x.p}.Has", BOOL, level=13)
            return X(f"{x.lvl(9)} == null", BOOL, level=8)
        if is_text(a.ty) and is_text(b.ty):
            if an == bn == "cstr":
                reject(node, "comparing the addresses of two literals")
            if op in ("==", "!="):
                return X(f"{a.lvl(9)} {op} {b.lvl(9)}", BOOL, level=8)
            return X(f"string.CompareOrdinal({a.code}, {b.code}) {op} 0", BOOL, level=9)
        if an == bn == "enum" and a.ty == b.ty:
            return X(f"{a.lvl(level)} {op} {b.lvl(level + 1)}", BOOL, level=level)
        if an == bn == "bool" and op in ("==", "!="):
            return X(f"{a.lvl(9)} {op} {b.lvl(9)}", BOOL, level=8)
        if (is_num(a.ty) or an == "enum") and (is_num(b.ty) or bn == "enum"):
            a, b = self.plain_number(a, node), self.plain_number(b, node)
            ty = common(a.ty, b.ty)
            value = None
            if a.value is not None and b.value is not None and is_int(ty):
                x, y = self.fit(a.value, ty), self.fit(b.value, ty)
                value = int({"==": x == y, "!=": x != y, "<": x < y, ">": x > y, "<=": x <= y, ">=": x >= y}[op])
            x, y = self.operand(a, ty, b), self.operand(b, ty, a)
            return X(f"{x.lvl(level)} {op} {y.lvl(level + 1)}", BOOL, level=level, value=value)
        if an in POINTERS | {"carray"} and bn in POINTERS | {"carray"} or an == bn in ("iter", "titer"):
            a, b = self.decay(a), self.decay(b)
            if op not in ("==", "!=") and (an == "titer" or an in POINTERS and by_reference(a.ty.args[0])):
                reject(node, "the order of these addresses is not defined")
            if an in POINTERS and by_reference(a.ty.args[0]) and not self.derives(a.ty, b.ty) and not self.derives(b.ty, a.ty):
                reject(node, "comparing unrelated pointers")
            return X(f"{a.lvl(level)} {op} {b.lvl(level + 1)}", BOOL, level=level)
        if an == bn == "citer":
            return X(f"{a.lvl(level)} {op} {b.lvl(level + 1)}", BOOL, level=level)
        if is_object(a.ty) and same(a.ty, b.ty):
            if op in ("==", "!="):
                code = self.eq(a, b, node)
                return X(code if op == "==" else "!" + X(code, BOOL).lvl(13), BOOL)
            x, y = (a, b) if op in ("<", ">=") else (b, a)
            code = self.less(x, y, node)
            return X(code if op in "<>" else "!" + X(code, BOOL).lvl(13), BOOL)
        reject(node, f"cannot compare {self.say(a.ty)} with {self.say(b.ty)}")

    def eq(self, a, b, node):
        ty = a.ty
        two = f"({self.cs(ty)} a, {self.cs(ty)} b)"
        if ty.name in SEQUENCES:
            return f"Cpp.SameAll({a.code}, {b.code}, {self.two(ty.args[0], self.eq_code, node)})"
        if ty.name in TREES:
            return f"Cpp.SameTree({a.code}, {b.code}, {self.two(self.element(ty), self.eq_code, node)})"
        if ty.name in ("pair", "tuple", "optional"):
            if not (simple(a.code) and simple(b.code)):
                return f"Cpp.With({a.code}, {b.code}, {two} => {self.eq(X('a', ty, lv=True), X('b', ty, lv=True), node)})"
            if ty.name == "optional":
                inner = self.eq_code(X(f"{a.code}.V", ty.args[0], lv=True), X(f"{b.code}.V", ty.args[0], lv=True), node)
                return f"{a.code}.Has == {b.code}.Has && (!{a.code}.Has || {inner})"
            return " && ".join(self.eq_code(x, y, node) for x, y in zip(self.parts(a, node), self.parts(b, node)))
        reject(node, f"cannot compare two values of type {self.say(ty)}")

    def eq_code(self, a, b, node):
        x = self.binary("==", a, b, node)
        return X(self.cond(x), BOOL, level=_level(x.code)).lvl(8)

    def less(self, a, b, node):
        ty = a.ty
        if ty.name in SEQUENCES:
            return f"Cpp.LessAll({a.code}, {b.code}, {self.less_fn(ty.args[0], node)})"
        if ty.name == "pair":
            return f"Cpp.LessPair({a.code}, {b.code}, {self.less_fn(ty.args[0], node)}, {self.less_fn(ty.args[1], node)})"
        if ty.name == "tuple":
            if not (simple(a.code) and simple(b.code)):
                return f"Cpp.With({a.code}, {b.code}, ({self.cs(ty)} a, {self.cs(ty)} b) => {self.less(X('a', ty, lv=True), X('b', ty, lv=True), node)})"
            pairs = list(zip(self.parts(a, node), self.parts(b, node)))
            code = X(self.cond(self.binary("<", *pairs[-1], node)), BOOL, atom=False).p
            for x, y in reversed(pairs[:-1]):
                code = f"({X(self.cond(self.binary('<', x, y, node)), BOOL, atom=False).p} || (!({self.cond(self.binary('<', y, x, node))}) && {code}))"
            return code
        reject(node, f"cannot order two values of type {self.say(ty)}")

    def two(self, ty, make, node):
        """A C# lambda of two values of one type."""
        cs = self.cs(ty)
        return f"({cs} a, {cs} b) => {make(X('a', plain(ty), lv=True, const=True), X('b', plain(ty), lv=True, const=True), node)}"

    def less_fn(self, ty, node):
        if ty.name == "string":
            return "Str.Less"
        return self.two(ty, lambda a, b, at: self.cond(self.binary("<", a, b, at)), node)

    def x_cond(self, node):
        c, a, b = self.condition(node.c), self.lower(node.a), self.lower(node.b)
        lv = a.lv and b.lv and not a.place and not b.place
        if a.ty == NEVER or b.ty == NEVER:
            ty = b.ty if a.ty == NEVER else a.ty
            if ty == NEVER:
                ty = VOID
        elif a.ty.name == "lambda" or b.ty.name == "lambda":
            ty = self.lambda_type(a)
        elif same(a.ty, b.ty):
            ty = plain(a.ty)
        elif is_text(a.ty) and is_text(b.ty):
            ty, lv = STRING, False
        elif is_num(a.ty) and is_num(b.ty):
            ty, lv = common(a.ty, b.ty), False
        elif a.ty == NULL or b.ty == NULL:
            ty, lv = plain(b.ty if a.ty == NULL else a.ty), False
        elif a.ty == NOPT or b.ty == NOPT:
            ty, lv = plain(b.ty if a.ty == NOPT else a.ty), False
        elif self.derives(a.ty, b.ty):
            ty = plain(b.ty)
        elif self.derives(b.ty, a.ty):
            ty = plain(a.ty)
        elif is_object(a.ty) or is_object(b.ty):
            ty, lv = plain(a.ty if is_object(a.ty) else b.ty), False
        else:
            reject(node, "the two results of ?: have different types")
        if ty == VOID:
            return X("", VOID)

        def side(x):
            if x.ty == NEVER:
                return x.code
            if x.ty == NULL:
                return self.null(ty)
            if is_num(ty) and self.cs(x.ty) != self.cs(ty):   # two small types have no common type in C#
                return self.as_(x, ty).lvl(2)
            return x.lvl(2) if lv or same(x.ty, ty) and not is_object(ty) else X(self.init(x, ty, node), ty).lvl(2)
        left = side(a)
        value = None
        test = self.lower(node.c).value
        if test is not None and (a if test else b).value is not None and is_int(ty):
            value = self.fit((a if test else b).value, ty)
        out = X(f"{X(c, BOOL, level=_level(c)).lvl(3)} ? {left} : {side(b)}", ty, lv=lv and is_object(ty), const=a.const or b.const, level=2, value=value)
        if lv and not is_object(ty) and same(a.ty, b.ty):
            out.ref = f"({X(c, BOOL, level=_level(c)).lvl(3)} ? ref {a.code} : ref {b.code})"
        return out

    def null(self, ty):
        if ty.name in POINTERS | {"iter", "titer"} and not (ty.name in POINTERS and by_reference(ty.args[0])):
            return f"default({self.cs(ty)})"
        return f"({self.cs(ty)})null"

    # casts, new

    def x_cast(self, node):
        how = node.how
        ty = self.resolve(node.type)
        x = self.lower(node.e)
        if how == "base":
            if x.ty.name in POINTERS:
                x = self.deref(x, node)
            if x.code != "this":
                reject(node, "a call of a base class function on another object is not supported")
            return X("base", ty, lv=True, const=x.const)
        if how == "reinterpret_cast":
            reject(node, "reinterpret_cast is not supported")
        ref = ty.name in ("ref", "rref")
        inner = ty.args[0] if ref else ty
        if how == "const_cast":
            return x.replace(const=False, ty=inner if not ref else x.ty)
        if ref:
            if same(x.ty, inner) or self.derives(x.ty, inner) and how != "dynamic_cast":
                return x.replace(moved=ty.name == "rref", const=inner.const or x.const, ty=plain(inner))
            if self.derives(inner, x.ty) and how == "static_cast":
                return X(f"({self.cs(inner)}){x.lvl(13)}", plain(inner), lv=True, const=inner.const)
            reject(node, "unsupported cast to a reference")
        if ty == VOID:
            return x
        if ty.name == "ptr" and x.ty.name == "ptr" and by_reference(ty.args[0]):
            if how == "dynamic_cast":
                return X(f"{x.lvl(9)} as {self.cs(ty)}", ty, level=9)
            if self.derives(x.ty, ty):
                return X(f"{x.code}", ty, level=x.level)
            if self.derives(ty, x.ty):
                return X(f"({self.cs(ty)}){x.lvl(13)}", ty)
            reject(node, "a cast between unrelated pointers")
        return X(self.init(x, ty, node, explicit=True), ty, value=self.fit(x.value, ty) if x.value is not None and is_int(ty) else None,
                 literal=x.literal and is_num(ty)) if not x.literal or not is_int(ty) or not is_int(x.ty) else self.lit(self.fit(x.value, ty), ty)

    def x_make(self, node):
        return self.construct(self.resolve(node.type), node.args, node)

    def x_new(self, node):
        ty = self.resolve(node.type)
        self.owner = True
        value = self.construct(ty, node.args, node)
        if by_reference(ty):
            return X(value.code, Ty("ptr", (ty,)))
        return X(f"It<{self.cs(ty)}>.Box({value.code})", Ty("ptr", (ty,)))

    def x_newarray(self, node):
        ty = self.resolve(node.type)
        if by_reference(ty):
            reject(node, "a new array of objects is not supported; use a vector")
        size = self.as_(self.lower(node.size), SIZE)
        if isinstance(node.init, N) and node.init.items:
            items = ", ".join(self.init(self.lower(i), ty, node) for i in node.init.items)
            return X(f"Vec<{self.cs(ty)}>.Padded({size.code}, () => {self.default(ty, node)}, {items}).Begin", Ty("ptr", (ty,)))
        return X(f"{self.filled(ty, size.code, node)}.Begin", Ty("ptr", (ty,)))

    def x_delete(self, node):
        reject(node, "delete inside an expression is not supported")

    # -- assignment ------------------------------------------------------------------------------------------------

    def hazard(self, node, a):
        """C++17 evaluates the right side first; C# would already have looked up the left one."""
        target, change = node.a, node.op != "="
        while target.kind == "paren":
            target = target.e
        busy = any(n.kind in ("assign", "new", "lambda") or n.kind in ("un", "post") and n.op in ("++", "--") or n.kind == "call" and _called(n) not in PURE
                   for n in _walk(node.b))
        if "Get(" in a.code and ".Get(" in a.code:
            return busy or any(n.kind in ("call", "idx") for n in _walk(node.b))
        if not busy:
            return False
        if target.kind == "name":
            var = self.local(target.path[0][0], target) if len(target.path) == 1 else None
            if var is not None:
                return change and any(n.kind == "lambda" for n in _walk(self.fn.node))
            return change
        if target.kind == "mem" and target.e.kind in ("name", "this"):
            return change
        return True

    def assign_statement(self, node):
        inner = node.b
        while inner.kind == "paren":
            inner = inner.e
        if node.op == "=" and inner.kind == "assign" and not any(n.kind in ("call", "assign", "post", "lambda") or n.kind == "un" and n.op in ("++", "--") for n in _walk(inner.a)):
            self.assign_statement(inner)   # a = b = c
            node = N("assign", node.at, op="=", a=node.a, b=inner.a)
        a = self.lower(node.a)
        if a.ref:
            a = a.replace(lv=True, code=a.ref)
        op, ty = node.op, a.ty
        if ty.name == "class":
            b = self.lower(node.b)
            if x := self.user_op("operator" + op, [a, b], node):
                self.line(x.code + ";")
                return
            if op != "=":
                reject(node, f"this class has no operator{op}")
        if not a.lv:
            reject(node, "assigning to a temporary")
        b = self.lower(node.b)
        if self.hazard(node, a):
            want = ty if op == "=" else plain(b.ty) if is_num(b.ty) or is_text(b.ty) else ty
            want = STRING if want == CSTR and op != "=" else want
            temp = self.name("value")
            self.line(f"{self.cs(want)} {temp} = {self.init(b, want, node)};")
            b = X(temp, want)
        if op == "=":
            if ty.name in STREAMS:
                reject(node, "assigning a stream is not supported")
            value = self.init(b, ty, node)
            if ty.name == "unique_ptr" and self.effect(ty):
                old = self.name("old")
                self.line(f"{self.cs(ty)} {old} = {a.code};")
                self.line(f"{a.code} = {value};")
                self.line(f"{old}?.Destroy();")
            elif is_object(ty):
                if ty.name == "class":
                    self.want(ty.args[0], "Assign")
                self.line(f"{a.p}.Assign({value});")
            elif a.place:
                self.line(self.set_char(a, value, node) + ";")
            else:
                self.line(f"{a.code} = {value};")
            return
        self.compound(a, op[:-1], b, node, statement=True)

    def set_char(self, a, value, node):
        base, index = a.place
        if not base.lv or base.const or base.ty == CSTR:
            reject(node, "changing a character of this text is not supported")
        return f"Str.Set(ref {base.code}, {index}, {value})"

    def compound(self, a, op, b, node, statement=False):
        ty = a.ty
        if ty.name == "string":
            if op != "+":
                reject(node, "unsupported operation on a string")
            if is_num(b.ty):
                b = self.as_(b, CHAR)
            code = f"{a.code} += {self.text_of(b, node).code}"
        elif ty.name in ("iter", "ptr") and op in "+-":
            if ty.name == "ptr" and by_reference(ty.args[0]):
                reject(node, "arithmetic on a pointer to an object is not supported")
            code = f"{a.code} {op}= {self.conv(b, LLONG)}"
        elif a.place:
            if re.search(r"\+\+|--|(?<!unchecked)\(", a.place[1]):
                reject(node, "this change of a character has an index that does something")
            whole = X(self.conv(self.arithmetic(op, a.replace(place=None), b, node), ty), ty)
            code = self.set_char(a, whole.code, node)
        elif not is_num(ty):
            reject(node, f"unsupported operation on a {self.say(ty)}")
        elif simple(a.code):
            result = self.arithmetic(op, a.replace(value=None), b, node)
            value = self.conv(result, ty)
            native = self.cs(result.ty) == self.cs(ty) and (result.wrap != "checked" or ty.name in FLOATS)
            code = f"{a.code} {op}= {self.compound_right(op, b, ty)}" if native and ty.name != "bool" else f"{a.code} = {value}"
        else:
            b = self.plain_number(b, node)
            work = promoted(ty) if op in ("<<", ">>") else common(ty, b.ty)
            if self.cs(work) != self.cs(ty):
                if not statement:
                    reject(node, "this assignment inside an expression is not supported")
                temp = self.name("target")
                self.line(f"ref {self.cs(ty)} {temp} = ref {a.code};")
                value = self.conv(self.arithmetic(op, X(temp, ty, lv=True), b, node), ty)
                self.line(f"{temp} = {value};")
                return None
            code = f"{a.code} {op}= {self.compound_right(op, b, ty)}"
            if is_int(ty) and int_info(ty)[2] and op in "+-*":
                if statement:
                    self.line(f"checked {{ {code}; }}")
                    return None
                return X(f"checked({code})", ty)
        if statement:
            self.line(code + ";")
            return None
        return X(code, ty, level=1)

    def compound_right(self, op, b, ty):
        return self.as_(b, INT).code if op in ("<<", ">>") else self.conv(b, ty)

    def x_assign(self, node):
        a = self.lower(node.a)
        if a.ty.name == "class":
            if x := self.user_op("operator" + node.op, [a, self.lower(node.b)], node):
                return x
        if is_object(a.ty) or self.effect(a.ty):
            reject(node, "assigning an object inside an expression is not supported")
        if not a.lv or self.hazard(node, a) and node.op != "=":
            reject(node, "this assignment inside an expression is not supported")
        if self.hazard(node, a):   # the right side first, then the place
            value = self.init(self.lower(node.b), a.ty, node)
            outer, self.scope = self.scope, type(self.scope)(self.scope, lam=Lambda(node, None))
            a = self.lower(node.a)
            self.scope = outer
            return X(f"Cpp.With({value}, value => {self.set_char(a, 'value', node) if a.place else a.code + ' = value'})", a.ty)
        b = self.lower(node.b)
        if node.op != "=":
            return self.compound(a, node.op[:-1], b, node)
        value = self.init(b, a.ty, node)
        return X(self.set_char(a, value, node) if a.place else f"{a.code} = {value}", a.ty, level=1)

    # -- values: copies, moves and conversions ---------------------------------------------------------------------

    @staticmethod
    def derives(a, b):
        """Whether a class (or a pointer to one) can stand for the other."""
        if a.name in POINTERS and b.name in POINTERS:
            a, b = a.args[0], b.args[0]
        if a.name == b.name == "class":
            return a.args[0].derives(b.args[0])
        if b.name == "error":
            name = a.args[0] if a.name == "error" else a.args[0].error if a.name == "class" else None
            while name is not None:
                if name == b.args[0]:
                    return True
                name = ERRORS[name]
            return False
        return same(a, b)

    def fits(self, a, b):
        """Whether a reference to ``a`` is already a reference to ``b``."""
        return same(a, b) or (is_object(a) and is_object(b) and self.derives(a, b))

    def init(self, x, ty, node, explicit=False):
        """Code for a new value of type ``ty`` made from ``x``."""
        ty = plain(ty.args[0]) if ty.name in ("ref", "rref") else plain(ty)
        name, have = ty.name, x.ty.name
        if x.ty == NEVER:
            return x.code
        if x.is_list:
            return self.from_list(x.node, ty, node, explicit)
        if name == "fn":
            return self.function_value(x, ty, node)
        if is_object(ty):
            if same(x.ty, ty):
                if x.moved:
                    return self.take(x, node)
                if x.lv:
                    return self.clone(x.code, ty, node)
                return x.code
            if name == "optional":
                return f"new {self.cs(ty)}()" if x.ty == NOPT else f"new {self.cs(ty)}({self.init(x, ty.args[0], node)})"
            if name == have == "pair":
                args = [self.init(X(f"p.{n}", t, lv=x.lv, moved=x.moved), u, node) for n, t, u in zip(("First", "Second"), x.ty.args, ty.args)]
                return f"Cpp.With({x.code}, p => new {self.cs(ty)}({', '.join(args)}))"
            if name == "class":
                if have == "class" and x.ty.args[0].derives(ty.args[0]):
                    reject(node, "copying part of a derived object is not supported")
                fns = [f for f in ty.args[0].ctors if explicit or "explicit" not in f.node.flags]
                if fns:
                    return self.construct(ty, [x], node).code
            if name == "error" and self.derives(x.ty, ty):
                reject(node, "copying part of a derived exception is not supported")
            if name in ("stack", "queue", "priority_queue", *STREAMS) and explicit:
                return self.construct(ty, [x], node).code
            if name in SEQUENCES and have in SEQUENCES and same(x.ty.args[0], ty.args[0]):
                return self.init(x.replace(ty=ty), ty, node)
            reject(node, f"unsupported conversion from {self.say(x.ty)} to {self.say(ty)}")
        if name in ("string", "cstr"):
            if not is_text(x.ty):
                reject(node, f"unsupported conversion from {self.say(x.ty)} to a string")
            return self.take(x, node) if x.moved and name == have == "string" else x.code
        if name in POINTERS:
            if x.ty == NULL:
                return "null" if by_reference(ty.args[0]) else self.null(ty)
            x = self.decay(x)
            if x.ty.name not in POINTERS or not self.derives(x.ty, ty):
                reject(node, f"unsupported conversion from {self.say(x.ty)} to {self.say(ty)}")
            return self.take(x, node) if x.moved else x.code
        if name in ("iter", "titer", "citer", "functor"):
            if have == name:
                return x.code
            reject(node, "unsupported conversion to an iterator")
        return self.conv(x, ty, node, explicit)

    def clone(self, code, ty, node=None):
        name, args = ty.name, ty.args
        at = X(code, ty).p
        if name in SEQUENCES:
            return f"{at}.Clone()" if not is_object(args[0]) and not self.deep(args[0]) else f"{at}.Clone(x => {self.copy_of('x', args[0], node)})"
        if name in TREES or name == "priority_queue":
            return f"{at}.Clone(x => {self.copy_of('x', self.element(ty) if name in TREES else args[0], node)})"
        if name in ("pair", "tuple"):
            if not any(is_object(a) or self.deep(a) for a in args):
                return f"{at}.Shallow()"
            parts = self.parts(X("p", ty, lv=True), node)
            return f"Cpp.With({code}, p => new {self.cs(ty)}({', '.join(self.copy_of(p.code, p.ty, node) for p in parts)}))"
        if name == "optional":
            if not is_object(args[0]):
                return f"{at}.Shallow()"
            return f"Cpp.With({code}, o => o.Has ? new {self.cs(ty)}({self.copy_of('o.V', args[0], node)}) : new {self.cs(ty)}())"
        if name == "class":
            cls = args[0]
            for c in cls.chain():
                if "copy constructor" in c.wants:
                    if c is not cls:
                        reject(node or cls.node, "copying a class whose base has its own copy constructor is not supported")
                    for f in c.ctors:
                        f.needed = True
                    return f"new {cls.cs}({code})"
            gone = next((m for m in cls.node.members if m.kind == "func" and m.gone == "delete" and m.name == "()"), None)
            if gone is not None and node is not None:
                reject(node, "copying an object that cannot be copied")
            self.want(cls, "Clone")
            return f"{at}.Clone()"
        if name == "error":
            return f"({self.cs(ty)}){at}.Clone()"
        if name in STREAMS:
            reject(node, "copying a stream is not supported")
        return self.copy_of(code, ty, node)

    def deep(self, ty):
        return ty.name == "fn" and self.mutable

    def copy_of(self, code, ty, node):
        if is_object(ty):
            return self.clone(code, ty, node)
        return f"Cpp.Copy({code})" if self.deep(ty) else code

    def take(self, x, node):
        """Move a value out of ``x``."""
        ty = x.ty
        name = ty.name
        if x.const:
            return self.copy_of(x.code, ty, node)
        if x.owned and x.name and self.fn is not None and sum(n.kind == "name" and n.path[0][0] == x.name for n in _walk(self.fn.node)) == 1:
            return x.code   # nothing looks at it again
        if name in SEQUENCES | TREES:
            return f"{x.p}.Take()"
        if name == "string":
            return f"Str.Take(ref {x.code})"
        if name in ("unique_ptr", "shared_ptr"):
            return f"Cpp.Move(ref {x.code})"
        if name in ("pair", "tuple"):
            parts = self.parts(X("p", ty, lv=True), node)
            return f"Cpp.With({x.code}, p => new {self.cs(ty)}({', '.join(self.take(p, node) for p in parts)}))"
        if name == "optional":
            return f"Cpp.With({x.code}, o => o.Has ? new {self.cs(ty)}({self.take(X('o.V', ty.args[0], lv=True), node)}) : new {self.cs(ty)}())"
        if name == "class":
            cls = ty.args[0]
            if any(c.dtor is not None or "copy constructor" in c.wants for c in cls.chain()):
                return self.clone(x.code, ty, node)   # such a class has no move of its own
            self.want(cls, "Take")
            return f"{x.p}.Take()"
        return self.copy_of(x.code, ty, node)

    def default(self, ty, node):
        """Code for the value of a variable without an initializer."""
        name = ty.name
        if is_num(ty):
            return self.number(0, ty)
        if name == "string":
            return '""'
        if name == "enum":
            return f"({self.cs(ty)})0" if 0 not in ty.args[0].members.values() else self.enumerator(ty.args[0], next(k for k, v in ty.args[0].members.items() if v == 0)).code
        if name in ("carray", "array"):
            return self.filled(ty.args[0], str(ty.args[1]), node)
        if is_object(ty):
            return self.construct(ty, [], node).code
        if name in POINTERS and by_reference(ty.args[0]) or name in ("fn", "cstr", "functor"):
            return "null"
        return f"default({self.cs(ty)})"

    def filled(self, ty, count, node):
        cs = self.cs(ty)
        if ty.name == "string" or is_object(ty):
            return f"Vec<{cs}>.Make({count}, () => {self.default(ty, node)})"
        return f"new Vec<{cs}>({count})"

    def from_list(self, lst, ty, node, explicit=False):
        items, name = lst.items, ty.name
        if any(i.kind == "field" for i in items) and name != "class":
            reject(node, "a named member needs a class")
        if name in SEQUENCES:
            elem = ty.args[0]
            if len(items) == 1 and items[0].kind != "list" and name != "carray":
                x = self.lower(items[0])
                if same(x.ty, ty):
                    return self.init(x, ty, node)
            if name == "array" and len(items) == 1 and items[0].kind == "list":
                items = items[0].items
            codes = [self.init(self.lower(i), elem, i) for i in items]
            if name in ("array", "carray"):
                if len(codes) > ty.args[1]:
                    reject(node, "too many values for this array")
                if len(codes) < ty.args[1]:
                    return f"{self.cs(ty)}.Padded({ty.args[1]}, () => {self.default(elem, node)}{''.join(', ' + c for c in codes)})" if codes else self.default(ty, node)
            if not codes:
                return f"new {self.cs(ty)}()"
            if len(codes) == 1 and (elem.name in POINTERS or elem.name == "fn"):
                return f"{self.cs(ty)}.Of(new {self.cs(elem)}[] {{ {codes[0]} }})"
            return f"{self.cs(ty)}.Of({', '.join(codes)})"
        if name in TREES:
            if len(items) == 1 and items[0].kind != "list":
                x = self.lower(items[0])
                if same(x.ty, ty):
                    return self.init(x, ty, node)
            codes = [self.init(self.lower(i), self.element(ty), i) for i in items]
            return self.construct(ty, [], node).code + (f".With({', '.join(codes)})" if codes else "")
        if name in ("class", "pair", "tuple", "error", "optional", "priority_queue", *STREAMS):
            return self.construct(ty, lst, node).code
        if name == "string":
            if not items:
                return '""'
            xs = self.xs(items)
            if all(x.ty == CHAR for x in xs):
                return " + ".join(self.text_of(x, node).p for x in xs) if len(xs) > 1 else self.text_of(xs[0], node).code
            return self.construct(ty, items, node).code
        if not items:
            return self.default(ty, node)
        if len(items) > 1:
            reject(node, "too many values")
        return self.init(self.lower(items[0]), ty, node, explicit)

    def construct_args(self, cls, args, brace, node):
        items = args.items if isinstance(args, N) else args
        if cls.ctors:
            fn = self.pick(cls.ctors, items, node)
            return self.bind_all(fn, items)
        if not items:
            return []
        if cls.base or cls.error:
            reject(node, "this class cannot be built from a list of values")
        if len(items) > len(cls.fields) or any(f.ref for f in cls.fields):
            reject(node, "wrong number of values for this class")
        cls.wants.add("aggregate")
        named = {i.name: i.e for i in items if not isinstance(i, X) and i.kind == "field"}
        out = []
        for k, f in enumerate(cls.fields):
            item = named.get(f.name) if named else items[k] if k < len(items) else None
            if item is not None:
                out.append(self.init(self.xs([item])[0], f.ty, node))
            else:
                saved = self.save(cls=cls, tmap=cls.tmap, ns=cls.ns, scope=type(self.scope)())
                out.append(self.initial(f.ty, f.node))
                self.restore(saved)
        return out

    def construct(self, ty, args, node):
        """``T(args)`` or ``T{...}``."""
        ty = plain(ty)
        name = ty.name
        brace = isinstance(args, N)
        items = args.items if brace else args
        owned, self.owner = self.owner, False
        if name == "class" and not owned and self.effect(ty):
            reject(node, "a temporary object whose destructor does something is not supported")
        if name == "class":
            cls = ty.args[0]
            if len(items) == 1 and not (not isinstance(items[0], X) and items[0].kind in ("list", "field")):
                x = self.xs(items)[0]
                if same(x.ty, ty) or (x.ty.name == "class" and x.ty.args[0].derives(cls) and not cls.ctors):
                    return X(self.init(x, ty, node), ty)
            if self.abstract(cls):
                reject(node, "an abstract class cannot be built")
            return X(f"new {cls.cs}({', '.join(self.construct_args(cls, args, brace, node))})", ty)
        if name in ("ref", "rref"):
            reject(node, "unsupported conversion")
        if name == "fn" or name in POINTERS or name == "enum" or is_num(ty) or name in ("cstr", "iter", "titer"):
            if not items:
                return X(self.default(ty, node), ty, value=0 if is_num(ty) else None, literal=is_num(ty))
            x = self.xs(items)[0]
            if x.literal and is_int(ty) and is_int(x.ty):
                return self.lit(self.fit(x.value, ty), ty)
            return X(self.init(x, ty, node, explicit=True), ty)
        if brace and name in SEQUENCES | TREES:
            return X(self.from_list(args, ty, node), ty)
        return X(self.construct_std(ty, items, node), ty)

    # -- calls -----------------------------------------------------------------------------------------------------

    def rank(self, x, p):
        """How well an argument suits a parameter: 0 exact, 1 promotion, 2 conversion, 3 built from it; None when it cannot."""
        ty, have = p.ty, x.ty
        x = x.replace(lv=True) if x.ref else x
        rref = p.node is not None and p.node.type.name == "rref"
        if p.how in ("ref", "box", "object") and not p.const and not rref and (x.const or not x.lv or x.moved or x.is_list or have.name in ("lambda", "list")):
            return None
        if rref and x.lv and not x.moved and not getattr(p, "forward", False):
            return None
        if p.how in ("ref", "box") and not p.const and not same(have, ty):
            return None
        score = self.score(x, ty)
        if score is None:
            return None
        return score + (0.1 if p.const and not rref and p.how in ("in", "object") else 0)

    def score(self, x, ty, nested=False):
        have = x.ty
        if have == NEVER:
            return 0
        if x.is_list:
            count = len(x.node.items)
            if ty.name in SEQUENCES | TREES | {"optional"}:
                return 3 if ty.name not in TREES or all(i.kind == "list" for i in x.node.items) or "map" not in ty.name else None
            if ty.name in ("pair", "tuple"):
                return 3 if count == len(ty.args) else None
            if ty.name == "class":
                cls = ty.args[0]
                if cls.ctors:
                    return 3 if any(self.viable(f, self.xs(x.node.items)) for f in cls.ctors) else None
                return 3 if count <= len(cls.fields) else None
            return 3 if count <= 1 else None
        if same(have, ty):
            return 0
        if is_num(ty):
            if is_num(have):
                return 1 if same(promoted(have), ty) or (have.name, ty.name) == ("float", "double") else 2
            if have.name == "enum" and not have.args[0].scoped:
                return 1 if ty == INT else 2
            return 2 if ty == BOOL and (have.name in POINTERS or have == CSTR) else None
        if is_text(ty):
            return 3 if have == CSTR else None
        if ty.name in POINTERS:
            if have == NULL:
                return 1
            if have.name == "carray":
                return 1 if same(have.args[0], ty.args[0]) else None
            return (2 if have.name == ty.name else 3) if have.name in POINTERS and self.derives(have, ty) and (ty.name != "ptr" or have.name == "ptr") else None
        if ty.name == "fn":
            if have.name == "lambda":
                return 3 if len(have.args[0].node.params) == len(ty.args) - 1 else None
            return 3 if have.name in ("fnset", "fn", "functor") or have == NULL or have.name == "class" and "operator()" in have.args[0].methods else None
        if ty.name == "optional":
            return 3 if have == NOPT or self.score(x, ty.args[0]) is not None else None
        if ty.name == have.name == "pair":
            return 3 if all(self.score(X("", a), b) is not None for a, b in zip(have.args, ty.args)) else None
        if self.derives(have, ty) and is_object(have):
            return 2
        if have.name in STREAMS and ty.name in ("ostream", "istream"):
            return 2
        if ty.name == "class" and not nested:   # C++ allows one conversion through a constructor, not two
            fns = [f for f in ty.args[0].ctors if "explicit" not in f.node.flags and f.params and all(q.node.default is not None for q in f.params[1:])]
            return 3 if any(self.score(x, f.params[0].ty, True) is not None for f in fns) else None
        return None

    def viable(self, fn, xs):
        params = fn.params
        if len(xs) > len(params) or any(p.node.default is None for p in params[len(xs):]):
            return None
        ranks = [self.rank(x, p) for x, p in zip(xs, params)]
        return None if any(r is None for r in ranks) else tuple(ranks) or (0,)

    def pick(self, fns, args, node, extra=None):
        """Overload resolution."""
        xs = self.xs(args)
        found = []
        for fn in fns:
            ranks = self.viable(fn, xs)
            if ranks is not None:
                found.append((ranks + (extra(fn) if extra else ()), fn))
        best = [(r, f) for r, f in found if not any(o is not f and all(a <= b for a, b in zip(q, r)) and q != r for q, o in found)]
        if len(best) > 1:
            plain_ones = [(r, f) for r, f in best if not f.node.template]
            best = plain_ones or best
        if len(best) != 1:
            name = fns[0].node.name if fns else "this"
            reject(node, f"no matching function for {'the constructor' if name == '()' else name}" if not best else f"more than one function matches {name}")
        fn = best[0][1]
        fn.needed = True
        return fn

    def bind_all(self, fn, args):
        xs = self.xs(args)
        out = [self.bind(x, p) for x, p in zip(xs, fn.params)]
        for p in fn.params[len(xs):]:
            saved = self.save(cls=fn.cls, tmap=self.names_of(fn), ns=fn.ns, scope=type(self.scope)())
            out.append(self.bind(self.lower(p.node.default), p))
            self.restore(saved)
        return out

    def bind(self, x, p):
        at = x.node or p.node
        if p.how == "object":
            if x.is_list or not self.fits(x.ty, p.ty) and not (x.ty.name in STREAMS and p.ty.name in STREAMS):
                return self.init(x, p.ty, at)
            return x.code
        if p.how == "in":
            return x.code if same(x.ty, p.ty) and not x.place else self.init(x.replace(moved=False), p.ty, at)
        if p.how == "ref":
            if x.place:
                reject(at, "a reference to a character of a string is not supported here")
            return f"ref {x.ref or x.code}"
        if p.how == "box":
            if x.lv and same(x.ty, p.ty) and not x.place:
                return self.address(x, at)
            return f"It<{self.cs(p.ty)}>.Box({self.init(x, p.ty, at)})"
        return self.init(x, p.ty, at)

    def result(self, code, fn, node):
        """The value of a call."""
        ret = self.returns(fn, node)
        if ret.name in ("ref", "rref"):
            inner = ret.args[0]
            return X(code, plain(inner), lv=True, const=fn.ret_const)
        return X(code, ret)

    def x_call(self, node):
        f = node.f
        while f.kind == "paren":
            f = f.e
        if f.kind == "name" and f.path[0][0] in ("std", "ios", "ios_base") and len(f.path) > 1:
            return self.std_call(f.path[f.path[0][0] == "std":], node.args, node)
        if f.kind == "name" and len(f.path) == 1 and self.lookup(f.path[0][0]) is None and not self.look(f.path[0][0]) \
                and not (self.cls and self.member(f.path[0][0], f)):
            xs = self.xs(node.args)
            if found := self.adl(f.path[0][0], xs, []):
                return self.call_set(X("", Ty("fnset", (tuple(found),)), name=f.path[0][0], node=f), xs, node, f.path[0][1])
        x = self.lower(f)
        if x.ty.name == "stdfn":
            return self.std_call(x.ty.args[0], node.args, node)
        if x.ty.name == "method":
            return self.method(x.obj, x.ty.args[0], node.args, node)
        if x.ty.name == "fnset":
            targs = f.path[-1][1] if f.kind == "name" else f.targs
            return self.call_set(x, node.args, node, targs)
        return self.call_value(x, self.xs(node.args), node)

    def call_set(self, x, args, node, targs=None):
        xs = self.xs(args)
        obj = x.obj
        fns, group = [], x.ty.args[0]
        for item in [*group, *(() if obj is not None or isinstance(group[0], tuple) or not hasattr(group[0], "kind") else self.adl(x.name, xs, group))]:
            fn = self.candidate(item, xs, node, targs)
            if fn is not None and fn not in fns:
                fns.append(fn)
        if not fns:
            reject(node, f"no matching function for {x.name}")
        const = obj.const if obj is not None else self.const_this()

        def fit_this(fn):
            if fn.cls is None or fn.static:
                return (0,)
            return (0 if bool(fn.node.const) == bool(const) else 0.1 if fn.node.const else 9,)
        fn = self.pick(fns, xs, node, fit_this)
        codes = ", ".join(self.bind_all(fn, xs))
        if fn.cls is None:
            return self.result(f"{self.outside_name(fn.cs)}({codes})", fn, node)
        if fn.static:
            return self.result(f"{fn.cls.cs}.{fn.cs}({codes})", fn, node)
        if fn.virtual and fn.cls is not None and self.fn is not None and (obj is None or obj.code == "this") and self.fn.node.name in ("()", "~"):
            if any(c is not fn.cls and fn.cls in c.chain() and any(m.cs == fn.cs for g in c.methods.values() for m in g) for c in self.classes.values()):
                reject(node, "calling a virtual function from a constructor or destructor is not supported when a class overrides it")
        if obj is None:
            owner = getattr(x, "owner", None)
            if owner is not None and owner is not self.cls and fn.virtual:
                return self.result(f"base.{fn.cs}({codes})", fn, node)
            return self.result(f"{'this.' if fn.cs in self.hidden_names() else ''}{fn.cs}({codes})", fn, node)
        return self.result(f"{obj.p}.{fn.cs}({codes})", fn, node)

    def adl(self, name, xs, have):
        """Functions found through the namespaces of the arguments."""
        out = []
        for x in xs:
            ty = x.ty.args[0] if x.ty.name in POINTERS else x.ty
            if ty.name == "class":
                for c in ty.args[0].chain():
                    out += [e for e in self.spaces.get(c.ns, {}).get(name, []) if e.kind == "func" and e not in have and e not in out]
            elif ty.name == "enum":
                for space in self.spaces.values():
                    out += [e for e in space.get(name, []) if e.kind == "func" and e not in have and e not in out]
        return out

    def candidate(self, item, xs, node, targs=None):
        """A declaration as a function of its own; templates are filled in from the arguments."""
        if hasattr(item, "params"):
            return item
        cls, decl = item if isinstance(item, tuple) else (None, item.node)
        if not decl.template:
            return self.function(item, None, {}) if not targs else None
        base = dict(cls.tmap) if cls else {}
        names = {p.name for p in decl.template}
        found = {}
        for p, a in zip(decl.template, targs or ()):
            found[p.name] = self.template_arg(a)
        if len(xs) > len(decl.params):
            return None
        for x, p in zip(xs, decl.params):
            if not self.unify(p.type, x, x.ty, names, found):
                return None
        for p in decl.template:
            if p.name not in found:
                if p.default is None:
                    return None
                saved = self.save(tmap={**base, **found}, ns=cls.ns if cls else item.ns)
                found[p.name] = self.template_arg(p.default)
                self.restore(saved)
        if cls is None:
            return self.function(item, None, found)
        key = id(decl), id(cls), tuple(sorted(found.items(), key=lambda kv: kv[0]))
        if key not in self.functions:
            fn = type(next(iter(self.functions.values())))(decl, cls, {**base, **found}, cls.ns, "", "static" in decl.flags, False)
            fn.cs = self.member_name(cls, decl.name, cls.used_names)
            self.functions[key] = fn
            self.signature(fn)
        return self.functions[key]

    def unify(self, pattern, x, ty, names, found):
        """Match a parameter's written type with an argument's type."""
        name = pattern.name
        if not self.uses(pattern, names - set(found)):
            return True
        if name in ("ref", "rref"):
            return self.unify(pattern.args[0], x, ty, names, found)
        if name == "?":
            path, _ = pattern.args
            word, args = path[-1]
            if len(path) == 1 and word in names and args is None:
                if word in found:
                    return True   # a second, different type is a conversion question for overload resolution
                if x is not None and x.is_list or ty.name in ("list", "null", "void"):
                    return False
                if ty.name == "lambda":
                    ty = self.lambda_type(x) or reject(x.node, "a lambda with auto parameters passed to a template is not supported")
                elif ty.name == "fnset":
                    ty = self.function_type(x)
                elif ty.name == "carray":
                    ty = self.decay(x).ty
                found[word] = plain(ty)
                return True
            if not args:
                return True
            if ty.name == "class":
                values = getattr(ty.args[0], "targs", ())
                return ty.args[0].name == word and all(self.unify_arg(a, v, names, found) for a, v in zip(args, values))
            if word == "function":
                return ty.name in ("fn", "lambda", "fnset", "functor", "class")
            if ty.name == word:
                return all(self.unify_arg(a, v, names, found) for a, v in zip(args, ty.args))
            return not any(self.uses(a, names) for a in args)
        if name == "ptr":
            if ty.name == "carray" or ty.name == "ptr":
                return self.unify(pattern.args[0], None, ty.args[0], names, found)
            return not self.uses(pattern, names)
        return True

    def unify_arg(self, a, value, names, found):
        if isinstance(a, Ty):
            return self.unify(a, None, value, names, found) if isinstance(value, Ty) else self.unify_value(a, value, names, found)
        if a.kind == "name" and len(a.path) == 1 and a.path[0][0] in names:
            found.setdefault(a.path[0][0], value)
        return True

    @staticmethod
    def unify_value(a, value, names, found):
        if a.name == "?" and a.args[0][-1][0] in names:
            found.setdefault(a.args[0][-1][0], value)
        return True

    def uses(self, ty, names):
        if isinstance(ty, N):
            return any(n.kind == "name" and n.path[0][0] in names for n in _walk(ty))
        if ty.name == "?":
            return any(n in names or any(self.uses(a, names) for a in args or ()) for n, args in ty.args[0])
        return any(self.uses(a, names) for a in ty.args if isinstance(a, (Ty, N)))

    def user_op(self, name, xs, node):
        """An overloaded operator, or None."""
        first = xs[0]
        fns = []
        if first.ty.name == "class":
            for c in reversed(first.ty.args[0].chain()):
                if group := self.members_named(c, name):
                    fns = [f for f in (self.candidate(i, xs[1:], node) for i in group) if f is not None]
                    break
        if fns:
            found = [f for f in fns if self.viable(f, xs[1:]) is not None and (f.node.const or not first.const)]
            if found:
                fn = self.pick(found, xs[1:], node, lambda f: (0 if bool(f.node.const) == bool(first.const) else 0.1,))
                self.check_op(fn, node)
                return self.result(f"{first.p}.{fn.cs}({', '.join(self.bind_all(fn, xs[1:]))})", fn, node)
        entries = [e for e in self.look(name) if e.kind == "func"]
        entries += self.adl(name, xs, entries)
        fns = [f for f in (self.candidate(e, xs, node) for e in entries) if f is not None and len(f.params) == len(xs) and self.viable(f, xs) is not None]
        if not fns:
            return None
        fn = self.pick(fns, xs, node)
        return self.result(f"{self.outside_name(fn.cs)}({', '.join(self.bind_all(fn, xs))})", fn, node)

    def outside_name(self, code):
        """A function or variable of the program itself, where a member or local may have the same name."""
        return f"Program.{code}" if self.cls is not None or code.split(".")[0] in self.hidden_names() else code

    @staticmethod
    def check_op(fn, node):
        if fn.node.name in ("operator&&", "operator||", "operator,"):
            reject(node, "an overloaded && or || is not supported")

    # -- function values and lambdas -------------------------------------------------------------------------------

    def function_type(self, x):
        group = x.ty.args[0]
        if len(group) != 1:
            reject(x.node, "the address of an overloaded function is not supported")
        fn = self.candidate(group[0], [], x.node)
        if fn is None or fn.cls is not None and not fn.static:
            reject(x.node, "a pointer to this function is not supported")
        return Ty("fn", (self.returns(fn, x.node), *(self.param_shape(p) for p in fn.params)))

    @staticmethod
    def param_shape(p):
        if p.how in ("ref", "box") and not p.const:
            return Ty("ref", (p.ty,))
        if p.how in ("in", "object", "box"):
            return Ty("ref", (Ty(p.ty.name, p.ty.args, p.const),))
        return p.ty

    def x_lambda(self, node):
        return X("", Ty("lambda", (Lambda(node, self.scope),)), node=node)

    def lambda_type(self, x):
        """The function type of a lambda, or None when its parameters are ``auto``."""
        if x.ty.name != "lambda":
            return x.ty
        node = x.ty.args[0].node
        if any(_auto(p.type) for p in node.params):
            return None
        return self.emit_lambda(x, None)[1]

    def function_value(self, x, ty, node):
        """Code of the delegate type for ``ty``."""
        if x.ty == NULL:
            return "null"
        if x.ty.name == "fn" and self.delegate(x.ty) == self.delegate(ty):
            return f"Cpp.Copy({x.code})" if x.lv and self.mutable else x.code
        if x.ty.name == "lambda":
            return self.emit_lambda(x, ty)[0]
        names = [f"a{i}" for i in range(len(ty.args) - 1)]
        args = [self.arg_x(n, t) for n, t in zip(names, ty.args[1:])]
        body = self.call_value(x, args, node)
        ret = body.code if ty.args[0] == VOID else self.init(body, ty.args[0], node)
        params = ", ".join(f"{self.fn_word(t)}{self.cs(t)} {n}" for n, t in zip(names, ty.args[1:]))
        return f"({self.delegate(ty)})(({params}) => {ret})"

    @staticmethod
    def arg_x(name, ty):
        if ty.name in ("ref", "rref"):
            return X(name, plain(ty.args[0]), lv=True, const=ty.args[0].const, moved=ty.name == "rref")
        return X(name, plain(ty), lv=False)

    def call_value(self, x, xs, node):
        """Call something that is not a plain function name."""
        name = x.ty.name
        if name == "lambda":
            ty = self.lambda_type(x) or self.emit_lambda(x, Ty("fn", (None, *(Ty("ref", (Ty(a.ty.name, a.ty.args, a.const),)) if a.lv and is_object(a.ty) else plain(a.ty)
                                                                             if a.ty != CSTR else CSTR for a in xs))))[1]
            x = X(f"({self.emit_lambda(x, ty)[0]})", ty)
            name = "fn"
        if name == "fn":
            if len(xs) != len(x.ty.args) - 1:
                reject(node, "wrong number of arguments")
            codes = []
            for a, t in zip(xs, x.ty.args[1:]):
                if self.fn_param(t):
                    if not a.lv or a.place or not same(a.ty, t.args[0]):
                        reject(node, "this argument cannot be passed by reference")
                    codes.append("ref " + a.code)
                elif t.name in ("ref", "rref") and is_object(t.args[0]) and self.fits(a.ty, t.args[0]) or self.fn_word(t) and a.lv and not a.place and same(a.ty, t.args[0]):
                    codes.append(a.code)
                else:
                    codes.append(self.init(a, t, node))
            ret = x.ty.args[0]
            if ret.name in ("ref", "rref"):
                return X(f"{x.p}({', '.join(codes)})", plain(ret.args[0]), lv=is_object(ret.args[0]), const=ret.args[0].const)
            return X(f"{x.p}({', '.join(codes)})", ret)
        if name == "fnset":
            return self.call_set(x, xs, node)
        if name == "stdfn":
            return self.std_call(x.ty.args[0], xs, node)
        if name == "functor":
            return self.binary({"less": "<", "greater": ">", "equal_to": "==", "plus": "+", "multiplies": "*"}[x.ty.args[0]], *xs, node)
        if name == "class":
            return self.user_op("operator()", [x, *xs], node) or reject(node, "this object cannot be called")
        if name == "ptr" and x.ty.args[0].name == "fn":
            return self.call_value(self.deref(x, node), xs, node)
        reject(node, f"a {self.say(x.ty)} cannot be called")

    def callback(self, x, tys, ret, node):
        """A C# lambda for an algorithm, and the type it returns. ``tys`` may hold references for elements it can change."""
        want = Ty("fn", (ret, *tys))
        if x.ty.name == "lambda":
            return self.emit_lambda(x, want, at_once=True)
        names = [f"a{i}" for i in range(len(tys))]
        xs = [self.arg_x(n, t).replace(lv=True) for n, t in zip(names, tys)]
        body = self.call_value(x, xs, node)
        ret = ret or plain(body.ty)
        code = body.code if ret == VOID else self.init(body, ret, node)
        params = ", ".join(f"{'ref ' if self.fn_param(t) else ''}{self.cs(t)} {n}" for n, t in zip(names, tys))
        return f"({params}) => {code}", Ty("fn", (ret, *tys))

    def emit_lambda(self, x, want, at_once=False):
        """C# for a lambda, and its function type. ``want`` is the type it is needed as; its result may be None."""
        source = x.ty.args[0]
        node = source.node
        if want is not None and len(want.args) - 1 != len(node.params):
            reject(node, "a lambda with another number of parameters than needed")
        saved = self.save(scope=type(self.scope)(source.scope), lines=[], depth=self.depth + 1)
        self.scope.own = set()
        held = self.captures(node, at_once)   # (new name, code of the value)
        outer = self.scope
        self.scope = type(self.scope)(outer, lam=source)
        old = source.ret, source.how, source.ret_const
        source.ret = self.resolve(node.ret) if node.ret is not None else want.args[0] if want is not None else None
        given = source.ret
        wanted = want.args[0] if want is not None else None
        params, shapes = [], []
        for i, p in enumerate(node.params):
            target = want.args[i + 1] if want is not None else None
            if _auto(p.type):
                if target is None:
                    reject(p, "cannot tell the type of this parameter")
                bare = target.args[0] if target.name in ("ref", "rref") else target
                ty = Ty("ref", (Ty(bare.name, bare.args, p.type.args[0].const or bare.const),)) if p.type.name in ("ref", "rref") else plain(bare)
            else:
                ty = self.resolve(p.type)
            target = target or ty
            shapes.append(target)
            inner = plain(ty.args[0]) if ty.name in ("ref", "rref") else plain(ty)
            given_inner = plain(target.args[0]) if target.name in ("ref", "rref") else plain(target)
            by_ref = self.fn_param(target)
            word = "" if at_once and not by_ref else self.fn_word(target)
            if p.name is None:
                params.append(f"{word}{self.cs(target)} unused{i}")
                continue
            boxed = id(p) in self.boxed
            owns = is_object(inner) and ty.name not in ("ref", "rref") and target.name in ("ref", "rref")
            if boxed and self.fn_param(ty):
                reject(p, "a reference parameter of a lambda that is kept is not supported")
            cs = self.name(p.name)
            const = ty.name == "ref" and ty.args[0].const
            if same(inner, given_inner) and not boxed and not owns and bool(by_ref) == bool(self.fn_param(ty)) and (word != "in " or ty.name == "ref"):
                params.append(f"{word}{self.cs(target)} {cs}")
            else:
                if self.fn_param(ty) and not by_ref:
                    reject(p, "this lambda needs a reference")
                raw = self.name(p.name + "_in")
                params.append(f"{word}{self.cs(target)} {raw}")
                code = self.init(X(raw, given_inner, lv=owns or bool(by_ref)), inner, p)
                self.line(f"It<{self.cs(inner)}> {cs} = It<{self.cs(inner)}>.Box({code});" if boxed else f"{self.cs(inner)} {cs} = {code};")
            self.scope.vars[p.name] = self.var(cs + (".V" if boxed else ""), inner, const=const, node=p, byref="ref" if by_ref and self.fn_param(ty) else "in" if word == "in " and not boxed else None,
                                               owned=ty.name not in ("ref", "rref"))
        self.block(node.body)
        ret = source.ret or VOID
        if ret != VOID and not _ends(node.body):
            self.line('throw new Trap("function ended without returning a value");')
        lines = self.lines
        source.ret, source.how, source.ret_const = old
        self.restore(saved)
        pad = "    " * self.depth
        only = lines[0].strip() if len(lines) == 1 and "\n" not in lines[0].strip() else ""
        if only.startswith("return ") and not only.startswith("return ref"):
            body = only[7:-1]
        elif ret == VOID and only and only.endswith(";") and not re.match(r"(return|if|for|while|ref|try|throw|checked) ?\b", only) and " = " not in re.sub(r"^[\w.@\[\]]+ = ", "", only.split("(")[0]) \
                and not re.match(r"[\w<>, ]+ [\w@]+ = ", only):
            body = only[:-1]
        else:
            body = "\n".join(["", pad + "{", *lines, pad + "}"])
        kind = Ty("fn", (ret, *shapes))
        code = f"({', '.join(params)}) =>{'' if body.startswith(chr(10)) else ' '}{body}"
        if wanted is not None and given is not wanted and not same(given, wanted):
            if wanted == VOID or any(self.fn_param(s) for s in shapes):
                reject(node, "this lambda returns another type than needed")
            names = [f"a{i}" for i in range(len(shapes))]
            call = X(f"(({self.delegate(kind)})({code}))({', '.join(names)})", given)
            code = f"({', '.join(f'{self.cs(s)} {n}' for s, n in zip(shapes, names))}) => {self.init(call, wanted, node)}"
            kind = Ty("fn", (wanted, *shapes))
        if not at_once or held:
            code = f"({self.delegate(kind)})({code})"
        while held:
            part, held = held[-4:], held[:-4]
            code = f"Cpp.With({', '.join(c for _, c in part)}, ({', '.join(n for n, _ in part)}) => {code})"
        if at_once and code.startswith("Cpp.With("):
            code += ".Invoke"
        return code, kind

    def captures(self, node, at_once):
        """Copies of what the lambda captures by value, unless nothing could tell the difference."""
        held = []
        named = {c[0]: c for c in node.captures}
        names = [c[0] for c in node.captures if not c[1] and c[0] != "this"]
        if node.default == "=":
            inner = {p.name for p in node.params}
            for n in _walk(node.body):
                if n.kind == "name" and len(n.path) == 1 and n.path[0][0] not in (*names, *named, *inner) and self.lookup(n.path[0][0]) is not None:
                    names.append(n.path[0][0])
        for name in names:
            init = named.get(name, (None, None, None))[2]
            if init is not None:
                x = self.lower(init if init.kind != "list" else init.items[0])
                if x.ty.name == "lambda":
                    x = X(self.emit_lambda(x, None)[0], self.lambda_type(x))
                ty = STRING if x.ty == CSTR else plain(x.ty)
                code = self.init(x, ty, node)
            else:
                var = self.lookup(name)
                if var is None:
                    continue
                if var.make or var.code.startswith("Program."):
                    if var.make is not None and var.ty.name != "lambda":
                        x = var.make()
                        cs = self.name(name)
                        held.append((cs, self.init(x, x.ty, node)))
                        self.scope.vars[name] = self.var(cs, plain(x.ty), const=not node.mutable, node=node)
                    continue
                same_thing = at_once or not is_object(var.ty) and (var.const or not self.changes(name))
                if same_thing and not var.byref and not node.mutable:
                    continue
                ty = plain(var.ty)
                code = self.copy_of(var.code, ty, node)
            if node.mutable and is_object(ty):
                reject(node, "a mutable lambda with a copy of an object is not supported")
            cs = self.name(name)
            held.append((cs, code))
            boxed = id(node) in self.boxed
            if boxed:
                reject(node, "the address of a captured copy is not supported")
            self.scope.vars[name] = self.var(cs, ty, const=not node.mutable, node=node)
        return held

    def lookup(self, name):
        scope = self.scope
        while scope is not None:
            if name in scope.vars:
                return scope.vars[name]
            scope = scope.parent
        return None

    def var(self, *args, **more):
        return self.Var(*args, **more)

    def changes(self, name):
        """Whether a variable of this function is ever given another value."""
        for n in _walk(self.fn.node) if self.fn is not None else ():
            if n.kind == "assign" and _base(n.a) == name or n.kind in ("un", "post") and n.op in ("++", "--", "&") and _base(n.e) == name:
                return True
            if n.kind == "call" and any(_base(a) == name for a in n.args) or n.kind == "bin" and n.op == ">>" and _base(n.b) == name:
                return True
            if n.kind == "var" and n.name == name and n.init is None:
                return True
            if n.kind == "var" and n.type.name == "ref" and isinstance(n.init, N) and _base(n.init) == name:
                return True
        return False


def _level(code):
    """The level of a condition: looks at the loosest operator outside brackets."""
    level = level_of(code)
    if level != 1:
        return level
    text = _outside(code)
    for op, n in (("=>", 1), ("?", 2), (" || ", 3), (" && ", 4), (" | ", 5), (" ^ ", 6), (" & ", 7), (" == ", 8), (" != ", 8), (" < ", 9), (" > ", 9), (" <= ", 9), (" >= ", 9)):
        if op in text:
            return n
    return 1


def _walk(node):
    if isinstance(node, N):
        yield node
        for value in list(node.__dict__.values()):
            yield from _walk(value)
    elif isinstance(node, (list, tuple)):
        for item in node:
            yield from _walk(item)


def _base(node):
    while node.kind in ("mem", "idx", "paren"):
        node = node.e
    return node.path[0][0] if node.kind == "name" and len(node.path) == 1 else None


def _called(node):
    f = node.f
    return f.name if f.kind == "mem" else f.path[-1][0] if f.kind == "name" else None


def _auto(ty):
    return ty.name == "auto" or ty.name in ("ref", "rref", "ptr") and _auto(ty.args[0])


def _ends(node):
    from .lower import _leaves
    return _leaves(node)
