"""C integer conversions and byte-oriented declarators for the Rust emitter."""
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


def function_name(name):
    if name == "main":
        return "c_main"
    return "r#" + name if name in _RUST_KEYWORDS else name


@dataclass(frozen=True, slots=True)
class Value:
    code: str
    ty: str

    def cast(self, ty):
        if self.ty == ty:
            return self.code
        if self.ty == "()" or ty == "()":
            raise ValueError("void expression used as a value")
        return f"({self.code} as {ty})"


@dataclass(frozen=True, slots=True)
class Pointer:
    base: str
    offset: str
    item: str

    def add(self, delta):
        if delta == "0isize":
            return self
        if self.offset == "0isize":
            return Pointer(self.base, delta, self.item)
        return Pointer(self.base, f"({self.offset} + {delta})", self.item)

    def index(self):
        if self.offset == "0isize":
            return "0"
        return f"({self.offset} as usize)"


_TYPE = {
    "int": "i32", "signed": "i32", "signed int": "i32", "int32_t": "i32",
    "unsigned": "u32", "unsigned int": "u32", "uint32_t": "u32",
    "char": "i8", "signed char": "i8", "unsigned char": "u8",
    "int8_t": "i8", "uint8_t": "u8", "void": "()",
    "short": "i16", "short int": "i16", "unsigned short": "u16",
    "unsigned short int": "u16", "int16_t": "i16", "uint16_t": "u16",
    "long long": "i64", "long long int": "i64", "int64_t": "i64",
    "unsigned long long": "u64", "unsigned long long int": "u64",
    "uint64_t": "u64", "size_t": "u64",
}


def kind(node):
    if set(getattr(node, "quals", ())) - {"const", "restrict"}:
        reject(node, "volatile and atomic types require a memory model")
    if isinstance(node, (c.PtrDecl, c.ArrayDecl)):
        item = kind(node.type)
        if item in ("i8", "u8"):
            return item + "*"
        reject(node, "only single-level byte pointers are supported")
    if isinstance(node, c.TypeDecl) and isinstance(node.type, c.IdentifierType):
        name = " ".join(node.type.names)
        if name in _TYPE:
            return _TYPE[name]
    reject(node, "unsupported C declarator or type")


def arguments(decl):
    params = decl.type.args.params if decl.type.args else []
    if len(params) == 1 and isinstance(params[0], c.Typename) and kind(params[0].type) == "()":
        return []
    if any(not isinstance(p, (c.Decl, c.Typename)) for p in params):
        reject(decl, "variadic or old-style function")
    return params


def promote(ty):
    return "i32" if ty in ("i8", "u8", "i16", "u16") else ty


def common(left, right):
    # Narrow values promote to int. A wider signed integer represents all
    # values of a narrower unsigned integer in the supported data model.
    order = ("i32", "u32", "i64", "u64")
    return max(promote(left), promote(right), key=order.index)


def magnitude(node):
    text = re.sub("[uUlL]+$", "", node.value)
    if not re.fullmatch("0[xX][0-9a-fA-F]+|0[0-7]*|[1-9][0-9]*", text):
        reject(node, "expected an integer constant")
    return int(text, 8 if re.fullmatch(r"0[0-7]*", text) else 0)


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
