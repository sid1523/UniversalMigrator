"""Lower C scalar, float, struct, slice, pointer and stdlib expressions to safe Rust."""
import json
import re

from pycparser import c_ast as c

from .types import (
    Pointer,
    Value,
    byte_string,
    common,
    floating,
    function_name,
    integer,
    is_bool,
    is_float,
    is_int,
    is_struct,
    kind,
    literal,
    promote,
    reject,
    rust_ident,
    struct_name,
    type_size,
)

_PRINTF_RE = re.compile(r"%([-+0 #]*)(\d*)(?:\.(\d+))?(hh|h|ll|l|z)?([diuoxXcsfeEgG%])")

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


class Expressions:
    def _root_name(self, base):
        return base.split(".", 1)[0].split("[", 1)[0]

    def _is_writable(self, base):
        return base in self.writable or self._root_name(base) in self.writable

    def _mark_written(self, base):
        self.written.add(base)
        self.written.add(self._root_name(base))

    def _check_alive(self, node, name):
        if name in self.freed:
            reject(node, f"use after free of {name}")

    def _check_unsequenced(self, node, name):
        if self._seq_mutated is not None:
            if name in self._seq_mutated:
                reject(node, f"unsequenced modification of {name}")
            self._seq_mutated.add(name)

    def _struct_def(self, node, ty):
        if not is_struct(ty):
            reject(node, "expected a struct value")
        sdef = self.structs.get(struct_name(ty))
        if sdef is None:
            reject(node, f"unknown struct {struct_name(ty)}")
        return sdef

    def _resolve_field(self, node):
        """Return (struct_access_expr, StructField, is_write_root_base)."""
        if node.type == "->":
            ptr = self.pointer(node.name)
            sdef = self._struct_def(node, ptr.item)
            f = sdef.field(node.field.name)
            if f is None:
                reject(node, f"unknown field {node.field.name} on {sdef.name}")
            owner = ptr.base if ptr.single else f"{ptr.base}[{ptr.index()}]"
            return owner, f, ptr.base
        # Dot access `s.f`
        if isinstance(node.name, c.StructRef):
            owner, parent_f, root_base = self._resolve_field(node.name)
            if parent_f.array_len is not None:
                reject(node, "field access on array member")
            sdef = self._struct_def(node, parent_f.ty)
            f = sdef.field(node.field.name)
            if f is None:
                reject(node, f"unknown field {node.field.name} on {sdef.name}")
            return f"{owner}.{rust_ident(parent_f.name)}", f, root_base
        if isinstance(node.name, c.ArrayRef):
            ptr = self.place(node.name)
            sdef = self._struct_def(node, ptr.item)
            f = sdef.field(node.field.name)
            if f is None:
                reject(node, f"unknown field {node.field.name} on {sdef.name}")
            return f"{ptr.base}[{ptr.index()}]", f, ptr.base
        if isinstance(node.name, c.ID):
            val = self.expr(node.name)
            if isinstance(val, Value) and is_struct(val.ty):
                sdef = self._struct_def(node, val.ty)
                f = sdef.field(node.field.name)
                if f is None:
                    reject(node, f"unknown field {node.field.name} on {sdef.name}")
                return val.code, f, val.code
        reject(node, "unsupported struct field access")

    def read(self, node):
        value = self.expr(node)
        if not isinstance(value, Value) or value.ty == "()" or is_struct(value.ty):
            reject(node, "expected a scalar value")
        return value

    def pointer(self, node, *, write=False):
        ptr = self.expr(node)
        if not isinstance(ptr, Pointer) or not ptr.base:
            reject(node, "pointer has no known buffer origin")
        if write:
            if not self._is_writable(ptr.base):
                reject(node, "write through read-only pointer")
            self._mark_written(ptr.base)
        return ptr

    def place(self, node, *, write=False):
        if isinstance(node, c.ArrayRef):
            delta = self.read(node.subscript)
            if isinstance(node.name, c.StructRef):
                owner, f, root_base = self._resolve_field(node.name)
                if f.array_len is None:
                    reject(node, f"field {f.name} is not an array")
                if write:
                    if not self._is_writable(root_base):
                        reject(node, "write through read-only pointer")
                    self._mark_written(root_base)
                idx = "0isize" if delta.code == "0i32" else delta.cast("isize")
                return Pointer(f"{owner}.{rust_ident(f.name)}", idx, f.ty)
            ptr = self.pointer(node.name, write=write)
            return ptr.add("0isize" if delta.code == "0i32" else delta.cast("isize"))
        if isinstance(node, c.UnaryOp) and node.op == "*":
            inner = node.expr
            if isinstance(inner, c.UnaryOp) and inner.op in ("p++", "p--", "++", "--") and isinstance(inner.expr, c.ID):
                self._check_alive(inner, inner.expr.name)
                self._check_unsequenced(inner, inner.expr.name)
                ptr = self.pointer(inner.expr, write=write)
                if inner.expr.name in self.arrays:
                    reject(node, "cannot increment an array")
                op = inner.op[-1]
                if inner.op.startswith("p"):
                    offset = f"{{ let pos = {ptr.offset}; {ptr.offset} {op}= 1; pos }}"
                else:
                    offset = f"{{ {ptr.offset} {op}= 1; {ptr.offset} }}"
                return Pointer(ptr.base, offset, ptr.item, ptr.elem, ptr.single)
            return self.pointer(node.expr, write=write)
        reject(node, "unsupported lvalue")

    def _inc_dec_scalar(self, node, name, op, postfix):
        val = self.env[name]
        if not isinstance(val, Value) or (not is_int(val.ty) and not is_float(val.ty)):
            reject(node, f"cannot apply {op}{op} to {name}")
        self._check_unsequenced(node, name)
        one = Value(f"1.0{val.ty}", val.ty) if is_float(val.ty) else Value("1i32", "i32")
        nxt = self.binary(node, op, val, one).cast(val.ty)
        if postfix:
            return Value(f"{{ let old = {val.code}; {val.code} = {nxt}; old }}", val.ty)
        return Value(f"{{ {val.code} = {nxt}; {val.code} }}", val.ty)

    def _inc_dec_ptr(self, node, name, op, postfix):
        self._check_alive(node, name)
        if name in self.arrays:
            reject(node, "cannot increment an array")
        ptr = self.env[name]
        if ptr.single:
            reject(node, "cannot increment a single-struct reference")
        self._check_unsequenced(node, name)
        if postfix:
            offset = f"{{ let pos = {ptr.offset}; {ptr.offset} {op}= 1; pos }}"
        else:
            offset = f"{{ {ptr.offset} {op}= 1; {ptr.offset} }}"
        return Pointer(ptr.base, offset, ptr.item, ptr.elem, ptr.single)

    def truth(self, node):
        if isinstance(node, c.UnaryOp) and node.op == "!":
            return f"!({self.truth(node.expr)})"
        if isinstance(node, c.UnaryOp) and node.op in ("p++", "p--", "++", "--") and isinstance(node.expr, c.ID):
            if node.expr.name in self.env and isinstance(self.env[node.expr.name], Value):
                v = self._inc_dec_scalar(node, node.expr.name, node.op[-1], node.op.startswith("p"))
                return f"({v.code} != 0)" if not is_float(v.ty) else f"({v.code} != 0.0)"
        if isinstance(node, c.BinaryOp):
            if node.op in ("&&", "||"):
                saved = self._seq_mutated
                self._seq_mutated = set()
                lhs = self.truth(node.left)
                self._seq_mutated = set()
                rhs = self.truth(node.right)
                self._seq_mutated = saved
                return f"({lhs} {node.op} {rhs})"
            if node.op in ("==", "!=", "<", "<=", ">", ">="):
                a, b = self.expr(node.left), self.expr(node.right)
                if isinstance(a, Value) and isinstance(b, Value):
                    if is_bool(a.ty) and is_bool(b.ty) and node.op in ("==", "!="):
                        return f"({a.code} {node.op} {b.code})"
                    ty = common(a.ty, b.ty)
                    return f"({a.cast(ty)} {node.op} {b.cast(ty)})"
                if isinstance(a, Pointer) and isinstance(b, Pointer):
                    return self.binary(node, node.op, a, b).code.replace(" as i32", "")
        value = self.expr(node)
        if isinstance(value, Pointer):
            return f"({value.offset} >= 0)"
        if value.ty == "()":
            reject(node, "void condition")
        if is_bool(value.ty):
            return value.code
        if is_float(value.ty):
            return f"({value.code} != 0.0)"
        return f"({value.code} != 0)"

    def _sizeof_expr(self, node):
        if isinstance(node.expr, c.ID) and node.expr.name in self.arrays:
            size = self.arrays[node.expr.name]
            return Value(f"{size}u64", "u64")
        if isinstance(node.expr, c.Typename):
            ty = kind(node.expr.type, typedefs=self.typedefs, structs=self.structs, enums=self.enum_names)
        elif isinstance(node.expr, c.UnaryOp) and node.expr.op == "*":
            ptr = self.pointer(node.expr.expr)
            ty = ptr.item
        elif isinstance(node.expr, c.StructRef):
            _, f, _ = self._resolve_field(node.expr)
            sz = type_size(f.ty, self.structs)
            if sz is None:
                reject(node, "unsupported sizeof field")
            return Value(f"{sz * (f.array_len or 1)}u64", "u64")
        else:
            val = self.expr(node.expr)
            if isinstance(val, Pointer):
                reject(node, "unsupported sizeof pointer")
            ty = val.ty
        sz = type_size(ty, self.structs)
        if sz is None:
            reject(node, f"unsupported sizeof {ty}")
        return Value(f"{sz}u64", "u64")

    def expr(self, node):
        if isinstance(node, c.ID):
            if node.name == "NULL":
                return Pointer("", "-1isize", "i8")
            if node.name in _SPECIAL_FLOAT_IDS:
                return _SPECIAL_FLOAT_IDS[node.name]
            if node.name in self.enums:
                return Value(f"{self.enums[node.name]}i32", "i32")
            if node.name in self.consts:
                ty, _ = self.consts[node.name]
                return Value(rust_ident(node.name), ty)
            if node.name in self.env:
                self._check_alive(node, node.name)
                return self.env[node.name]
            if node.name in self.tables:
                tname, item = self.tables[node.name]
                if item.endswith("*"):
                    return Pointer(tname, "0isize", item[:-1])
                return Pointer(tname, "0isize", item)
            reject(node, f"unknown identifier {node.name}")
        if isinstance(node, c.Constant):
            if node.type == "string":
                return Pointer(byte_string(literal(node)), "0isize", "i8")
            if node.type in ("float", "double"):
                return floating(node)
            return integer(node)
        if isinstance(node, c.Cast):
            ty = kind(node.to_type.type, typedefs=self.typedefs, structs=self.structs, enums=self.enum_names)
            if ty.endswith("*"):
                ptr = self.pointer(node.expr)
                target_item = ty[:-1]
                # Allow byte-pointer reinterpretation (char* <-> unsigned char*).
                if {ptr.item, target_item} <= {"i8", "u8"}:
                    return Pointer(ptr.base, ptr.offset, target_item, "u8", ptr.single)
                if ptr.item == target_item:
                    return Pointer(ptr.base, ptr.offset, target_item, ptr.elem, ptr.single)
                reject(node, f"incompatible pointer cast from {ptr.item}* to {ty}")
            return Value(self.read(node.expr).cast(ty), ty)
        if isinstance(node, c.StructRef):
            owner, f, _ = self._resolve_field(node)
            fname = rust_ident(f.name)
            if f.array_len is not None:
                return Pointer(f"{owner}.{fname}", "0isize", f.ty)
            return Value(f"{owner}.{fname}", f.ty)
        if isinstance(node, c.ArrayRef) and isinstance(node.name, c.ID) and node.name.name in self.tables:
            table, item = self.tables[node.name.name]
            entry = f"{table}[{self.read(node.subscript).cast('usize')}]"
            return Pointer(entry, "0isize", item[:-1]) if item.endswith("*") else Value(entry, item)
        if isinstance(node, c.ArrayRef) or (isinstance(node, c.UnaryOp) and node.op == "*"):
            ptr = self.place(node)
            if ptr.single:
                return Value(f"(*{ptr.base})" if ptr.base.startswith("buf_") else ptr.base, ptr.item)
            if is_struct(ptr.item):
                return Value(f"{ptr.base}[{ptr.index()}]", ptr.item)
            elem = f"{ptr.base}[{ptr.index()}]"
            if ptr.item == "i8" and ptr.elem == "u8":
                return Value(f"({elem} as i8)", "i8")
            return Value(elem, ptr.item)
        if isinstance(node, c.UnaryOp):
            if node.op in ("++", "--", "p++", "p--"):
                if isinstance(node.expr, c.ID) and node.expr.name in self.env:
                    entry = self.env[node.expr.name]
                    if isinstance(entry, Pointer):
                        return self._inc_dec_ptr(node, node.expr.name, node.op[-1], node.op.startswith("p"))
                    return self._inc_dec_scalar(node, node.expr.name, node.op[-1], node.op.startswith("p"))
                if isinstance(node.expr, c.StructRef):
                    owner, f, root_base = self._resolve_field(node.expr)
                    if not self._is_writable(root_base):
                        reject(node, "write through read-only pointer")
                    self._mark_written(root_base)
                    fld = f"{owner}.{rust_ident(f.name)}"
                    val = Value(fld, f.ty)
                    one = Value(f"1.0{f.ty}", f.ty) if is_float(f.ty) else Value("1i32", "i32")
                    nxt = self.binary(node, node.op[-1], val, one).cast(f.ty)
                    if node.op.startswith("p"):
                        return Value(f"{{ let old = {fld}; {fld} = {nxt}; old }}", f.ty)
                    return Value(f"{{ {fld} = {nxt}; {fld} }}", f.ty)
                reject(node, "unsupported increment/decrement target")
            if node.op == "&":
                if isinstance(node.expr, c.ArrayRef):
                    return self.place(node.expr)
                if isinstance(node.expr, c.StructRef):
                    owner, f, _ = self._resolve_field(node.expr)
                    if f.array_len is not None:
                        return Pointer(f"{owner}.{rust_ident(f.name)}", "0isize", f.ty)
                    return Pointer(f"{owner}.{rust_ident(f.name)}", "0isize", f.ty, single=True)
                if isinstance(node.expr, c.ID) and node.expr.name in self.env:
                    target = self.env[node.expr.name]
                    if isinstance(target, Value) and is_struct(target.ty):
                        return Pointer(target.code, "0isize", target.ty, single=True)
                    if isinstance(target, Value) and target.ty != "()":
                        return Pointer(target.code, "0isize", target.ty, single=True)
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
                saved = self._seq_mutated
                self._seq_mutated = set()
                lhs = self.truth(node.left)
                self._seq_mutated = set()
                rhs = self.truth(node.right)
                self._seq_mutated = saved
                return Value(f"(({lhs} {node.op} {rhs}) as i32)", "i32")
            return self.binary(node, node.op, self.expr(node.left), self.expr(node.right))
        if isinstance(node, c.TernaryOp):
            saved = self._seq_mutated
            self._seq_mutated = set()
            cond = self.truth(node.cond)
            self._seq_mutated = set()
            a = self.read(node.iftrue)
            self._seq_mutated = set()
            b = self.read(node.iffalse)
            self._seq_mutated = saved
            ty = common(a.ty, b.ty)
            return Value(f"(if {cond} {{ {a.cast(ty)} }} else {{ {b.cast(ty)} }})", ty)
        if isinstance(node, c.FuncCall) and isinstance(node.name, c.ID):
            return self.call(node, node.name.name, node.args.exprs if node.args else [])
        reject(node, f"unsupported expression {type(node).__name__}")

    def _assign_expr(self, node):
        """Evaluate an assignment occurring inside an expression, e.g. `(c = *p++) != 0`."""
        rhs = self.expr(node.rvalue)
        if isinstance(node.lvalue, c.ID):
            cur = self.expr(node.lvalue)
            if isinstance(cur, Value) and isinstance(rhs, Value):
                if node.op != "=":
                    rhs = self.binary(node, node.op[:-1], cur, rhs)
                casted = rhs.cast(cur.ty)
                return Value(f"{{ let __v = {casted}; {cur.code} = __v; __v }}", cur.ty)
        elif isinstance(node.lvalue, c.StructRef):
            owner, f, root_base = self._resolve_field(node.lvalue)
            if not self._is_writable(root_base):
                reject(node, "write through read-only pointer")
            self._mark_written(root_base)
            fld = f"{owner}.{rust_ident(f.name)}"
            cur = Value(fld, f.ty)
            if node.op != "=":
                rhs = self.binary(node, node.op[:-1], cur, rhs)
            casted = rhs.cast(f.ty)
            return Value(f"{{ let __v = {casted}; {fld} = __v; __v }}", f.ty)
        elif isinstance(node.lvalue, (c.ArrayRef, c.UnaryOp)):
            dest = self.place(node.lvalue, write=True)
            if dest.single:
                target = f"(*{dest.base})" if dest.base.startswith("buf_") else dest.base
            else:
                target = f"{dest.base}[{dest.index()}]"
            if node.op != "=":
                cur_val = Value(f"({target} as i8)" if dest.item == "i8" and dest.elem == "u8" else target, dest.item)
                rhs = self.binary(node, node.op[:-1], cur_val, rhs)
            casted = rhs.cast(dest.elem)
            ret = "(__v as i8)" if dest.item == "i8" and dest.elem == "u8" else "__v"
            return Value(f"{{ let __v = {casted}; {target} = __v; {ret} }}", dest.item)
        reject(node, "unsupported assignment expression")

    def binary(self, node, op, a, b):
        if isinstance(a, Pointer) and isinstance(b, Pointer):
            if op == "-" and a.base and a.base == b.base and not a.single and not b.single:
                return Value(f"(({a.offset} - {b.offset}) as i64)", "i64")
            if op in ("==", "!=") and (not a.base or not b.base or a.base == b.base):
                return Value(f"(({a.offset} {op} {b.offset}) as i32)", "i32")
            reject(node, "pointers with incompatible origins")
        if isinstance(a, Pointer) or isinstance(b, Pointer):
            if isinstance(a, Pointer) and a.base and not a.single and op in ("+", "-") and isinstance(b, Value):
                delta = b.cast("isize")
                return a.add(delta if op == "+" else f"(-{delta})")
            reject(node, "unsupported pointer arithmetic")
        if op in ("<<", ">>"):
            if is_float(a.ty) or is_float(b.ty):
                reject(node, "bitwise shift on floating-point value")
            ty = promote(a.ty)
            return Value(f"({a.cast(ty)} {op} {b.code})", ty)
        ty = common(a.ty, b.ty)
        left, right = a.cast(ty), b.cast(ty)
        if op in ("==", "!=", "<", "<=", ">", ">="):
            return Value(f"(({left} {op} {right}) as i32)", "i32")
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

    def _format_printf(self, node, args, fmt_arg_idx):
        text = literal(args[fmt_arg_idx]).decode("utf-8", errors="replace").split("\0", 1)[0]
        values = []
        pos = fmt_arg_idx + 1
        out = []
        cursor = 0
        for m in _PRINTF_RE.finditer(text):
            literal_chunk = text[cursor:m.start()]
            out.append(literal_chunk.replace("{", "{{").replace("}", "}}"))
            cursor = m.end()
            flags, width, prec, length, spec = m.groups()
            if spec == "%":
                if flags or width or prec or length:
                    reject(node, "unsupported %% modifier")
                out.append("%")
                continue
            if pos >= len(args):
                reject(node, "missing printf argument")
            arg_node = args[pos]
            pos += 1
            if spec == "s":
                p = self.pointer(arg_node)
                expr = f'String::from_utf8_lossy({p.base}[{p.index()}..].split(|&b| b == 0).next().unwrap_or(&[]))'
                values.append(expr)
                align = "<" if "-" in flags else ">"
                out.append(f"{{:{align}{width}}}" if width else "{}")
            elif spec == "c":
                arg = self.read(arg_node)
                values.append(f"(({arg.code} as u8) as char)")
                out.append("{}")
            elif spec in ("d", "i", "u", "o", "x", "X"):
                arg = self.read(arg_node)
                if spec in ("d", "i"):
                    cast_ty = "i64" if length == "ll" else "i32"
                    fmt_kind = ""
                elif length == "ll":
                    cast_ty = "u64"
                    fmt_kind = "" if spec == "u" else spec
                elif length == "z":
                    cast_ty = "u64"
                    fmt_kind = "" if spec == "u" else spec
                else:
                    cast_ty = "u32"
                    fmt_kind = "" if spec == "u" else spec
                values.append(arg.cast(cast_ty))
                spec_bits = ""
                if "-" in flags:
                    spec_bits += "<"
                elif "+" in flags and spec in ("d", "i"):
                    spec_bits += "+"
                if "0" in flags and "-" not in flags:
                    spec_bits += "0"
                spec_bits += width + fmt_kind
                out.append(f"{{:{spec_bits}}}" if spec_bits else "{}")
            elif spec in ("f", "e", "E", "g", "G"):
                arg = self.read(arg_node)
                values.append(arg.cast("f64"))
                p_val = prec if prec != "" and prec is not None else ("6" if spec == "f" else "")
                f_spec = ""
                if "+" in flags:
                    f_spec += "+"
                if "0" in flags and "-" not in flags:
                    f_spec += "0"
                if width:
                    f_spec += width
                if p_val != "":
                    f_spec += f".{p_val}"
                if spec in ("e", "E"):
                    f_spec += spec
                out.append(f"{{:{f_spec}}}" if f_spec else "{}")
            else:
                reject(node, f"unsupported printf format %{spec}")
        tail = text[cursor:]
        if "%" in tail:
            reject(node, "unsupported printf format specifier")
        out.append(tail.replace("{", "{{").replace("}", "}}"))
        if pos != len(args):
            reject(node, "extra printf arguments")
        return json.dumps("".join(out)), values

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
            target = (f"(*{out_ptr.base})" if out_ptr.base.startswith("buf_") else out_ptr.base) if out_ptr.single else f"{out_ptr.base}[{out_ptr.index()}]"
            return Value(
                f"({{ let (__r, __ov) = ({a.cast('i128')}).{op}({b.cast('i128')}); "
                f"let __n = __r as {out_ty}; {target} = __n; "
                f"((__ov || ((__n as i128) != __r)) as i32) }})",
                "i32",
            )
        if name == "assert" and len(args) == 1:
            return Value(f"assert!({self.truth(args[0])})", "()")
        if name in self.signatures:
            ret, kinds = self.signatures[name]
            if len(args) != len(kinds):
                reject(node, f"wrong argument count for {name}")
            single_set = self.single_params.get(name, set())
            mut_set = self.mutations.get(name, set())
            values = []
            for index, (arg, ty) in enumerate(zip(args, kinds)):
                if ty.endswith("*"):
                    mutable = index in mut_set
                    p = self.pointer(arg, write=mutable)
                    ref_prefix = "&mut " if mutable else "&"
                    if index in single_set:
                        if p.single:
                            if p.base.startswith("buf_"):
                                values.append(f"{ref_prefix}*{p.base}")
                            else:
                                values.append(f"{ref_prefix}{p.base}")
                        else:
                            values.append(f"{ref_prefix}{p.base}[{p.index()}]")
                    else:
                        if p.single:
                            fn = "from_mut" if mutable else "from_ref"
                            inner = f"{ref_prefix}*{p.base}" if p.base.startswith("buf_") else f"{ref_prefix}{p.base}"
                            values.append(f"std::slice::{fn}({inner})")
                        else:
                            start = "" if p.offset == "0isize" else p.index()
                            values.append(f"{ref_prefix}{p.base}[{start}..]")
                else:
                    values.append(self.read(arg).cast(ty))
            return Value(f"{function_name(name)}({', '.join(values)})", ret)
        if name == "free" and len(args) == 1:
            if not isinstance(args[0], c.ID):
                reject(node, "free expects a local heap pointer variable")
            ptr_name = args[0].name
            self._check_alive(node, ptr_name)
            buf = self.heap_buffers.get(ptr_name)
            if not buf:
                reject(node, f"free of non-heap pointer {ptr_name}")
            self.freed.add(ptr_name)
            return Value(f"{buf}.clear()", "()")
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
            p = self.pointer(args[0])
            endp = args[1]
            if not (isinstance(endp, c.ID) and endp.name == "NULL") and not (
                isinstance(endp, c.Cast) and isinstance(endp.expr, c.Constant) and endp.expr.value == "0"
            ):
                reject(node, f"{name} currently requires NULL endptr")
            base_expr = self.read(args[2]).cast("i32")
            unsigned = name.startswith("strtou")
            rty = "u64" if unsigned else "i64"
            return Value(
                f"({{ let s0 = {p.index()}; let raw = {p.base}[s0..].split(|&b| b == 0).next().unwrap_or(&[]); "
                f"let t = String::from_utf8_lossy(raw); let tr = t.trim_start(); "
                f"let (neg, mut rest) = if let Some(r) = tr.strip_prefix('-') {{ (true, r) }} "
                f"else if let Some(r) = tr.strip_prefix('+') {{ (false, r) }} else {{ (false, tr) }}; "
                f"let mut b: u32 = ({base_expr}) as u32; "
                f"if b == 0 {{ if rest.starts_with(\"0x\") || rest.starts_with(\"0X\") {{ b = 16; rest = &rest[2..]; }} "
                f"else if rest.starts_with('0') && rest.len() > 1 {{ b = 8; rest = &rest[1..]; }} else {{ b = 10; }} }} "
                f"else if b == 16 && (rest.starts_with(\"0x\") || rest.starts_with(\"0X\")) {{ rest = &rest[2..]; }} "
                f"let mut acc: u64 = 0; for ch in rest.chars() {{ match ch.to_digit(b) {{ Some(d) => acc = acc.saturating_mul(b as u64).saturating_add(d as u64), None => break }} }} "
                f"if neg {{ (acc as {rty}).wrapping_neg() }} else {{ acc as {rty} }} }})",
                rty,
            )
        if name == "memset" and len(args) == 3:
            dst = self.pointer(args[0], write=True)
            val = self.read(args[1]).cast("u8")
            size = self.read(args[2]).cast("usize")
            if is_struct(dst.item):
                if dst.single:
                    target = f"(*{dst.base})" if dst.base.startswith("buf_") else dst.base
                    return Value(f"{{ assert!(({val}) == 0); {target} = Default::default(); }}", "()")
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
            ch = self.read(args[0]).cast("u8")
            return Value(f'print!("{{}}", ({ch}) as char)', "i32")
        if name == "puts" and len(args) == 1:
            if isinstance(args[0], c.Constant) and args[0].type == "string":
                text = literal(args[0]).decode("utf-8", errors="replace").split("\0", 1)[0]
                return Value(f'({{ println!("{{}}", {json.dumps(text)}); 0i32 }})', "i32")
            p = self.pointer(args[0])
            return Value(
                f'({{ let __s = String::from_utf8_lossy({p.base}[{p.index()}..].split(|&b| b == 0).next().unwrap_or(&[])); '
                f'println!("{{}}", __s); 0i32 }})',
                "i32",
            )
        if name == "printf" and args:
            fmt, values = self._format_printf(node, args, 0)
            return Value("print!(" + ", ".join([fmt, *values]) + ")", "()")
        if name == "sprintf" and len(args) >= 2:
            dst = self.pointer(args[0], write=True)
            fmt, values = self._format_printf(node, args, 1)
            return Value(
                f"({{ let __s = format!({', '.join([fmt, *values])}); let __b = __s.as_bytes(); "
                f"let __d = {dst.index()}; {dst.base}[__d..][..__b.len()].copy_from_slice(__b); "
                f"{dst.base}[__d + __b.len()] = 0u8; __b.len() as i32 }})",
                "i32",
            )
        if name == "snprintf" and len(args) >= 3:
            dst = self.pointer(args[0], write=True)
            cap = self.read(args[1]).cast("usize")
            fmt, values = self._format_printf(node, args, 2)
            return Value(
                f"({{ let __s = format!({', '.join([fmt, *values])}); let __b = __s.as_bytes(); "
                f"let __cap = {cap}; let __d = {dst.index()}; "
                f"if __cap > 0 {{ let __n = __b.len().min(__cap - 1); "
                f"{dst.base}[__d..][..__n].copy_from_slice(&__b[..__n]); {dst.base}[__d + __n] = 0u8; }} "
                f"__b.len() as i32 }})",
                "i32",
            )
        reject(node, f"unsupported call {name}")
