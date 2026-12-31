"""C to safe Rust over one array of bytes: every pointer is an address in it, laid out as the C compiler lays it out.

This is the mode for programs that the typed translation refuses because they look at memory in more than one way:
pointers to pointers, unions, one ``void *`` for several types, allocators, variable arguments, ``goto``.
"""
import math
import os
import re
import struct as pack
from dataclasses import dataclass, field
from pathlib import Path

from pycparser import c_ast as c
from pycparser import c_parser

from . import HOST_LONG
from .program import walk
from .types import literal, reject, rust_ident

_RUNTIMES = Path(__file__).with_name("runtime")
BASE, FUNCTIONS, FILES = 4096, 1 << 40, 1 << 41


# -- types ---------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Num:
    rust: str      # i8 .. u64, f32, f64
    bits: int
    signed: bool = True
    boolean: bool = False
    odd: bool = False        # the value of a bit field wider than an int: gcc calculates with just its bits

    @property
    def size(self):
        return self.bits // 8

    align = size

    @property
    def real(self):
        return self.rust[0] == "f"


@dataclass(frozen=True, slots=True)
class Void:
    size = 1
    align = 1
    rust = "()"


@dataclass(frozen=True, slots=True)
class Ptr:
    to: object
    size = 8
    align = 8
    rust = "u64"


@dataclass(frozen=True, slots=True)
class Arr:
    of: object
    count: int | None

    @property
    def size(self):
        return self.of.size * (self.count or 0)

    @property
    def align(self):
        return self.of.align


@dataclass(eq=False, slots=True)
class Rec:
    name: str
    union: bool
    fields: dict = field(default_factory=dict)    # name -> (offset, type), those of anonymous members included
    members: list = field(default_factory=list)   # (offset, type, names) in order, an anonymous member as one
    size: int = 0
    align: int = 1
    complete: bool = False
    rust = "u64"


@dataclass(frozen=True, slots=True)
class Bits:
    """A field of some bits inside a number. Its value is an int, or an unsigned int when it needs all 32 bits."""

    of: Num
    shift: int
    width: int

    @property
    def size(self):
        return self.of.size

    align = size

    @property
    def value(self):
        if self.width > 32:
            return Num(self.of.rust, 64, self.of.signed, odd=True)
        return I32 if self.of.signed or self.width < 32 else U32


@dataclass(frozen=True, slots=True)
class Fn:
    ret: object
    params: tuple
    variadic: bool = False
    size = 1
    align = 1

    @property
    def signature(self):
        ret = "" if isinstance(self.ret, (Void, Rec)) else f" -> {self.ret.rust}"
        params = ["&mut Mem"] + (["u64"] if isinstance(self.ret, Rec) else []) + [p.rust for p in self.params] + (["u64"] if self.variadic else [])
        return f"fn({', '.join(params)}){ret}"


I8, U8, I16, U16 = Num("i8", 8), Num("u8", 8, False), Num("i16", 16), Num("u16", 16, False)
I32, U32, I64, U64 = Num("i32", 32), Num("u32", 32, False), Num("i64", 64), Num("u64", 64, False)
F32, F64, BOOL, VOID = Num("f32", 32), Num("f64", 64), Num("u8", 8, False, True), Void()
TEXT, ANY = Ptr(I8), Ptr(VOID)

_WORDS = {
    "char": I8, "signed char": I8, "unsigned char": U8, "short": I16, "unsigned short": U16, "int": I32, "unsigned": U32,
    "long long": I64, "unsigned long long": U64, "float": F32, "double": F64, "void": VOID, "_Bool": BOOL,
}
_FIXED = """
typedef signed char int8_t; typedef unsigned char uint8_t; typedef short int16_t; typedef unsigned short uint16_t;
typedef int int32_t; typedef unsigned int uint32_t; typedef long long int64_t; typedef unsigned long long uint64_t;
typedef signed char int_least8_t; typedef unsigned char uint_least8_t; typedef short int_least16_t; typedef unsigned short uint_least16_t;
typedef int int_least32_t; typedef unsigned int uint_least32_t; typedef long long int_least64_t; typedef unsigned long long uint_least64_t;
typedef unsigned long long size_t; typedef long long ptrdiff_t; typedef long long ssize_t; typedef long long intptr_t;
typedef unsigned long long uintptr_t; typedef long long intmax_t; typedef unsigned long long uintmax_t; typedef _Bool bool;
typedef unsigned short wchar_t; typedef long long time_t; typedef long long clock_t; typedef long long off_t; typedef int pid_t;
typedef unsigned int mode_t; typedef int sig_atomic_t; typedef struct __um_file { long long id; } FILE; typedef char *va_list;
struct lconv { char *decimal_point; char *thousands_sep; };
""".replace("\n", " ")

# name: result and parameters. p text or any pointer, i int, I long long, u unsigned, U size_t, d double, f float,
# l long, L unsigned long, v nothing, . variable arguments
_LIBRARY = {
    **{n: "i:i" for n in ("isdigit", "isxdigit", "isalpha", "isalnum", "isspace", "isupper", "islower", "isprint", "isgraph", "iscntrl", "ispunct", "isblank", "tolower", "toupper")},
    **{n: "d:d" for n in ("fabs", "sqrt", "floor", "ceil", "round", "trunc", "sin", "cos", "tan", "exp", "log", "log2", "log10", "asin", "acos", "atan", "sinh", "cosh", "tanh", "cbrt", "expm1", "log1p")},
    **{n: "f:f" for n in ("fabsf", "sqrtf", "floorf", "ceilf", "roundf", "truncf", "sinf", "cosf", "tanf", "expf", "logf", "log2f", "log10f", "asinf", "acosf", "atanf")},
    **{n: "d:dd" for n in ("fmin", "fmax", "pow", "hypot", "atan2", "copysign", "fmod")},
    **{n: "f:ff" for n in ("fminf", "fmaxf", "powf", "hypotf", "atan2f", "copysignf", "fmodf")},
    "__builtin_bswap16": "h:h", "__builtin_bswap32": "u:u", "__builtin_bswap64": "K:K", "__builtin_clz": "i:u", "__builtin_ctz": "i:u",
    "__builtin_popcount": "i:u", "__builtin_clzll": "i:K", "__builtin_ctzll": "i:K", "__builtin_popcountll": "i:K", "perror": "v:c",
    "ldexp": "d:di", "abs": "i:i", "llabs": "I:I", "labs": "l:l",
    "memcpy": "p:ppU", "memmove": "p:ppU", "memset": "p:piU", "memcmp": "i:ppU", "memchr": "p:piU",
    "strlen": "U:c", "strnlen": "U:cU", "strcmp": "i:cc", "strncmp": "i:ccU", "strcasecmp": "i:cc", "strncasecmp": "i:ccU",
    "strcpy": "c:cc", "strncpy": "c:ccU", "strcat": "c:cc", "strncat": "c:ccU", "strchr": "c:ci", "strrchr": "c:ci",
    "strstr": "c:cc", "strspn": "U:cc", "strcspn": "U:cc", "strpbrk": "c:cc", "strdup": "c:c",
    "malloc": "p:U", "calloc": "p:UU", "realloc": "p:pU", "free": "v:p", "exit": "v:i", "abort": "v:",
    "atoi": "i:c", "atoll": "I:c", "atol": "l:c", "atof": "d:c", "strtod": "d:cp", "strtoll": "I:cpi", "strtoull": "K:cpi", "strtol": "l:cpi", "strtoul": "L:cpi",
    "srand": "v:u", "rand": "i:", "time": "I:p", "clock": "I:",
    "qsort": "v:pUUp", "bsearch": "p:ppUUp",
    "printf": "i:c.", "fprintf": "i:pc.", "sprintf": "i:cc.", "snprintf": "i:cUc.",
    "vprintf": "i:cc", "vfprintf": "i:pcc", "vsprintf": "i:ccc", "vsnprintf": "i:cUcc",
    "sscanf": "i:cc.", "fscanf": "i:pc.", "scanf": "i:c.", "putchar": "i:i", "puts": "i:c",
    "fopen": "p:cc", "fclose": "i:p", "fflush": "i:p", "fgetc": "i:p", "getc": "i:p", "getchar": "i:", "ungetc": "i:ip",
    "fputc": "i:ip", "putc": "i:ip", "fputs": "i:cp", "fgets": "c:cip", "fread": "U:pUUp", "fwrite": "U:pUUp",
    "fseek": "i:pli", "ftell": "l:p", "rewind": "v:p", "feof": "i:p", "ferror": "i:p", "clearerr": "v:p", "remove": "i:c",
}
_ALIAS = {"getc": "fgetc", "putc": "fputc", "vprintf": "printf", "vfprintf": "fprintf", "vsprintf": "sprintf", "vsnprintf": "snprintf"}
_REAL = {"fabs": "abs", "log": "ln", "expm1": "exp_m1", "log1p": "ln_1p", "fmin": "min", "fmax": "max", "pow": "powf"}
_CTYPE = {
    "isdigit": "48..=57", "isxdigit": "48..=57 | 65..=70 | 97..=102", "isalpha": "65..=90 | 97..=122", "isalnum": "48..=57 | 65..=90 | 97..=122",
    "isspace": "9..=13 | 32", "isupper": "65..=90", "islower": "97..=122", "isprint": "32..=126", "isgraph": "33..=126", "iscntrl": "0..=31 | 127",
    "ispunct": "33..=47 | 58..=64 | 91..=96 | 123..=126", "isblank": "9 | 32",
}
_SETS_ERRNO = {"sqrt", "exp", "log", "log2", "log10", "asin", "acos", "sinh", "cosh", "expm1", "log1p", "pow", "hypot", "atan2"}
_USES = re.compile(r"\{|\(m[,)]|\bm\.(?!r[uf]?\d+\()")     # changes the memory, or may


@dataclass(slots=True)
class Thing:
    """What a name stands for."""

    kind: str               # function, global, local (a Rust variable), frame (at an offset), enum
    ty: object
    at: object = None       # Rust name, address, offset or value


class Unit:
    """The names of one file: types are its own, functions and variables may be shared."""

    def __init__(self, path):
        self.path = path
        self.typedefs, self.tags, self.names = {}, {}, {}


class Flat:
    def __init__(self, long_size, first=BASE, functions=None):
        self.long = long_size
        self.words = {**_WORDS, "long": I32 if long_size == 4 else I64, "unsigned long": U32 if long_size == 4 else U64}
        self.image = bytearray()
        self.first = first
        self.strings = {}
        self.pointers = functions if functions is not None else {}    # function name -> (number, signature)
        self.shared = {}                          # names with external linkage
        self.rust_names = {"start", "with_tests", "main", "c_main", "c_mem", "c_rt"}
        self.bodies, self.inits = [], []
        self.library = set()
        self.reads_errno = False
        self.conventions = None
        self.truths = {}                          # Rust of an int -> the bool that it was made from

    # -- memory of the program ---------------------------------------------------------------------------------------

    def decl_align(self, decl, ty, unit, scope):
        """Return effective alignment for a field or variable declaration, honoring C11 ``_Alignas``."""
        align = max(ty.align, 1)
        if getattr(decl, "align", None):
            for al in decl.align:
                spec = getattr(al, "alignment", al)
                if isinstance(spec, c.Typename):
                    req = self.type(spec.type, unit, scope).align
                else:
                    req = self.constant(spec, unit, scope)[0]
                if req == 0:
                    continue
                if req < 0 or (req & (req - 1)) != 0:
                    reject(decl, f"invalid _Alignas alignment {req}")
                align = max(align, req)
        return align

    def reserve(self, size, align):
        at = -(-(self.first + len(self.image)) // align) * align
        self.image.extend(bytes(at + size - self.first - len(self.image)))
        return at

    def text(self, raw):
        if raw not in self.strings:
            at = self.reserve(len(raw) + 1, 1)
            self.image[at - self.first:at - self.first + len(raw)] = raw
            self.strings[raw] = at
        return self.strings[raw]

    def locale(self):
        """What localeconv gives: the program runs in the C locale."""
        if self.conventions is None:
            self.conventions = self.reserve(16, 8)
            for i, text in enumerate((b".", b"")):
                at = self.conventions - self.first + 8 * i
                self.image[at:at + 8] = self.text(text).to_bytes(8, "little")
        return self.conventions

    def function_address(self, name, rust, signature):
        if name not in self.pointers:
            self.pointers[name] = len(self.pointers), rust, signature
        return FUNCTIONS + 16 * self.pointers[name][0]

    def rust_name(self, name, unit, static):
        if name == "main":
            return "c_main"
        name = "mem_" if name == "m" else name
        made = name
        if static and made in self.rust_names:
            made = f"{name}_{unit.path.stem}"
        n = 2
        while made in self.rust_names:
            made, n = f"{name}_{n}", n + 1
        self.rust_names.add(made)
        return rust_ident(made)

    # -- types ---------------------------------------------------------------------------------------------------------

    def type(self, node, unit, scope=None):
        if set(getattr(node, "quals", None) or ()) & {"_Atomic"}:
            reject(node, "atomic types are not supported")
        if isinstance(node, (c.Typename, c.Decl)):
            return self.type(node.type, unit, scope)
        if isinstance(node, c.PtrDecl):
            return Ptr(self.type(node.type, unit, scope))
        if isinstance(node, c.ArrayDecl):
            count = None
            if node.dim is not None:
                count = self.constant(node.dim, unit, scope)[0]
                if not isinstance(count, int) or count < 0:
                    reject(node, "array needs a constant length")
            of = self.type(node.type, unit, scope)
            return Arr(of, count)
        if isinstance(node, c.FuncDecl):
            params, variadic = [], False
            for p in node.args.params if node.args else []:
                if isinstance(p, c.EllipsisParam):
                    variadic = True
                    continue
                if isinstance(p, c.ID):
                    reject(node, "old-style function")
                ty = self.type(p.type, unit, scope)
                if isinstance(ty, Void) and len(node.args.params) == 1:
                    continue
                params.append(self.decay(ty))
            return Fn(self.type(node.type, unit, scope), tuple(params), variadic)
        if not isinstance(node, c.TypeDecl):
            reject(node, "unsupported C declarator or type")
        inner = node.type
        if isinstance(inner, (c.Struct, c.Union)):
            return self.record(inner, unit, scope)
        if isinstance(inner, c.Enum):
            return self.enum(inner, unit, scope)
        names = list(inner.names)
        if len(names) == 1:
            for level in reversed(scope or ()):
                if ("typedef", names[0]) in level:
                    return level["typedef", names[0]]
            if names[0] in unit.typedefs:
                return unit.typedefs[names[0]]
        if "_Complex" in names or "long" in names and "double" in names:
            reject(node, "long double and complex numbers are not supported")
        unsigned = "unsigned" in names
        core = [n for n in names if n not in ("signed", "unsigned", "int")] or ["int"]
        if core == ["char"] and "signed" in names:
            return I8
        key = " ".join(sorted(core, key=lambda n: n != "long"))
        key = {"unsigned int": "unsigned"}.get(("unsigned " if unsigned else "") + key, ("unsigned " if unsigned else "") + key)
        if key not in self.words:
            reject(node, f"unsupported type {' '.join(names)}")
        return self.words[key]

    @staticmethod
    def decay(ty):
        return Ptr(ty.of) if isinstance(ty, Arr) else Ptr(ty) if isinstance(ty, Fn) else ty

    def enum(self, node, unit, scope):
        """gcc keeps an enum in an unsigned int unless one of its values is negative."""
        tag = "tag", f"enum {node.name}"
        if node.values is None:
            found = next((level[tag] for level in reversed(scope or ()) if tag in level), None) or unit.tags.get(tag)
            return found or reject(node, "enum that is not defined yet")
        value, least = -1, 0
        for item in node.values.enumerators:
            value = self.constant(item.value, unit, scope)[0] if item.value is not None else value + 1
            if not -2**31 <= value < 2**31:
                reject(item, "enum value does not fit an int")
            least = min(least, value)
            (scope[-1] if scope else unit.names)[item.name] = Thing("enum", I32, value)
        ty = I32 if least < 0 else U32
        if node.name:
            (scope[-1] if scope else unit.tags)[tag] = ty
        return ty

    def record(self, node, unit, scope):
        tag = ("union " if isinstance(node, c.Union) else "struct ") + (node.name or f"#{id(node)}")
        found = None
        for level in reversed(scope or ()):
            found = found or level.get(("tag", tag))
        found = found or unit.tags.get(tag)
        if found is None or (node.decls is not None and found.complete and scope and ("tag", tag) not in scope[-1] and node.name):
            found = Rec(node.name or "", isinstance(node, c.Union))
            if scope:
                scope[-1]["tag", tag] = found
            else:
                unit.tags[tag] = found
        if node.decls is None or found.complete:
            return found
        size, fields, unit_at, used = 0, {}, None, 0
        for d in node.decls:
            if isinstance(d, c.StaticAssert) or isinstance(d, c.Pragma):
                if isinstance(d, c.Pragma):
                    reject(d, "a pragma inside a struct is not supported")
                continue
            ty = self.record(d.type, unit, scope) if isinstance(d.type, (c.Struct, c.Union)) else self.type(d.type, unit, scope)
            field_align = ty.align
            if getattr(d, "align", None):
                for al in d.align:
                    spec = getattr(al, "alignment", al)
                    if isinstance(spec, c.Typename):
                        req = self.type(spec.type, unit, scope).align
                    else:
                        req = self.constant(spec, unit, scope)[0]
                    if req == 0:
                        continue
                    if req < 0 or (req & (req - 1)) != 0:
                        reject(d, f"invalid _Alignas alignment {req}")
                    field_align = max(field_align, req)
            if d.bitsize is not None:
                width = self.constant(d.bitsize, unit, scope)[0]
                if not isinstance(ty, Num) or ty.real or ty.boolean or not 0 < width <= ty.bits or found.union:
                    reject(d, "unsupported bit field")
                if unit_at is None or unit_at[1].bits != ty.bits or used + width > ty.bits:
                    if unit_at is not None and unit_at[1].bits != ty.bits:
                        reject(d, "bit fields of different sizes next to each other: compilers place them differently")
                    unit_at, used = (-(-size // ty.align) * ty.align, ty), 0
                    if unit_at[0] != size:
                        reject(d, "a bit field after a smaller field: compilers place it differently")
                    size = unit_at[0] + ty.size
                if d.name:
                    fields[d.name] = unit_at[0], Bits(ty, used, width)
                    found.members.append((*fields[d.name], {d.name}))
                used += width
                found.align = max(found.align, ty.align)
                continue
            if unit_at is not None and unit_at[1].bits - used >= 8 * ty.align:
                reject(d, "a small field after bit fields: compilers place it differently")
            unit_at = None
            if isinstance(ty, (Void, Fn)) or isinstance(ty, Rec) and not ty.complete:
                reject(d, "field of an incomplete type")
            at = 0 if found.union else -(-size // field_align) * field_align
            inner = {d.name: (at, ty)} if d.name else {n: (at + o, t) for n, (o, t) in ty.fields.items()} if isinstance(ty, Rec) else {}
            if inner:
                fields.update(inner)
                found.members.append((at, ty, set(inner)))
            found.align = max(found.align, field_align)
            size = max(size, at + ty.size)
        found.fields, found.size, found.complete = fields, -(-size // found.align) * found.align, True
        return found

    # -- constants -----------------------------------------------------------------------------------------------------

    def find(self, name, unit, scope):
        for level in reversed(scope or ()):
            if name in level:
                return level[name]
        return unit.names.get(name)

    @staticmethod
    def wrap(value, ty):
        if isinstance(ty, Bits):
            value = int(value) & (1 << ty.width) - 1
            return value - (1 << ty.width) if ty.of.signed and value >> (ty.width - 1) else value
        if isinstance(ty, Ptr):
            return value & (1 << 64) - 1
        if ty.real:
            return pack.unpack("<f", pack.pack("<f", value))[0] if ty.bits == 32 and math.isfinite(value) and abs(value) < 3.5e38 else float(value)
        if ty.boolean:
            return int(value != 0)
        value = int(value) & (1 << ty.bits) - 1
        return value - (1 << ty.bits) if ty.signed and value >> (ty.bits - 1) else value

    def number(self, node):
        """Value and type of a number or a character."""
        raw = node.value
        if node.type == "char":
            text = literal(c.Constant("string", '"' + raw.lstrip("LuU")[1:-1].replace('"', '\\"').replace("\\\\\"", '\\"') + '"', node.coord))
            if len(text) != 1:
                reject(node, "character constant with several characters")
            return self.wrap(text[0], I8), I32
        if "float" in node.type or "double" in node.type:
            single = raw[-1] in "fF" and not raw.lower().startswith("0x")
            text = raw.rstrip("fFlL") if not raw.lower().startswith("0x") else raw.rstrip("lL")
            value = float.fromhex(text) if raw.lower().startswith("0x") else float(text)
            return (self.wrap(value, F32), F32) if single else (value, F64)
        digits = raw.rstrip("uUlL")
        suffix = raw[len(digits):].lower()
        value = int(digits, 16) if digits.lower().startswith("0x") else int(digits, 2) if digits.lower().startswith("0b") else int(digits, 8) if digits.startswith("0") and len(digits) > 1 else int(digits)
        decimal = digits[0] != "0" or digits == "0"
        order = [I32, U32, I64, U64]
        longs = suffix.count("l")
        if longs == 2 or longs == 1 and self.long == 8:
            order = order[2:]
        if "u" in suffix:
            order = [t for t in order if not t.signed]
        elif decimal:
            order = [t for t in order if t.signed]
        for ty in order:
            if self.wrap(value, ty) == value:
                return value, ty
        reject(node, "number does not fit")

    def common(self, a, b):
        if isinstance(a, Ptr) or isinstance(b, Ptr):
            return U64
        if a.real or b.real:
            return F64 if F64 in (a, b) or not (a.real and b.real) and F64 in (a, b) else F32
        a, b = self.promote(a), self.promote(b)
        if a == b:
            return a
        if a.odd and b.bits == 64 and not b.odd or b.odd and a.bits == 64 and not a.odd:
            a, b = (Num(t.rust, t.bits, t.signed) for t in (a, b))
            return a if not a.signed else b
        if a.bits == b.bits:
            return a if not a.signed else b
        return a if a.bits > b.bits else b

    @staticmethod
    def promote(ty):
        return I32 if isinstance(ty, Num) and not ty.real and ty.bits < 32 else ty

    def constant(self, node, unit, scope=None):
        """Value and type of an expression that is known now; addresses are numbers."""
        def of(n):
            return self.constant(n, unit, scope)

        if isinstance(node, c.Constant):
            if node.type == "string":
                return self.text(literal(node)), TEXT
            return self.number(node)
        if isinstance(node, c.ID):
            thing = self.find(node.name, unit, scope)
            if node.name == "NULL":
                return 0, ANY
            if thing is None and node.name == "__LINE__":
                return node.coord.line, I32
            if thing is None and node.name == "__FILE__":
                return self.text(Path(node.coord.file).name.encode()), TEXT
            if thing is None and node.name in ("stdin", "stdout", "stderr"):
                return FILES + 16 * ("stdin", "stdout", "stderr").index(node.name), ANY
            if thing is None and node.name in _LIBRARY:
                return self.library_address(node.name), Ptr(self.library_type(node.name))
            if thing is None:
                reject(node, f"{node.name} is not a constant")
            if thing.kind == "enum":
                return thing.at, thing.ty
            if thing.kind == "function":
                return self.function_address(thing.at, thing.at, thing.ty.signature), Ptr(thing.ty)
            if thing.kind == "global" and isinstance(thing.ty, Arr):
                return thing.at, Ptr(thing.ty.of)
            reject(node, f"{node.name} is not a constant")
        if isinstance(node, c.Cast):
            ty = self.type(node.to_type, unit, scope)
            value, _ = of(node.expr)
            if not isinstance(ty, (Num, Ptr)):
                reject(node, "unsupported constant")
            return self.wrap(value, ty), ty
        if isinstance(node, c.UnaryOp):
            if node.op in ("sizeof", "_Alignof"):
                ty = self.type(node.expr, unit, scope) if isinstance(node.expr, c.Typename) else self.typeof(node.expr, unit, scope)
                if isinstance(ty, Rec) and not ty.complete:
                    reject(node, "size of an incomplete type")
                return ty.size if node.op == "sizeof" else ty.align, U64
            if node.op == "&":
                at, ty = self.place(node.expr, unit, scope)
                return at, ty if isinstance(ty, Ptr) and isinstance(ty.to, Fn) and isinstance(node.expr, c.ID) else Ptr(ty)
            value, ty = of(node.expr)
            if node.op == "!":
                return int(not value), I32
            ty = self.promote(ty)
            if node.op == "-":
                return self.wrap(-value, ty), ty
            if node.op == "~":
                return self.wrap(~value, ty), ty
            if node.op == "+":
                return value, ty
        if isinstance(node, c.TernaryOp):
            return of(node.iftrue if of(node.cond)[0] else node.iffalse)
        if isinstance(node, c.BinaryOp):
            if node.op in ("&&", "||"):
                left = bool(of(node.left)[0])
                return int(left and bool(of(node.right)[0]) if node.op == "&&" else left or bool(of(node.right)[0])), I32
            (a, ta), (b, tb) = of(node.left), of(node.right)
            if isinstance(ta, Ptr) and node.op in ("+", "-") and not isinstance(tb, Ptr):
                return a + (b if node.op == "+" else -b) * ta.to.size, ta
            if isinstance(tb, Ptr) and node.op == "+":
                return b + a * tb.to.size, tb
            if isinstance(ta, Ptr) and isinstance(tb, Ptr) and node.op == "-":
                return (a - b) // ta.to.size, I64
            if node.op in ("<<", ">>"):
                ty = self.promote(ta)
                return self.wrap(a << b if node.op == "<<" else a >> b, ty), ty
            ty = self.common(ta, tb)
            a, b = self.wrap(a, ty), self.wrap(b, ty)
            if node.op in ("==", "!=", "<", ">", "<=", ">="):
                return int({"==": a == b, "!=": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[node.op]), I32
            if node.op in ("/", "%") and not b and not ty.real:
                reject(node, "division by zero")
            if node.op == "/":
                value = (a / b if b else math.copysign(math.inf, a) if a else math.nan) if ty.real else abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)
            elif node.op == "%":
                value = abs(a) % abs(b) * (-1 if a < 0 else 1)
            else:
                value = {"+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b, "&": lambda: a & b, "|": lambda: a | b, "^": lambda: a ^ b}[node.op]()
            return self.wrap(value, ty), ty
        reject(node, "expected a constant")

    def place(self, node, unit, scope):
        """Address and type of something that lives as long as the program."""
        if isinstance(node, c.ID):
            thing = self.find(node.name, unit, scope)
            if thing is not None and thing.kind == "global":
                return thing.at, thing.ty
            return self.constant(node, unit, scope)
        if isinstance(node, c.StructRef):
            if node.type == "->":
                at, ty = self.constant(node.name, unit, scope)
                ty = ty.to if isinstance(ty, Ptr) else None
            else:
                at, ty = self.place(node.name, unit, scope)
            offset, ty = self.member(node, ty)
            return at + offset, ty
        if isinstance(node, c.ArrayRef):
            at, ty = self.constant(c.BinaryOp("+", node.name, node.subscript, node.coord), unit, scope) if isinstance(node.name, (c.ID, c.Cast)) else (None, None)
            if at is None:
                base, whole = self.place(node.name, unit, scope)
                if not isinstance(whole, Arr):
                    reject(node, "expected a constant")
                return base + self.constant(node.subscript, unit, scope)[0] * whole.of.size, whole.of
            return at, ty.to
        if isinstance(node, c.UnaryOp) and node.op == "*":
            at, ty = self.constant(node.expr, unit, scope)
            return at, ty.to
        reject(node, "expected the address of a variable")

    def member(self, node, ty):
        if not isinstance(ty, Rec) or node.field.name not in ty.fields:
            reject(node, f"unknown field {node.field.name}")
        return ty.fields[node.field.name]

    def typeof(self, node, unit, scope):
        if isinstance(node, c.ID):
            thing = self.find(node.name, unit, scope)
            if thing is not None:
                return thing.ty
        if isinstance(node, c.Constant) and node.type == "string":
            return Arr(I8, len(literal(node)) + 1)
        return Body(self, unit, Fn(VOID, ()), scope)._value(node)[1]      # an array stays an array here

    # -- library -------------------------------------------------------------------------------------------------------

    def library_type(self, name):
        letters = {"p": ANY, "c": TEXT, "i": I32, "I": I64, "u": U32, "U": U64, "K": U64, "d": F64, "f": F32, "v": VOID, "h": U16, "l": self.words["long"], "L": self.words["unsigned long"]}
        ret, params = _LIBRARY[name].split(":")
        return Fn(letters[ret], tuple(letters[p] for p in params if p != "."), params.endswith("."))

    def library_address(self, name):
        """A library function as a value: a function of ours that calls it."""
        ty = self.library_type(name)
        self.library.add(name)
        return self.function_address("c_" + name, "c_" + name, ty.signature)

    def library_wrappers(self):
        out = []
        for name in sorted(self.library):
            ty = self.library_type(name)
            args = [f"a{i}" for i in range(len(ty.params))]
            params = [f"{a}: {t.rust}" for a, t in zip(args, ty.params)] + (["list: u64"] if ty.variadic else [])
            ret = "" if isinstance(ty.ret, Void) else f" -> {ty.ret.rust}"
            out.append(f"fn {'c_' + name}({', '.join(['m: &mut Mem', *params])}){ret} {{ {self.library_call(name, args + (['list'] if ty.variadic else []))} }}")
        return out

    def library_call(self, name, a):
        """Rust for a library function whose arguments are already converted."""
        if name.startswith("__builtin_"):
            how = {"bsw": "swap_bytes", "clz": "leading_zeros", "ctz": "trailing_zeros", "pop": "count_ones"}[name[10:13]]
            return f"({a[0]}).{how}()" if how == "swap_bytes" else f"(({a[0]}).{how}() as i32)"
        if name in _CTYPE:
            code = f"matches!({a[0]}, {_CTYPE[name]})"
            self.truths[f"({code} as i32)"] = code
            return f"({code} as i32)"
        if name in ("tolower", "toupper"):
            low, delta = ("65..=90", "+ 32") if name == "tolower" else ("97..=122", "- 32")
            return f"{{ let ch: i32 = {a[0]}; if matches!(ch, {low}) {{ ch {delta} }} else {{ ch }} }}"
        spec = _LIBRARY[name]
        plain = name[:-1] if spec[0] == "f" and name.endswith("f") else name
        if plain in ("fmod",):
            return f"({a[0]} % {a[1]})"
        if name == "ldexp":
            return f"c_mem::ldexp({a[0]}, {a[1]})"
        if set(spec) <= set("df:"):
            code = f"({a[0]}).{_REAL.get(plain, plain)}({', '.join(a[1:])})"
            return f"c_mem::checked({code}, &[{', '.join(a)}])" if self.reads_errno and spec[0] == "d" and plain in _SETS_ERRNO else code
        if name in ("abs", "labs", "llabs"):
            return f"({a[0]}).abs()"
        if name == "exit":
            return f"std::process::exit({a[0]})"
        if name == "abort":
            return 'panic!("abort")'
        if name == "clock":
            return "c_rt::clock()"
        if name == "atol":
            return f"m.atoi({a[0]})" if self.long == 4 else f"m.atoll({a[0]})"
        if name in ("strtol", "strtoul"):
            name = (name + "32") if self.long == 4 else name.replace("strto", "strtol")
            name = {"strtolul": "strtoull"}.get(name, name)
        if name == "scanf":
            return f"m.fscanf(STDIN, {', '.join(a)})"
        if name == "fseek" and self.long == 4:
            a = [a[0], f"({a[1]} as i64)", a[2]]
        call = f"m.{_ALIAS.get(name, name)}({', '.join(a)})"
        return f"({call} as i32)" if name == "ftell" and self.long == 4 else call


class Body:
    """One function: expressions are Rust expressions, memory is reached through ``m``."""

    def __init__(self, flat, unit, ty, scope=None):
        self.flat, self.unit, self.ty = flat, unit, ty
        self.scopes = list(scope or [])
        self.locals, self.used = [], set()
        self.frame, self.temps, self.labels = 0, 0, 0
        self.lines, self.indent = [], 1
        self.leave, self.again = [], []
        self.machine = None

    # -- helpers -------------------------------------------------------------------------------------------------------

    def temp(self):
        self.temps += 1
        return f"t{self.temps}"

    def slot(self, ty, align=None):
        a = max(1, ty.align if align is None else align)
        self.frame = -(-self.frame // a) * a
        at, self.frame = self.frame, self.frame + ty.size
        return f"(fp + {at})"

    def bind(self, code, then):
        """``then`` applied to a value that is computed first when it needs the memory for itself."""
        if not _USES.search(code):
            return then(code)
        name = self.temp()
        return f"{{ let {name} = {code}; {then(name)} }}"

    def load(self, at, ty):
        if isinstance(ty, (Arr, Rec, Fn)):
            return at
        if isinstance(ty, Void):
            return "()"
        if isinstance(ty, Bits):
            return self.cut(f"({self.load(at, Num('u' + ty.of.rust[1:], ty.of.bits, False))} >> {ty.shift})", ty)
        how = {"i8": "r8", "i16": "r16", "i32": "r32", "i64": "r64"}.get(ty.rust, "r" + ty.rust)
        return self.bind(at, lambda a: f"m.{how}({a})")

    @staticmethod
    def cut(code, ty):
        """The value of a bit field from the low bits of a number."""
        if ty.width > 32:
            gap = 64 - ty.width
            return f"((({code} as {ty.of.rust}) << {gap}) >> {gap})"
        if ty.of.signed:
            return f"((({code} as i32) << {32 - ty.width}) >> {32 - ty.width})"
        return f"(({code} as u32 & {(1 << ty.width) - 1:#x}) as {ty.value.rust})"

    def store(self, at, ty, value):
        """Statement that writes a value of the type at an address."""
        if isinstance(ty, Bits):
            whole, to, new = Num("u" + ty.of.rust[1:], ty.of.bits, False), self.temp(), self.temp()
            mask = (1 << ty.width) - 1
            keep = (1 << ty.of.bits) - 1 & ~(mask << ty.shift)
            code = f"({self.load(to, whole)} & {keep:#x}) | ((({new} as {whole.rust}) & {mask:#x}) << {ty.shift})"
            return f"let {new} = {value}; let {to} = {at}; {self.store(to, whole, code)}"
        if isinstance(ty, Rec):
            return self.bind(value, lambda v: self.bind(at, lambda a: f"m.memmove({a}, {v}, {ty.size});"))
        how = {"i8": "w8", "i16": "w16", "i32": "w32", "i64": "w64"}.get(ty.rust, "w" + ty.rust)
        return self.bind(value, lambda v: self.bind(at, lambda a: f"m.{how}({a}, {v});"))

    def convert(self, code, ty, to, node):
        if isinstance(to, Void):
            return f"{{ {code}; }}"
        if isinstance(ty, Void):
            reject(node, "void expression used as a value")
        if isinstance(ty, Rec) or isinstance(to, Rec):
            if ty is not to and not (isinstance(ty, Rec) and isinstance(to, Rec) and (ty.fields.keys(), ty.size) == (to.fields.keys(), to.size)):
                reject(node, "a struct is needed here" if isinstance(to, Rec) else "a struct where a number is needed")
            return code
        if isinstance(to, Bits):
            return self.cut(self.convert(code, ty, to.value, node), to)
        if isinstance(to, Num) and to.boolean:
            return f"({self.truth_of(code, ty)} as u8)" if not (isinstance(ty, Num) and ty.boolean) else code
        if ty.rust == to.rust:
            return code
        found = re.fullmatch(r"\(?(-?\d+)(i32|u32|i64|u64)\)?", code)
        if found and isinstance(to, (Num, Ptr)) and not (isinstance(to, Num) and to.real):
            return self.show(self.flat.wrap(int(found.group(1)), to), to)
        return f"({code} as {to.rust})"

    def flag(self, code):
        """A Rust bool as the int that C makes of it. The bool is remembered for places that only ask whether it is true."""
        made = f"({code} as i32)"
        self.flat.truths[made] = code
        return made

    def truth_of(self, code, ty):
        return self.flat.truths.get(code) or f"({code} != {'0.0' if isinstance(ty, Num) and ty.real else '0'})"

    @staticmethod
    def show(value, ty):
        if isinstance(ty, Num) and ty.real:
            if math.isinf(value) or math.isnan(value):
                return f"{ty.rust}::{'NAN' if math.isnan(value) else 'INFINITY' if value > 0 else 'NEG_INFINITY'}"
            text = repr(float(value))
            return f"({text}{ty.rust})" if value < 0 or text[0] == "-" else text + ty.rust
        if value == -(1 << 63):
            return "i64::MIN"
        return f"({value}{ty.rust})" if value < 0 else f"{value}{ty.rust}"

    # -- places --------------------------------------------------------------------------------------------------------

    def place(self, node):
        """(address, None, type) of memory, or (None, Rust variable, type)."""
        if isinstance(node, c.ID):
            thing = self.flat.find(node.name, self.unit, self.scopes)
            if thing is None or thing.kind in ("function", "enum"):
                code, ty = self.value(node)
                return code, None, ty.to if isinstance(ty, Ptr) else ty
            if thing.kind == "local":
                return None, thing.at, thing.ty
            if thing.at is None:
                reject(node, f"{node.name} is not defined in these files")
            return (f"{thing.at}u64" if thing.kind == "global" else thing.at), None, thing.ty
        if isinstance(node, c.UnaryOp) and node.op == "*":
            code, ty = self.value(node.expr)
            if not isinstance(ty, Ptr):
                reject(node, "expected a pointer")
            return code, None, ty.to
        if isinstance(node, c.ArrayRef):
            code, ty = self.binary(node, "+", self.value(node.name), self.value(node.subscript))
            if not isinstance(ty, Ptr):
                reject(node, "expected a pointer")
            return code, None, ty.to
        if isinstance(node, c.StructRef):
            if node.type == "->":
                at, ty = self.value(node.name)
                ty = ty.to if isinstance(ty, Ptr) else None
            else:
                at, _, ty = self.place(node.name)
            offset, ty = self.flat.member(node, ty)
            return self.offset(at, offset), None, ty
        if isinstance(node, c.CompoundLiteral):
            ty = self.flat.type(node.type, self.unit, self.scopes)
            if isinstance(ty, Arr) and ty.count is None:
                ty = Arr(ty.of, self.count(ty, node.init))
            at = self.slot(ty)
            return f"{{ {self.fill(at, ty, node.init)} {at} }}", None, ty
        code, ty = self.value(node)     # a struct that a call returned
        if isinstance(ty, Rec):
            return code, None, ty
        reject(node, "unsupported lvalue")

    @staticmethod
    def offset(at, offset):
        if not offset:
            return at
        if found := re.fullmatch(r"(\d+)u64", at):
            return f"{int(found.group(1)) + offset}u64"
        if found := re.fullmatch(r"\(fp \+ (\d+)\)", at):
            return f"(fp + {int(found.group(1)) + offset})"
        return f"{at}.wrapping_add({offset})" if not at.startswith("{") else f"({at}).wrapping_add({offset})"

    def assign(self, node, at, name, ty, value, keep=True):
        """Store, and give the stored value back when it is used."""
        if name is not None:
            return f"{{ {name} = {value}; {name} }}" if keep else f"{name} = {value}"
        if isinstance(ty, Arr) or isinstance(ty, Fn):
            reject(node, "cannot assign to an array")
        if not keep:
            return f"{{ {self.store(at, ty, value)} }}"
        if isinstance(ty, Rec):
            to, new = self.temp(), self.temp()
            return f"{{ let {new} = {value}; let {to} = {at}; m.memmove({to}, {new}, {ty.size}); {to} }}"
        new = self.temp()
        return f"{{ let {new} = {value}; {self.store(at, ty, new)} {new} }}"

    # -- expressions ---------------------------------------------------------------------------------------------------

    def truth(self, node):
        if isinstance(node, c.UnaryOp) and node.op == "!":
            return f"!{self.truth(node.expr)}"
        if isinstance(node, c.BinaryOp) and node.op in ("&&", "||"):
            return f"({self.truth(node.left)} {node.op} {self.truth(node.right)})"
        code, ty = self.value(node)
        if isinstance(ty, (Void, Rec)):
            reject(node, "expected a scalar value")
        return self.truth_of(code, ty)

    def value(self, node):
        """Rust code and C type. Arrays and functions are already pointers; a struct is its address."""
        code, ty = self._value(node)
        if isinstance(ty, Arr):
            return code, Ptr(ty.of)
        return code, Ptr(ty) if isinstance(ty, Fn) else ty

    def read(self, node):
        at, name, ty = self.place(node)
        return (name, ty) if name is not None else (self.load(at, ty), self.seen(ty))

    @staticmethod
    def seen(ty):
        """The type of the value that a place of this type holds."""
        return ty.value if isinstance(ty, Bits) else ty

    def stepped(self, ty):
        """The type to calculate a new value of a place in. What does not fit is cut when it is stored."""
        ty = self.seen(ty)
        return Num(ty.rust, 64, ty.signed) if isinstance(ty, Num) and ty.odd else ty

    def _value(self, node):
        flat = self.flat
        if isinstance(node, c.Constant):
            value, ty = flat.constant(node, self.unit)
            return self.show(value, ty) if ty is not TEXT else f"{value}u64", ty
        if isinstance(node, c.ID):
            thing = flat.find(node.name, self.unit, self.scopes)
            if thing is None and node.name in ("INFINITY", "HUGE_VAL", "NAN", "HUGE_VALF"):
                return ("f64::INFINITY", F64) if node.name == "HUGE_VAL" else (f"f32::{'NAN' if node.name == 'NAN' else 'INFINITY'}", F32)
            if thing is None and node.name == "errno":
                return "c_rt::errno()", I32
            if thing is None and node.name == "__FILE__":
                return f"{flat.constant(node, self.unit)[0]}u64", TEXT
            if thing is None and node.name in ("__func__", "__FUNCTION__"):
                return f"{flat.text(self.name.encode())}u64", TEXT
            if thing is None or thing.kind in ("function", "enum"):
                value, ty = flat.constant(node, self.unit, self.scopes)
                return self.show(value, ty) if isinstance(ty, Num) else f"{value}u64", ty
            return self.read(node)
        if isinstance(node, (c.ArrayRef, c.StructRef, c.CompoundLiteral)):
            return self.read(node)
        if isinstance(node, c.Cast):
            to = flat.type(node.to_type, self.unit, self.scopes)
            code, ty = self.value(node.expr)
            return self.convert(code, ty, to, node), to
        if isinstance(node, c.UnaryOp):
            return self.unary(node)
        if isinstance(node, c.Assignment):
            return self.assignment(node, True)
        if isinstance(node, c.ExprList):
            before = " ".join(self.effect(e) + ";" for e in node.exprs[:-1])
            code, ty = self.value(node.exprs[-1])
            return (f"{{ {before} {code} }}" if before else code), ty
        if isinstance(node, c.BinaryOp):
            if node.op in ("&&", "||"):
                return self.flag(self.truth(node)), I32
            return self.binary(node, node.op, self.value(node.left), self.value(node.right))
        if isinstance(node, c.TernaryOp):
            cond = self.truth(node.cond)
            (a, ta), (b, tb) = self.value(node.iftrue), self.value(node.iffalse)
            if isinstance(ta, Void) or isinstance(tb, Void):
                return f"if {cond} {{ {a}; }} else {{ {b}; }}", VOID
            if isinstance(ta, Rec):
                ty = ta
            elif isinstance(ta, Ptr) or isinstance(tb, Ptr):
                ty = ta if isinstance(ta, Ptr) and not (isinstance(ta.to, Void) and isinstance(tb, Ptr)) else tb
                a, b = self.convert(a, ta, U64, node), self.convert(b, tb, U64, node)
            else:
                ty = flat.common(ta, tb)
                a, b = self.convert(a, ta, ty, node), self.convert(b, tb, ty, node)
            return f"(if {cond} {{ {a} }} else {{ {b} }})", ty
        if isinstance(node, c.FuncCall):
            return self.call(node)
        reject(node, f"unsupported expression {type(node).__name__}")

    def unary(self, node):
        if node.op in ("sizeof", "_Alignof"):
            value, ty = self.flat.constant(node, self.unit, self.scopes)
            return self.show(value, ty), ty
        if node.op == "&":
            at, name, ty = self.place(node.expr)
            if name is not None:
                reject(node, "address of a register variable")
            if isinstance(ty, Bits):
                reject(node, "address of a bit field")
            return at, Ptr(ty)
        if node.op == "*":
            return self.read(node)
        if node.op == "!":
            return self.flag(f"(!{self.truth(node.expr)})"), I32
        if node.op in ("++", "--", "p++", "p--"):
            at, name, ty = self.place(node.expr)
            one = ("1i32", I32)
            old = self.temp()
            if name is not None:
                code, made = self.binary(node, node.op[-1], (name, ty), one)
                code = self.convert(code, made, ty, node)
                return (f"{{ let {old} = {name}; {name} = {code}; {old} }}" if node.op[0] == "p" else f"{{ {name} = {code}; {name} }}"), ty
            to, new = self.temp(), self.temp()
            code, made = self.binary(node, node.op[-1], (old, self.stepped(ty)), one)
            code = self.convert(code, made, ty, node)
            return f"{{ let {to} = {at}; let {old} = {self.load(to, ty)}; let {new} = {code}; {self.store(to, ty, new)} {old if node.op[0] == 'p' else new} }}", self.seen(ty)
        code, ty = self.value(node.expr)
        if not isinstance(ty, Num) or ty.odd and node.op != "+":
            reject(node, f"unsupported operand of {node.op}")
        to = self.flat.promote(ty)
        code = self.convert(code, ty, to, node)
        if node.op == "+":
            return code, to
        if node.op == "~" and not to.real:
            return f"(!{code})", to
        if node.op == "-":
            found = re.fullmatch(r"(\d+)(i32|i64)|(\d[\d.e+-]*)(f32|f64)", code)
            return (f"(-{code})" if found or to.signed or to.real else f"({code}).wrapping_neg()"), to
        reject(node, f"unsupported operator {node.op}")

    def binary(self, node, op, left, right):
        (a, ta), (b, tb) = left, right
        if any(isinstance(t, (Void, Rec)) for t in (ta, tb)):
            reject(node, "expected a scalar value")
        if op in ("+", "-") and (isinstance(ta, Ptr) or isinstance(tb, Ptr)):
            if isinstance(ta, Ptr) and isinstance(tb, Ptr):
                if op == "+":
                    reject(node, "sum of pointers")
                size = max(1, ta.to.size)
                return (f"(({a}).wrapping_sub({b}) as i64)" if size == 1 else f"((({a}).wrapping_sub({b}) as i64) / {size})"), I64
            if isinstance(tb, Ptr):
                if op == "-":
                    reject(node, "number minus pointer")
                a, ta, b, tb = b, tb, a, ta
            if tb.real or isinstance(ta.to, Rec) and not ta.to.complete:
                reject(node, "unsupported pointer arithmetic")
            size = ta.to.size
            if found := re.fullmatch(r"(\d+)i32", b):
                delta = int(found.group(1)) * size
                if op == "+":
                    return self.offset(a, delta), ta
                return f"({a}).wrapping_sub({delta})", ta
            wide = self.convert(b, tb, I64 if tb.signed else U64, node)
            wide = f"({wide} as u64)" if tb.signed else wide
            wide = f"{wide}.wrapping_mul({size})" if size != 1 else wide
            return f"({a}).wrapping_{'add' if op == '+' else 'sub'}({wide})", ta
        if op in ("<<", ">>"):
            ty = self.flat.promote(ta)
            if ty.real or not isinstance(tb, Num) or tb.real or ty.odd and op == "<<":
                reject(node, "shift of something that is not an integer")
            return f"({self.convert(a, ta, ty, node)} {op} {b})", ty
        ty = self.flat.common(ta, tb)
        a, b = self.convert(a, ta, ty, node), self.convert(b, tb, ty, node)
        if ty.odd and op in ("+", "-", "*"):
            reject(node, "arithmetic on a bit field wider than an int; convert it first")
        if op in ("==", "!=", "<", ">", "<=", ">="):
            return self.flag(f"({a} {op} {b})"), I32
        if op in ("&", "|", "^") and ty.real or op == "%" and ty.real or isinstance(ta, Ptr) or isinstance(tb, Ptr):
            reject(node, f"unsupported operands of {op}")
        if not ty.signed and op in "+-*" and not ty.real:
            return f"({a}).wrapping_{ {'+': 'add', '-': 'sub', '*': 'mul'}[op]}({b})", ty
        return f"({a} {op} {b})", ty

    def assignment(self, node, keep):
        if isinstance(node.lvalue, c.ID) and node.lvalue.name == "errno" and self.flat.find("errno", self.unit, self.scopes) is None and node.op == "=":
            code, ty = self.value(node.rvalue)
            return f"c_rt::set_errno({self.convert(code, ty, I32, node)})", I32
        if node.op == "=":
            code, ty = self.value(node.rvalue)
            at, name, to = self.place(node.lvalue)
            return self.assign(node, at, name, to, self.convert(code, ty, to, node), keep), self.seen(to)
        at, name, to = self.place(node.lvalue)
        op = node.op[:-1]
        if name is not None:
            code, ty = self.binary(node, op, (name, to), self.value(node.rvalue))
            return self.assign(node, None, name, to, self.convert(code, ty, to, node), keep), to
        where, right = self.temp(), self.temp()
        value, ty = self.value(node.rvalue)
        code, made = self.binary(node, op, (self.load(where, to), self.stepped(to)), (right, ty))
        done = self.assign(node, where, None, to, self.convert(code, made, to, node), keep)
        return f"{{ let {right} = {value}; let {where} = {at}; {done} }}", self.seen(to)

    def effect(self, node):
        """An expression whose value nobody uses."""
        if isinstance(node, c.Assignment):
            return self.assignment(node, False)[0]
        if isinstance(node, c.UnaryOp) and node.op in ("++", "--", "p++", "p--"):
            one = c.Constant("int", "1", node.coord)
            at, name, ty = self.place(node.expr)
            if name is not None:
                return self.assignment(c.Assignment(node.op[-1] + "=", node.expr, one, node.coord), False)[0]
        if isinstance(node, c.ExprList):
            return "{ " + " ".join(self.effect(e) + ";" for e in node.exprs) + " }"
        code, ty = self.value(node)
        return code if isinstance(ty, Void) else f"let _ = {code}"

    def call(self, node):
        flat, args = self.flat, node.args.exprs if node.args else []
        name = node.name.name if isinstance(node.name, c.ID) else None
        thing = flat.find(name, self.unit, self.scopes) if name else None
        if thing is None and name:
            if name == "assert" and len(args) == 1:
                return f"assert!({self.truth(args[0])})", VOID
            if name == "__um_va_begin":
                return "list", ANY
            if name == "__um_va_next":
                code, _ = self.value(args[0])
                return self.bind(code, lambda a: f"m.next({a})"), ANY
            if name == "localeconv":
                return f"{flat.locale()}u64", Ptr(self.unit.tags["struct lconv"])
            if name == "setlocale" and len(args) == 2:
                code, _ = self.value(args[1])
                return f"m.setlocale({code}, {flat.text(b'C')})", TEXT
            if name in ("isnan", "isinf", "isfinite", "signbit") and len(args) == 1:
                code, ty = self.value(args[0])
                how = {"isnan": "is_nan", "isinf": "is_infinite", "isfinite": "is_finite", "signbit": "is_sign_negative"}[name]
                return self.flag(f"({code}).{how}()"), I32
            if name == "__builtin_expect" and len(args) == 2:
                return self.value(args[0])
            if name == "strtold" or name not in _LIBRARY:
                reject(node, f"unsupported call {name}")
            ty = flat.library_type(name)
        elif thing is not None and thing.kind == "function":
            ty = thing.ty
        else:
            code, ty = self.value(node.name)
            while isinstance(ty, Ptr):
                ty = ty.to
            if not isinstance(ty, Fn):
                reject(node, "call of something that is not a function")
        if len(args) < len(ty.params) or len(args) > len(ty.params) and not ty.variadic:
            if not (thing is not None and thing.kind == "function" and not ty.params and not ty.variadic and thing.at is None):
                reject(node, f"wrong argument count for {name or 'a function pointer'}")
        before, values = [], []

        def keep(code):
            """Arguments are computed one after the other, before the call borrows the memory."""
            if not re.search(r"\bm\b|\{", code):
                return code
            made = self.temp()
            before.append(f"let {made} = {code};")
            return made

        target = None
        if thing is None and name or thing is not None and thing.kind == "function":
            pass
        else:
            target = keep(code)
        for arg, to in zip(args, ty.params):
            code, given = self.value(arg)
            values.append(keep(self.convert(code, given, to, arg)))
        if ty.variadic:
            extra = []
            for arg in args[len(ty.params):]:
                code, given = self.value(arg)
                if isinstance(given, (Rec, Void)):
                    reject(arg, "a struct as a variable argument is not supported")
                if isinstance(given, Num) and given.real:
                    code = f"({self.convert(code, given, F64, arg)}).to_bits()"
                elif isinstance(given, Num):
                    to = flat.promote(given)
                    code = f"({self.convert(code, given, to, arg)} as {'i64 as ' if to.signed else ''}u64)"
                extra.append(keep(code))
            base = self.temp()
            before.append(f"let {base} = m.push(&[{', '.join(extra)}]);")
            values.append(base)
        if target is not None:
            call = f"m.function::<{ty.signature}>({target})(m, "
            made = self.temp()
            before.append(f"let {made}: {ty.signature} = m.function({target});")
            call = f"{made}("
        elif thing is not None:
            call = f"{thing.at}("
        if thing is None and target is None:
            code = flat.library_call(name, values)
        else:
            result = [self.slot(ty.ret)] if isinstance(ty.ret, Rec) else []
            code = call + ", ".join(["m", *result, *values]) + ")"
            if result:
                before.append(code + ";")
                code = result[0]
        if ty.variadic:
            made = self.temp()
            before.append(f"let {made} = {code}; m.leave({base});")
            code = made
        return (f"{{ {' '.join(before)} {code} }}" if before else code), ty.ret

    # -- initializers --------------------------------------------------------------------------------------------------

    def items(self, ty, node, at=0):
        """(offset, type, expression) of every value in an initializer, braces left out as C allows."""
        if isinstance(ty, Arr) and isinstance(ty.of, Num) and ty.of.bits == 8 and isinstance(node, c.InitList) and len(node.exprs) == 1 and isinstance(node.exprs[0], c.Constant) and node.exprs[0].type == "string":
            node = node.exprs[0]
        if isinstance(ty, Arr) and isinstance(node, c.Constant) and node.type == "string":
            return [(at, ty, node)]
        if not isinstance(node, c.InitList):
            return [(at, ty, node)]
        if not isinstance(ty, (Arr, Rec)):
            if len(node.exprs) != 1:
                reject(node, "excess initializer")
            return self.items(ty, node.exprs[0], at)
        out = []
        self._aggregate(ty, node.exprs, 0, at, True, out)
        return out

    def _aggregate(self, ty, exprs, pos, at, whole, out):
        parts = ty.members if isinstance(ty, Rec) else None
        limit = len(parts) if parts is not None else ty.count if ty.count is not None else 1 << 40
        if isinstance(ty, Rec) and ty.union:
            limit = 1
        i = 0
        while pos < len(exprs):
            item = exprs[pos]
            if isinstance(item, c.NamedInitializer):
                if not whole:
                    return pos
                inner, offset = ty, at
                for depth, name in enumerate(item.name):
                    if isinstance(inner, Rec):
                        if not isinstance(name, c.ID) or name.name not in inner.fields:
                            reject(item, "unsupported designated initializer")
                        if depth == 0:
                            i = next(k for k, (_, _, names) in enumerate(parts) if name.name in names)
                        o, inner = inner.fields[name.name]
                    else:
                        index = self.flat.constant(name, self.unit, self.scopes)[0]
                        if depth == 0:
                            i = index
                        o, inner = index * inner.of.size, inner.of
                    offset += o
                out.extend(self.items(inner, item.expr, offset))
                pos, i = pos + 1, i + 1
                if isinstance(ty, Rec) and ty.union:
                    i = 0
                continue
            if i >= limit:
                if whole:
                    reject(item, "excess initializer")
                return pos
            offset, part = parts[i][:2] if parts is not None else (i * ty.of.size, ty.of)
            text = isinstance(part, Arr) and isinstance(part.of, Num) and part.of.bits == 8 and isinstance(item, c.Constant) and item.type == "string"
            if isinstance(part, (Arr, Rec)) and not isinstance(item, c.InitList) and not text:
                same = isinstance(part, Rec) and not isinstance(item, c.Constant) and self.flat.typeof(item, self.unit, self.scopes) is part
                if not same:
                    pos = self._aggregate(part, exprs, pos, at + offset, False, out)
                    i += 1
                    continue
            out.extend(self.items(part, item, at + offset))
            pos, i = pos + 1, i + 1
        return pos

    def count(self, ty, init):
        """Length of an array that takes it from its initializer."""
        if init is None:
            reject(init, "array needs a length")
        if isinstance(init, c.InitList) and len(init.exprs) == 1 and isinstance(init.exprs[0], c.Constant) and init.exprs[0].type == "string" and isinstance(ty.of, Num):
            init = init.exprs[0]
        if isinstance(init, c.Constant):
            return len(literal(init)) + 1
        items = self.items(ty, init)
        return max((o // ty.of.size + 1 for o, _, _ in items), default=0)

    def fill(self, at, ty, init):
        """Statements that give memory its first value."""
        if init is None:
            return ""
        items = self.items(ty, init)
        whole = len(items) == 1 and items[0][1] is ty and not isinstance(ty, Arr)
        out = [] if whole else [f"m.memset({at}, 0, {ty.size});"]
        for offset, part, expr in items:
            to = self.offset(at, offset)
            if isinstance(part, Arr):
                raw = literal(expr)
                n = min(part.size, len(raw) + 1)
                if len(raw) > part.size:
                    reject(expr, "string too long")
                out.append(f"m.memcpy({to}, {self.flat.text(raw)}, {n});")
                continue
            code, given = self.value(expr)
            code = self.convert(code, given, part, expr)
            if not whole and code in ("0i8", "0u8", "0i16", "0u16", "0i32", "0u32", "0i64", "0u64", "0.0f32", "0.0f64"):
                continue
            out.append(self.store(to, part, code))
        return " ".join(out)

    def static(self, at, ty, init):
        flat = self.flat
        for offset, part, expr in self.items(ty, init) if init is not None else []:
            start = at + offset - flat.first
            if isinstance(part, Arr):
                raw = literal(expr)
                if len(raw) > part.size:
                    reject(expr, "string too long")
                flat.image[start:start + len(raw)] = raw
                continue
            if isinstance(part, Rec):
                reject(expr, "expected a constant")
            value, given = flat.constant(expr, self.unit, self.scopes)
            if isinstance(part, Bits):
                old = int.from_bytes(flat.image[start:start + part.size], "little")
                value, part = old | (flat.wrap(value, U32) & (1 << part.width) - 1) << part.shift, part.of
            value = flat.wrap(value, part)
            raw = pack.pack("<f" if part.size == 4 else "<d", value) if isinstance(part, Num) and part.real else (value & (1 << part.size * 8) - 1).to_bytes(part.size, "little")
            flat.image[start:start + len(raw)] = raw

    # -- statements ----------------------------------------------------------------------------------------------------

    def line(self, text):
        self.lines.append("    " * self.indent + text)

    def label(self, name):
        self.labels += 1
        return f"'{name}{self.labels}"

    def declare(self, node):
        flat = self.flat
        if isinstance(node.type, (c.Struct, c.Union, c.Enum)):
            flat.type(c.TypeDecl(None, [], None, node.type), self.unit, self.scopes)
            return
        ty = flat.type(node.type, self.unit, self.scopes)
        if isinstance(ty, Fn) or "extern" in node.storage:
            thing = self.unit.names.get(node.name)
            if thing is not None:
                self.scopes[-1][node.name] = thing
            elif node.name not in _LIBRARY:
                reject(node, f"{node.name} is not defined in these files")
            return
        if isinstance(ty, Arr) and ty.count is None:
            ty = Arr(ty.of, self.count(ty, node.init))
        if isinstance(ty, Void) or isinstance(ty, Rec) and not ty.complete:
            reject(node, "variable of an incomplete type")
        var_align = flat.decl_align(node, ty, self.unit, self.scopes)
        if "static" in node.storage:
            at = flat.reserve(ty.size, var_align)
            self.scopes[-1][node.name] = Thing("global", ty, at)
            self.static(at, ty, node.init)
            return
        if isinstance(ty, (Arr, Rec)) or node.name in self.addressed:
            at = self.slot(ty, align=var_align)
            self.scopes[-1][node.name] = Thing("frame", ty, at)
            if node.init is not None:
                self.line(self.fill(at, ty, node.init))
            return
        name, n = f"v_{node.name}", 2
        while name in self.used:
            name, n = f"v_{node.name}_{n}", n + 1
        self.used.add(name)
        self.locals.append((name, ty))
        self.scopes[-1][node.name] = Thing("local", ty, name)
        if node.init is not None:
            init = node.init.exprs[0] if isinstance(node.init, c.InitList) else node.init
            code, given = self.value(init)
            self.line(f"{name} = {self.convert(code, given, ty, node)};")

    def block(self, node):
        self.scopes.append({})
        for item in (node.block_items or []) if isinstance(node, c.Compound) else [node]:
            self.statement(item)
        self.scopes.pop()

    def nested(self, node):
        self.indent += 1
        self.block(node)
        self.indent -= 1

    def statement(self, node):
        if node is None or isinstance(node, c.EmptyStatement):
            return
        if self.machine is not None:
            return self.machine_statement(node)
        if isinstance(node, c.Compound):
            return self.block(node)
        if isinstance(node, c.If):
            self.line(f"if {self.truth(node.cond)} {{")
            self.nested(node.iftrue)
            if node.iffalse is not None:
                self.line("} else {")
                self.nested(node.iffalse)
            self.line("}")
        elif isinstance(node, (c.While, c.DoWhile, c.For)):
            self.scopes.append({})
            if isinstance(node, c.For) and node.init is not None:
                for d in node.init.decls if isinstance(node.init, c.DeclList) else [node.init]:
                    self.simple(d)
            out, step = self.label("loop"), self.label("next")
            self.line(f"{out}: loop {{")
            self.indent += 1
            if not isinstance(node, c.DoWhile) and node.cond is not None:
                self.line(f"if !{self.truth(node.cond)} {{ break {out}; }}")
            self.line(f"{step}: {{")
            self.leave.append(f"break {out};")
            self.again.append(f"break {step};")
            self.nested(node.stmt)
            self.leave.pop()
            self.again.pop()
            self.line("}")
            if isinstance(node, c.For) and node.next is not None:
                self.line(self.effect(node.next) + ";")
            if isinstance(node, c.DoWhile):
                self.line(f"if !{self.truth(node.cond)} {{ break {out}; }}")
            self.indent -= 1
            self.line("}")
            self.scopes.pop()
        elif isinstance(node, c.Switch):
            self.switch(node)
        elif isinstance(node, c.Break):
            self.line(self.leave[-1])
        elif isinstance(node, c.Continue):
            self.line(self.again[-1])
        else:
            self.simple(node)

    def simple(self, node):
        """Statements that do not choose what runs next."""
        if isinstance(node, c.Decl):
            self.declare(node)
        elif isinstance(node, c.DeclList):
            for d in node.decls:
                self.declare(d)
        elif isinstance(node, c.Typedef):
            self.scopes[-1]["typedef", node.name] = self.flat.type(node.type, self.unit, self.scopes)
        elif isinstance(node, c.Return):
            ret = self.ty.ret
            if node.expr is None or isinstance(ret, Void):
                if node.expr is not None:
                    self.line(self.effect(node.expr) + ";")
                self.line("break 'body;" if isinstance(ret, (Void, Rec)) else f"break 'body {self.show(0, ret) if isinstance(ret, Num) else '0'};")
                return
            code, ty = self.value(node.expr)
            code = self.convert(code, ty, ret, node)
            if isinstance(ret, Rec):
                self.line(self.store("ret", ret, code))
                self.line("break 'body;")
            else:
                self.line(f"break 'body {code};")
        elif isinstance(node, (c.Pragma, c.StaticAssert)):
            pass
        else:
            self.line(self.effect(node) + ";")

    def sections(self, node):
        """The statements of a switch between its labels, or None when a label hides inside another statement."""
        body = node.stmt.block_items or [] if isinstance(node.stmt, c.Compound) else [node.stmt]
        out, loose = [], []

        def take(item):
            values, default = [], False
            rest = None
            while isinstance(item, (c.Case, c.Default)):
                if isinstance(item, c.Case):
                    values.append(item.expr)
                else:
                    default = True
                rest = item.stmts or []
                item = rest[0] if len(rest) == 1 and isinstance(rest[0], (c.Case, c.Default)) else None
            out.append((values, default, []))
            for s in rest:
                if isinstance(s, (c.Case, c.Default)):
                    take(s)
                else:
                    out[-1][2].append(s)

        for item in body:
            if isinstance(item, (c.Case, c.Default)):
                take(item)
            elif out:
                out[-1][2].append(item)
            else:
                loose.append(item)
        hidden = any(_labels(s) for _, _, stmts in out for s in stmts) or any(_labels(s) for s in loose)
        return None if hidden or any(not isinstance(s, (c.Decl, c.EmptyStatement)) for s in loose) else (loose, out)

    def switch(self, node):
        loose, sections = self.sections(node)
        code, ty = self.value(node.cond)
        to = self.flat.promote(ty)
        out = self.label("switch")
        labels = [self.label("case") for _ in sections]
        self.scopes.append({})
        self.line(f"{out}: {{")
        self.indent += 1
        for d in loose:
            self.statement(d)
        for name in reversed(labels):
            self.line(f"{name}: {{")
        self.line(f"match {self.convert(code, ty, to, node)} {{")
        default = out
        for (values, other, _), name in zip(sections, labels):
            if values:
                numbers = [self.flat.wrap(self.flat.constant(v, self.unit, self.scopes)[0], to) for v in values]
                self.line(f"    {' | '.join(self.show(v, to).strip('()') for v in numbers)} => break {name},")
            if other:
                default = name
        self.line(f"    _ => break {default},")
        self.line("}")
        self.leave.append(f"break {out};")
        for _, _, stmts in sections:
            self.line("}")
            for s in stmts:
                self.statement(s)
        self.leave.pop()
        self.indent -= 1
        self.line("}")
        self.scopes.pop()

    # -- functions with goto: numbered blocks in a loop ------------------------------------------------------------------

    def new_block(self):
        self.machine.append([])
        return len(self.machine) - 1

    def start(self, number):
        self.current = number
        self.lines = self.machine[number]

    def go(self, number):
        self.line(f"at = {number}; continue 'run;")

    def branch(self, cond, yes, no):
        self.line(f"at = if {cond} {{ {yes} }} else {{ {no} }}; continue 'run;")

    def machine_statement(self, node):
        if isinstance(node, c.Compound):
            self.block(node)
        elif isinstance(node, c.If):
            yes, done = self.new_block(), self.new_block()
            no = self.new_block() if node.iffalse is not None else done
            self.branch(self.truth(node.cond), yes, no)
            self.start(yes)
            self.block(node.iftrue)
            self.go(done)
            if node.iffalse is not None:
                self.start(no)
                self.block(node.iffalse)
                self.go(done)
            self.start(done)
        elif isinstance(node, (c.While, c.DoWhile, c.For)):
            self.scopes.append({})
            if isinstance(node, c.For) and node.init is not None:
                for d in node.init.decls if isinstance(node.init, c.DeclList) else [node.init]:
                    self.simple(d)
            test, body, step, done = (self.new_block() for _ in range(4))
            self.go(body if isinstance(node, c.DoWhile) else test)
            self.start(test)
            self.branch(self.truth(node.cond) if node.cond is not None else "true", body, done)
            self.start(body)
            self.leave.append(done)
            self.again.append(step)
            self.block(node.stmt)
            self.leave.pop()
            self.again.pop()
            self.go(step)
            self.start(step)
            if isinstance(node, c.For) and node.next is not None:
                self.line(self.effect(node.next) + ";")
            self.go(test)
            self.start(done)
            self.scopes.pop()
        elif isinstance(node, c.Switch):
            code, ty = self.value(node.cond)
            to = self.flat.promote(ty)
            cases, done = [], self.new_block()
            head = self.lines
            self.start(self.new_block())
            self.leave.append(done)
            self.cases.append((cases, to))
            self.block(node.stmt)
            self.cases.pop()
            self.leave.pop()
            self.go(done)
            arms = " ".join(f"{self.show(v, to).strip('()')} => {b}," for v, b in cases if v is not None)
            other = next((b for v, b in cases if v is None), done)
            head.append("    " * self.indent + f"at = match {self.convert(code, ty, to, node)} {{ {arms} _ => {other} }}; continue 'run;")
            self.start(done)
        elif isinstance(node, (c.Case, c.Default)):
            cases, to = self.cases[-1]
            number = self.new_block()
            self.go(number)
            self.start(number)
            cases.append((self.flat.wrap(self.flat.constant(node.expr, self.unit, self.scopes)[0], to) if isinstance(node, c.Case) else None, number))
            for s in node.stmts or []:
                self.statement(s)
        elif isinstance(node, c.Label):
            number = self.targets[node.name]
            self.go(number)
            self.start(number)
            self.statement(node.stmt)
        elif isinstance(node, c.Goto):
            self.go(self.targets[node.name])
            self.start(self.new_block())
        elif isinstance(node, (c.Break, c.Continue)):
            self.go((self.leave if isinstance(node, c.Break) else self.again)[-1])
            self.start(self.new_block())
        else:
            self.simple(node)

    # -- the whole function --------------------------------------------------------------------------------------------

    def emit(self, node, rust, public):
        self.name = node.decl.name
        self.addressed = {n.name for x in walk(node.body) if isinstance(x, c.UnaryOp) and x.op == "&" for n in [_base(x.expr)] if n is not None}
        self.scopes.append({})
        params, copies = [], []
        if isinstance(self.ty.ret, Rec):
            params.append("ret: u64")
        given = [p for p in (node.decl.type.args.params if node.decl.type.args else []) if isinstance(p, c.Decl)]
        for p, ty in zip(given, self.ty.params):
            name = f"v_{p.name}"
            self.used.add(name)
            params.append(f"mut {name}: {ty.rust}")
            if isinstance(ty, Rec) or p.name in self.addressed:
                at = self.slot(ty)
                self.scopes[-1][p.name] = Thing("frame", ty, at)
                copies.append(self.store(at, ty, name))
            else:
                self.scopes[-1][p.name] = Thing("local", ty, name)
        if self.ty.variadic:
            params.append("list: u64")
        irregular = any(isinstance(n, (c.Goto, c.Label)) or isinstance(n, c.Switch) and self.sections(n) is None for n in walk(node.body))
        self.indent = 2
        if irregular:
            self.machine, self.cases = [[]], []
            self.targets = {}
            for n in walk(node.body):
                if isinstance(n, c.Label):
                    self.targets[n.name] = self.new_block()
            self.indent = 5
            self.start(0)
        for item in node.body.block_items or []:
            self.statement(item)
        ret = self.ty.ret
        none = isinstance(ret, (Void, Rec))
        last = "" if none else self.show(0, ret) if isinstance(ret, Num) else "0"
        if irregular:
            self.line(f"break 'body {last};" if last else "break 'body;")
            body = ["        let mut at = 0;", "        'run: loop {", "            match at {"]
            for i, lines in enumerate(self.machine):
                body += [f"                {i} => {{", *lines, "                }"]
            body += ["                _ => unreachable!(),", "            }", "        }"]
        else:
            body = self.lines + ([f"        {last}"] if last else [])
        head = f"{'pub ' if public else ''}fn {rust}({', '.join(['m: &mut Mem', *params])}){'' if none else ' -> ' + ret.rust} {{"
        start = [f"    let mut {n}: {t.rust} = {self.show(0, t) if isinstance(t, Num) else '0'};" for n, t in self.locals]
        if self.frame:
            start.insert(0, f"    let fp = m.enter({self.frame});")
            start += ["    " + x for x in copies]
            return "\n".join([head, *start, f"    let result{'' if none else ': ' + ret.rust} = 'body: {{", *body, "    };", "    m.leave(fp);", "    result", "}"])
        return "\n".join([head, *start, "    'body: {", *body, "    }", "}"])


def _labels(node):
    """Whether a case label of this switch hides inside a statement."""
    if isinstance(node, (c.Case, c.Default)):
        return True
    return not isinstance(node, c.Switch) and any(_labels(child) for child in node)


def _base(node):
    """The variable whose own memory an expression names."""
    while isinstance(node, (c.StructRef, c.ArrayRef)):
        if isinstance(node, c.StructRef) and node.type == "->":
            return None
        node = node.name
    return node if isinstance(node, c.ID) else None


# -- program --------------------------------------------------------------------------------------------------------------


_LAYOUT = re.compile(r"packed|aligned|ms_struct|gcc_struct|scalar_storage|mode|vector|cleanup|constructor|destructor|weak|alias|ifunc|transparent|naked")


def _attributes(source, path):
    """Take out what only advises the compiler, and refuse what changes the program."""
    if re.search(r"^\s*#\s*pragma\s+pack|\b_Pragma\s*\(", source, re.M):
        raise ValueError(f"{path.name}: packed structs are not supported")
    out, at = [], 0
    for found in re.finditer(r"\b(?:__attribute__|__attribute|__declspec)\s*\(", source):
        if found.start() < at:
            continue
        end, depth = found.end(), 1
        while depth and end < len(source):
            depth += {"(": 1, ")": -1}.get(source[end], 0)
            end += 1
        inner = source[found.end():end]
        if bad := _LAYOUT.search(inner):
            line = source.rfind("#line", 0, found.start())
            where = source[line:found.start()].split("\n", 1) if line >= 0 else ["", source[:found.start()]]
            start = re.match(r'#line (\d+)(?: "([^"]*)")?', where[0])
            number = (int(start.group(1)) if start else 1) + where[-1].count("\n")
            raise ValueError(f"{start.group(2) if start and start.group(2) else path.name}:{number}: attribute {inner.strip('() ')} is not supported ({bad.group(0)})")
        out += [source[at:found.start()], "\n" * inner.count("\n")]
        at = end
    return "".join(out) + source[at:]


def _parse(path, read, include_dirs, flags, long_size, *, frontend="pycparser"):
    if frontend == "clang":
        from .clang_frontend import parse_c_with_clang
        tree = parse_c_with_clang(path, include_dirs=include_dirs, extra_flags=flags)
        # It leaves out what the system's headers define, so the types of <stdint.h> and the like come from here.
        own = {entry.name for entry in tree.ext if isinstance(entry, c.Typedef)}
        fixed = [entry for entry in c_parser.CParser().parse(_FIXED).ext if isinstance(entry, c.Typedef) and entry.name not in own]
        tree.ext = [*fixed, *tree.ext]
        return tree
    from .project import Preprocessor

    defines = dict(f[2:].partition("=")[::2] if "=" in f else (f[2:], "1") for f in flags if f.startswith("-D"))
    pre = Preprocessor(include_dirs=[*include_dirs, *(Path(f[2:]) for f in flags if f.startswith("-I"))], defines=defines, read_include=read)
    pre.keep_lines = pre.line_markers = True
    most = "2147483647L" if long_size == 4 else "9223372036854775807L"
    pre.obj_macros.update({"LONG_MAX": most, "LONG_MIN": f"(-{most}-1L)", "ULONG_MAX": "4294967295UL" if long_size == 4 else "18446744073709551615UL",
                           "SEEK_SET": "0", "SEEK_CUR": "1", "SEEK_END": "2", "LC_ALL": "0", "LC_NUMERIC": "4", "__restrict": "restrict", "__restrict__": "restrict", "__inline": "inline", "__inline__": "inline", "__extension__": "",
                           "RAND_MAX": "32767" if os.name == "nt" else "2147483647", "BUFSIZ": "512"})
    pre.fn_macros.update({
        "va_start": (["ap", "last"], "((ap) = __um_va_begin())"), "va_end": (["ap"], "((void)(ap))"), "va_copy": (["to", "from"], "((to) = (from))"),
        "va_arg": (["ap", "T"], "(*(T *)__um_va_next(&(ap)))"), "offsetof": (["T", "f"], "((size_t)&((T *)0)->f)"),
    })
    source = _attributes(pre.process(read(path), path), path)
    try:
        return c_parser.CParser().parse(f'{_FIXED}\n#line 1 "{path.name}"\n{source}', filename=path.name)
    except c_parser.ParseError as exc:
        raise ValueError(str(exc)) from exc


def _declare(flat, unit, tree, bodies, public):
    """Types, functions and variables of a file. Variables get their addresses now and their values once all are known."""
    later = []
    flat.reads_errno |= any(isinstance(n, c.ID) and n.name == "errno" for n in walk(tree))
    for entry in tree.ext:
        if isinstance(entry, c.Typedef):
            unit.typedefs[entry.name] = flat.type(entry.type, unit)
            continue
        if isinstance(entry, (c.Pragma, c.StaticAssert)):
            continue
        decl = entry.decl if isinstance(entry, c.FuncDef) else entry
        if decl.name is None:
            flat.type(c.TypeDecl(None, [], None, decl.type), unit)
            continue
        if decl.name == "errno" and "extern" in decl.storage:
            continue
        ty = flat.type(decl.type, unit)
        static = "static" in decl.storage
        table = unit.names if static else flat.shared
        thing = unit.names.get(decl.name) or table.get(decl.name)
        if isinstance(ty, Fn):
            if thing is None:
                thing = Thing("function", ty, flat.rust_name(decl.name, unit, static))
            if isinstance(entry, c.FuncDef):
                if any(t is thing for t, *_ in bodies):
                    reject(decl, f"duplicate function {decl.name}")
                if ty.params or not thing.ty.params:
                    thing.ty = ty
                bodies.append((thing, unit, entry, public and not static))
            table[decl.name] = unit.names[decl.name] = thing
            continue
        if isinstance(ty, Arr) and ty.count is None and decl.init is not None:
            ty = Arr(ty.of, Body(flat, unit, Fn(VOID, ())).count(ty, decl.init))
        if thing is None:
            thing = Thing("global", ty, None)
        elif isinstance(thing.ty, Arr) and thing.ty.count is None:
            thing.ty = ty
        table[decl.name] = unit.names[decl.name] = thing
        if "extern" in decl.storage and decl.init is None:
            continue
        if isinstance(ty, Rec) and not ty.complete or isinstance(ty, (Void, Arr)) and not getattr(ty, "count", 1):
            reject(decl, "variable of an incomplete type")
        if thing.at is None:
            thing.at = flat.reserve(ty.size, flat.decl_align(decl, ty, unit, [{}]))
        if decl.init is not None:
            later.append((unit, thing, decl))
    return later


def _call_typed(thing, name, signature, public):
    """The flat version of a function that hybrid mode wrote as plain Rust: a call to it."""
    ret, params = thing.ty.ret, [p.rust for p in thing.ty.params]
    shown = "()" if isinstance(ret, Void) else ret.rust
    if (shown, params) != signature or thing.ty.variadic:
        raise ValueError(f"{name}: typed and flat memory disagree about its signature")
    given = "".join(f", a{i}: {p}" for i, p in enumerate(params))
    return (f"{'pub ' if public else ''}fn {thing.at}(_m: &mut Mem{given}){'' if shown == '()' else ' -> ' + shown} {{\n"
            f"    typed::{name}({', '.join(f'a{i}' for i in range(len(params)))})\n}}\n")


def _emit(flat, trees, public, known=frozenset(), capture=None, typed=None):
    """Rust of the functions. ``known`` holds what a library already defines for its test driver."""
    bodies, later = [], []
    for unit, tree in trees:
        later += _declare(flat, unit, tree, bodies, public)
    defined = {id(t) for t, *_ in bodies} | set(known)
    for unit, _ in trees:
        for name, thing in list(unit.names.items()):
            if thing.kind == "function" and id(thing) not in defined and name in _LIBRARY:
                del unit.names[name]      # a prototype of a C library function
                flat.shared.pop(name, None)
    for unit, thing, decl in later:
        Body(flat, unit, Fn(VOID, ())).static(thing.at, thing.ty, decl.init)
    parts, info = [], {}
    for thing, unit, node, visible in bodies:
        name = node.decl.name
        parts.append(_call_typed(thing, name, typed[name], visible) if name in (typed or {}) else Body(flat, unit, thing.ty).emit(node, thing.at, visible))
        ret = thing.ty.ret
        info[node.decl.name] = {"return": ret.name if isinstance(ret, Rec) else ret.rust, "parameters": [p.rust for p in thing.ty.params],
                                "public": visible and node.decl.name != "main", "test": not public}
        if capture is not None:
            capture.append((thing, unit, node, visible))
    text = "\n".join(parts)
    for unit, _ in trees:
        for name, thing in unit.names.items():
            missing = thing.kind == "function" and id(thing) not in defined and (thing.at in flat.pointers or re.search(rf"\b{re.escape(thing.at)}\(m\b", text))
            if missing:
                raise ValueError(f"{unit.path.name}: {name} is used but not defined in these files")
    return parts, info


def _flat_const_params(node):
    """Indices of pointer/array parameters whose immediate pointee is const-qualified."""
    result = set()
    params = node.decl.type.args.params if node.decl.type.args else []
    for idx, p in enumerate(params):
        if not isinstance(p, c.Decl):
            continue
        ty = p.type
        if isinstance(ty, (c.PtrDecl, c.ArrayDecl)):
            quals = getattr(ty.type, "quals", None) or ()
            if "const" in quals:
                result.add(idx)
    return result


def _escaping_uses(node, by_name, defs, escape, edge):
    """Report each use of a pointer in ``by_name`` other than ``p->f``, ``*p``, a null test or a call."""

    def pointer(sub):
        return by_name.get(sub.name) if isinstance(sub, c.ID) else None

    if isinstance(node, c.ID):
        if node.name in by_name:
            escape(by_name[node.name])
        return
    if isinstance(node, c.StructRef):
        if node.type != "->" or pointer(node.name) is None:
            _escaping_uses(node.name, by_name, defs, escape, edge)
        return
    if isinstance(node, c.UnaryOp) and node.op in ("*", "!", "sizeof") and pointer(node.expr) is not None:
        return
    if isinstance(node, c.If) and pointer(node.cond) is not None:
        skip = {id(node.cond)}
    elif isinstance(node, c.BinaryOp) and node.op in ("==", "!=", "&&", "||"):
        skip = {id(side) for side in (node.left, node.right) if pointer(side) is not None}
    elif isinstance(node, c.FuncCall) and isinstance(node.name, c.ID) and node.args:
        skip = {id(node.name)}
        args = node.args.exprs
        one_struct = (
            node.name.name in ("memcpy", "memmove", "memset", "memcmp") and len(args) == 3
            and isinstance(args[2], c.UnaryOp) and args[2].op == "sizeof"
            and isinstance(args[2].expr, c.UnaryOp) and args[2].expr.op == "*"
        )
        for at, arg in enumerate(args):
            idx = pointer(arg)
            if idx is None:
                _escaping_uses(arg, by_name, defs, escape, edge)
            elif node.name.name in defs:
                edge(idx, node.name.name, at)
            elif not (one_struct and pointer(args[2].expr.expr) == idx):
                escape(idx)
        return
    else:
        skip = set()
    for child in node:
        if id(child) not in skip:
            _escaping_uses(child, by_name, defs, escape, edge)


def _flat_single_struct_params(captured):
    """Return ``{fn_name: set[param_idx]}`` for ``Ptr(Rec)`` params that only ever reach one struct."""
    defs = {}
    for thing, _, node, _ in captured:
        params = [p for p in (node.decl.type.args.params if node.decl.type.args else []) if isinstance(p, c.Decl)]
        names = [p.name for p in params]
        defs[node.decl.name] = (thing, node, names)

    non_single = {name: set() for name in defs}
    call_edges = []  # (caller_name, caller_param_idx, callee_name, callee_param_idx)

    for name, (thing, node, names) in defs.items():
        ptr_rec = {
            idx: pname
            for idx, (pname, pty) in enumerate(zip(names, thing.ty.params))
            if isinstance(pty, Ptr) and isinstance(pty.to, Rec)
        }
        if not ptr_rec:
            continue
        by_name = {pname: idx for idx, pname in ptr_rec.items()}
        # Only uses that touch the one struct are allowed; any other use may reach its neighbours.
        for child in node.body:
            _escaping_uses(child, by_name, defs, non_single[name].add,
                           lambda idx, callee, at, caller=name: call_edges.append((caller, idx, callee, at)))

    changed = True
    while changed:
        changed = False
        for caller, cidx, callee, kidx in call_edges:
            if kidx in non_single[callee] and cidx not in non_single[caller]:
                non_single[caller].add(cidx)
                changed = True

    return {
        name: {
            idx
            for idx, pty in enumerate(thing.ty.params)
            if isinstance(pty, Ptr) and isinstance(pty.to, Rec) and idx not in non_single[name]
        }
        for name, (thing, _, _) in defs.items()
    }


def _flat_rec_names(trees):
    """Map ``id(Rec) -> name`` preferring struct tag name, then typedef name."""
    names = {}
    for unit, _ in trees:
        for td_name, ty in unit.typedefs.items():
            if isinstance(ty, Rec):
                if ty.name:
                    names.setdefault(id(ty), ty.name)
                else:
                    names.setdefault(id(ty), td_name)
    return names


def _image(name, data):
    data = bytes(data).rstrip(b"\0")
    text = "".join(chr(b) if 32 <= b < 127 and b not in b'"\\' else f"\\x{b:02x}" for b in data)
    lines = [text] if len(text) < 180 else _broken(text)
    return f'static {name}: &[u8] = b"' + "\\\n    ".join(lines) + '";'


def _broken(text):
    """Lines of a byte string. A line that starts with a space would lose it, so it is written as a number."""
    out, at = [], 0
    while at < len(text):
        end = min(len(text), at + 160)
        while end < len(text) and (text[max(0, end - 3):end].count("\\") and re.search(r"\\(x.?)?$", text[at:end])):
            end -= 1
        piece = text[at:end]
        out.append("\\x20" + piece[1:] if piece.startswith(" ") else piece)
        at = end
    return out


def _registered(flat, start=0):
    items = [(n, rust, sig) for n, rust, sig in sorted(flat.pointers.values()) if n >= start]
    return "".join(f"    m.register(Box::new({rust} as {sig}));\n" for _, rust, sig in items)


def translate_flat(files, drivers, read, hashes, cc_flags, *, c_abi=False, long_bytes=None, frontend="pycparser", typed=None):
    long_size = HOST_LONG if long_bytes is None else long_bytes
    if frontend == "clang" and long_size != HOST_LONG:
        raise ValueError(f"clang reads this C with a long of {HOST_LONG} bytes; use --frontend pycparser with --long-bytes {long_size}")
    if long_size not in (4, 8):
        raise ValueError("a C long has 4 or 8 bytes")
    roots = sorted({path.parent for path in files})
    flat = Flat(long_size)

    def load(paths):
        return [(Unit(p), _parse(p, read, roots, cc_flags.get(p.resolve(), ()), long_size, frontend=frontend)) for p in paths]

    trees = load(files)
    captured = [] if c_abi else None
    parts, functions = _emit(flat, trees, True, capture=captured, typed=typed)
    if not parts:
        raise ValueError("no C function definitions")
    header = "#![forbid(unsafe_code)]\n#![allow(unused, non_snake_case, non_camel_case_types, non_upper_case_globals, unreachable_code, arithmetic_overflow, unconditional_panic)]"
    runtime = (_RUNTIMES / "c_rt.rs").read_text(encoding="utf-8").rstrip() + "\n\n" + (_RUNTIMES / "c_mem.rs").read_text(encoding="utf-8").rstrip().replace(
        "    pub const BASE: u64 = 4096;", f"    pub const BASE: u64 = 4096;\n    /// Bytes of a C long.\n    pub const LONG: u64 = {long_size};")
    main = next(((t, info) for t, info in functions.items() if t == "main"), None)
    if main and drivers:
        raise ValueError("test driver must define main and the library must not")

    def entry(info, begin):
        params = info["parameters"]
        if params not in ([], ["i32", "u64"], ["i32", "u64", "u64"]):
            raise ValueError("unsupported parameters of main")
        args = "" if not params else ", argc, argv" + (", 0" if len(params) == 3 else "")
        more = "        let (argc, argv) = c_mem::arguments(m);\n" if params else ""
        code = f"c_main(m{args})"
        code = f"{{ {code}; 0 }}" if info["return"] == "()" else code
        return f"fn main() {{\n    c_mem::run(|| {{\n        let m = &mut {begin};\n{more}        {code}\n    }})\n}}"

    start = f"/// The memory of the program with its constants and variables.\npub fn start() -> Mem {{\n    let mut m = Mem::new(IMAGE, {len(flat.image)});\n{_registered(flat)}    m\n}}"
    out = [header, "use c_mem::*;" if main else "pub use c_mem::*;", _image("IMAGE", flat.image), start, *flat.library_wrappers(), *parts]
    if main:
        out.append(entry(functions["main"], "start()"))
    result = {"src/main.rs" if main else "src/lib.rs": "\n\n".join([*out, runtime]) + "\n"}
    if drivers:
        first = -(-(flat.first + len(flat.image)) // 16) * 16
        known = len(flat.pointers)
        test = Flat(long_size, first, flat.pointers)
        test.shared, test.rust_names = flat.shared, set(flat.rust_names)
        test_parts, info = _emit(test, load(drivers), False, {id(t) for t in flat.shared.values()})
        if "main" not in info:
            raise ValueError("test driver must define main and the library must not")
        own = test.library_wrappers()
        begin = "with_tests()"
        begin_fn = f"fn with_tests() -> Mem {{\n    let mut m = start();\n    m.extend({first}, IMAGE, {len(test.image)});\n{_registered(test, known)}    m\n}}"
        result["tests/original.rs"] = "\n\n".join([header, "use migrated::*;\nuse migrated::c_rt;\nuse migrated::c_mem;", _image("IMAGE", test.image), begin_fn, *own, *test_parts, entry(info["main"], begin)]) + "\n"
        functions.update(info)
    exported_structs = []
    if c_abi:
        if main:
            raise ValueError("--c-abi is only supported for library crates")
        singles_map = _flat_single_struct_params(captured)
        public_entries = [
            {
                "name": node.decl.name,
                "rust": thing.at,
                "ret": thing.ty.ret,
                "params": thing.ty.params,
                "param_names": [getattr(p, "name", None) or "" for p in (node.decl.type.args.params if node.decl.type.args else [])],
                "const_params": _flat_const_params(node),
                "single_params": singles_map.get(node.decl.name, set()),
                "variadic": thing.ty.variadic,
            }
            for thing, _, node, visible in captured
            if visible and node.decl.name != "main"
        ]
        from .ffi import generate_flat_bridge
        ffi_files, exported_structs = generate_flat_bridge(public_entries, _flat_rec_names(trees))
        result.update(ffi_files)
    report = {
        "schema": "c-rust-v1", "kind": "binary" if main else "library", "memory": "flat", "long_bytes": long_size,
        "inputs": [{"file": path.name, "sha256": digest} for path, digest in hashes.items()],
        "functions": functions, "tables": [], "globals": [], "structs": exported_structs, "enums": [], "c_abi": bool(c_abi), "frontend": frontend, "proof": False,
    }
    return result, report
