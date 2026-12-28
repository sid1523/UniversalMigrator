"""Lower C scalar, float, struct, slice, pointer and stdlib expressions to safe Rust."""
import json
import re
from dataclasses import replace

from pycparser import c_ast as c

from .program import ALLOCATORS, called, is_null, unwrap
from .types import (
    Pointer,
    Value,
    byte_string,
    cell,
    common,
    default_expr,
    floating,
    function_name,
    integer,
    is_bool,
    is_float,
    is_fn,
    is_handle,
    is_int,
    is_struct,
    kind,
    literal,
    prod,
    promote,
    reject,
    rust_ident,
    rust_type,
    struct_name,
    type_size,
)

_PRINTF_RE = re.compile(r"%([-+0 #]*)(\*|\d*)(?:\.(\*|\d*))?(hh|h|ll|l|z|j|t)?([diuoxXcsfFeEgG%])")
_PLAIN = re.compile(r"-?[\w.]+|\(-?[\w.]+( as \w+)?\)")

_MATH_UNARY = {
    "fabs": ("f64", "abs"), "fabsf": ("f32", "abs"),
    "sqrt": ("f64", "sqrt"), "sqrtf": ("f32", "sqrt"),
    "floor": ("f64", "floor"), "floorf": ("f32", "floor"),
    "ceil": ("f64", "ceil"), "ceilf": ("f32", "ceil"),
    "round": ("f64", "round"), "roundf": ("f32", "round"),
    "trunc": ("f64", "trunc"), "truncf": ("f32", "trunc"),
    "sin": ("f64", "sin"), "sinf": ("f32", "sin"),
    "cos": ("f64", "cos"), "cosf": ("f32", "cos"),
    "tan": ("f64", "tan"), "tanf": ("f32", "tan"),
    "exp": ("f64", "exp"), "expf": ("f32", "exp"),
    "log": ("f64", "ln"), "logf": ("f32", "ln"),
    "log2": ("f64", "log2"), "log2f": ("f32", "log2"),
    "log10": ("f64", "log10"), "log10f": ("f32", "log10"),
    "asin": ("f64", "asin"), "asinf": ("f32", "asin"),
    "acos": ("f64", "acos"), "acosf": ("f32", "acos"),
    "atan": ("f64", "atan"), "atanf": ("f32", "atan"),
    "sinh": ("f64", "sinh"), "sinhf": ("f32", "sinh"),
    "cosh": ("f64", "cosh"), "coshf": ("f32", "cosh"),
    "tanh": ("f64", "tanh"), "tanhf": ("f32", "tanh"),
    "cbrt": ("f64", "cbrt"), "cbrtf": ("f32", "cbrt"),
    "expm1": ("f64", "exp_m1"), "expm1f": ("f32", "exp_m1"),
    "log1p": ("f64", "ln_1p"), "log1pf": ("f32", "ln_1p"),
    "__builtin_fabs": ("f64", "abs"), "__builtin_fabsf": ("f32", "abs"),
}
_MATH_BINARY = {
    "fmin": ("f64", "min"), "fminf": ("f32", "min"),
    "fmax": ("f64", "max"), "fmaxf": ("f32", "max"),
    "pow": ("f64", "powf"), "powf": ("f32", "powf"),
    "hypot": ("f64", "hypot"), "hypotf": ("f32", "hypot"),
    "atan2": ("f64", "atan2"), "atan2f": ("f32", "atan2"),
    "copysign": ("f64", "copysign"), "copysignf": ("f32", "copysign"),
}
_MATH_PRED = {
    "isnan": "is_nan", "isinf": "is_infinite", "isfinite": "is_finite",
    "signbit": "is_sign_negative",
    "__builtin_isnan": "is_nan", "__builtin_isfinite": "is_finite",
    "__builtin_signbit": "is_sign_negative", "__builtin_signbitf": "is_sign_negative",
}
_SPECIAL_FLOAT_IDS = {
    "INFINITY": Value("f32::INFINITY", "f32"),
    "NAN": Value("f32::NAN", "f32"),
    "HUGE_VAL": Value("f64::INFINITY", "f64"),
    "HUGE_VALF": Value("f32::INFINITY", "f32"),
}
_BUILTIN_LIBC_ALIAS = {
    "__builtin_memcpy": "memcpy", "__builtin_memmove": "memmove",
    "__builtin_memset": "memset", "__builtin_memcmp": "memcmp",
    "__builtin_memchr": "memchr", "__builtin_strlen": "strlen",
    "__builtin_strnlen": "strnlen", "__builtin_strcmp": "strcmp",
    "__builtin_strncmp": "strncmp", "__builtin_strcpy": "strcpy",
    "__builtin_strncpy": "strncpy", "__builtin_strcat": "strcat",
    "__builtin_strncat": "strncat", "__builtin_strchr": "strchr",
    "__builtin_strrchr": "strrchr", "__builtin_strstr": "strstr",
}
_BUILTIN_OVERFLOW = {
    "__builtin_add_overflow": "overflowing_add",
    "__builtin_sadd_overflow": "overflowing_add",
    "__builtin_saddll_overflow": "overflowing_add",
    "__builtin_uadd_overflow": "overflowing_add",
    "__builtin_uaddll_overflow": "overflowing_add",
    "__builtin_sub_overflow": "overflowing_sub",
    "__builtin_ssub_overflow": "overflowing_sub",
    "__builtin_ssubll_overflow": "overflowing_sub",
    "__builtin_usub_overflow": "overflowing_sub",
    "__builtin_usubll_overflow": "overflowing_sub",
    "__builtin_mul_overflow": "overflowing_mul",
    "__builtin_smul_overflow": "overflowing_mul",
    "__builtin_smulll_overflow": "overflowing_mul",
    "__builtin_umul_overflow": "overflowing_mul",
    "__builtin_umulll_overflow": "overflowing_mul",
}
_CTYPE_PREDS = {
    "isdigit": "is_ascii_digit",
    "isxdigit": "is_ascii_hexdigit",
    "isalpha": "is_ascii_alphabetic",
    "isalnum": "is_ascii_alphanumeric",
    "isspace": "is_ascii_whitespace",
    "isupper": "is_ascii_uppercase",
    "islower": "is_ascii_lowercase",
    "isprint": "is_ascii_graphic",
    "iscntrl": "is_ascii_control",
    "ispunct": "is_ascii_punctuation",
}
# Where C's "C" locale and Rust's ASCII tests differ: \\v is a space, and a space can be printed.
_CTYPE_RANGES = {"isspace": "9..=13 | 32", "isprint": "32..=126"}


class _Never(list):
    """Collects nothing: the format needs the general code."""

    def append(self, item):
        pass


def effectful(code):
    """Whether Rust code may do more than compute a value."""
    return "{" in code or "\x01" in code


def kind_is_cursor(ty):
    return ty.endswith("**")


class Expressions:
    def _root_name(self, base):
        return re.match(r"\(?\*?(\w*)", base).group(1)

    def _is_writable(self, base):
        root = self._root_name(base)
        return root.startswith("heap_") or base in self.writable or root in self.writable

    def _need_writable(self, node, base):
        if not self._is_writable(base):
            reject(node, "write through read-only pointer")

    def _check_alive(self, node, name):
        if name in self.freed:
            reject(node, f"use after free of {name}")

    def _check_unsequenced(self, node, name):
        if self._seq_mutated is not None:
            if name in self._seq_mutated:
                reject(node, f"unsequenced modification of {name}")
            self._seq_mutated.add(name)

    # -- places ----------------------------------------------------------------------------------------------------

    def text_pointer(self, code):
        return Pointer(code, f"c_rt::text_at({code})", "i8", static=True)

    def static_slice(self, ptr):
        if ptr.offset == f"c_rt::text_at({ptr.base})":
            return ptr.base
        return f"&{ptr.base}[{'' if ptr.index() == '0' else ptr.index()}..]"

    def _resolve_field(self, node):
        """Return (struct place, StructField, name of the variable that holds it)."""
        value = self.expr(node.name)
        if node.type == "->":
            if isinstance(value, Value) and is_handle(value.ty):
                heap, at = f"heap_{value.ty[2:]}", self._settle(value.code)
                # An index that needs the heap itself is computed before the heap is borrowed for the node.
                place = f"c_rt::node({at}, {heap})" if "\x01" in at else f"{heap}[{at}]"
                value = Value(place, "struct:" + value.ty[2:])
            elif isinstance(value, Pointer) and value.base and is_struct(value.item) and not value.dims:
                value = Value(value.slot(), value.item)
            else:
                reject(node, "pointer has no known buffer origin")
        if not isinstance(value, Value) or not is_struct(value.ty):
            reject(node, "unsupported struct field access")
        sdef = self.structs.get(struct_name(value.ty))
        if sdef is None:
            reject(node, f"unknown struct {struct_name(value.ty)}")
        f = sdef.field(node.field.name)
        if f is None:
            reject(node, f"unknown field {node.field.name} on {sdef.name}")
        return value.code, f, value.code

    def read(self, node):
        value = self.expr(node)
        if not isinstance(value, Value) or value.ty == "()" or is_struct(value.ty) or is_handle(value.ty) or is_fn(value.ty):
            reject(node, "expected a scalar value")
        return value

    def pointer(self, node, *, write=False):
        ptr = self.expr(node)
        if not isinstance(ptr, Pointer) or not ptr.base:
            reject(node, "pointer has no known buffer origin")
        if write:
            self._need_writable(node, ptr.base)
        return ptr

    def _tag(self):
        self._tags += 1
        return self._tags

    def once(self, body):
        """A block with an effect, tagged so that emitting it twice is noticed."""
        return f"{{ \x03{self._tag()}\x03{body} }}"

    def _settle(self, code):
        """While the target of an assignment is computed, an index with an effect becomes a statement of its own."""
        if self._hoist and (effectful(code) or "heap_" in code):
            return self.temporary(code)
        return code

    def place(self, node, *, write=False):
        """The element, or the row, that ``a[i]`` or ``*p`` names."""
        if isinstance(node, c.ArrayRef):
            value, delta = self.expr(node.name), self.read(node.subscript)
            delta = "0isize" if delta.code == "0i32" else delta.cast("isize")
        elif isinstance(node, c.UnaryOp) and node.op == "*":
            value, delta = self.expr(node.expr), "0isize"
        else:
            reject(node, "unsupported lvalue")
        if isinstance(value, Value) and is_handle(value.ty):
            struct = value.ty[2:]
            at = value.code if delta == "0isize" else f"({value.code} + {delta})"
            return Pointer("heap_" + struct, self._settle(at), "struct:" + struct)
        if not isinstance(value, Pointer) or not value.base:
            reject(node, "pointer has no known buffer origin")
        if write:
            self._need_writable(node, value.base)
        if value.dims:
            delta = delta if delta == "0isize" else f"({delta} * {prod(value.dims)})"
            return replace(value.add(delta), dims=value.dims[1:], row=True)
        value = value.add(delta)
        return replace(value, offset=self._settle(value.offset))

    def load(self, ptr):
        """The value of a place."""
        if ptr.row:
            return replace(ptr, row=False)
        code = ptr.slot()
        if ptr.item == "text":
            return self.text_pointer(code)
        if ptr.item == "i8" and not (ptr.single and not ptr.base.startswith("buf_")):
            return Value(f"({code} as i8)", "i8")
        return Value(code, ptr.item)

    def target_type(self, node):
        """Type of an assignment's target and whether it owns a block, without evaluating the target."""
        if isinstance(node, c.StructRef):
            hoist, sequence, self._seq_mutated = self._hoist, self._seq_mutated, None
            f = self._resolve_field(node)[1]
            self._hoist, self._seq_mutated = hoist, sequence
            return f.own or f.ty, bool(f.own)
        if isinstance(node, c.ID):
            entry = self.expr(node) if node.name not in self.freed else self.env[node.name]
            if isinstance(entry, Value):
                return entry.ty, False
            if entry.static:
                return "text", False
            return entry.item, True
        sequence, self._seq_mutated = self._seq_mutated, None
        item = self.place(node).item
        self._seq_mutated = sequence
        return item, False

    def lvalue(self, node):
        """(Rust place, C type, whether it owns a block) of something that can be assigned."""
        if isinstance(node, c.ID):
            if node.name not in self.env:
                reject(node, "write through read-only pointer" if node.name in self.tables or node.name in self.consts else f"unknown identifier {node.name}")
            entry = self.env[node.name]
            if node.name in self.arrays:
                reject(node, "cannot assign to an array")
            if isinstance(entry, Value):
                self._need_writable(node, entry.code)
                return entry.code, entry.ty, False
            if entry.static:
                return entry.base, "text", False
            return entry.base, entry.item, True
        if isinstance(node, c.StructRef):
            owner, f, root = self._resolve_field(node)
            if f.array_len is not None:
                reject(node, "cannot assign directly to array field")
            self._need_writable(node, root)
            return f"{owner}.{rust_ident(f.name)}", f.own or f.ty, bool(f.own)
        ptr = self.place(node, write=True)
        if ptr.row:
            reject(node, "cannot assign to a row")
        return ptr.slot(), ptr.item, False

    def _bytes(self, node):
        """Whether a char target is an array element, which Rust stores as an unsigned byte."""
        if isinstance(node, c.ArrayRef):
            return True
        if isinstance(node, c.UnaryOp):
            ptr = self.expr(node.expr) if isinstance(node.expr, c.ID) else None
            return not (isinstance(ptr, Pointer) and ptr.single and not ptr.base.startswith("buf_"))
        return False

    def stored(self, target, ty, node):
        return Value(f"({target} as i8)", "i8") if ty == "i8" and self._bytes(node) else Value(target, ty)

    def in_memory(self, code, ty, node):
        return f"({code} as u8)" if ty == "i8" and self._bytes(node) else code

    def convert(self, node, ty, *, moving=False):
        """The value of an expression as C converts it to ``ty``."""
        inner = unwrap(node)
        if ty == "text":
            value = self.expr(node)
            if isinstance(value, Pointer) and not value.base:
                return "&[]"
            if not isinstance(value, Pointer) or not value.static:
                reject(node, "a stored string must live as long as the program")
            return self.static_slice(value)
        if is_handle(ty) and called(inner) in ("malloc", "calloc"):
            struct = ty[2:]
            return f"heap_{struct}.alloc({self._requested(inner, 'struct:' + struct)}, || {rust_ident(struct)}::default())"
        if is_handle(ty) or is_fn(ty):
            if is_null(node):
                return default_expr(ty)
        value = self.expr(node)
        if not isinstance(value, Value):
            reject(node, "pointer assigned to scalar")
        if is_struct(ty):
            if value.ty != ty:
                reject(node, f"expected {ty}, got {value.ty}")
            local = moving and isinstance(inner, c.ID) and value.code == f"v_{inner.name}"
            if not self.structs.copies(ty) and not isinstance(inner, c.FuncCall) and not local:
                reject(node, "copying a struct that owns a block would give the block two owners")
            return value.code
        return value.cast(ty)

    # -- increments and conditions ---------------------------------------------------------------------------------

    def _inc_dec(self, node):
        op, postfix = node.op[-1], node.op.startswith("p")
        if isinstance(node.expr, c.ID):
            self._check_unsequenced(node, node.expr.name)
            entry = self.expr(node.expr)
            if isinstance(entry, Pointer):
                if node.expr.name in self.arrays or not re.fullmatch(r"v_\w+|\(\*v_\w+\)", entry.offset):
                    reject(node, "cannot increment an array")
                if entry.single:
                    reject(node, "cannot increment a single-struct reference")
                step = f"{entry.offset} {op}= {entry.stride}"
                offset = self.once(f"let pos = {entry.offset}; {step}; pos" if postfix else f"{step}; {entry.offset}")
                return replace(entry, offset=offset)
        target, ty, own = self.lvalue(node.expr)
        if own or ty == "text" or effectful(target):
            reject(node, "unsupported increment/decrement target")
        value = self.stored(target, ty, node.expr)
        one = Value(f"1.0{ty}", ty) if is_float(ty) else Value("1i32", "i32")
        after = self.in_memory(self.binary(node, op, value, one).cast(ty), ty, node.expr)
        if postfix:
            return Value(self.once(f"let old = {value.code}; {target} = {after}; old"), ty)
        return Value(self.once(f"{target} = {after}; {value.code}"), ty)

    def _branch(self, visit, node):
        """Evaluate something that may not run: its effects stay inside it."""
        hoist, sequence = self._hoist, self._seq_mutated
        self._hoist, self._seq_mutated = False, set()
        try:
            return visit(node)
        finally:
            self._hoist, self._seq_mutated = hoist, sequence

    def truth(self, node):
        if isinstance(node, c.UnaryOp) and node.op == "!":
            return f"!({self.truth(node.expr)})"
        if isinstance(node, c.BinaryOp):
            if node.op in ("&&", "||"):
                return f"({self._branch(self.truth, node.left)} {node.op} {self._branch(self.truth, node.right)})"
            if node.op in ("==", "!=", "<", "<=", ">", ">="):
                a, b = self.expr(node.left), self.expr(node.right)
                if isinstance(a, Value) and isinstance(b, Value) and is_bool(a.ty) and is_bool(b.ty) and node.op in ("==", "!="):
                    return f"({a.code} {node.op} {b.code})"
                return self.compare(node, node.op, a, b)
        value = self.expr(node)
        if isinstance(value, Pointer):
            return "true" if value.single else f"({value.offset} >= 0)"
        if value.ty == "()":
            reject(node, "void condition")
        if is_bool(value.ty):
            return value.code
        if is_handle(value.ty):
            return f"({value.code} >= 0)"
        if is_fn(value.ty):
            return f"{value.code}.is_some()"
        if is_float(value.ty):
            return f"({value.code} != 0.0)"
        return f"({value.code} != 0)"

    def compare(self, node, op, a, b):
        """A comparison as a Rust condition."""
        null = [isinstance(x, Pointer) and not x.base or isinstance(x, Value) and x.code == "0i32" for x in (a, b)]
        for x, other_null in ((a, null[1]), (b, null[0])):
            if other_null and op in ("==", "!="):
                want = "" if op == "!=" else "!"
                if isinstance(x, Value) and is_fn(x.ty):
                    return f"({want}{x.code}.is_some())"
                if isinstance(x, Value) and is_handle(x.ty):
                    return f"({x.code} {op} -1)"
                if isinstance(x, Pointer) and x.base:
                    return ("false" if op == "==" else "true") if x.single else f"({x.offset} {op} -1)"
        if isinstance(a, Pointer) and isinstance(b, Pointer):
            if a.base and a.base == b.base and a.single == b.single:
                return f"({a.offset} {op} {b.offset})"
            reject(node, "pointers with incompatible origins")
        if isinstance(a, Pointer) or isinstance(b, Pointer):
            reject(node, "comparison of a pointer with a number")
        if is_handle(a.ty) or is_handle(b.ty):
            if a.ty != b.ty:
                reject(node, "comparison of unrelated pointers")
            return f"({a.code} {op} {b.code})"
        if any(is_fn(x.ty) or is_struct(x.ty) or x.ty == "()" for x in (a, b)):
            reject(node, "unsupported comparison")
        ty = common(a.ty, b.ty)
        left = a.cast(ty)
        return f"({f'({left})' if op == '<' and left.endswith(ty) else left} {op} {b.cast(ty)})"

    def _sizeof_expr(self, node):
        if isinstance(node.expr, c.Typename):
            names = {"typedefs": self.typedefs, "structs": self.structs, "enums": self.enum_names}
            size = type_size(kind(node.expr.type, **names), self.structs)
            if isinstance(node.expr.type, c.ArrayDecl) or size is None:
                reject(node, "unsupported sizeof")
            return Value(f"{size}u64", "u64")
        if isinstance(node.expr, c.ID) and node.expr.name in self.arrays:
            return Value(f"{self.arrays[node.expr.name]}u64", "u64")
        if isinstance(node.expr, c.ID) and node.expr.name in self.tables and node.expr.name not in self.env:
            _, ty, _, count = self.tables[node.expr.name]
            return Value(f"{count * type_size(ty, self.structs)}u64", "u64")
        hoist, sequence = self._hoist, self._seq_mutated
        self._hoist, self._seq_mutated = False, None
        try:
            if isinstance(node.expr, c.StructRef):
                _, f, _ = self._resolve_field(node.expr)
                size = 8 if f.own else type_size(f.ty, self.structs) * (1 if f.array_len is None else f.array_len)
            elif isinstance(node.expr, (c.ArrayRef, c.UnaryOp)) and (isinstance(node.expr, c.ArrayRef) or node.expr.op == "*"):
                at = self.expr(node.expr.name if isinstance(node.expr, c.ArrayRef) else node.expr.expr)
                size = type_size("struct:" + at.ty[2:] if isinstance(at, Value) else at.item, self.structs) * (
                    1 if isinstance(at, Value) else at.stride)
            elif isinstance(node.expr, c.Constant) and node.expr.type == "string":
                size = len(literal(node.expr)) + 1
            else:
                value = self.expr(node.expr)
                size = 8 if isinstance(value, Pointer) else type_size(value.ty, self.structs)
        finally:
            self._hoist, self._seq_mutated = hoist, sequence
        if size is None:
            reject(node, "unsupported sizeof")
        return Value(f"{size}u64", "u64")

    def expr(self, node):
        if isinstance(node, c.ID):
            if node.name == "NULL":
                return Pointer("", "-1isize", "i8")
            if node.name in self.env:
                self._check_alive(node, node.name)
                return self.env[node.name]
            if node.name in _SPECIAL_FLOAT_IDS:
                return _SPECIAL_FLOAT_IDS[node.name]
            if node.name in self.enums:
                return Value(f"{self.enums[node.name]}i32", "i32")
            if node.name in self.consts:
                return Value(rust_ident(node.name), self.consts[node.name][0])
            if node.name in self.tables:
                name, item, dims, _ = self.tables[node.name]
                return Pointer(name, "0isize", item, dims=dims, static=True)
            if node.name in self.signatures:
                ty = self.program.function_type(node, node.name)
                return Value(f"{rust_type(ty)}::Some({function_name(node.name)})", ty)
            reject(node, f"unknown identifier {node.name}")
        if isinstance(node, c.Constant):
            if node.type == "string":
                return Pointer(byte_string(literal(node)), "0isize", "i8", static=True)
            if node.type in ("float", "double"):
                return floating(node)
            return integer(node)
        if isinstance(node, c.Cast):
            ty = kind(node.to_type.type, typedefs=self.typedefs, structs=self.structs, enums=self.enum_names)
            if ty == "()":
                return self.expr(node.expr)
            if is_handle(ty) or is_fn(ty):
                value = Value(self.convert(node.expr, ty), ty)
                return Pointer("", "-1isize", "i8") if is_null(node) else value
            if ty.endswith("*"):
                if is_null(node.expr):
                    return Pointer("", "-1isize", "i8")
                ptr = self.pointer(node.expr)
                target_item = ty[:-1]
                # Allow byte-pointer reinterpretation (char* <-> unsigned char*).
                if ptr.item == target_item or {ptr.item, target_item} <= {"i8", "u8"}:
                    return replace(ptr, item=target_item)
                reject(node, f"incompatible pointer cast from {ptr.item}* to {ty}")
            return Value(self.read(node.expr).cast(ty), ty)
        if isinstance(node, c.CompoundLiteral):
            ty = kind(node.type.type, typedefs=self.typedefs, structs=self.structs, enums=self.enum_names)
            if not is_struct(ty):
                reject(node, "unsupported compound literal")
            return Value(self._initial(node.init, ty), ty)
        if isinstance(node, c.StructRef):
            owner, f, _ = self._resolve_field(node)
            place = f"{owner}.{rust_ident(f.name)}"
            if f.array_len is not None:
                return Pointer(place, "0isize", f.ty, dims=f.dims)
            if f.own:
                return Pointer(place, f"{place}.at()", f.own)
            return self.text_pointer(place) if f.ty == "text" else Value(place, f.ty)
        if isinstance(node, c.UnaryOp) and node.op == "*" and isinstance(node.expr, (c.ID, c.StructRef)):
            value = self.expr(node.expr)
            if isinstance(value, Value) and is_fn(value.ty):
                return value
        if isinstance(node, c.ArrayRef) or (isinstance(node, c.UnaryOp) and node.op == "*"):
            return self.load(self.place(node))
        if isinstance(node, c.UnaryOp):
            if node.op in ("++", "--", "p++", "p--"):
                return self._inc_dec(node)
            if node.op == "&":
                target = node.expr
                if isinstance(target, c.ArrayRef) or (isinstance(target, c.UnaryOp) and target.op == "*"):
                    ptr = self.place(target)
                    if ptr.base.startswith("heap_") and ptr.base.isidentifier():
                        return Value(ptr.offset, "h:" + ptr.base[5:])
                    if ptr.row:
                        reject(node, "address of a row")
                    return ptr
                if isinstance(target, c.ID) and target.name in self.arrays:
                    reject(node, "address of an array")
                value = self.expr(target)
                if isinstance(target, c.StructRef) and isinstance(value, Pointer) and value.offset == "0isize":
                    return value
                if isinstance(value, Value) and is_fn(value.ty) and isinstance(target, c.ID) and target.name not in self.env:
                    return value
                if isinstance(value, Value) and isinstance(target, (c.ID, c.StructRef)) and value.ty != "()":
                    if is_struct(value.ty) and struct_name(value.ty) in self.structs.handles:
                        if match := re.fullmatch(r"heap_\w+\[(.*)\]", value.code):
                            return Value(match.group(1), "h:" + struct_name(value.ty))
                        reject(node, "address of a node stored inside another value")
                    return Pointer(value.code, "0isize", value.ty, single=True)
                reject(node, "unsupported address-of expression")
            if node.op == "!":
                return Value(f"(!{self.truth(node.expr)} as i32)", "i32")
            if node.op == "sizeof":
                return self._sizeof_expr(node)
            val = self.read(node.expr)
            if is_float(val.ty):
                if node.op == "+":
                    return val
                if node.op == "-":
                    return Value(f"(-{val.code})", val.ty)
                reject(node, f"unsupported float unary operator {node.op}")
            ty = promote(val.ty)
            arg = val.cast(ty)
            if node.op == "+":
                return Value(arg, ty)
            if node.op == "-":
                return Value(f"({arg}).wrapping_neg()" if ty.startswith("u") else f"(-{arg})", ty)
            if node.op == "~":
                return Value(f"(!{arg})", ty)
            reject(node, f"unsupported unary operator {node.op}")
        if isinstance(node, c.Assignment):
            return self._assign_expr(node)
        if isinstance(node, c.ExprList):
            if not node.exprs:
                reject(node, "empty comma expression")
            saved = self._seq_mutated
            stmts = []
            for e in node.exprs[:-1]:
                self._seq_mutated = set()
                stmts.append(self.expr(e).code + ";")
            self._seq_mutated = set()
            last = self.expr(node.exprs[-1])
            self._seq_mutated = saved
            return Value(f"{{ {' '.join(stmts)} {last.code} }}", last.ty)
        if isinstance(node, c.BinaryOp):
            if node.op in ("&&", "||"):
                return Value(f"({self.truth(node)} as i32)", "i32")
            return self.binary(node, node.op, self.expr(node.left), self.expr(node.right))
        if isinstance(node, c.TernaryOp):
            cond = self._branch(self.truth, node.cond)
            a, b = self._branch(self.expr, node.iftrue), self._branch(self.expr, node.iffalse)
            if isinstance(a, Pointer) and isinstance(b, Pointer):
                if (a.base == b.base or not a.base or not b.base) and not a.single and not b.single:
                    return replace(a if a.base else b, offset=f"(if {cond} {{ {a.offset} }} else {{ {b.offset} }})")
                if a.static and b.static and a.item == b.item and not a.dims:
                    return self.text_pointer(f"(if {cond} {{ {self.static_slice(a)} }} else {{ {self.static_slice(b)} }})")
                reject(node, "pointers with incompatible origins")
            null = next((x for x in (a, b) if isinstance(x, Pointer) and not x.base), None)
            if null is not None:
                ty = (b if null is a else a).ty
                a, b = (Value(default_expr(ty), ty) if x is null else x for x in (a, b))
            if not isinstance(a, Value) or not isinstance(b, Value) or "()" in (a.ty, b.ty):
                reject(node, "unsupported conditional expression")
            same = a.ty == b.ty and not is_int(a.ty) and not is_bool(a.ty)
            if same and is_struct(a.ty) and not self.structs.copies(a.ty):
                reject(node, "copying a struct that owns a block would give the block two owners")
            ty = a.ty if same else common(a.ty, b.ty)
            return Value(f"(if {cond} {{ {a.cast(ty)} }} else {{ {b.cast(ty)} }})", ty)
        if isinstance(node, c.FuncCall) and isinstance(node.name, c.ID):
            if node.name.name not in self.env and node.name.name not in self.tables:
                return self.call(node, node.name.name, node.args.exprs if node.args else [])
        if isinstance(node, c.FuncCall):
            return self._pointer_call(node)
        reject(node, f"unsupported expression {type(node).__name__}")

    def _assign_expr(self, node):
        """Evaluate an assignment occurring inside an expression, e.g. `(c = *p++) != 0`."""
        left = node.lvalue
        if isinstance(left, c.ID) and left.name in self.env and self._borrowed(left.name):
            entry, value = self.env[left.name], self.expr(node.rvalue)
            if node.op != "=":
                value = self.binary(node, node.op[:-1], entry, value)
            if not isinstance(value, Pointer) or value.base not in ("", entry.base) or not entry.base:
                reject(node, "pointer assignment inside an expression needs a pointer that already has this buffer")
            return replace(entry, offset=self.once(f"{entry.offset} = {value.offset}; {entry.offset}"))
        rhs = None if node.op == "=" else self.expr(node.rvalue)
        ty, own = self.target_type(left)
        if rhs is None:
            code = self.owned(node.rvalue, ty) if own else self.convert(node.rvalue, ty)
        target, ty, own = self.lvalue(left)
        if own:
            if rhs is not None or not isinstance(left, c.ID) or left.name not in self.owners:
                reject(node, "unsupported assignment expression")
            self.freed.discard(left.name)
            entry = self.env[left.name]
            return replace(entry, offset=self.once(f"{target} = {code}; {entry.offset} = {target}.at(); {entry.offset}"))
        if rhs is not None:
            if effectful(target):
                reject(node, "compound assignment with effectful index")
            code = self.binary(node, node.op[:-1], self.stored(target, ty, left), rhs).cast(ty)
        if ty == "text" or (is_struct(ty) and not self.structs.copies(ty)):
            reject(node, "unsupported assignment expression")
        return Value(self.once(f"let __v = {code}; {target} = {self.in_memory('__v', ty, left)}; __v"), ty)

    def binary(self, node, op, a, b):
        if op in ("==", "!=", "<", "<=", ">", ">="):
            return Value(f"({self.compare(node, op, a, b)} as i32)", "i32")
        if isinstance(a, Pointer) and isinstance(b, Pointer):
            if op == "-" and a.base and a.base == b.base and not a.single and not b.single and a.dims == b.dims:
                return Value(f"((({a.offset} - {b.offset}) / {a.stride}) as i64)" if a.dims else f"(({a.offset} - {b.offset}) as i64)", "i64")
            reject(node, "pointers with incompatible origins")
        if isinstance(b, Pointer) and op == "+":
            a, b = b, a
        if isinstance(a, Pointer) or isinstance(b, Pointer):
            if isinstance(a, Pointer) and a.base and not a.single and op in ("+", "-") and isinstance(b, Value) and is_int(b.ty):
                delta = b.cast("isize") if not a.dims else f"({b.cast('isize')} * {a.stride})"
                return a.add(delta if op == "+" else f"(-{delta})")
            reject(node, "unsupported pointer arithmetic")
        if is_handle(a.ty) or is_handle(b.ty):
            if op == "-" and a.ty == b.ty:
                return Value(f"(({a.code} - {b.code}) as i64)", "i64")
            if op in ("+", "-") and is_handle(a.ty) and is_int(b.ty):
                return Value(f"({a.code} {op} {b.cast('isize')})", a.ty)
            reject(node, "unsupported pointer arithmetic")
        if any(is_struct(x.ty) or is_fn(x.ty) or x.ty == "()" for x in (a, b)):
            reject(node, "expected a scalar value")
        if op in ("<<", ">>"):
            if is_float(a.ty) or is_float(b.ty):
                reject(node, "bitwise shift on floating-point value")
            ty = promote(a.ty)
            return Value(f"({a.cast(ty)} {op} {b.code})", ty)
        ty = common(a.ty, b.ty)
        left, right = a.cast(ty), b.cast(ty)
        if is_float(ty):
            if op not in ("+", "-", "*", "/"):
                reject(node, f"unsupported float operator {op}")
            return Value(f"({left} {op} {right})", ty)
        wrapping = {"+": "add", "-": "sub", "*": "mul"}
        if ty.startswith("u") and op in wrapping:
            return Value(f"({left}).wrapping_{wrapping[op]}({right})", ty)
        if op not in ("+", "-", "*", "/", "%", "^", "&", "|"):
            reject(node, f"unsupported operator {op}")
        return Value(f"({left} {op} {right})", ty)

    def _format_printf(self, node, args, at):
        """printf's bytes: ``print!`` arguments when Rust formats them the same way, and code for the general case."""
        raw = literal(args[at]).split(b"\0", 1)[0]
        text = raw.decode("latin-1")
        rest = iter(args[at + 1:])
        simple, plain, values, cursor = [], [], [], 0

        def argument():
            arg = next(rest, None)
            if arg is None:
                reject(node, "missing printf argument")
            return arg

        for m in _PRINTF_RE.finditer(text):
            flags, width, precision, length, spec = m.groups()
            chunk = text[cursor:m.start()]
            if "%" in chunk:
                reject(node, "unsupported printf format specifier")
            simple.append(chunk.replace("{", "{{").replace("}", "}}"))
            cursor = m.end()
            if spec == "%":
                if flags or width or precision is not None or length:
                    reject(node, "unsupported %% modifier")
                simple.append("%")
                continue
            for star in (width, precision):
                if star == "*":
                    values.append(f"c_rt::Arg::I({self.read(argument()).cast('i32')} as i64)")
            arg = argument()
            if spec == "s":
                p = self.pointer(arg)
                if cell(p.item) != "u8" or length:
                    reject(arg, "%s needs a string")
                values.append(f"c_rt::Arg::S(&{p.base}[{p.index()}..])")
                simple = None
            elif spec in "fFeEgG":
                values.append(f"c_rt::Arg::F({self.read(arg).cast('f64')})")
                simple = None
            else:
                value = self.read(arg)
                if is_float(value.ty):
                    reject(arg, f"%{spec} needs an integer")
                bits = {"hh": 8, "h": 16, "ll": 64, "z": 64, "j": 64, "t": 64}.get(length, 32)
                signed = spec in "dic"
                code = value.cast(("i" if signed else "u") + str(bits))
                values.append(f"c_rt::Arg::{'I' if signed else 'U'}({code} as {'i64' if signed else 'u64'})")
                if spec == "c" or precision is not None or width == "*" or set(flags) - {"-", "0"}:
                    simple = None
                elif simple is not None:
                    how = ("<" if "-" in flags else "0" if "0" in flags and width else "") + width + (spec if spec in "xXo" else "")
                    simple.append(f"{{:{how}}}" if how and how != "<" else "{}")
                    plain.append(code)
            if simple is None:
                simple = _Never()
        if "%" in text[cursor:]:
            reject(node, "unsupported printf format specifier")
        if next(rest, None) is not None:
            reject(node, "extra printf arguments")
        code = f"&c_rt::format({byte_string(raw)[:-3]}\", &[{', '.join(values)}])"
        if isinstance(simple, _Never) or not text.isascii():
            return None, code
        if any("\x01" in value for value in plain):  # print! borrows its arguments; a call among them needs copies
            plain = [f"{{ {value} }}" for value in plain]
        return ", ".join([json.dumps("".join(simple) + text[cursor:].replace("{", "{{").replace("}", "}}")), *plain]), code

    # -- calls -----------------------------------------------------------------------------------------------------

    def _arguments(self, node, args, kinds, callee):
        """Lower the arguments of a call. Returns statements to run first, Rust arguments, pointers and shared buffers."""
        program = self.program
        facts = callee if callee in program.definitions else next((n for n, t in program.taken.items() if t == callee), None)
        writes, single, owned, static = (group.get(facts, set()) for group in (program.writes, program.single, program.owned, program.static))
        if len(args) != len(kinds):
            reject(node, f"wrong argument count for {callee}")
        first, values, pointers = [], {}, {}
        for index, (arg, ty) in enumerate(zip(args, kinds)):
            if ty.endswith("**"):
                inner = arg.expr if isinstance(arg, c.UnaryOp) and arg.op == "&" else c.ID("*" + arg.name) if isinstance(arg, c.ID) else None
                name = getattr(inner, "name", None)
                if not isinstance(inner, c.ID) or name not in self.env or not self._borrowed(name) or not self.env[name].base:
                    reject(arg, "multi-level pointers are not supported here: pass the address of a pointer that has a buffer")
                p = self.env[name]
                if cell(p.item) != cell(ty.rstrip("*")):
                    reject(arg, "incompatible pointer argument")
                if index in writes:
                    self._need_writable(arg, p.base)
                values[index] = [f"&{'mut ' if index in writes else ''}{p.base}[..]", f"&mut {p.offset}"]
                pointers[index] = replace(p, offset="0isize")
            elif index in owned:
                values[index] = [self.owned(arg, ty[:-1])]
            elif index in static:
                values[index] = [self.convert(arg, "text")]
            elif ty.endswith("*") and is_null(arg) and facts and index not in single and index not in program.nulls[facts]:
                values[index] = [f"&{'mut ' if index in writes else ''}[]"]   # nobody asks whether it is null
            elif ty.endswith("*") and is_null(arg):
                reject(arg, f"NULL for an argument that {callee} compares with NULL, keeps or takes as a reference is not supported")
            elif ty.endswith("*"):
                p = self.pointer(arg, write=index in writes)
                if cell(p.item) != cell(ty[:-1]) or p.stride != (self._row(callee, index) if callee in program.definitions else 1):
                    reject(arg, f"incompatible pointer argument: {p.item}* for {ty}")
                pointers[index] = p
            else:
                code = self.convert(arg, ty)
                if (pointers or values) and any(k.endswith("*") for k in kinds[:index]) and not _PLAIN.fullmatch(code):
                    self._temporaries += 1
                    first.append(f"let arg_{self._temporaries} = {code};")
                    code = f"arg_{self._temporaries}"
                values[index] = [code]
        if callee in program.replaces or (callee not in program.definitions and program.replaces & set(program.taken)):
            for name, entry in self.env.items():
                if isinstance(entry, Pointer) and entry.base and name not in self.arrays and self._borrowed(name) and not entry.static:
                    root = self._root_name(entry.base)
                    if "." in entry.base and any(self._root_name(p.base) == root for p in pointers.values()) or root.startswith("g_"):
                        reject(node, f"{name} may point into a block that {callee} replaces")
        shared, copied = {}, {}
        by_global = {g.name: source for source, g in program.globals.items()}
        for index, p in pointers.items():
            root = self._root_name(p.base)
            if root in by_global and by_global[root] in program.uses.get(callee, ()) and p.base in (root, f"(*{root})"):
                shared[index] = root
        for index, p in pointers.items():
            for other in (i for i in pointers if i < index):
                q = pointers[other]
                together = facts in program.related and {(index, other), (other, index)} & program.related[facts]
                if isinstance(shared.get(index), int) or isinstance(shared.get(index), str) or isinstance(shared.get(other), str):
                    continue
                if not together and not (index in writes or other in writes):
                    continue
                if p.base == q.base and not p.single and not q.single and not kinds[index].endswith("**") and not kinds[other].endswith("**"):
                    shared[index] = shared.get(other, other)
                elif self._can_snapshot_field_slice(callee, index, p, other, q, writes):
                    copied[index] = p
                elif self._can_snapshot_field_slice(callee, other, q, index, p, writes):
                    copied[other] = q
                elif self._overlap(p.base, q.base):
                    reject(node, "two arguments point into the same value and one of them is written")
        if shared and callee not in program.definitions:
            reject(node, "arguments of a call through a pointer share a buffer")
        reps = {r for r in shared.values() if isinstance(r, int)}
        for index, p in pointers.items():
            if index in values:
                continue
            ref = "&mut " if index in writes else "&"
            if index in copied:
                self._temporaries += 1
                tmp = f"arg_{self._temporaries}"
                first.append(f"let {tmp} = {p.base};")
                start = p.index()
                values[index] = [f"&{tmp}[{'' if start == '0' else start}..]"]
            elif isinstance(shared.get(index), str) and p.single:
                values[index] = []
            elif index in shared:
                values[index] = [p.offset]
            elif index in reps:
                group = {index} | {i for i, r in shared.items() if r == index}
                values[index] = [f"&{'mut ' if group & writes else ''}{p.base}[..]", p.offset]
            elif index in single:
                values[index] = [ref + p.slot()]
            elif p.single:
                values[index] = [f"std::slice::{'from_mut' if index in writes else 'from_ref'}({ref}{p.slot()})"]
            else:
                start = p.index()
                values[index] = [f"{ref}{p.base}[{'' if start == '0' else start}..]"]
        roots = {self._root_name(p.base) for i, p in pointers.items() if not isinstance(shared.get(i), str)}
        return first, [code for i in range(len(args)) for code in values[i]], pointers, tuple(sorted(shared.items())), roots

    def _row(self, callee, index):
        from .types import row_dims
        arg = self.program.parameters[callee][index]
        return prod(row_dims(arg.type, self.enums, self.consts)) if isinstance(arg.type, (c.ArrayDecl, c.PtrDecl)) else 1

    def _can_snapshot_field_slice(self, callee, slice_idx, slice_ptr, struct_idx, struct_ptr, writes):
        """True when ``slice_ptr`` is a read-only Copy array field of ``struct_ptr`` untouched by ``callee``."""
        if slice_idx in writes or slice_ptr.single or not struct_ptr.single:
            return False
        field = None
        for prefix in (struct_ptr.base + ".", f"(*{struct_ptr.base})."):
            if slice_ptr.base.startswith(prefix):
                field = slice_ptr.base[len(prefix):]
                break
        if field is None or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", field):
            return False
        defn = self.program.definitions.get(callee)
        params = self.program.parameters.get(callee)
        if defn is None or not params or struct_idx >= len(params):
            return False
        if not self.program.structs.copies(slice_ptr.item):
            return False
        owner_param = params[struct_idx].name
        # Confirm owner_param only ever appears as owner_param->other_field (never raw, never ->field).
        ok = True

        def walk(n, parent=None):
            nonlocal ok
            if not ok or n is None:
                return
            if isinstance(n, c.StructRef) and isinstance(n.name, c.ID) and n.name.name == owner_param:
                if n.type != "->" or n.field.name == field:
                    ok = False
                return
            if isinstance(n, c.ID) and n.name == owner_param:
                ok = False
                return
            for _, child in n.children():
                walk(child, n)

        walk(defn.body)
        return ok

    @staticmethod
    def _overlap(a, b):
        def norm(s):
            s = s.strip()
            while s.startswith("(*") and ")" in s:
                idx = s.find(")")
                s = s[2:idx] + s[idx + 1:]
            return s.lstrip("*").strip()
        a, b = norm(a), norm(b)
        if a.startswith("heap_") and b.startswith("heap_") and a.split("[")[0] == b.split("[")[0]:
            return True
        short, long = sorted((a, b), key=len)
        return long == short or long.startswith((short + ".", short + "["))

    def _finish_call(self, node, target, label, first, values, roots):
        self.calls.add(label)
        self.program.pending_checks.append((node, label, roots))
        call = f"{target}({', '.join(values)}\x01A{label}~{self._tag()}\x01)"
        return f"({{ {' '.join(first)} {call} }})" if first else call

    def _direct_call(self, node, name, args):
        first, values, pointers, shared, roots = self._arguments(node, args, self.signatures[name][1], name)
        self.program.function(name, shared)
        label = self.program.label((name, shared))
        return self._finish_call(node, function_name(name) + label[len(name):], label, first, values, roots), pointers, shared

    def _pointer_call(self, node):
        value = self.expr(node.name)
        if not isinstance(value, Value) or not is_fn(value.ty):
            reject(node, "call of something that is not a function")
        ret, kinds = self.structs.fns[int(value.ty[3:])]
        first, values, _, _, roots = self._arguments(node, node.args.exprs if node.args else [], kinds, value.ty)
        return Value(self._finish_call(node, f'({value.code}.expect("null function pointer"))', value.ty, first, values, roots), ret)

    def _ordered(self, node, name, args):
        """qsort and bsearch with a comparison function that is named in the call."""
        key, (base, count, size, compare) = (None, args) if name == "qsort" else (args[0], args[1:])
        compare = unwrap(compare)
        compare = compare.expr if isinstance(compare, c.UnaryOp) and compare.op == "&" else compare
        func = compare.name if isinstance(compare, c.ID) and compare.name not in self.env else None
        if func not in self.program.definitions:
            reject(node, f"{name} needs a comparison function that is named in the call")
        items = self.pointer(base, write=name == "qsort")
        ret, kinds = self.signatures[func]
        single = self.program.single[func]
        if (ret != "i32" or len(kinds) != 2 or any(not k.endswith("*") or cell(k[:-1]) != cell(items.item) for k in kinds)
                or self.program.writes[func] or items.single or items.dims):
            reject(node, f"{func} does not compare elements of the type that {name} gets")
        self.program.function(func, ())
        self.calls.add(func)
        self.program.pending_checks.append((node, func, {self._root_name(items.base)}))
        state = f"\x01A{func}~{self._tag()}\x01"
        width = type_size(items.item, self.structs)
        whole = (f"let n = {self.read(count).cast('usize')}; assert!({self.read(size).cast('u64')} == {width}, \"size of an element\"); let at = {items.index()};")
        if name == "qsort":
            left, right = (f"&{v}[0]" if i in single else v for i, v in enumerate("ab"))
            return Value(f"{{ {whole} c_rt::sort(&mut {items.base}[at..][..n], |a, b| {function_name(func)}({left}, {right}{state})); }}", "()")
        wanted = self.pointer(key)
        if cell(wanted.item) != cell(items.item):
            reject(node, "bsearch for a key of another type")
        first = f"&{wanted.slot()}" if 0 in single else f"std::slice::from_ref(&{wanted.slot()})" if wanted.single else f"&{wanted.base}[{'' if wanted.index() == '0' else wanted.index()}..]"
        second = "&b[0]" if 1 in single else "b"
        return replace(items, offset=f"{{ {whole} let found = c_rt::search(&{items.base}[at..][..n], |b| {function_name(func)}({first}, {second}{state})); "
                                     "if found < 0 { -1 } else { at as isize + found } }")

    def call(self, node, name, args):
        if name in _BUILTIN_LIBC_ALIAS:
            return self.call(node, _BUILTIN_LIBC_ALIAS[name], args)
        if name == "__builtin_expect" and len(args) == 2:
            return self.read(args[0])
        if name == "__builtin_inf" and not args:
            return Value("f64::INFINITY", "f64")
        if name == "__builtin_inff" and not args:
            return Value("f32::INFINITY", "f32")
        if name == "__builtin_nan" and len(args) == 1:
            return Value("f64::NAN", "f64")
        if name == "__builtin_nanf" and len(args) == 1:
            return Value("f32::NAN", "f32")
        # GCC/Clang bit builtins adapted from immunant/c2rust (BSD-3-Clause) into safe Rust
        if name in ("__builtin_clz", "__builtin_clzll") and len(args) == 1:
            cast_ty = "u64" if name.endswith("ll") else "u32"
            return Value(f"(({self.read(args[0]).cast(cast_ty)}).leading_zeros() as i32)", "i32")
        if name in ("__builtin_ctz", "__builtin_ctzll") and len(args) == 1:
            cast_ty = "u64" if name.endswith("ll") else "u32"
            return Value(f"(({self.read(args[0]).cast(cast_ty)}).trailing_zeros() as i32)", "i32")
        if name in ("__builtin_popcount", "__builtin_popcountll") and len(args) == 1:
            cast_ty = "u64" if name.endswith("ll") else "u32"
            return Value(f"(({self.read(args[0]).cast(cast_ty)}).count_ones() as i32)", "i32")
        if name in ("__builtin_ffs", "__builtin_ffsll") and len(args) == 1:
            cast_ty = "u64" if name.endswith("ll") else "u32"
            return Value(
                f"({{ let __x = {self.read(args[0]).cast(cast_ty)}; "
                f"if __x == 0 {{ 0i32 }} else {{ (__x.trailing_zeros() + 1) as i32 }} }})",
                "i32",
            )
        if name == "__builtin_bswap16" and len(args) == 1:
            return Value(f"({self.read(args[0]).cast('u16')}).swap_bytes()", "u16")
        if name == "__builtin_bswap32" and len(args) == 1:
            return Value(f"({self.read(args[0]).cast('u32')}).swap_bytes()", "u32")
        if name == "__builtin_bswap64" and len(args) == 1:
            return Value(f"({self.read(args[0]).cast('u64')}).swap_bytes()", "u64")
        if name in _BUILTIN_OVERFLOW and len(args) == 3:
            op = _BUILTIN_OVERFLOW[name]
            a = self.read(args[0])
            b = self.read(args[1])
            out_ptr = self.pointer(args[2], write=True)
            out_ty = out_ptr.item
            if not is_int(out_ty):
                reject(node, f"{name} output pointer must point to an integer")
            target = out_ptr.slot()
            return Value(
                f"({{ let (__r, __ov) = ({a.cast('i128')}).{op}({b.cast('i128')}); "
                f"let __n = __r as {out_ty}; {target} = __n; "
                f"((__ov || ((__n as i128) != __r)) as i32) }})",
                "i32",
            )
        if name == "assert" and len(args) == 1:
            return Value(f"assert!({self.truth(args[0])})", "()")
        if name in self.signatures:
            ret = self.signatures[name][0]
            if not ret.endswith("*"):
                return Value(self._direct_call(node, name, args)[0], ret)
            mode = self.program.result_mode(node, name)
            if mode == "own":
                reject(node, f"the block returned by {name} needs a variable that owns it")
            code, pointers, shared = self._direct_call(node, name, args)
            if mode == "text":
                return self.text_pointer(code)
            if mode[0] == "global":
                return Pointer(mode[1], code, ret[:-1])
            _, index, path = mode
            p = pointers[index]
            whole = path or p.offset == "0isize" or kind_is_cursor(self.signatures[name][1][index]) or index in dict(shared) or index in dict(shared).values()
            offset = code if whole else f"{{ let at = {p.offset}; let found = {code}; if found < 0 {{ -1 }} else {{ at + found }} }}"
            base = p.slot() + path if path else p.base
            return Pointer(base, offset, ret[:-1])
        if name == "free" and len(args) == 1:
            inner = unwrap(args[0])
            if is_null(inner):
                return Value("()", "()")
            value = self.expr(inner)
            if isinstance(value, Value) and is_handle(value.ty):
                return Value(f"heap_{value.ty[2:]}.free({value.code})", "()")
            if not isinstance(value, Pointer) or not self._owns(inner, value):
                reject(node, "free of a pointer that does not own a block")
            self._need_writable(node, value.base)
            if isinstance(inner, c.ID):
                if inner.name in self.moving:
                    return Value(f"{{ assert!({value.offset} <= 0, \"free of an inner pointer\"); {value.base}.free() }}", "()")
                self.freed.add(inner.name)
            return Value(f"{value.base}.free()", "()")
        if name in ALLOCATORS:
            reject(node, "a new block needs a variable or a field that owns it")
        if name == "exit" and len(args) == 1:
            return Value(f"std::process::exit({self.read(args[0]).cast('i32')})", "()")
        if name == "abs" and len(args) == 1:
            return Value(f"({self.read(args[0]).cast('i32')}).abs()", "i32")
        if name == "llabs" and len(args) == 1:
            return Value(f"({self.read(args[0]).cast('i64')}).abs()", "i64")
        if name in _MATH_UNARY and len(args) == 1:
            ty, method = _MATH_UNARY[name]
            return Value(f"({self.read(args[0]).cast(ty)}).{method}()", ty)
        if name in ("fmod", "fmodf") and len(args) == 2:
            ty = "f32" if name.endswith("f") else "f64"
            return Value(f"({self.read(args[0]).cast(ty)} % {self.read(args[1]).cast(ty)})", ty)
        if name in _MATH_BINARY and len(args) == 2:
            ty, method = _MATH_BINARY[name]
            a = self.read(args[0]).cast(ty)
            b = self.read(args[1]).cast(ty)
            return Value(f"({a}).{method}({b})", ty)
        if name in _MATH_PRED and len(args) == 1:
            pty = "f32" if name.endswith("f") else "f64"
            return Value(f"(({self.read(args[0]).cast(pty)}).{_MATH_PRED[name]}() as i32)", "i32")
        if name in _CTYPE_PREDS and len(args) == 1:
            v = self.read(args[0]).cast("u8")
            if name in _CTYPE_RANGES:
                return Value(f"(matches!({v}, {_CTYPE_RANGES[name]}) as i32)", "i32")
            return Value(f"({v}.{_CTYPE_PREDS[name]}() as i32)", "i32")
        if name == "tolower" and len(args) == 1:
            v = self.read(args[0]).cast("u8")
            return Value(f"({v}.to_ascii_lowercase() as i32)", "i32")
        if name == "toupper" and len(args) == 1:
            v = self.read(args[0]).cast("u8")
            return Value(f"({v}.to_ascii_uppercase() as i32)", "i32")
        if name == "strlen" and len(args) == 1:
            p = self.pointer(args[0])
            return Value(f'({p.base}[{p.index()}..].iter().position(|&b| b == 0).expect("missing NUL") as u64)', "u64")
        if name == "strnlen" and len(args) == 2:
            p = self.pointer(args[0])
            lim = self.read(args[1]).cast("usize")
            return Value(
                f'({{ let s = &{p.base}[{p.index()}..]; let lim = ({lim}).min(s.len()); '
                f's[..lim].iter().position(|&b| b == 0).unwrap_or(lim) as u64 }})',
                "u64",
            )
        if name == "strcmp" and len(args) == 2:
            a, b = self.pointer(args[0]), self.pointer(args[1])
            return Value(
                f"({{ let sa = {a.base}[{a.index()}..].split(|&x| x == 0).next().unwrap_or(&[]); "
                f"let sb = {b.base}[{b.index()}..].split(|&x| x == 0).next().unwrap_or(&[]); "
                f"sa.cmp(sb) as i32 }})",
                "i32",
            )
        if name == "strncmp" and len(args) == 3:
            a, b = self.pointer(args[0]), self.pointer(args[1])
            n = self.read(args[2]).cast("usize")
            return Value(
                f"({{ let n = {n}; let sa = &{a.base}[{a.index()}..]; let sb = &{b.base}[{b.index()}..]; "
                f"let la = sa[..n.min(sa.len())].split(|&x| x == 0).next().unwrap_or(&[]); "
                f"let lb = sb[..n.min(sb.len())].split(|&x| x == 0).next().unwrap_or(&[]); "
                f"la.cmp(lb) as i32 }})",
                "i32",
            )
        if name == "strchr" and len(args) == 2:
            p = self.pointer(args[0])
            ch = self.read(args[1]).cast("u8")
            offset_expr = (
                f"{{ let start = {p.index()}; let ch = {ch}; let hay = &{p.base}[start..]; "
                f"let end = hay.iter().position(|&b| b == 0).map_or(hay.len(), |k| k + 1); "
                f"match hay[..end].iter().position(|&b| b == ch) {{ Some(k) => (start + k) as isize, None => -1isize }} }}"
            )
            return Pointer(p.base, offset_expr, p.item, p.elem)
        if name == "strrchr" and len(args) == 2:
            p = self.pointer(args[0])
            ch = self.read(args[1]).cast("u8")
            offset_expr = (
                f"{{ let start = {p.index()}; let ch = {ch}; let hay = &{p.base}[start..]; "
                f"let end = hay.iter().position(|&b| b == 0).map_or(hay.len(), |k| k + 1); "
                f"match hay[..end].iter().rposition(|&b| b == ch) {{ Some(k) => (start + k) as isize, None => -1isize }} }}"
            )
            return Pointer(p.base, offset_expr, p.item, p.elem)
        if name == "memchr" and len(args) == 3:
            p = self.pointer(args[0])
            ch = self.read(args[1]).cast("u8")
            n = self.read(args[2]).cast("usize")
            offset_expr = (
                f"{{ let start = {p.index()}; let ch = {ch}; let n = {n}; "
                f"match {p.base}[start..][..n].iter().position(|&b| b == ch) "
                f"{{ Some(k) => (start + k) as isize, None => -1isize }} }}"
            )
            return Pointer(p.base, offset_expr, p.item, p.elem)
        if name == "strcpy" and len(args) == 2:
            dst = self.pointer(args[0], write=True)
            src = self.pointer(args[1])
            return Value(
                f"{{ let d = {dst.index()}; let s = {src.index()}; "
                f"let n = {src.base}[s..].iter().position(|&b| b == 0).expect(\"missing NUL\") + 1; "
                f"{dst.base}[d..][..n].copy_from_slice(&{src.base}[s..][..n]); }}",
                "()",
            )
        if name == "strncpy" and len(args) == 3:
            dst = self.pointer(args[0], write=True)
            src = self.pointer(args[1])
            n = self.read(args[2]).cast("usize")
            return Value(
                f"{{ let d = {dst.index()}; let s = {src.index()}; let n = {n}; "
                f"let mut k = 0usize; while k < n {{ let b = {src.base}[s + k]; {dst.base}[d + k] = b; k += 1; if b == 0 {{ break; }} }} "
                f"while k < n {{ {dst.base}[d + k] = 0u8; k += 1; }} }}",
                "()",
            )
        if name == "strcat" and len(args) == 2:
            dst = self.pointer(args[0], write=True)
            src = self.pointer(args[1])
            return Value(
                f"{{ let d0 = {dst.index()}; let s0 = {src.index()}; "
                f"let dlen = {dst.base}[d0..].iter().position(|&b| b == 0).expect(\"missing NUL\"); "
                f"let slen = {src.base}[s0..].iter().position(|&b| b == 0).expect(\"missing NUL\") + 1; "
                f"{dst.base}[d0 + dlen..][..slen].copy_from_slice(&{src.base}[s0..][..slen]); }}",
                "()",
            )
        if name == "strncat" and len(args) == 3:
            dst = self.pointer(args[0], write=True)
            src = self.pointer(args[1])
            n = self.read(args[2]).cast("usize")
            return Value(
                f"{{ let d0 = {dst.index()}; let s0 = {src.index()}; let n = {n}; "
                f"let dlen = {dst.base}[d0..].iter().position(|&b| b == 0).expect(\"missing NUL\"); "
                f"let src_s = &{src.base}[s0..]; let lim = n.min(src_s.len()); "
                f"let slen = src_s[..lim].iter().position(|&b| b == 0).unwrap_or(lim); "
                f"{dst.base}[d0 + dlen..][..slen].copy_from_slice(&src_s[..slen]); "
                f"{dst.base}[d0 + dlen + slen] = 0u8; }}",
                "()",
            )
        if name == "strstr" and len(args) == 2:
            hay = self.pointer(args[0])
            ndl = self.pointer(args[1])
            offset_expr = (
                f"{{ let h0 = {hay.index()}; let n0 = {ndl.index()}; "
                f"let hs = {hay.base}[h0..].split(|&b| b == 0).next().unwrap_or(&[]); "
                f"let ns = {ndl.base}[n0..].split(|&b| b == 0).next().unwrap_or(&[]); "
                f"if ns.is_empty() {{ h0 as isize }} else {{ "
                f"match hs.windows(ns.len()).position(|w| w == ns) {{ Some(k) => (h0 + k) as isize, None => -1isize }} }} }}"
            )
            return Pointer(hay.base, offset_expr, hay.item, hay.elem)
        if name in ("strspn", "strcspn") and len(args) == 2:
            s = self.pointer(args[0])
            acc = self.pointer(args[1])
            cond = "acc_s.contains(b)" if name == "strspn" else "!acc_s.contains(b)"
            return Value(
                f"({{ let s0 = {s.index()}; let a0 = {acc.index()}; "
                f"let ss = {s.base}[s0..].split(|&b| b == 0).next().unwrap_or(&[]); "
                f"let acc_s = {acc.base}[a0..].split(|&b| b == 0).next().unwrap_or(&[]); "
                f"ss.iter().take_while(|b| {cond}).count() as u64 }})",
                "u64",
            )
        if name == "strpbrk" and len(args) == 2:
            s = self.pointer(args[0])
            acc = self.pointer(args[1])
            offset_expr = (
                f"{{ let s0 = {s.index()}; let a0 = {acc.index()}; "
                f"let ss = {s.base}[s0..].split(|&b| b == 0).next().unwrap_or(&[]); "
                f"let acc_s = {acc.base}[a0..].split(|&b| b == 0).next().unwrap_or(&[]); "
                f"match ss.iter().position(|b| acc_s.contains(b)) {{ Some(k) => (s0 + k) as isize, None => -1isize }} }}"
            )
            return Pointer(s.base, offset_expr, s.item, s.elem)
        if name in ("atoi", "atoll") and len(args) == 1:
            p = self.pointer(args[0])
            rty = "i64" if name == "atoll" else "i32"
            return Value(
                f"({{ let s0 = {p.index()}; let raw = {p.base}[s0..].split(|&b| b == 0).next().unwrap_or(&[]); "
                f"let t = String::from_utf8_lossy(raw); let tr = t.trim_start(); "
                f"let (neg, rest) = if let Some(r) = tr.strip_prefix('-') {{ (true, r) }} "
                f"else if let Some(r) = tr.strip_prefix('+') {{ (false, r) }} else {{ (false, tr) }}; "
                f"let digits: String = rest.chars().take_while(|c| c.is_ascii_digit()).collect(); "
                f"let mag: {rty} = digits.parse().unwrap_or(0); if neg {{ mag.wrapping_neg() }} else {{ mag }} }})",
                rty,
            )
        if name == "atof" and len(args) == 1:
            p = self.pointer(args[0])
            return Value(
                f"({{ let s0 = {p.index()}; let raw = {p.base}[s0..].split(|&b| b == 0).next().unwrap_or(&[]); "
                f"let t = String::from_utf8_lossy(raw); t.trim_start().split_whitespace().next().unwrap_or(\"\").parse::<f64>().unwrap_or(0.0) }})",
                "f64",
            )
        if name in ("strtol", "strtoll", "strtoul", "strtoull") and len(args) == 3:
            p, end = self.pointer(args[0]), unwrap(args[1])
            signed = not name.startswith("strtou")
            ty = "i64" if signed else "u64"
            made = (f"let at = {p.index()}; let (value, used) = c_rt::integer(&{p.base}[at..], {self.read(args[2]).cast('i32')}, "
                    f"{str(signed).lower()}, {str(name.endswith('ll')).lower()});")
            if is_null(end):
                return Value(f"{{ {made} value as {ty} }}", ty)
            inner = end.expr if isinstance(end, c.UnaryOp) and end.op == "&" else None
            entry = self.env.get(inner.name) if isinstance(inner, c.ID) else None
            if isinstance(entry, Pointer) and entry.base != p.base and inner.name not in self.owners:
                self.set_pointer(inner.name, replace(p, offset="0isize"), node)   # now it has the buffer of the text
                entry = self.env[inner.name]
            if not isinstance(entry, Pointer) or entry.base not in (p.base, f"view_{inner.name}") or not re.fullmatch(r"v_\w+|\(\*v_\w+\)", entry.offset):
                reject(node, f"{name} needs NULL or the address of a pointer that has the same buffer as the text")
            return Value(self.once(f"{made} {entry.offset} = (at + used) as isize; value as {ty}"), ty)
        if name == "errno" and not args:
            return Value("c_rt::errno()", "i32")
        if name == "__um_set_errno" and len(args) == 1:
            return Value(f"c_rt::set_errno({self.read(args[0]).cast('i32')})", "i32")
        if name in ("time", "clock") and (name == "clock" and not args or len(args) == 1 and is_null(args[0])):
            return Value("c_rt::now()" if name == "time" else "c_rt::clock()", "i64")
        if name in ("strcasecmp", "strncasecmp") and len(args) == (2 if name == "strcasecmp" else 3):
            a, b = self.pointer(args[0]), self.pointer(args[1])
            limit = self.read(args[2]).cast("usize") if len(args) == 3 else "usize::MAX"
            return Value(f"c_rt::compare_caseless(&{a.base}[{a.index()}..], &{b.base}[{b.index()}..], {limit})", "i32")
        if name == "qsort" and len(args) == 4 or name == "bsearch" and len(args) == 5:
            return self._ordered(node, name, args)
        if name == "memset" and len(args) == 3:
            dst = self.pointer(args[0], write=True)
            val = self.read(args[1]).cast("u8")
            size = self.read(args[2]).cast("usize")
            if is_struct(dst.item):
                if dst.single:
                    return Value(f"{{ assert!(({val}) == 0); {dst.slot()} = Default::default(); }}", "()")
                sz = type_size(dst.item, self.structs) or 1
                return Value(
                    f"{{ assert!(({val}) == 0); let d = {dst.index()}; let n = ({size}) / {sz}; "
                    f"{dst.base}[d..][..n].fill(Default::default()); }}",
                    "()",
                )
            if dst.elem == "u8":
                return Value(f"{{ let d = {dst.index()}; let n = {size}; {dst.base}[d..][..n].fill({val}); }}", "()")
            sz = type_size(dst.elem, self.structs) or 1
            return Value(
                f"{{ assert!(({val}) == 0); let d = {dst.index()}; let n = ({size}) / {sz}; "
                f"{dst.base}[d..][..n].fill(Default::default()); }}",
                "()",
            )
        if name in ("memcpy", "memmove", "memcmp") and len(args) == 3:
            a = self.pointer(args[0], write=name != "memcmp")
            b = self.pointer(args[1])
            size = self.read(args[2]).cast("usize")
            if name == "memcmp":
                if a.elem != "u8" or b.elem != "u8":
                    reject(node, "memcmp is only supported on byte buffers")
                start = f"{{ let dst = {a.index()}; let src = {b.index()}; let n = {size}; "
                return Value(start + f"{a.base}[dst..][..n].cmp(&{b.base}[src..][..n]) as i32 }}", "i32")
            if a.elem != b.elem:
                reject(node, "memcpy/memmove between incompatible element types")
            elem_sz = type_size(a.elem, self.structs) or 1
            if elem_sz == 1:
                count = size
            else:
                count = f"(({size}) / {elem_sz})"
            start = f"{{ let dst = {a.index()}; let src = {b.index()}; let n = {count}; "
            left, right = f"{a.base}[dst..][..n]", f"{b.base}[src..][..n]"
            copy = (
                f"{a.base}.copy_within(src..src+n, dst)"
                if a.base == b.base
                else f"{left}.copy_from_slice(&{right})"
            )
            return Value(start + copy + " }", "()")
        if name == "putchar" and len(args) == 1:
            return Value(f"({{ let byte = {self.read(args[0]).cast('u8')}; c_rt::print(&[byte]); byte as i32 }})", "i32")
        if name == "puts" and len(args) == 1:
            p = self.pointer(args[0])
            return Value(f'(c_rt::print(c_rt::cut(&{p.base}[{p.index()}..])) + c_rt::print(b"\\n"))', "i32")
        if name in ("fputs", "fputc", "putc", "fprintf") and len(args) >= 2:
            stream = args[0] if name == "fprintf" else args[1]
            if not isinstance(stream, c.ID) or stream.name not in ("stdout", "stderr") or stream.name in self.env:
                reject(node, "only stdout and stderr are supported")
            to = "c_rt::print" if stream.name == "stdout" else "c_rt::eprint"
            if name == "fprintf":
                return Value(f"{to}({self._format_printf(node, args, 1)[1]})", "i32")
            if name == "fputs":
                p = self.pointer(args[0])
                return Value(f"{to}(c_rt::cut(&{p.base}[{p.index()}..]))", "i32")
            return Value(f"({{ let byte = {self.read(args[0]).cast('u8')}; {to}(&[byte]); byte as i32 }})", "i32")
        if name == "printf" and args:
            return Value(f"c_rt::print({self._format_printf(node, args, 0)[1]})", "i32")
        if name in ("sprintf", "snprintf") and len(args) >= (2 if name == "sprintf" else 3):
            dst = self.pointer(args[0], write=True)
            cap = self.read(args[1]).cast("usize") if name == "snprintf" else "usize::MAX"
            code = self._format_printf(node, args, 1 if name == "sprintf" else 2)[1]
            return Value(
                f"({{ let made = {code[1:]}; let cap: usize = {cap}; let at = {dst.index()}; "
                f"if cap > 0 {{ let n = made.len().min(cap - 1); "
                f"{dst.base}[at..][..n].copy_from_slice(&made[..n]); {dst.base}[at + n] = 0u8; }} made.len() as i32 }})",
                "i32",
            )
        reject(node, f"unsupported call {name}")
