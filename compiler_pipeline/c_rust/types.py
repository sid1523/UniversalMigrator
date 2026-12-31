"""C scalar, struct, enum and pointer types for the safe Rust emitter."""
import re
from dataclasses import dataclass, replace
from math import prod
from typing import NoReturn

from pycparser import c_ast as c


def reject(node, reason) -> NoReturn:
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


def is_handle(ty):
    """A pointer to a node of a linked structure: a slot number in that struct's heap."""
    return ty.startswith("h:")


def is_fn(ty):
    return ty.startswith("fn#")


class Structs(dict):
    """Struct definitions by name, with the structs that point to each other and the function pointer types."""

    def __init__(self):
        super().__init__()
        self.handles = set()
        self.fns = []

    def fn_type(self, ret, params):
        if (ret, params) not in self.fns:
            self.fns.append((ret, params))
        return f"fn#{self.fns.index((ret, params))}"

    def copies(self, ty):
        """Whether C's plain copy of the value is a Rust copy: not when it owns a block."""
        return not is_struct(ty) or all(f.own is None and self.copies(f.ty) for f in self[struct_name(ty)].fields)


def rust_type(ty):
    if ty == "text":
        return "&'static [u8]"
    if is_handle(ty):
        return "isize"
    if is_fn(ty):
        return "Fn" + ty[3:]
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
    dims: tuple = ()
    own: str | None = None

    @property
    def rust(self):
        if self.own:
            return f"c_rt::HeapBuf<{cell(self.own)}>"
        return cell(self.ty) if self.array_len is not None else rust_type(self.ty)

    @property
    def default(self):
        if self.own:
            return "c_rt::HeapBuf::null()"
        return default_expr(self.ty) if self.array_len is None else filled(cell(self.ty), self.array_len, self.ty)


@dataclass(frozen=True, slots=True)
class StructDef:
    name: str
    fields: tuple[StructField, ...]

    def field(self, name):
        for f in self.fields:
            if f.name == name:
                return f
        return None


def cell(ty):
    """Rust type of an element in memory: every char is a byte."""
    return "u8" if ty == "i8" else rust_type(ty)


def type_layout(ty, structs=None):
    """Size and alignment of a C type on the 64-bit targets both programs run on."""
    if ty in _SCALAR_BYTES:
        return _SCALAR_BYTES[ty], _SCALAR_BYTES[ty]
    if ty == "text" or ty.endswith("*") or is_handle(ty) or is_fn(ty):
        return 8, 8
    if is_struct(ty) and structs is not None and struct_name(ty) in structs:
        total, widest = 0, 1
        for f in structs[struct_name(ty)].fields:
            size, align = (8, 8) if f.own else type_layout(f.ty, structs)
            total = -(-total // align) * align + size * (1 if f.array_len is None else f.array_len)
            widest = max(widest, align)
        return -(-total // widest) * widest, widest
    return None


def type_size(ty, structs=None):
    layout = type_layout(ty, structs)
    return layout and layout[0]


def default_expr(ty):
    if ty == "bool":
        return "false"
    if ty in _FLOAT_TYPES:
        return f"0.0{ty}"
    if ty in _INT_TYPES:
        return f"0{ty}"
    if ty == "text":
        return "&[]"
    if is_handle(ty):
        return "-1isize"
    if is_fn(ty):
        return "None"
    return "Default::default()"


def filled(rust, count, ty):
    """An array of ``count`` zero values."""
    zero = default_expr("u8" if ty == "i8" else ty)
    return f"std::array::from_fn(|_| {zero})" if is_struct(ty) else f"[{zero}; {count}]"


@dataclass(frozen=True, slots=True)
class Value:
    code: str
    ty: str

    def cast(self, ty):
        if self.ty == ty:
            return self.code
        if self.ty == "()" or ty == "()":
            raise ValueError("void expression used as a value")
        if is_handle(ty) and self.code == "0i32":
            return "-1isize"
        if is_fn(ty) and self.code == "0i32":
            return "None"
        if any(is_struct(t) or is_handle(t) or is_fn(t) for t in (self.ty, ty)):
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
    dims: tuple = ()       # sizes of the rows this points to, for an array of arrays
    row: bool = False      # a whole row, not one of its elements
    static: bool = False   # memory that lives as long as the program

    def __post_init__(self):
        if not self.elem:
            val = "u8" if self.item in ("i8", "u8") else self.item
            object.__setattr__(self, "elem", val)

    @property
    def stride(self):
        return prod(self.dims)

    def add(self, delta):
        if delta == "0isize":
            return self
        if self.single:
            raise ValueError("cannot do pointer arithmetic on a single-struct reference")
        return replace(self, offset=delta if self.offset == "0isize" else f"({self.offset} + {delta})")

    def index(self):
        # A null or moved block is empty, so its elements need no test of their own.
        offset = self.offset.replace(f"{self.base}.at()", "0isize").replace(f"c_rt::text_at({self.base})", "0isize")
        return "0" if offset == "0isize" else f"({offset} as usize)"

    def slot(self):
        """The element as a Rust place."""
        if self.base.startswith("heap_") and self.base.isidentifier():
            return f"{self.base}[{self.offset}]"
        if self.single:
            return f"(*{self.base})" if self.base.startswith("buf_") and self.base.isidentifier() else self.base
        return f"{self.base}[{self.index()}]"

    def elem_rust(self):
        return cell(self.elem)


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
    "time_t": "i64", "clock_t": "i64", "off_t": "i64", "pid_t": "i32", "mode_t": "u32", "sig_atomic_t": "i32",
    "ptrdiff_t": "i64", "ssize_t": "i64", "intptr_t": "i64", "uintptr_t": "u64",
    "bool": "bool", "_Bool": "bool",
    "float": "f32", "double": "f64",
}


def kind(node, *, typedefs=None, structs=None, enums=None):
    if set(getattr(node, "quals", ())) - {"const", "restrict"}:
        reject(node, "volatile and atomic types require a memory model")
    names = {"typedefs": typedefs, "structs": structs, "enums": enums}
    if isinstance(node, (c.PtrDecl, c.ArrayDecl)):
        inner = node.type
        if isinstance(inner, c.FuncDecl):
            if not isinstance(structs, Structs):   # checks of other routes hand in a plain dict
                reject(node, "function pointers are not supported")
            ret = kind(inner.type, **names)
            params = tuple(kind(p.type, **names) for p in parameters(inner, node, **names))
            if ret.endswith("*") or any(p.endswith("**") or p == "()" for p in params):
                reject(node, "unsupported function pointer signature")
            return structs.fn_type(ret, params)
        while isinstance(inner, c.ArrayDecl):  # rows of a multi-dimensional array are stored one after another
            inner = inner.type
        item = kind(inner, **names)
        if item == "()":
            reject(node, "void pointers are not supported")
        if item.endswith("**"):
            reject(node, "multi-level pointers are not supported")
        if item.endswith("*"):
            if isinstance(node, c.ArrayDecl):
                if item == "i8*":
                    return "text*"
                reject(node, "arrays of pointers are not supported")
            return item + "*"
        if isinstance(node, c.PtrDecl) and is_struct(item) and struct_name(item) in getattr(structs, "handles", ()):
            return "h:" + struct_name(item)
        return item + "*"
    if isinstance(node, c.TypeDecl):
        inner = node.type
        if isinstance(inner, c.Struct):
            if inner.name and (structs is None or inner.name in structs or inner.name in getattr(structs, "handles", ())):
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
            if name in ("FILE", "va_list"):
                reject(node, "files (FILE *) are not supported" if name == "FILE" else "variable arguments (va_list) are not supported")
    reject(node, "unsupported C declarator or type")


def row_dims(node, enums=None, consts=None):
    """Lengths of the inner arrays of what ``node`` points to: ``int a[3][4]`` gives ``(4,)``."""
    dims = []
    inner = node.type
    while isinstance(inner, c.ArrayDecl):
        dims.append(const_int(inner.dim, enums, consts))
        inner = inner.type
    return tuple(dims)


def parameters(func, node, **names):
    params = func.args.params if func.args else []
    if len(params) == 1 and isinstance(params[0], c.Typename) and kind(params[0].type, **names) == "()":
        return []
    if any(not isinstance(p, (c.Decl, c.Typename)) for p in params):
        reject(node, "variadic or old-style function")
    return params


def arguments(decl, *, typedefs=None, structs=None, enums=None):
    return parameters(decl.type, decl, typedefs=typedefs, structs=structs, enums=enums)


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
