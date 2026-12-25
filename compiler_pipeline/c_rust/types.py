"""C scalar, struct, enum and pointer types for the safe Rust emitter."""
from dataclasses import dataclass
import re

from pycparser import c_ast as c


def reject(node, reason):
    raise ValueError(f"{getattr(node, 'coord', None) or 'C input'}: {reason}")


_RUST_KEYWORDS = frozenset("""
as async await break const continue crate dyn else enum extern false fn for if impl in let loop
match mod move mut pub ref return self Self static struct super trait true type unsafe use where
while abstract become box do final macro override priv typeof unsized virtual yield try
""".split())

_INT_TYPES = frozenset(("i8", "u8", "i16", "u16", "i32", "u32", "i64", "u64"))
_FLOAT_TYPES = frozenset(("f32", "f64"))
_SCALAR_BYTES = {
    "bool": 1, "i8": 1, "u8": 1, "i16": 2, "u16": 2,
    "i32": 4, "u32": 4, "i64": 8, "u64": 8,
    "f32": 4, "f64": 8,
}


def rust_ident(name):
    return "r#" + name if name in _RUST_KEYWORDS else name


def function_name(name):
    if name == "main":
        return "c_main"
    return rust_ident(name)


def is_int(ty):
    return ty in _INT_TYPES


def is_float(ty):
    return ty in _FLOAT_TYPES


def is_bool(ty):
    return ty == "bool"


def is_struct(ty):
    return ty.startswith("struct:")


def struct_name(ty):
    return ty.split(":", 1)[1] if is_struct(ty) else ty


def rust_type(ty):
    if is_struct(ty):
        return rust_ident(struct_name(ty))
    if ty.endswith("*"):
        item = ty[:-1]
        elem = "u8" if item in ("i8", "u8") else rust_type(item)
        return f"[{elem}]"
    return ty


@dataclass(frozen=True, slots=True)
class StructField:
    name: str
    ty: str
    array_len: int | None = None


@dataclass(frozen=True, slots=True)
class StructDef:
    name: str
    fields: tuple[StructField, ...]

    def field(self, name):
        for f in self.fields:
            if f.name == name:
                return f
        return None


def type_size(ty, structs=None):
    if ty in _SCALAR_BYTES:
        return _SCALAR_BYTES[ty]
    if is_struct(ty) and structs is not None:
        sdef = structs.get(struct_name(ty))
        if sdef is not None:
            total = 0
            for f in sdef.fields:
                count = f.array_len if f.array_len is not None else 1
                total += type_size(f.ty, structs) * count
            return max(1, total)
    return None


def default_expr(ty):
    if ty == "bool":
        return "false"
    if ty in _FLOAT_TYPES:
        return f"0.0{ty}"
    if ty in _INT_TYPES:
        return f"0{ty}"
    return "Default::default()"


@dataclass(frozen=True, slots=True)
class Value:
    code: str
    ty: str

    def cast(self, ty):
        if self.ty == ty:
            return self.code
        if self.ty == "()" or ty == "()":
            raise ValueError("void expression used as a value")
        if is_struct(self.ty) or is_struct(ty):
            raise ValueError(f"cannot cast between {self.ty} and {ty}")
        if self.ty == "bool" and is_int(ty):
            return f"({self.code} as {ty})"
        if self.ty == "bool" and is_float(ty):
            return f"(({self.code} as i32) as {ty})"
        if is_int(self.ty) and ty == "bool":
            return f"({self.code} != 0)"
        if is_float(self.ty) and ty == "bool":
            return f"({self.code} != 0.0)"
        return f"({self.code} as {ty})"


@dataclass(frozen=True, slots=True)
class Pointer:
    base: str
    offset: str
    item: str
    elem: str = ""
    single: bool = False

    def __post_init__(self):
        if not self.elem:
            val = "u8" if self.item in ("i8", "u8") else self.item
            object.__setattr__(self, "elem", val)

    def add(self, delta):
        if self.single:
            raise ValueError("cannot do pointer arithmetic on a single-struct reference")
        if delta == "0isize":
            return self
        if self.offset == "0isize":
            return Pointer(self.base, delta, self.item, self.elem, self.single)
        return Pointer(self.base, f"({self.offset} + {delta})", self.item, self.elem, self.single)

    def index(self):
        if self.offset == "0isize":
            return "0"
        return f"({self.offset} as usize)"

    def elem_rust(self):
        return rust_type(self.elem)


_TYPE = {
    "int": "i32", "signed": "i32", "signed int": "i32", "int32_t": "i32",
    "unsigned": "u32", "unsigned int": "u32", "uint32_t": "u32",
    "char": "i8", "signed char": "i8", "unsigned char": "u8",
    "int8_t": "i8", "uint8_t": "u8", "void": "()",
    "short": "i16", "short int": "i16", "signed short": "i16", "signed short int": "i16",
    "unsigned short": "u16", "unsigned short int": "u16",
    "int16_t": "i16", "uint16_t": "u16",
    "long long": "i64", "long long int": "i64", "signed long long": "i64",
    "signed long long int": "i64", "int64_t": "i64",
    "unsigned long long": "u64", "unsigned long long int": "u64",
    "uint64_t": "u64", "size_t": "u64",
    "ptrdiff_t": "i64", "ssize_t": "i64", "intptr_t": "i64", "uintptr_t": "u64",
    "bool": "bool", "_Bool": "bool",
    "float": "f32", "double": "f64",
}


def kind(node, *, typedefs=None, structs=None, enums=None):
    if set(getattr(node, "quals", ())) - {"const", "restrict"}:
        reject(node, "volatile and atomic types require a memory model")
    if isinstance(node, (c.PtrDecl, c.ArrayDecl)):
        if isinstance(node.type, c.FuncDecl):
            reject(node, "function pointers are not supported")
        item = kind(node.type, typedefs=typedefs, structs=structs, enums=enums)
        if item.endswith("*"):
            reject(node, "multi-level pointers are not supported")
        if item == "()":
            reject(node, "void pointers are not supported")
        return item + "*"
    if isinstance(node, c.TypeDecl):
        inner = node.type
        if isinstance(inner, c.Struct):
            if inner.name and (structs is None or inner.name in structs):
                return f"struct:{inner.name}"
            reject(node, f"unknown struct {inner.name or '<anonymous>'}")
        if isinstance(inner, c.Enum):
            if inner.name and (enums is None or inner.name in enums):
                return "i32"
            if inner.values is not None:
                return "i32"
            reject(node, f"unknown enum {inner.name or '<anonymous>'}")
        if isinstance(inner, c.IdentifierType):
            name = " ".join(inner.names)
            if name in _TYPE:
                return _TYPE[name]
            if typedefs and name in typedefs:
                return typedefs[name]
    reject(node, "unsupported C declarator or type")


def arguments(decl, *, typedefs=None, structs=None, enums=None):
    params = decl.type.args.params if decl.type.args else []
    if len(params) == 1 and isinstance(params[0], c.Typename) and kind(
        params[0].type, typedefs=typedefs, structs=structs, enums=enums
    ) == "()":
        return []
    if any(not isinstance(p, (c.Decl, c.Typename)) for p in params):
        reject(decl, "variadic or old-style function")
    return params


def promote(ty):
    return "i32" if ty in ("bool", "i8", "u8", "i16", "u16") else ty


def common(left, right):
    if left == "f64" or right == "f64":
        return "f64"
    if left == "f32" or right == "f32":
        return "f32"
    order = ("i32", "u32", "i64", "u64")
    return max(promote(left), promote(right), key=order.index)


def magnitude(node):
    text = re.sub("[uUlL]+$", "", node.value)
    if not re.fullmatch("0[xX][0-9a-fA-F]+|0[bB][01]+|0[0-7]*|[1-9][0-9]*", text):
        reject(node, "expected an integer constant")
    if text.lower().startswith("0b"):
        return int(text, 2)
    return int(text, 8 if re.fullmatch(r"0[0-7]*", text) else 0)


def const_int(node, enums=None, consts=None):
    """Evaluate a compile-time integer constant expression."""
    if isinstance(node, c.Constant):
        if node.type == "char":
            raw = literal(node)
            if len(raw) != 1:
                reject(node, "multi-character constant")
            return raw[0] if raw[0] < 128 else raw[0] - 256
        return magnitude(node)
    if isinstance(node, c.ID):
        if enums and node.name in enums:
            return enums[node.name]
        if consts and node.name in consts:
            ty, val = consts[node.name]
            if is_int(ty) or ty == "bool":
                return int(val)
        reject(node, f"expected a compile-time integer constant, got {node.name}")
    if isinstance(node, c.Cast):
        return const_int(node.expr, enums, consts)
    if isinstance(node, c.UnaryOp):
        v = const_int(node.expr, enums, consts)
        if node.op == "+":
            return v
        if node.op == "-":
            return -v
        if node.op == "~":
            return ~v
        if node.op == "!":
            return 0 if v else 1
    if isinstance(node, c.BinaryOp):
        a = const_int(node.left, enums, consts)
        b = const_int(node.right, enums, consts)
        ops = {
            "+": lambda x, y: x + y, "-": lambda x, y: x - y,
            "*": lambda x, y: x * y,
            "/": lambda x, y: int(x / y) if y else reject(node, "division by zero in constant"),
            "%": lambda x, y: x - int(x / y) * y if y else reject(node, "modulo by zero in constant"),
            "<<": lambda x, y: x << y, ">>": lambda x, y: x >> y,
            "&": lambda x, y: x & y, "|": lambda x, y: x | y, "^": lambda x, y: x ^ y,
            "==": lambda x, y: int(x == y), "!=": lambda x, y: int(x != y),
            "<": lambda x, y: int(x < y), "<=": lambda x, y: int(x <= y),
            ">": lambda x, y: int(x > y), ">=": lambda x, y: int(x >= y),
            "&&": lambda x, y: int(bool(x and y)), "||": lambda x, y: int(bool(x or y)),
        }
        if node.op in ops:
            return ops[node.op](a, b)
    if isinstance(node, c.TernaryOp):
        cond = const_int(node.cond, enums, consts)
        return const_int(node.iftrue if cond else node.iffalse, enums, consts)
    reject(node, f"unsupported constant expression {type(node).__name__}")


def floating(node):
    text = node.value
    suffix = text[len(text.rstrip("fFlL")):].lower()
    if "l" in suffix:
        reject(node, "platform-dependent long double literal")
    raw = text[:len(text) - len(suffix)]
    if raw.startswith("."):
        raw = "0" + raw
    if raw.endswith("."):
        raw = raw + "0"
    if "." not in raw and "e" not in raw.lower():
        raw = raw + ".0"
    ty = "f32" if "f" in suffix else "f64"
    return Value(f"{raw}{ty}", ty)


def integer(node):
    if node.type == "char":
        raw = literal(node)
        if len(raw) != 1:
            reject(node, "multi-character constant")
        return Value(f"({raw[0]}u8 as i8 as i32)", "i32")
    number = magnitude(node)
    text = node.value
    suffix = text[len(text.rstrip("uUlL")):].lower()
    if suffix.count("l") == 1:
        reject(node, "platform-dependent long literal")
    unsigned = "u" in suffix
    wide = "ll" in suffix
    if not wide and number < 2**31 and not unsigned:
        ty = "i32"
    elif not wide and number < 2**32 and (unsigned or text.startswith("0")):
        ty = "u32"
    elif not unsigned and number < 2**63:
        ty = "i64"
    elif number < 2**64 and (unsigned or text.startswith("0")):
        ty = "u64"
    else:
        reject(node, "integer literal outside supported widths")
    return Value(f"{number}{ty}", ty)


_ESCAPES = dict(zip("abfnrtv\\'\"?", b"\a\b\f\n\r\t\v\\'\"?", strict=True))


def literal(node):
    """Decode ordinary C string/character literals, including octal table bytes."""
    if not isinstance(node, c.Constant) or node.value[0] not in "'\"":
        reject(node, "expected a narrow literal")
    text = node.value[1:-1]
    data = bytearray()
    i = 0
    while i < len(text):
        ch = text[i]
        i += 1
        if ch != "\\":
            data.extend(ch.encode("utf-8"))
            continue
        if i < len(text) and text[i] in _ESCAPES:
            data.append(_ESCAPES[text[i]])
            i += 1
            continue
        match = re.compile(r"x[0-9a-fA-F]+|[0-7]{1,3}").match(text, i)
        if not match:
            reject(node, "unsupported byte escape")
        token = match.group()
        data.append(int(token[1:], 16) if token.startswith("x") else int(token, 8))
        i = match.end()
    return bytes(data)


def byte_string(raw):
    body = "".join(chr(b) if 32 <= b < 127 and b not in (34, 92) else f"\\x{b:02x}" for b in raw)
    return f'b"{body}\\0"'
