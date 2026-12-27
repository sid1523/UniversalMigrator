"""Direct C++17 emitter for `umig rust-cpp`."""
from __future__ import annotations

import re

from .parser import (
    Block,
    EnumDef,
    Expr,
    FnDef,
    MatchArm,
    Pattern,
    StructDef,
)
from .types import (
    INT_TYPES,
    TY_BOOL,
    TY_CHAR,
    TY_F32,
    TY_F64,
    TY_I32,
    TY_I64,
    TY_STR,
    TY_STRING,
    TY_U32,
    TY_UNIT,
    TY_UNKNOWN,
    TY_USIZE,
    Program,
    Ty,
)

_CPP_INT_MAP = {
    "i8": "std::int8_t",
    "i16": "std::int16_t",
    "i32": "std::int32_t",
    "i64": "std::int64_t",
    "isize": "std::ptrdiff_t",
    "u8": "std::uint8_t",
    "u16": "std::uint16_t",
    "u32": "std::uint32_t",
    "u64": "std::uint64_t",
    "usize": "std::size_t",
    "f32": "float",
    "f64": "double",
    "bool": "bool",
    "char": "char32_t",
}

_CPP_KEYWORDS = frozenset({
    "alignas", "alignof", "and", "asm", "auto", "bitand", "bitor", "bool", "break",
    "case", "catch", "char", "class", "compl", "concept", "const", "constexpr",
    "continue", "decltype", "default", "delete", "do", "double", "else", "enum",
    "explicit", "export", "extern", "false", "float", "for", "friend", "goto", "if",
    "inline", "int", "long", "mutable", "namespace", "new", "noexcept", "not",
    "nullptr", "operator", "or", "private", "protected", "public", "register",
    "reinterpret_cast", "return", "short", "signed", "sizeof", "static", "struct",
    "switch", "template", "this", "throw", "true", "try", "typedef", "typeid",
    "typename", "union", "unsigned", "using", "virtual", "void", "volatile", "while",
    "xor", "std", "string", "vector", "map", "set", "optional", "Result",
})

_FMT_RE = re.compile(r"\{\{|\}\}|\{([^}:]*)(?::([^}]*))?\}")

_BIT_METHODS = frozenset({
    "leading_zeros", "trailing_zeros", "count_ones", "count_zeros",
    "leading_ones", "trailing_ones", "rotate_left", "rotate_right",
    "swap_bytes", "reverse_bits",
})
_WRAPPING_METHODS = frozenset({
    "wrapping_add", "wrapping_sub", "wrapping_mul", "wrapping_neg",
    "wrapping_shl", "wrapping_shr", "wrapping_pow",
})
_SATURATING_METHODS = frozenset({
    "saturating_add", "saturating_sub", "saturating_mul",
})
_CHECKED_METHODS = frozenset({
    "checked_add", "checked_sub", "checked_mul", "checked_div",
})
_MAPPED_STD_PREFIXES = (
    "std::collections::", "std::cmp::", "std::mem::", "std::ops::", "std::fmt::",
)
_KNOWN_UNMAPPED_STD = (
    "std::fs::", "std::io::", "std::env::", "std::net::", "std::thread::",
    "std::process::", "std::sync::", "std::time::", "std::path::",
)


def _escape_cpp_str(s: str) -> str:
    out = ['"']
    for ch in s:
        o = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\0":
            out.append("\\0")
        elif 32 <= o < 127:
            out.append(ch)
        else:
            for b in ch.encode("utf-8"):
                out.append(f"\\x{b:02x}")
    out.append('"')
    return "".join(out)


def _safe_ident(name: str) -> str:
    clean = name.replace("::", "__")
    if clean in _CPP_KEYWORDS:
        return f"rs_{clean}"
    return clean


def _fmt_lit_int(val: int, ty: Ty) -> str:
    kind = ty.kind if ty.kind in INT_TYPES else "i32"
    if kind == "i8":
        return f"static_cast<std::int8_t>({val})"
    if kind == "i16":
        return f"static_cast<std::int16_t>({val})"
    if kind == "i32":
        if val == -2147483648:
            return "(-2147483647 - 1)"
        return f"static_cast<std::int32_t>({val})"
    if kind == "i64":
        if val == -9223372036854775808:
            return "(-9223372036854775807LL - 1)"
        return f"static_cast<std::int64_t>({val}LL)"
    if kind == "isize":
        if val == -9223372036854775808:
            return "static_cast<std::ptrdiff_t>(-9223372036854775807LL - 1)"
        return f"static_cast<std::ptrdiff_t>({val}LL)"
    if kind == "u8":
        return f"static_cast<std::uint8_t>({val}u)"
    if kind == "u16":
        return f"static_cast<std::uint16_t>({val}u)"
    if kind == "u32":
        return f"static_cast<std::uint32_t>({val}ULL)"
    if kind == "u64":
        return f"static_cast<std::uint64_t>({val}ULL)"
    if kind == "usize":
        return f"static_cast<std::size_t>({val}ULL)"
    return str(val)


def _is_c_enum(edef: EnumDef) -> bool:
    return all(v.kind == "unit" for v in edef.variants)


class CppEmitter:
    def __init__(self, prog: Program):
        self.prog = prog
        self._scopes: list[dict[str, tuple[str, Ty]]] = []
        self._used_names: set[str] = set()
        self._tmp_id = 0
        self._cur_fn_ret: Ty = TY_UNIT
        self._cur_self_ty: str | None = None
        self._in_loop_label: str | None = None
        self._fn_sigs: dict[str, tuple[list[Ty], Ty]] = {}
        self._build_sigs()

    def _build_sigs(self) -> None:
        for fname, fn in self.prog.functions.items():
            ptys = [self.prog.resolve_ty(p.ty) for p in fn.params]
            rty = self.prog.resolve_ty(fn.ret_ty) if fn.ret_ty else TY_UNIT
            self._fn_sigs[fname] = (ptys, rty)
        for (tname, mname), fn in self.prog.methods.items():
            ptys = [self.prog.resolve_ty(p.ty) for p in fn.params if not p.is_self]
            rty = self.prog.resolve_ty(fn.ret_ty) if fn.ret_ty else TY_UNIT
            self._fn_sigs[f"{tname}::{mname}"] = (ptys, rty)

    def _fresh_tmp(self, prefix: str = "_t") -> str:
        self._tmp_id += 1
        return f"{prefix}_{self._tmp_id}"

    def _push_scope(self) -> None:
        self._scopes.append({})

    def _pop_scope(self) -> None:
        self._scopes.pop()

    def _bind(self, rs_name: str, ty: Ty) -> str:
        base = _safe_ident(rs_name)
        name = base
        if name in self._used_names:
            k = 1
            while f"{base}__{k}" in self._used_names:
                k += 1
            name = f"{base}__{k}"
        self._used_names.add(name)
        self._scopes[-1][rs_name] = (name, ty)
        return name

    def _lookup(self, rs_name: str) -> tuple[str, Ty] | None:
        for sc in reversed(self._scopes):
            if rs_name in sc:
                return sc[rs_name]
        return None

    def _cpp_ty(self, ty: Ty) -> str:
        if ty.kind in _CPP_INT_MAP:
            return _CPP_INT_MAP[ty.kind]
        if ty.kind == "unit" or ty.kind == "never":
            return "void"
        if ty.kind in ("str", "string"):
            return "std::string"
        if ty.kind == "vec":
            inner = self._cpp_ty(ty.args[0]) if ty.args else "std::int64_t"
            return f"std::vector<{inner}>"
        if ty.kind == "option":
            inner = self._cpp_ty(ty.args[0]) if ty.args else "std::int64_t"
            return f"std::optional<{inner}>"
        if ty.kind == "result":
            ok = self._cpp_ty(ty.args[0]) if ty.args else "std::int64_t"
            err = self._cpp_ty(ty.args[1]) if len(ty.args) > 1 else "std::string"
            return f"umig_rs::Result<{ok}, {err}>"
        if ty.kind == "map":
            k = self._cpp_ty(ty.args[0]) if ty.args else "std::string"
            v = self._cpp_ty(ty.args[1]) if len(ty.args) > 1 else "std::int64_t"
            return f"std::map<{k}, {v}>"
        if ty.kind == "set":
            k = self._cpp_ty(ty.args[0]) if ty.args else "std::int64_t"
            return f"std::set<{k}>"
        if ty.kind == "tuple":
            if not ty.args:
                return "void"
            return f"std::tuple<{', '.join(self._cpp_ty(a) for a in ty.args)}>"
        if ty.kind == "array":
            inner = self._cpp_ty(ty.args[0]) if ty.args else "std::int64_t"
            return f"std::vector<{inner}>"
        if ty.kind in ("struct", "enum"):
            return _safe_ident(ty.name)
        return "std::int64_t"

    # ---- Type Inference ----
    def _infer(self, e: Expr) -> Ty:
        k = e.kind
        d = e.data
        if k == "int":
            suf = d.get("suffix") or ""
            if suf in INT_TYPES:
                return Ty(suf)
            v = int(d["value"])
            if v > 2147483647 or v < -2147483648:
                return TY_I64
            return TY_I32
        if k == "float":
            return TY_F32 if d.get("suffix") == "f32" else TY_F64
        if k == "bool":
            return TY_BOOL
        if k == "char":
            return TY_CHAR
        if k in ("str", "bytes"):
            return TY_STR
        if k == "unit":
            return TY_UNIT
        if k == "path":
            nm = d["name"]
            if nm == "None":
                return Ty("option", args=(TY_UNKNOWN,))
            found = self._lookup(nm)
            if found:
                return found[1]
            short = nm.split("::")[-1]
            found = self._lookup(short)
            if found:
                return found[1]
            if "::" in nm:
                head = nm.split("::")[0]
                if head in self.prog.enums:
                    return Ty("enum", name=head)
            for c in self.prog.consts:
                if c.name == nm or c.name == short:
                    return self.prog.resolve_ty(c.ty)
            if "::" in nm:
                if "f64::" in nm:
                    return TY_F64
                if "f32::" in nm:
                    return TY_F32
                parts = nm.split("::")
                if parts[-1] in ("MIN", "MAX") and parts[-2] in INT_TYPES:
                    return Ty(parts[-2])
            return TY_UNKNOWN
        if k == "ref":
            return self._infer(d["expr"])
        if k == "deref":
            return self._infer(d["expr"])
        if k == "cast":
            return self.prog.resolve_ty(d["ty"])
        if k == "unop":
            t = self._infer(d["expr"])
            if d["op"] == "!" and t.kind == "bool":
                return TY_BOOL
            return t
        if k == "binop":
            op = d["op"]
            if op in ("==", "!=", "<", "<=", ">", ">=", "&&", "||"):
                return TY_BOOL
            lt = self._infer(d["lhs"])
            rt = self._infer(d["rhs"])
            if lt.is_int() or lt.is_float():
                return lt
            if rt.is_int() or rt.is_float():
                return rt
            return TY_I32
        if k == "tuple":
            return Ty("tuple", args=tuple(self._infer(x) for x in d["elems"]))
        if k == "tuple_field":
            ot = self._infer(d["obj"])
            idx = d["index"]
            if ot.kind == "tuple" and idx < len(ot.args):
                return ot.args[idx]
            if ot.kind == "struct" and ot.name in self.prog.structs:
                sdef = self.prog.structs[ot.name]
                if idx < len(sdef.fields):
                    return self.prog.resolve_ty(sdef.fields[idx].ty)
            return TY_UNKNOWN
        if k == "field":
            ot = self._infer(d["obj"])
            if ot.kind == "struct" and ot.name in self.prog.structs:
                for f in self.prog.structs[ot.name].fields:
                    if f.name == d["name"]:
                        return self.prog.resolve_ty(f.ty)
            return TY_UNKNOWN
        if k == "array":
            if d["elems"]:
                return Ty("vec", args=(self._infer(d["elems"][0]),))
            return Ty("vec", args=(TY_I64,))
        if k == "array_repeat":
            return Ty("vec", args=(self._infer(d["value"]),))
        if k == "index":
            ot = self._infer(d["obj"])
            if ot.kind in ("vec", "array") and ot.args:
                return ot.args[0]
            if ot.kind == "map" and len(ot.args) > 1:
                return ot.args[1]
            return TY_UNKNOWN
        if k == "struct_lit":
            nm = d["name"].split("::")[-1]
            if nm in self.prog.structs:
                return Ty("struct", name=nm)
            if "::" in d["name"]:
                en = d["name"].split("::")[0]
                if en in self.prog.enums:
                    return Ty("enum", name=en)
            return TY_UNKNOWN
        if k == "macro":
            mn = d["name"]
            if mn == "format":
                return TY_STRING
            if mn == "matches":
                return TY_BOOL
            if mn == "vec":
                if d["args"]:
                    return Ty("vec", args=(self._infer(d["args"][0]),))
                return Ty("vec", args=(TY_I64,))
            if mn == "vec_repeat":
                return Ty("vec", args=(self._infer(d["args"][0]),))
            return TY_UNIT
        if k == "call":
            c = d["callee"]
            if c.kind == "path":
                nm = c.data["name"]
                if nm == "Some":
                    inner = self._infer(d["args"][0]) if d["args"] else TY_I64
                    return Ty("option", args=(inner,))
                if nm == "Ok":
                    inner = self._infer(d["args"][0]) if d["args"] else TY_I64
                    return Ty("result", args=(inner, TY_STRING))
                if nm == "Err":
                    inner = self._infer(d["args"][0]) if d["args"] else TY_STRING
                    return Ty("result", args=(TY_I64, inner))
                if nm == "String::from" or nm == "String::new":
                    return TY_STRING
                if nm in ("Vec::new",):
                    return Ty("vec", args=(TY_I64,))
                if nm in ("HashMap::new", "BTreeMap::new", "std::collections::HashMap::new", "std::collections::BTreeMap::new"):
                    return Ty("map", args=(TY_STRING, TY_I64))
                if nm in ("HashSet::new", "BTreeSet::new"):
                    return Ty("set", args=(TY_I64,))
                if nm in self._fn_sigs:
                    return self._fn_sigs[nm][1]
                short = nm.split("::")[-1]
                if short in self._fn_sigs:
                    return self._fn_sigs[short][1]
                if "::" in nm:
                    parts = nm.split("::")
                    head, tail = parts[-2], parts[-1]
                    if head == "Self" and self._cur_self_ty:
                        head = self._cur_self_ty
                    if tail in ("from_le_bytes", "from_be_bytes") and head in INT_TYPES:
                        return Ty(head)
                    if tail == "from_bits" and head in ("f32", "f64"):
                        return Ty(head)
                    if head in self.prog.enums:
                        return Ty("enum", name=head)
                    if f"{head}::{tail}" in self._fn_sigs:
                        return self._fn_sigs[f"{head}::{tail}"][1]
            return TY_UNKNOWN
        if k == "method":
            ot = self._infer(d["obj"])
            mn = d["name"]
            if mn in _BIT_METHODS or mn == "ilog2":
                return TY_U32 if mn in ("leading_zeros", "trailing_zeros", "count_ones", "count_zeros", "leading_ones", "trailing_ones", "ilog2") else ot
            if mn in _WRAPPING_METHODS or mn in _SATURATING_METHODS or mn in ("abs", "min", "max", "clamp", "pow", "div_euclid", "rem_euclid", "signum", "next_power_of_two", "to_le", "to_be", "from_le", "from_be", "wrapping_div", "wrapping_rem", "wrapping_abs", "saturating_pow", "saturating_neg"):
                return ot
            if mn == "abs_diff":
                umap = {"i8": "u8", "i16": "u16", "i32": "u32", "i64": "u64", "isize": "usize"}
                return Ty(umap.get(ot.kind, ot.kind))
            if mn in ("to_le_bytes", "to_be_bytes"):
                return Ty("vec", args=(Ty("u8"),))
            if mn == "to_bits":
                return TY_U32 if ot.kind == "f32" else Ty("u64")
            if mn in _CHECKED_METHODS:
                return Ty("option", args=(ot,))
            if mn in ("len",):
                return TY_USIZE
            if mn in ("is_empty", "is_some", "is_none", "is_ok", "is_err", "contains", "contains_key", "starts_with", "ends_with", "is_power_of_two", "is_nan", "is_infinite", "is_finite", "is_sign_positive", "is_sign_negative"):
                return TY_BOOL
            if mn in ("to_string", "to_uppercase", "to_lowercase", "trim", "trim_start", "trim_end", "replace", "repeat", "join"):
                return TY_STRING
            if mn in ("strip_prefix", "strip_suffix"):
                return Ty("option", args=(TY_STRING,))
            if mn == "find":
                return Ty("option", args=(TY_USIZE,))
            if mn in ("unwrap", "expect", "unwrap_or"):
                if ot.kind in ("option", "result") and ot.args:
                    return ot.args[0]
                return ot
            if mn in ("copied", "cloned"):
                return ot
            if mn == "unwrap_err" and ot.kind == "result" and len(ot.args) > 1:
                return ot.args[1]
            if mn == "pop" and ot.kind == "vec" and ot.args:
                return Ty("option", args=(ot.args[0],))
            if mn == "get" and ot.kind == "map" and len(ot.args) > 1:
                return Ty("option", args=(ot.args[1],))
            if mn == "get" and ot.kind == "vec" and ot.args:
                return Ty("option", args=(ot.args[0],))
            if mn == "parse":
                targs = d.get("targs") or []
                inner = self.prog.resolve_ty(targs[0]) if targs else TY_I64
                return Ty("result", args=(inner, TY_STRING))
            if mn == "sum":
                targs = d.get("targs") or []
                if targs:
                    return self.prog.resolve_ty(targs[0])
                return ot.args[0] if ot.args else TY_I64
            if mn == "collect":
                return Ty("vec", args=(TY_I64,))
            if mn in ("sqrt", "floor", "ceil", "round", "abs", "sin", "cos", "tan", "ln", "exp", "powf", "powi") and ot.is_float():
                return ot
            if mn == "clone":
                return ot
            if mn == "as_str":
                return TY_STR
            if ot.kind in ("struct", "enum") and f"{ot.name}::{mn}" in self._fn_sigs:
                return self._fn_sigs[f"{ot.name}::{mn}"][1]
            return TY_UNKNOWN
        if k == "try":
            inner = self._infer(d["expr"])
            if inner.kind in ("option", "result") and inner.args:
                return inner.args[0]
            return inner
        if k == "block":
            blk: Block = d["block"]
            return self._infer(blk.tail) if blk.tail is not None else TY_UNIT
        if k == "if":
            then_blk: Block = d["then"]
            if then_blk.tail is not None:
                return self._infer(then_blk.tail)
            if d["else"] is not None:
                return self._infer(d["else"])
            return TY_UNIT
        if k == "match":
            for arm in d["arms"]:
                t = self._infer(arm.body)
                if t.kind not in ("never", "unknown"):
                    return t
            return TY_UNIT
        return TY_UNKNOWN

    # ---- Top-level emission ----
    def emit(self) -> tuple[str, str]:
        hpp: list[str] = [
            "#ifndef UMIG_MIGRATED_HPP",
            "#define UMIG_MIGRATED_HPP",
            '#include "umig_rust_rt.hpp"',
            "",
        ]
        cpp: list[str] = [
            '#include "migrated.hpp"',
            "",
        ]

        # Forward declarations
        for name in self.prog.structs:
            hpp.append(f"struct {_safe_ident(name)};")
        for name, edef in self.prog.enums.items():
            if _is_c_enum(edef):
                hpp.append(f"enum class {_safe_ident(name)} : std::int64_t;")
            else:
                hpp.append(f"struct {_safe_ident(name)};")
        if self.prog.structs or self.prog.enums:
            hpp.append("")

        # Struct & Enum definitions
        for sdef in self.prog.structs.values():
            hpp.extend(self._emit_struct_def(sdef))
        for edef in self.prog.enums.values():
            hpp.extend(self._emit_enum_def(edef))

        # Constants & Statics
        for c in self.prog.consts:
            cty = self._cpp_ty(self.prog.resolve_ty(c.ty))
            cval = self._emit_expr(c.value, self.prog.resolve_ty(c.ty))
            qual = "" if (c.is_static and c.is_mut) else "const "
            hpp.append(f"inline {qual}{cty} {_safe_ident(c.name)} = {cval};")
        if self.prog.consts:
            hpp.append("")

        # Free function declarations (skip main in header)
        for fname, fn in self.prog.functions.items():
            if "::" in fname or fn.body is None:
                continue
            if fname == "main":
                continue
            hpp.append(self._emit_fn_sig(fn) + ";")
        # Method declarations
        for (tname, mname), fn in self.prog.methods.items():
            if fn.body is None:
                continue
            hpp.append(self._emit_method_sig(tname, fn) + ";")
        hpp.append("")
        hpp.append("#endif  // UMIG_MIGRATED_HPP")
        hpp.append("")

        # Function & method definitions
        for (tname, mname), fn in self.prog.methods.items():
            if fn.body is None:
                continue
            cpp.extend(self._emit_method_def(tname, fn))
            cpp.append("")
        for fname, fn in self.prog.functions.items():
            if "::" in fname or fn.body is None:
                continue
            cpp.extend(self._emit_fn_def(fn))
            cpp.append("")

        return "\n".join(hpp), "\n".join(cpp)

    def _emit_struct_def(self, sdef: StructDef) -> list[str]:
        nm = _safe_ident(sdef.name)
        lines = [f"struct {nm} {{"]
        for f in sdef.fields:
            fty = self.prog.resolve_ty(f.ty)
            lines.append(f"    {self._cpp_ty(fty)} {_safe_ident(f.name)}{{}};")
        lines.append("};")
        # Emit operator== if PartialEq/Eq derived
        if "PartialEq" in sdef.derives or "Eq" in sdef.derives:
            cmp_parts = [f"a.{_safe_ident(f.name)} == b.{_safe_ident(f.name)}" for f in sdef.fields]
            cond = " && ".join(cmp_parts) if cmp_parts else "true"
            lines.append(f"inline bool operator==(const {nm}& a, const {nm}& b) {{ return {cond}; }}")
            lines.append(f"inline bool operator!=(const {nm}& a, const {nm}& b) {{ return !(a == b); }}")
        lines.append("")
        return lines

    def _emit_enum_def(self, edef: EnumDef) -> list[str]:
        nm = _safe_ident(edef.name)
        if _is_c_enum(edef):
            lines = [f"enum class {nm} : std::int64_t {{"]
            next_val = 0
            for v in edef.variants:
                if v.discriminant is not None and v.discriminant.kind == "int":
                    next_val = int(v.discriminant.data["value"])
                lines.append(f"    {_safe_ident(v.name)} = {next_val},")
                next_val += 1
            lines.append("};")
            lines.append("")
            return lines
        # Tagged struct ADT enum
        lines = [f"struct {nm} {{"]
        lines.append(f"    enum class Tag {{ {', '.join(_safe_ident(v.name) for v in edef.variants)} }};")
        lines.append("    Tag tag{};")
        for v in edef.variants:
            vn = _safe_ident(v.name)
            if v.kind == "tuple":
                for idx, tt in enumerate(v.tuple_types):
                    lines.append(f"    {self._cpp_ty(self.prog.resolve_ty(tt))} {vn}_{idx}{{}};")
            elif v.kind == "struct":
                for sf in v.struct_fields:
                    lines.append(f"    {self._cpp_ty(self.prog.resolve_ty(sf.ty))} {vn}_{_safe_ident(sf.name)}{{}};")
        # Constructors
        for v in edef.variants:
            vn = _safe_ident(v.name)
            if v.kind == "unit":
                lines.append(f"    static {nm} make_{vn}() {{ {nm} r; r.tag = Tag::{vn}; return r; }}")
            elif v.kind == "tuple":
                args = [f"{self._cpp_ty(self.prog.resolve_ty(tt))} p{i}" for i, tt in enumerate(v.tuple_types)]
                assigns = "; ".join(f"r.{vn}_{i} = std::move(p{i})" for i in range(len(v.tuple_types)))
                lines.append(f"    static {nm} make_{vn}({', '.join(args)}) {{ {nm} r; r.tag = Tag::{vn}; {assigns}; return r; }}")
            elif v.kind == "struct":
                args = [f"{self._cpp_ty(self.prog.resolve_ty(sf.ty))} {_safe_ident(sf.name)}" for sf in v.struct_fields]
                assigns = "; ".join(f"r.{vn}_{_safe_ident(sf.name)} = std::move({_safe_ident(sf.name)})" for sf in v.struct_fields)
                lines.append(f"    static {nm} make_{vn}({', '.join(args)}) {{ {nm} r; r.tag = Tag::{vn}; {assigns}; return r; }}")
        lines.append("};")
        lines.append("")
        return lines

    def _emit_fn_sig(self, fn: FnDef) -> str:
        rty = self.prog.resolve_ty(fn.ret_ty) if fn.ret_ty else TY_UNIT
        params = [f"{self._cpp_ty(self.prog.resolve_ty(p.ty))} {_safe_ident(p.pattern.name or 'arg')}" for p in fn.params]
        return f"{self._cpp_ty(rty)} {_safe_ident(fn.name)}({', '.join(params)})"

    def _emit_method_sig(self, tname: str, fn: FnDef) -> str:
        rty = self.prog.resolve_ty(fn.ret_ty) if fn.ret_ty else TY_UNIT
        params: list[str] = []
        for p in fn.params:
            if p.is_self:
                qual = "" if p.self_mut else "const "
                params.append(f"{qual}{_safe_ident(tname)}& self_arg")
            else:
                params.append(f"{self._cpp_ty(self.prog.resolve_ty(p.ty))} {_safe_ident(p.pattern.name or 'arg')}")
        return f"{self._cpp_ty(rty)} {_safe_ident(tname)}__M__{_safe_ident(fn.name)}({', '.join(params)})"

    def _emit_fn_def(self, fn: FnDef) -> list[str]:
        self._used_names = set()
        self._push_scope()
        is_main = fn.name == "main"
        rty = TY_UNIT if is_main else (self.prog.resolve_ty(fn.ret_ty) if fn.ret_ty else TY_UNIT)
        self._cur_fn_ret = rty
        self._cur_self_ty = None
        if is_main:
            header = "int main()"
        else:
            pstrs: list[str] = []
            for p in fn.params:
                pty = self.prog.resolve_ty(p.ty)
                pname = self._bind(p.pattern.name or "arg", pty)
                pstrs.append(f"{self._cpp_ty(pty)} {pname}")
            header = f"{self._cpp_ty(rty)} {_safe_ident(fn.name)}({', '.join(pstrs)})"
        lines = [f"{header} {{"]
        assert fn.body is not None
        self._emit_block_body(fn.body, lines, indent="    ", return_tail=not is_main and rty.kind not in ("unit", "never"))
        if is_main:
            lines.append("    return 0;")
        lines.append("}")
        self._pop_scope()
        return lines

    def _emit_method_def(self, tname: str, fn: FnDef) -> list[str]:
        self._used_names = set()
        self._push_scope()
        rty = self.prog.resolve_ty(fn.ret_ty) if fn.ret_ty else TY_UNIT
        self._cur_fn_ret = rty
        self._cur_self_ty = tname
        self_ty = Ty("enum" if tname in self.prog.enums else "struct", name=tname)
        pstrs: list[str] = []
        for p in fn.params:
            if p.is_self:
                sname = self._bind("self", self_ty)
                qual = "" if p.self_mut else "const "
                pstrs.append(f"{qual}{_safe_ident(tname)}& {sname}")
            else:
                pty = self.prog.resolve_ty(p.ty)
                pname = self._bind(p.pattern.name or "arg", pty)
                pstrs.append(f"{self._cpp_ty(pty)} {pname}")
        header = f"{self._cpp_ty(rty)} {_safe_ident(tname)}__M__{_safe_ident(fn.name)}({', '.join(pstrs)})"
        lines = [f"{header} {{"]
        assert fn.body is not None
        self._emit_block_body(fn.body, lines, indent="    ", return_tail=rty.kind not in ("unit", "never"))
        lines.append("}")
        self._pop_scope()
        return lines

    # ---- Statements & Blocks ----
    def _emit_block_body(self, blk: Block, out: list[str], indent: str, return_tail: bool) -> None:
        self._push_scope()
        for stmt in blk.stmts:
            if stmt.kind == "let":
                self._emit_let(stmt.data, out, indent)
            elif stmt.kind in ("semi", "expr"):
                e: Expr = stmt.data["expr"]
                if e.kind in ("if", "if_let", "while", "while_let", "loop", "for", "match"):
                    self._emit_ctrl_stmt(e, out, indent)
                elif e.kind == "block":
                    out.append(f"{indent}{{")
                    self._emit_block_body(e.data["block"], out, indent + "    ", return_tail=False)
                    out.append(f"{indent}}}")
                else:
                    out.append(f"{indent}{self._emit_expr(e)};")
        if blk.tail is not None:
            if return_tail:
                if blk.tail.kind == "return":
                    rv = blk.tail.data["value"]
                    out.append(f"{indent}return {self._emit_expr(rv, self._cur_fn_ret)};" if rv else f"{indent}return;")
                elif blk.tail.kind == "macro" and blk.tail.data["name"] in ("panic", "unreachable", "todo", "unimplemented"):
                    out.append(f"{indent}{self._emit_expr(blk.tail)};")
                else:
                    out.append(f"{indent}return {self._emit_expr(blk.tail, self._cur_fn_ret)};")
            elif blk.tail.kind in ("if", "if_let", "while", "while_let", "loop", "for", "match"):
                self._emit_ctrl_stmt(blk.tail, out, indent)
            else:
                out.append(f"{indent}{self._emit_expr(blk.tail)};")
        self._pop_scope()

    def _emit_let(self, data: dict, out: list[str], indent: str) -> None:
        pat: Pattern = data["pattern"]
        tref = data["ty"]
        init: Expr | None = data["init"]
        ann_ty = self.prog.resolve_ty(tref) if tref is not None else TY_UNKNOWN
        inf_ty = self._infer(init) if init is not None else TY_UNKNOWN
        eff_ty = ann_ty if ann_ty.kind != "unknown" else inf_ty
        if pat.kind == "wild" or (pat.kind == "ident" and pat.name == "_"):
            if init is not None:
                val = self._emit_expr(init)
                if inf_ty.kind in ("unit", "never") or "umig_rs::trap(" in val:
                    out.append(f"{indent}{val};")
                else:
                    out.append(f"{indent}(void)({val});")
            return
        if pat.kind == "ident":
            vname = self._bind(pat.name, eff_ty)
            if init is not None and init.kind == "try":
                inner_e: Expr = init.data["expr"]
                it = self._infer(inner_e)
                tmp = self._fresh_tmp("_try")
                out.append(f"{indent}auto {tmp} = {self._emit_expr(inner_e)};")
                if it.kind == "option":
                    if self._cur_fn_ret.kind == "option":
                        out.append(f"{indent}if (!{tmp}.has_value()) return {self._cpp_ty(self._cur_fn_ret)}(std::nullopt);")
                    else:
                        out.append(f'{indent}if (!{tmp}.has_value()) umig_rs::panic("called Option::unwrap() on a None value");')
                    out.append(f"{indent}auto {vname} = *{tmp};")
                else:
                    if self._cur_fn_ret.kind == "result":
                        out.append(f"{indent}if ({tmp}.is_err()) return {self._cpp_ty(self._cur_fn_ret)}::Err({tmp}.err_val);")
                    else:
                        out.append(f"{indent}if ({tmp}.is_err()) umig_rs::panic({tmp}.err_val);")
                    out.append(f"{indent}auto {vname} = {tmp}.ok_val;")
            elif init is not None:
                val = self._emit_expr(init, ann_ty if ann_ty.kind != "unknown" else None)
                if ann_ty.kind != "unknown":
                    out.append(f"{indent}{self._cpp_ty(ann_ty)} {vname} = {val};")
                elif inf_ty.kind not in ("unknown", "unit", "never"):
                    out.append(f"{indent}{self._cpp_ty(inf_ty)} {vname} = {val};")
                else:
                    out.append(f"{indent}auto {vname} = {val};")
            else:
                cty = self._cpp_ty(ann_ty) if ann_ty.kind != "unknown" else "std::int64_t"
                out.append(f"{indent}{cty} {vname}{{}};")
            return
        if pat.kind == "tuple" and init is not None:
            tmp = self._fresh_tmp("_tup")
            out.append(f"{indent}auto {tmp} = {self._emit_expr(init)};")
            for idx, sub in enumerate(pat.sub):
                if sub.kind == "ident":
                    sty = inf_ty.args[idx] if (inf_ty.kind == "tuple" and idx < len(inf_ty.args)) else TY_UNKNOWN
                    vn = self._bind(sub.name, sty)
                    out.append(f"{indent}auto {vn} = std::get<{idx}>({tmp});")
            return
        if init is not None:
            out.append(f"{indent}(void)({self._emit_expr(init)});")

    def _emit_ctrl_stmt(self, e: Expr, out: list[str], indent: str) -> None:
        k = e.kind
        d = e.data
        if k == "if":
            out.append(f"{indent}if ({self._emit_expr(d['cond'], TY_BOOL)}) {{")
            self._emit_block_body(d["then"], out, indent + "    ", return_tail=False)
            if d["else"] is not None:
                el: Expr = d["else"]
                if el.kind == "if" or el.kind == "if_let":
                    out.append(f"{indent}}} else {{")
                    self._emit_ctrl_stmt(el, out, indent + "    ")
                    out.append(f"{indent}}}")
                else:
                    out.append(f"{indent}}} else {{")
                    self._emit_block_body(el.data["block"], out, indent + "    ", return_tail=False)
                    out.append(f"{indent}}}")
            else:
                out.append(f"{indent}}}")
            return
        if k == "if_let":
            scrut_ty = self._infer(d["scrut"])
            tmp = self._fresh_tmp("_ifl")
            out.append(f"{indent}{{ auto {tmp} = {self._emit_expr(d['scrut'])};")
            cond, binds = self._emit_pattern_match(d["pattern"], tmp, scrut_ty)
            out.append(f"{indent}if ({cond}) {{")
            self._push_scope()
            for bn, be, bty in binds:
                cn = self._bind(bn, bty)
                out.append(f"{indent}    auto {cn} = {be};")
            self._emit_block_body(d["then"], out, indent + "    ", return_tail=False)
            self._pop_scope()
            if d["else"] is not None:
                out.append(f"{indent}}} else {{")
                el = d["else"]
                if el.kind == "block":
                    self._emit_block_body(el.data["block"], out, indent + "    ", return_tail=False)
                else:
                    self._emit_ctrl_stmt(el, out, indent + "    ")
            out.append(f"{indent}}} }}")
            return
        if k == "while":
            out.append(f"{indent}while ({self._emit_expr(d['cond'], TY_BOOL)}) {{")
            self._emit_block_body(d["body"], out, indent + "    ", return_tail=False)
            out.append(f"{indent}}}")
            return
        if k == "while_let":
            scrut_ty = self._infer(d["scrut"])
            tmp = self._fresh_tmp("_wl")
            out.append(f"{indent}while (true) {{")
            out.append(f"{indent}    auto {tmp} = {self._emit_expr(d['scrut'])};")
            cond, binds = self._emit_pattern_match(d["pattern"], tmp, scrut_ty)
            out.append(f"{indent}    if (!({cond})) break;")
            self._push_scope()
            for bn, be, bty in binds:
                cn = self._bind(bn, bty)
                out.append(f"{indent}    auto {cn} = {be};")
            self._emit_block_body(d["body"], out, indent + "    ", return_tail=False)
            self._pop_scope()
            out.append(f"{indent}}}")
            return
        if k == "loop":
            out.append(f"{indent}while (true) {{")
            self._emit_block_body(d["body"], out, indent + "    ", return_tail=False)
            out.append(f"{indent}}}")
            return
        if k == "for":
            it: Expr = d["iter"]
            pat: Pattern = d["pattern"]
            self._push_scope()
            if it.kind == "range":
                start_e = it.data["start"]
                end_e = it.data["end"]
                inc = it.data["inclusive"]
                start_s = self._emit_expr(start_e, TY_I64) if start_e else "0"
                end_s = self._emit_expr(end_e, TY_I64) if end_e else "0"
                op = "<=" if inc else "<"
                vname = self._bind(pat.name, TY_I64) if pat.kind == "ident" else self._fresh_tmp("_i")
                end_tmp = self._fresh_tmp("_end")
                out.append(f"{indent}{{ auto {end_tmp} = {end_s};")
                out.append(f"{indent}for (std::int64_t {vname} = {start_s}; {vname} {op} {end_tmp}; ++{vname}) {{")
                self._emit_block_body(d["body"], out, indent + "    ", return_tail=False)
                out.append(f"{indent}}} }}")
            else:
                it_expr = self._emit_expr(it)
                it_ty = self._infer(it)
                elem_ty = it_ty.args[0] if it_ty.args else TY_UNKNOWN
                vname = self._bind(pat.name, elem_ty) if pat.kind == "ident" else self._fresh_tmp("_el")
                out.append(f"{indent}for (auto {vname} : {it_expr}) {{")
                self._emit_block_body(d["body"], out, indent + "    ", return_tail=False)
                out.append(f"{indent}}}")
            self._pop_scope()
            return
        if k == "match":
            scrut_ty = self._infer(d["scrut"])
            tmp = self._fresh_tmp("_m")
            out.append(f"{indent}{{ auto {tmp} = {self._emit_expr(d['scrut'])};")
            for idx, arm in enumerate(d["arms"]):
                arm: MatchArm
                cond, binds = self._emit_pattern_match(arm.pattern, tmp, scrut_ty)
                kw = "if" if idx == 0 else "else if"
                if arm.guard is not None:
                    self._push_scope()
                    bind_decls = []
                    for bn, be, bty in binds:
                        cn = self._bind(bn, bty)
                        bind_decls.append(f"auto {cn} = {be};")
                    g_s = self._emit_expr(arm.guard, TY_BOOL)
                    self._pop_scope()
                    cond_full = f"({cond}) && ([&]() {{ {' '.join(bind_decls)} return ({g_s}); }}())"
                else:
                    cond_full = cond
                out.append(f"{indent}{kw} ({cond_full}) {{")
                self._push_scope()
                for bn, be, bty in binds:
                    cn = self._bind(bn, bty)
                    out.append(f"{indent}    auto {cn} = {be};")
                if arm.body.kind == "block":
                    self._emit_block_body(arm.body.data["block"], out, indent + "    ", return_tail=False)
                elif arm.body.kind in ("if", "if_let", "while", "while_let", "loop", "for", "match"):
                    self._emit_ctrl_stmt(arm.body, out, indent + "    ")
                else:
                    out.append(f"{indent}    {self._emit_expr(arm.body)};")
                self._pop_scope()
                out.append(f"{indent}}}")
            out.append(f"{indent}}}")

    # ---- Patterns ----
    def _emit_pattern_match(self, pat: Pattern, scrut: str, sty: Ty) -> tuple[str, list[tuple[str, str, Ty]]]:
        binds: list[tuple[str, str, Ty]] = []
        if pat.kind == "wild":
            return "true", binds
        if pat.kind == "ref":
            return self._emit_pattern_match(pat.sub[0], scrut, sty)
        if pat.kind == "ident":
            # Check if it's a unit enum variant
            if sty.kind == "enum" and sty.name in self.prog.enums:
                edef = self.prog.enums[sty.name]
                for v in edef.variants:
                    if v.name == pat.name and v.kind == "unit":
                        if _is_c_enum(edef):
                            return f"({scrut} == {_safe_ident(sty.name)}::{_safe_ident(v.name)})", binds
                        return f"({scrut}.tag == {_safe_ident(sty.name)}::Tag::{_safe_ident(v.name)})", binds
            binds.append((pat.name, scrut, sty))
            return "true", binds
        if pat.kind == "lit":
            v = pat.value
            if isinstance(v, bool):
                return f"({scrut} == {'true' if v else 'false'})", binds
            if isinstance(v, str):
                return f"({scrut} == {_escape_cpp_str(v)})", binds
            if isinstance(v, int):
                return f"({scrut} == {v})", binds
            if isinstance(v, float):
                return f"({scrut} == {v!r})", binds
            return "true", binds
        if pat.kind == "range":
            op = "<=" if pat.inclusive else "<"
            lo = pat.value
            hi = pat.end
            lo_s = f"'{lo}'" if isinstance(lo, str) else repr(lo)
            hi_s = f"'{hi}'" if isinstance(hi, str) else repr(hi)
            return f"(({scrut}) >= {lo_s} && ({scrut}) {op} {hi_s})", binds
        if pat.kind == "or":
            parts = []
            for sub in pat.sub:
                sc, sb = self._emit_pattern_match(sub, scrut, sty)
                parts.append(f"({sc})")
                if not binds:
                    binds.extend(sb)
            return f"({' || '.join(parts)})", binds
        if pat.kind == "tuple":
            conds = []
            for i, sub in enumerate(pat.sub):
                sub_ty = sty.args[i] if (sty.kind == "tuple" and i < len(sty.args)) else TY_UNKNOWN
                sc, sb = self._emit_pattern_match(sub, f"std::get<{i}>({scrut})", sub_ty)
                conds.append(sc)
                binds.extend(sb)
            return f"({' && '.join(conds) or 'true'})", binds
        if pat.kind == "tuple_struct":
            nm = pat.name
            short = nm.split("::")[-1]
            if short == "Some":
                sub_ty = sty.args[0] if sty.args else TY_UNKNOWN
                if pat.sub:
                    sc, sb = self._emit_pattern_match(pat.sub[0], f"(*({scrut}))", sub_ty)
                    binds.extend(sb)
                    return f"(({scrut}).has_value() && ({sc}))", binds
                return f"({scrut}).has_value()", binds
            if short == "None":
                return f"(!({scrut}).has_value())", binds
            if short == "Ok":
                sub_ty = sty.args[0] if sty.args else TY_UNKNOWN
                if pat.sub:
                    sc, sb = self._emit_pattern_match(pat.sub[0], f"(({scrut}).ok_val)", sub_ty)
                    binds.extend(sb)
                    return f"(({scrut}).is_ok() && ({sc}))", binds
                return f"({scrut}).is_ok()", binds
            if short == "Err":
                sub_ty = sty.args[1] if len(sty.args) > 1 else TY_STRING
                if pat.sub:
                    sc, sb = self._emit_pattern_match(pat.sub[0], f"(({scrut}).err_val)", sub_ty)
                    binds.extend(sb)
                    return f"(({scrut}).is_err() && ({sc}))", binds
                return f"({scrut}).is_err()", binds
            # Enum variant
            en = nm.split("::")[0] if "::" in nm else sty.name
            if en in self.prog.enums:
                edef = self.prog.enums[en]
                vn = short
                vdef = next((v for v in edef.variants if v.name == vn), None)
                if _is_c_enum(edef):
                    return f"({scrut} == {_safe_ident(en)}::{_safe_ident(vn)})", binds
                conds = [f"({scrut}.tag == {_safe_ident(en)}::Tag::{_safe_ident(vn)})"]
                if vdef and vdef.kind == "tuple":
                    for i, sub in enumerate(pat.sub):
                        ft = self.prog.resolve_ty(vdef.tuple_types[i]) if i < len(vdef.tuple_types) else TY_UNKNOWN
                        sc, sb = self._emit_pattern_match(sub, f"{scrut}.{_safe_ident(vn)}_{i}", ft)
                        conds.append(sc)
                        binds.extend(sb)
                return f"({' && '.join(conds)})", binds
            return "true", binds
        if pat.kind == "struct":
            nm = pat.name
            short = nm.split("::")[-1]
            if "::" in nm:
                en = nm.split("::")[0]
                if en in self.prog.enums:
                    edef = self.prog.enums[en]
                    vdef = next((v for v in edef.variants if v.name == short), None)
                    conds = [f"({scrut}.tag == {_safe_ident(en)}::Tag::{_safe_ident(short)})"]
                    for fn, fp in pat.fields:
                        ft = TY_UNKNOWN
                        if vdef:
                            for sf in vdef.struct_fields:
                                if sf.name == fn:
                                    ft = self.prog.resolve_ty(sf.ty)
                        sc, sb = self._emit_pattern_match(fp, f"{scrut}.{_safe_ident(short)}_{_safe_ident(fn)}", ft)
                        conds.append(sc)
                        binds.extend(sb)
                    return f"({' && '.join(conds)})", binds
            conds = []
            for fn, fp in pat.fields:
                ft = TY_UNKNOWN
                if short in self.prog.structs:
                    for sf in self.prog.structs[short].fields:
                        if sf.name == fn:
                            ft = self.prog.resolve_ty(sf.ty)
                sc, sb = self._emit_pattern_match(fp, f"{scrut}.{_safe_ident(fn)}", ft)
                conds.append(sc)
                binds.extend(sb)
            return f"({' && '.join(conds) or 'true'})", binds
        return "true", binds

    # ---- Expressions ----
    def _emit_expr(self, e: Expr, expected: Ty | None = None) -> str:
        k = e.kind
        d = e.data
        if k == "int":
            ty = expected if (expected and expected.is_int()) else self._infer(e)
            suf = d.get("suffix") or ""
            if suf in INT_TYPES:
                ty = Ty(suf)
            return _fmt_lit_int(int(d["value"]), ty)
        if k == "float":
            v = float(d["value"])
            if expected and expected.kind == "f32" or d.get("suffix") == "f32":
                return f"static_cast<float>({v!r})"
            return repr(v)
        if k == "bool":
            return "true" if d["value"] else "false"
        if k == "char":
            cv = d["value"]
            code = cv if isinstance(cv, int) else ord(cv)
            return f"static_cast<char32_t>({code}u)"
        if k == "str":
            return f"std::string({_escape_cpp_str(d['value'])})"
        if k == "bytes":
            bs = [str(b) for b in d["value"].encode("latin-1", errors="replace")]
            return f"std::vector<std::uint8_t>{{{', '.join(bs)}}}"
        if k == "unit":
            return "void()"
        if k == "path":
            nm = d["name"]
            if nm == "None":
                if expected and expected.kind == "option":
                    return f"{self._cpp_ty(expected)}(std::nullopt)"
                return "std::nullopt"
            found = self._lookup(nm)
            if found:
                return found[0]
            if "::" in nm:
                parts = nm.split("::")
                en, vn = parts[-2], parts[-1]
                if en in self.prog.enums:
                    edef = self.prog.enums[en]
                    if _is_c_enum(edef):
                        return f"{_safe_ident(en)}::{_safe_ident(vn)}"
                    return f"{_safe_ident(en)}::make_{_safe_ident(vn)}()"
                if nm in ("std::i8::MAX", "i8::MAX"):
                    return "std::numeric_limits<std::int8_t>::max()"
                if nm in ("std::i8::MIN", "i8::MIN"):
                    return "std::numeric_limits<std::int8_t>::min()"
                if nm in ("std::i16::MAX", "i16::MAX"):
                    return "std::numeric_limits<std::int16_t>::max()"
                if nm in ("std::i16::MIN", "i16::MIN"):
                    return "std::numeric_limits<std::int16_t>::min()"
                if nm in ("std::i32::MAX", "i32::MAX"):
                    return "std::numeric_limits<std::int32_t>::max()"
                if nm in ("std::i32::MIN", "i32::MIN"):
                    return "std::numeric_limits<std::int32_t>::min()"
                if nm in ("std::i64::MAX", "i64::MAX"):
                    return "std::numeric_limits<std::int64_t>::max()"
                if nm in ("std::i64::MIN", "i64::MIN"):
                    return "std::numeric_limits<std::int64_t>::min()"
                if nm in ("std::isize::MAX", "isize::MAX"):
                    return "std::numeric_limits<std::ptrdiff_t>::max()"
                if nm in ("std::isize::MIN", "isize::MIN"):
                    return "std::numeric_limits<std::ptrdiff_t>::min()"
                if nm in ("std::u8::MAX", "u8::MAX"):
                    return "std::numeric_limits<std::uint8_t>::max()"
                if nm in ("std::u16::MAX", "u16::MAX"):
                    return "std::numeric_limits<std::uint16_t>::max()"
                if nm in ("std::u32::MAX", "u32::MAX"):
                    return "std::numeric_limits<std::uint32_t>::max()"
                if nm in ("std::u64::MAX", "u64::MAX"):
                    return "std::numeric_limits<std::uint64_t>::max()"
                if nm in ("std::usize::MAX", "usize::MAX"):
                    return "std::numeric_limits<std::size_t>::max()"
                if nm in ("std::f64::consts::PI", "f64::consts::PI", "std::f32::consts::PI", "f32::consts::PI"):
                    return "3.14159265358979323846"
                if nm in ("std::f64::consts::E", "f64::consts::E", "std::f32::consts::E", "f32::consts::E"):
                    return "2.7182818284590452354"
                if nm in ("std::f64::INFINITY", "f64::INFINITY", "std::f32::INFINITY", "f32::INFINITY"):
                    return "std::numeric_limits<double>::infinity()"
                if nm in ("std::f64::NEG_INFINITY", "f64::NEG_INFINITY", "std::f32::NEG_INFINITY", "f32::NEG_INFINITY"):
                    return "(-std::numeric_limits<double>::infinity())"
                if nm in ("std::f64::NAN", "f64::NAN", "std::f32::NAN", "f32::NAN"):
                    return "std::numeric_limits<double>::quiet_NaN()"
            return _safe_ident(nm.split("::")[-1])
        if k == "ref" or k == "deref":
            return self._emit_expr(d["expr"], expected)
        if k == "cast":
            dst = self.prog.resolve_ty(d["ty"])
            src = self._infer(d["expr"])
            inner = self._emit_expr(d["expr"], dst if d["expr"].kind == "int" else None)
            if src.is_float() and dst.is_int():
                return f"umig_rs::float_to_int<{self._cpp_ty(dst)}>({inner})"
            return f"static_cast<{self._cpp_ty(dst)}>({inner})"
        if k == "unop":
            op = d["op"]
            t = self._infer(d["expr"])
            eff = expected if (op == "-" and expected and expected.is_int()) else t
            inner = self._emit_expr(d["expr"], eff if op == "-" else expected)
            if op == "-":
                if eff.is_int():
                    return f"umig_rs::neg_checked<{self._cpp_ty(eff)}>({inner})"
                return f"(-({inner}))"
            if op == "!":
                if t.kind == "bool":
                    return f"(!({inner}))"
                return f"static_cast<{self._cpp_ty(t)}>(~({inner}))"
            return f"({op}({inner}))"
        if k == "binop":
            op = d["op"]
            lt = self._infer(d["lhs"])
            rt = self._infer(d["rhs"])
            # Propagate known int type to untyped literal peer
            if lt.is_int() and d["rhs"].kind == "int" and not d["rhs"].data.get("suffix"):
                eff = lt
            elif rt.is_int() and d["lhs"].kind == "int" and not d["lhs"].data.get("suffix"):
                eff = rt
            elif expected and expected.is_int():
                eff = expected
            else:
                eff = lt if lt.kind != "unknown" else rt
            if op in ("+", "-", "*", "/", "%") and eff.is_int():
                ls = self._emit_expr(d["lhs"], eff)
                rs = self._emit_expr(d["rhs"], eff)
                fn = {"+": "add_checked", "-": "sub_checked", "*": "mul_checked", "/": "div_checked", "%": "rem_checked"}[op]
                return f"umig_rs::{fn}<{self._cpp_ty(eff)}>({ls}, {rs})"
            if op in ("<<", ">>"):
                ls = self._emit_expr(d["lhs"], eff if eff.is_int() else None)
                rs = self._emit_expr(d["rhs"])
                fn = "shl_checked" if op == "<<" else "shr_checked"
                return f"umig_rs::{fn}<{self._cpp_ty(eff)}>({ls}, static_cast<std::uint32_t>({rs}))"
            ls = self._emit_expr(d["lhs"], eff if (eff.is_int() and op in ("==", "!=", "<", "<=", ">", ">=", "&", "|", "^")) else None)
            rs = self._emit_expr(d["rhs"], eff if (eff.is_int() and op in ("==", "!=", "<", "<=", ">", ">=", "&", "|", "^")) else None)
            if op == "+" and (lt.is_str_like() or rt.is_str_like()):
                return f"({ls} + {rs})"
            return f"(({ls}) {op} ({rs}))"
        if k == "assign":
            op = d["op"]
            lhs_e = d["lhs"]
            lt = self._infer(lhs_e)
            ls = self._emit_expr(lhs_e)
            if op == "=":
                rs = self._emit_expr(d["rhs"], lt if lt.kind != "unknown" else None)
                return f"({ls} = {rs})"
            base_op = op[:-1]
            rs = self._emit_expr(d["rhs"], lt if lt.is_int() else None)
            if base_op in ("+", "-", "*", "/", "%") and lt.is_int():
                fn = {"+": "add_checked", "-": "sub_checked", "*": "mul_checked", "/": "div_checked", "%": "rem_checked"}[base_op]
                return f"({ls} = umig_rs::{fn}<{self._cpp_ty(lt)}>({ls}, {rs}))"
            if base_op in ("<<", ">>"):
                fn = "shl_checked" if base_op == "<<" else "shr_checked"
                return f"({ls} = umig_rs::{fn}<{self._cpp_ty(lt)}>({ls}, static_cast<std::uint32_t>({rs})))"
            return f"({ls} {op} {rs})"
        if k == "tuple":
            parts = [self._emit_expr(x, expected.args[i] if (expected and expected.kind == "tuple" and i < len(expected.args)) else None)
                     for i, x in enumerate(d["elems"])]
            return f"std::make_tuple({', '.join(parts)})"
        if k == "tuple_field":
            ot = self._infer(d["obj"])
            if ot.kind == "struct":
                return f"{self._emit_expr(d['obj'])}._{d['index']}"
            return f"std::get<{d['index']}>({self._emit_expr(d['obj'])})"
        if k == "field":
            return f"{self._emit_expr(d['obj'])}.{_safe_ident(d['name'])}"
        if k == "array":
            et = expected.args[0] if (expected and expected.args) else (self._infer(d["elems"][0]) if d["elems"] else TY_I64)
            parts = [self._emit_expr(x, et) for x in d["elems"]]
            return f"std::vector<{self._cpp_ty(et)}>{{{', '.join(parts)}}}"
        if k == "array_repeat":
            et = expected.args[0] if (expected and expected.args) else self._infer(d["value"])
            return f"std::vector<{self._cpp_ty(et)}>(static_cast<std::size_t>({self._emit_expr(d['count'])}), {self._emit_expr(d['value'], et)})"
        if k == "index":
            ot = self._infer(d["obj"])
            os_s = self._emit_expr(d["obj"])
            idx_s = self._emit_expr(d["index"])
            if ot.kind == "map":
                return f"({os_s}.at({idx_s}))"
            return f"umig_rs::vec_at({os_s}, static_cast<std::size_t>({idx_s}))"
        if k == "struct_lit":
            return self._emit_struct_lit(d)
        if k == "macro":
            return self._emit_macro(d)
        if k == "call":
            return self._emit_call(d, expected)
        if k == "method":
            return self._emit_method(d, expected)
        if k == "try":
            inner_e: Expr = d["expr"]
            it = self._infer(inner_e)
            tmp = self._fresh_tmp("_try")
            if it.kind == "option":
                return f"([&]() {{ auto {tmp} = {self._emit_expr(inner_e)}; if (!{tmp}.has_value()) return std::optional<{self._cpp_ty(it.args[0])}>(std::nullopt); return {tmp}; }}())"
            return f"([&]() {{ auto {tmp} = {self._emit_expr(inner_e)}; if ({tmp}.is_err()) umig_rs::panic({tmp}.err_val); return {tmp}.ok_val; }}())"
        if k == "closure":
            pstrs = []
            self._push_scope()
            for p in d["params"]:
                pty = self.prog.resolve_ty(p.ty)
                pn = self._bind(p.pattern.name or "arg", pty)
                pstrs.append(f"{self._cpp_ty(pty) if pty.kind != 'unknown' else 'auto'} {pn}")
            body_s = self._emit_expr(d["body"])
            self._pop_scope()
            return f"[&]({', '.join(pstrs)}) {{ return {body_s}; }}"
        if k == "block":
            buf: list[str] = []
            self._emit_block_body(d["block"], buf, indent="", return_tail=True)
            return f"([&]() {{ {' '.join(buf)} }}())"
        if k == "if":
            rty = expected if (expected and expected.kind not in ("unknown", "unit")) else self._infer(e)
            ret_annot = f" -> {self._cpp_ty(rty)}" if rty.kind not in ("unknown", "unit", "never") else ""
            buf = [f"if ({self._emit_expr(d['cond'], TY_BOOL)}) {{"]
            self._emit_block_body(d["then"], buf, indent="", return_tail=rty.kind not in ("unit", "never"))
            buf.append("}")
            if d["else"] is not None:
                buf.append("else {")
                el = d["else"]
                if el.kind == "block":
                    self._emit_block_body(el.data["block"], buf, indent="", return_tail=rty.kind not in ("unit", "never"))
                else:
                    buf.append(f"return {self._emit_expr(el, rty)};")
                buf.append("}")
            return f"([&](){ret_annot} {{ {' '.join(buf)} }}())"
        if k == "match":
            rty = expected if (expected and expected.kind not in ("unknown", "unit")) else self._infer(e)
            return self._emit_match_expr(d, rty)
        if k == "return":
            rv = d["value"]
            return f"return {self._emit_expr(rv, self._cur_fn_ret)}" if rv else "return"
        if k == "break":
            return "break"
        if k == "continue":
            return "continue"
        return "0"

    def _emit_struct_lit(self, d: dict) -> str:
        nm = d["name"]
        short = nm.split("::")[-1]
        if "::" in nm:
            en = nm.split("::")[0]
            if en in self.prog.enums:
                edef = self.prog.enums[en]
                vdef = next((v for v in edef.variants if v.name == short), None)
                if vdef:
                    fmap = {fn: fv for fn, fv in d["fields"]}
                    args = []
                    for sf in vdef.struct_fields:
                        args.append(self._emit_expr(fmap[sf.name], self.prog.resolve_ty(sf.ty)))
                    return f"{_safe_ident(en)}::make_{_safe_ident(short)}({', '.join(args)})"
        sdef = self.prog.structs.get(short)
        tmp = self._fresh_tmp("_st")
        init = f"{_safe_ident(short)} {tmp} = {self._emit_expr(d['base'])};" if d["base"] else f"{_safe_ident(short)} {tmp}{{}};"
        assigns = []
        for fn, fv in d["fields"]:
            fty = None
            if sdef:
                for sf in sdef.fields:
                    if sf.name == fn:
                        fty = self.prog.resolve_ty(sf.ty)
            assigns.append(f"{tmp}.{_safe_ident(fn)} = {self._emit_expr(fv, fty)};")
        return f"([&]() {{ {init} {' '.join(assigns)} return {tmp}; }}())"

    def _emit_match_expr(self, d: dict, rty: Ty) -> str:
        scrut_ty = self._infer(d["scrut"])
        tmp = self._fresh_tmp("_m")
        ret_annot = f" -> {self._cpp_ty(rty)}" if rty.kind not in ("unknown", "unit", "never") else ""
        parts = [f"auto {tmp} = {self._emit_expr(d['scrut'])};"]
        for arm in d["arms"]:
            cond, binds = self._emit_pattern_match(arm.pattern, tmp, scrut_ty)
            if arm.guard is not None:
                self._push_scope()
                bds = []
                for bn, be, bty in binds:
                    cn = self._bind(bn, bty)
                    bds.append(f"auto {cn} = {be};")
                g_s = self._emit_expr(arm.guard, TY_BOOL)
                self._pop_scope()
                cond = f"({cond}) && ([&]() {{ {' '.join(bds)} return ({g_s}); }}())"
            parts.append(f"if ({cond}) {{")
            self._push_scope()
            for bn, be, bty in binds:
                cn = self._bind(bn, bty)
                parts.append(f"auto {cn} = {be};")
            if arm.body.kind == "block":
                self._emit_block_body(arm.body.data["block"], parts, indent="", return_tail=rty.kind not in ("unit", "never"))
            elif arm.body.kind == "macro" and arm.body.data["name"] in ("panic", "unreachable", "todo", "unimplemented"):
                parts.append(f"{self._emit_expr(arm.body)};")
            else:
                parts.append(f"return {self._emit_expr(arm.body, rty)};")
            self._pop_scope()
            parts.append("}")
        parts.append('umig_rs::panic("non-exhaustive match");')
        return f"([&](){ret_annot} {{ {' '.join(parts)} }}())"

    def _emit_call(self, d: dict, expected: Ty | None) -> str:
        c: Expr = d["callee"]
        args: list[Expr] = d["args"]
        if c.kind == "path":
            nm = c.data["name"]
            # Unmapped std:: calls emit explicit exit-70 trap
            if any(nm.startswith(p) for p in _KNOWN_UNMAPPED_STD):
                self.prog.traps[nm] = f"unmapped stdlib call {nm}"
                return f"umig_rs::trap({_escape_cpp_str(nm)})"
            if nm == "Some":
                et = expected.args[0] if (expected and expected.kind == "option" and expected.args) else (self._infer(args[0]) if args else TY_I64)
                return f"std::optional<{self._cpp_ty(et)}>({self._emit_expr(args[0], et)})"
            if nm == "Ok":
                ot = expected.args[0] if (expected and expected.kind == "result" and expected.args) else (self._infer(args[0]) if args else TY_I64)
                et = expected.args[1] if (expected and expected.kind == "result" and len(expected.args) > 1) else TY_STRING
                return f"umig_rs::Result<{self._cpp_ty(ot)}, {self._cpp_ty(et)}>::Ok({self._emit_expr(args[0], ot)})"
            if nm == "Err":
                ot = expected.args[0] if (expected and expected.kind == "result" and expected.args) else TY_I64
                et = expected.args[1] if (expected and expected.kind == "result" and len(expected.args) > 1) else (self._infer(args[0]) if args else TY_STRING)
                return f"umig_rs::Result<{self._cpp_ty(ot)}, {self._cpp_ty(et)}>::Err({self._emit_expr(args[0], et)})"
            if nm == "String::from":
                return f"std::string({self._emit_expr(args[0])})" if args else 'std::string("")'
            if nm == "String::new":
                return 'std::string("")'
            if nm == "Vec::new":
                et = expected.args[0] if (expected and expected.kind == "vec" and expected.args) else TY_I64
                return f"std::vector<{self._cpp_ty(et)}>{{}}"
            if nm in ("HashMap::new", "BTreeMap::new", "std::collections::HashMap::new", "std::collections::BTreeMap::new"):
                kt = expected.args[0] if (expected and expected.kind == "map" and expected.args) else TY_STRING
                vt = expected.args[1] if (expected and expected.kind == "map" and len(expected.args) > 1) else TY_I64
                return f"std::map<{self._cpp_ty(kt)}, {self._cpp_ty(vt)}>{{}}"
            if nm in ("HashSet::new", "BTreeSet::new", "std::collections::HashSet::new", "std::collections::BTreeSet::new"):
                kt = expected.args[0] if (expected and expected.kind == "set" and expected.args) else TY_I64
                return f"std::set<{self._cpp_ty(kt)}>{{}}"
            if "::" in nm:
                parts = nm.split("::")
                head, tail = parts[-2], parts[-1]
                if head == "Self" and self._cur_self_ty:
                    head = self._cur_self_ty
                if tail in ("from_le_bytes", "from_be_bytes") and head in INT_TYPES:
                    return f"umig_rs::{tail}<{self._cpp_ty(Ty(head))}>({self._emit_expr(args[0], Ty('vec', args=(Ty('u8'),)))})"
                if tail == "from_bits" and head in ("f32", "f64"):
                    bt = TY_U32 if head == "f32" else Ty("u64")
                    return f"umig_rs::{head}_from_bits({self._emit_expr(args[0], bt)})"
                if head in self.prog.enums:
                    edef = self.prog.enums[head]
                    vdef = next((v for v in edef.variants if v.name == tail), None)
                    ast_args = []
                    for i, a in enumerate(args):
                        ft = self.prog.resolve_ty(vdef.tuple_types[i]) if (vdef and i < len(vdef.tuple_types)) else None
                        ast_args.append(self._emit_expr(a, ft))
                    return f"{_safe_ident(head)}::make_{_safe_ident(tail)}({', '.join(ast_args)})"
                if head in self.prog.structs and (head, tail) not in self.prog.methods:
                    # Tuple struct constructor
                    sdef = self.prog.structs[head]
                    ast_args = [self._emit_expr(a, self.prog.resolve_ty(sdef.fields[i].ty) if i < len(sdef.fields) else None)
                                for i, a in enumerate(args)]
                    return f"{_safe_ident(head)}{{{', '.join(ast_args)}}}"
                if (head, tail) in self.prog.methods:
                    sig = self._fn_sigs.get(f"{head}::{tail}", ([], TY_UNIT))[0]
                    ast_args = [self._emit_expr(a, sig[i] if i < len(sig) else None) for i, a in enumerate(args)]
                    return f"{_safe_ident(head)}__M__{_safe_ident(tail)}({', '.join(ast_args)})"
            short = nm.split("::")[-1]
            sig = self._fn_sigs.get(nm, self._fn_sigs.get(short, ([], TY_UNIT)))[0]
            ast_args = [self._emit_expr(a, sig[i] if i < len(sig) else None) for i, a in enumerate(args)]
            return f"{_safe_ident(short)}({', '.join(ast_args)})"
        return f"{self._emit_expr(c)}({', '.join(self._emit_expr(a) for a in args)})"

    def _emit_method(self, d: dict, expected: Ty | None) -> str:
        obj_e: Expr = d["obj"]
        mn: str = d["name"]
        args: list[Expr] = d["args"]
        ot = self._infer(obj_e)
        os_s = self._emit_expr(obj_e)
        # Integer / bitwise / wrapping / saturating / checked methods
        if mn in _BIT_METHODS:
            tname = self._cpp_ty(ot if ot.is_int() else TY_U32)
            if mn in ("rotate_left", "rotate_right"):
                return f"umig_rs::{mn}<{tname}>({os_s}, static_cast<std::uint32_t>({self._emit_expr(args[0])}))"
            return f"umig_rs::{mn}<{tname}>({os_s})"
        if mn in _WRAPPING_METHODS or mn in ("wrapping_div", "wrapping_rem", "wrapping_abs"):
            tname = self._cpp_ty(ot if ot.is_int() else TY_I32)
            if mn in ("wrapping_neg", "wrapping_abs"):
                return f"umig_rs::{mn}<{tname}>({os_s})"
            if mn in ("wrapping_shl", "wrapping_shr", "wrapping_pow"):
                return f"umig_rs::{mn}<{tname}>({os_s}, static_cast<std::uint32_t>({self._emit_expr(args[0])}))"
            return f"umig_rs::{mn}<{tname}>({os_s}, {self._emit_expr(args[0], ot)})"
        if mn in _SATURATING_METHODS or mn in ("saturating_pow", "saturating_neg"):
            tname = self._cpp_ty(ot if ot.is_int() else TY_I32)
            if mn == "saturating_neg":
                return f"umig_rs::saturating_neg<{tname}>({os_s})"
            if mn == "saturating_pow":
                return f"umig_rs::saturating_pow<{tname}>({os_s}, static_cast<std::uint32_t>({self._emit_expr(args[0])}))"
            return f"umig_rs::{mn}<{tname}>({os_s}, {self._emit_expr(args[0], ot)})"
        if mn in ("div_euclid", "rem_euclid", "abs_diff"):
            tname = self._cpp_ty(ot if ot.is_int() else TY_I32)
            return f"umig_rs::{mn}<{tname}>({os_s}, {self._emit_expr(args[0], ot)})"
        if mn in ("signum", "ilog2", "is_power_of_two", "next_power_of_two"):
            tname = self._cpp_ty(ot if ot.is_int() else TY_I32)
            return f"umig_rs::{mn}<{tname}>({os_s})"
        if mn in ("to_le_bytes", "to_be_bytes"):
            tname = self._cpp_ty(ot if ot.is_int() else TY_U32)
            return f"umig_rs::{mn}<{tname}>({os_s})"
        if mn in ("to_le", "from_le"):
            tname = self._cpp_ty(ot if ot.is_int() else TY_U32)
            return f"(umig_rs::host_is_le() ? ({os_s}) : umig_rs::swap_bytes<{tname}>({os_s}))"
        if mn in ("to_be", "from_be"):
            tname = self._cpp_ty(ot if ot.is_int() else TY_U32)
            return f"(umig_rs::host_is_le() ? umig_rs::swap_bytes<{tname}>({os_s}) : ({os_s}))"
        if mn == "to_bits" and ot.is_float():
            return f"umig_rs::{ot.kind}_to_bits({os_s})"
        if mn in _CHECKED_METHODS:
            tname = self._cpp_ty(ot if ot.is_int() else TY_I32)
            return f"umig_rs::{mn}<{tname}>({os_s}, {self._emit_expr(args[0], ot)})"
        if mn == "abs":
            if ot.is_float():
                return f"std::fabs({os_s})"
            return f"umig_rs::abs_checked<{self._cpp_ty(ot if ot.is_int() else TY_I32)}>({os_s})"
        if mn == "pow" and ot.is_int():
            return f"umig_rs::pow_int<{self._cpp_ty(ot)}>({os_s}, static_cast<std::uint32_t>({self._emit_expr(args[0])}))"
        if mn == "powf" and ot.is_float():
            return f"std::pow({os_s}, {self._emit_expr(args[0], ot)})"
        if mn == "powi" and ot.is_float():
            return f"std::pow({os_s}, static_cast<double>({self._emit_expr(args[0])}))"
        if mn in ("floor", "ceil", "round", "sqrt", "sin", "cos", "tan", "exp", "trunc", "log2", "log10") and ot.is_float():
            return f"std::{mn}({os_s})"
        if mn == "ln" and ot.is_float():
            return f"std::log({os_s})"
        if mn == "fract" and ot.is_float():
            return f"(({os_s}) - std::trunc({os_s}))"
        if mn == "recip" and ot.is_float():
            return f"(1.0 / ({os_s}))"
        if mn in ("hypot", "atan2") and ot.is_float():
            return f"std::{mn}({os_s}, {self._emit_expr(args[0], ot)})"
        if mn == "to_radians" and ot.is_float():
            return f"(({os_s}) * 0.017453292519943295769)"
        if mn == "to_degrees" and ot.is_float():
            return f"(({os_s}) * 57.295779513082320877)"
        if mn == "is_nan" and ot.is_float():
            return f"std::isnan({os_s})"
        if mn == "is_infinite" and ot.is_float():
            return f"std::isinf({os_s})"
        if mn == "is_finite" and ot.is_float():
            return f"std::isfinite({os_s})"
        if mn == "is_sign_negative" and ot.is_float():
            return f"std::signbit({os_s})"
        if mn == "is_sign_positive" and ot.is_float():
            return f"(!std::signbit({os_s}))"
        if mn == "min" and ot.is_float():
            return f"std::fmin({os_s}, {self._emit_expr(args[0], ot)})"
        if mn == "min" and ot.is_int():
            return f"std::min({os_s}, {self._emit_expr(args[0], ot)})"
        if mn == "max" and ot.is_float():
            return f"std::fmax({os_s}, {self._emit_expr(args[0], ot)})"
        if mn == "max" and ot.is_int():
            return f"std::max({os_s}, {self._emit_expr(args[0], ot)})"
        if mn == "clamp":
            return f"umig_rs::clamp({os_s}, {self._emit_expr(args[0], ot)}, {self._emit_expr(args[1], ot)})"
        # String methods
        if mn in ("to_string", "to_owned"):
            return f"umig_rs::fmt_display({os_s})"
        if mn == "as_str":
            return os_s
        if mn == "clone":
            return os_s
        if mn == "copied" or mn == "cloned":
            return os_s
        if mn == "trim":
            return f"umig_rs::str_trim({os_s})"
        if mn == "trim_start":
            return f"umig_rs::str_trim_start({os_s})"
        if mn == "trim_end":
            return f"umig_rs::str_trim_end({os_s})"
        if mn == "strip_prefix":
            return f"umig_rs::str_strip_prefix({os_s}, {self._emit_expr(args[0])})"
        if mn == "strip_suffix":
            return f"umig_rs::str_strip_suffix({os_s}, {self._emit_expr(args[0])})"
        if mn == "to_uppercase":
            return f"umig_rs::str_to_upper({os_s})"
        if mn == "to_lowercase":
            return f"umig_rs::str_to_lower({os_s})"
        if mn == "starts_with":
            return f"umig_rs::str_starts_with({os_s}, {self._emit_expr(args[0])})"
        if mn == "ends_with":
            return f"umig_rs::str_ends_with({os_s}, {self._emit_expr(args[0])})"
        if mn == "contains":
            if ot.is_str_like():
                return f"umig_rs::str_contains({os_s}, {self._emit_expr(args[0])})"
            if ot.kind == "set":
                return f"({os_s}.count({self._emit_expr(args[0])}) > 0)"
            return f"umig_rs::vec_contains({os_s}, {self._emit_expr(args[0])})"
        if mn == "contains_key":
            return f"({os_s}.count({self._emit_expr(args[0])}) > 0)"
        if mn == "find":
            return f"umig_rs::str_find({os_s}, {self._emit_expr(args[0])})"
        if mn == "replace":
            return f"umig_rs::str_replace({os_s}, {self._emit_expr(args[0])}, {self._emit_expr(args[1])})"
        if mn == "repeat":
            return f"umig_rs::str_repeat({os_s}, static_cast<std::size_t>({self._emit_expr(args[0])}))"
        if mn == "push_str":
            return f"({os_s} += {self._emit_expr(args[0])})"
        if mn == "parse":
            targs = d.get("targs") or []
            dst = self.prog.resolve_ty(targs[0]) if targs else (expected.args[0] if (expected and expected.kind == "result" and expected.args) else TY_I64)
            if dst.is_float():
                return f"umig_rs::parse_f64({os_s})"
            if dst.kind == "bool":
                return f"umig_rs::parse_bool({os_s})"
            return f"umig_rs::parse_i64({os_s})"
        # Option / Result methods
        if mn == "is_some":
            return f"({os_s}).has_value()"
        if mn == "is_none":
            return f"(!({os_s}).has_value())"
        if mn == "is_ok":
            return f"({os_s}).is_ok()"
        if mn == "is_err":
            return f"({os_s}).is_err()"
        if mn == "unwrap":
            return f"({os_s}).unwrap()" if ot.kind == "result" else f"umig_rs::opt_unwrap({os_s})"
        if mn == "unwrap_err":
            return f"({os_s}).unwrap_err()"
        if mn == "expect":
            return f"({os_s}).expect({self._emit_expr(args[0])})" if ot.kind == "result" else f"umig_rs::opt_expect({os_s}, {self._emit_expr(args[0])})"
        if mn == "unwrap_or":
            inner_et = ot.args[0] if ot.args else None
            return f"({os_s}).unwrap_or({self._emit_expr(args[0], inner_et)})" if ot.kind == "result" else f"umig_rs::opt_unwrap_or({os_s}, {self._emit_expr(args[0], inner_et)})"
        # Vec / Map / Set methods
        if mn == "len":
            return f"({os_s}).size()"
        if mn == "is_empty":
            return f"({os_s}).empty()"
        if mn == "push":
            if ot.is_str_like():
                return f"({os_s}.push_back(static_cast<char>({self._emit_expr(args[0])})))"
            return f"({os_s}.push_back({self._emit_expr(args[0], ot.args[0] if ot.args else None)}))"
        if mn == "pop":
            return f"umig_rs::vec_pop({os_s})"
        if mn == "remove":
            if ot.kind == "map":
                return f"([&]() {{ auto _it = {os_s}.find({self._emit_expr(args[0])}); if (_it == {os_s}.end()) return std::optional<{self._cpp_ty(ot.args[1])}>(std::nullopt); auto _v = _it->second; {os_s}.erase(_it); return std::optional<{self._cpp_ty(ot.args[1])}>(_v); }}())"
            return f"umig_rs::vec_remove({os_s}, static_cast<std::size_t>({self._emit_expr(args[0])}))"
        if mn == "insert":
            if ot.kind == "map":
                return f"({os_s}[{self._emit_expr(args[0], ot.args[0] if ot.args else None)}] = {self._emit_expr(args[1], ot.args[1] if len(ot.args) > 1 else None)})"
            if ot.kind == "set":
                return f"({os_s}.insert({self._emit_expr(args[0], ot.args[0] if ot.args else None)}).second)"
            return f"umig_rs::vec_insert({os_s}, static_cast<std::size_t>({self._emit_expr(args[0])}), {self._emit_expr(args[1])})"
        if mn == "get":
            if ot.kind == "map":
                vt = self._cpp_ty(ot.args[1]) if len(ot.args) > 1 else "std::int64_t"
                return f"([&]() -> std::optional<{vt}> {{ auto _it = {os_s}.find({self._emit_expr(args[0])}); return _it == {os_s}.end() ? std::nullopt : std::optional<{vt}>(_it->second); }}())"
            et = self._cpp_ty(ot.args[0]) if ot.args else "std::int64_t"
            return f"([&]() -> std::optional<{et}> {{ std::size_t _i = static_cast<std::size_t>({self._emit_expr(args[0])}); return _i < {os_s}.size() ? std::optional<{et}>({os_s}[_i]) : std::nullopt; }}())"
        if mn == "clear":
            return f"({os_s}.clear())"
        if mn == "sort":
            return f"umig_rs::vec_sort({os_s})"
        if mn == "reverse":
            return f"umig_rs::vec_reverse({os_s})"
        if mn == "resize":
            return f"umig_rs::vec_resize({os_s}, static_cast<std::size_t>({self._emit_expr(args[0])}), {self._emit_expr(args[1], ot.args[0] if ot.args else None)})"
        if mn == "dedup":
            return f"umig_rs::vec_dedup({os_s})"
        if mn == "extend":
            return f"umig_rs::vec_extend({os_s}, {self._emit_expr(args[0])})"
        if mn == "copy_from_slice":
            return f"umig_rs::vec_copy_from_slice({os_s}, {self._emit_expr(args[0])})"
        if mn == "iter" or mn == "into_iter":
            return os_s
        if mn == "sum":
            targs = d.get("targs") or []
            rt = self._cpp_ty(self.prog.resolve_ty(targs[0])) if targs else "std::int64_t"
            return f"std::accumulate({os_s}.begin(), {os_s}.end(), {rt}{{0}})"
        if mn == "join":
            return f"umig_rs::str_join({os_s}, {self._emit_expr(args[0])})"
        if mn == "split":
            return f"umig_rs::str_split({os_s}, {self._emit_expr(args[0])})"
        if mn == "collect":
            return os_s
        # User-defined method dispatch (static)
        if ot.kind in ("struct", "enum") and (ot.name, mn) in self.prog.methods:
            mfn = self.prog.methods[(ot.name, mn)]
            sig = [self.prog.resolve_ty(p.ty) for p in mfn.params if not p.is_self]
            ast_args = [self._emit_expr(a, sig[i] if i < len(sig) else None) for i, a in enumerate(args)]
            return f"{_safe_ident(ot.name)}__M__{_safe_ident(mn)}({', '.join([os_s, *ast_args])})"
        # Unknown method: emit trap for honesty
        self.prog.traps[f"method:{mn}"] = f"unmapped method .{mn}()"
        return f"umig_rs::trap({_escape_cpp_str(f'unmapped method .{mn}()')})"

    # ---- Macros ----
    def _emit_format_str(self, args: list[Expr]) -> str:
        if not args:
            return 'std::string("")'
        fmt_e = args[0]
        if fmt_e.kind != "str":
            return f"umig_rs::fmt_display({self._emit_expr(fmt_e)})"
        fmt_text: str = fmt_e.data["value"]
        rest = args[1:]
        pos = 0
        arg_idx = 0
        parts: list[str] = []
        for m in _FMT_RE.finditer(fmt_text):
            if m.start() > pos:
                parts.append(f"std::string({_escape_cpp_str(fmt_text[pos:m.start()])})")
            tok = m.group(0)
            if tok == "{{":
                parts.append('std::string("{")')
            elif tok == "}}":
                parts.append('std::string("}")')
            else:
                name_part = (m.group(1) or "").strip()
                spec = (m.group(2) or "").strip()
                if not name_part:
                    expr = rest[arg_idx]
                    arg_idx += 1
                elif name_part.isdigit():
                    expr = rest[int(name_part)]
                else:
                    # Rust 2021 implicit captured variable `{x}`
                    expr = Expr("path", fmt_e.line, {"name": name_part, "targs": []})
                parts.append(self._emit_fmt_arg(expr, spec))
            pos = m.end()
        if pos < len(fmt_text):
            parts.append(f"std::string({_escape_cpp_str(fmt_text[pos:])})")
        if not parts:
            return 'std::string("")'
        return "(" + " + ".join(parts) + ")"

    def _emit_fmt_arg(self, expr: Expr, spec: str) -> str:
        val = self._emit_expr(expr)
        ty = self._infer(expr)
        if spec == "?":
            return f"umig_rs::fmt_debug({val})"
        if spec == "x":
            return f"umig_rs::fmt_hex({val}, false)"
        if spec == "X":
            return f"umig_rs::fmt_hex({val}, true)"
        if spec == "o":
            return f"umig_rs::fmt_oct({val})"
        if spec == "b":
            return f"umig_rs::fmt_bin({val})"
        if spec.startswith(".") and spec.endswith("f") and spec[1:-1].isdigit():
            return f"umig_rs::fmt_prec(static_cast<double>({val}), {int(spec[1:-1])})"
        if ty.kind == "char":
            return f"umig_rs::fmt_char_u32(static_cast<std::uint32_t>({val}))"
        return f"umig_rs::fmt_display({val})"

    def _emit_macro(self, d: dict) -> str:
        mn = d["name"]
        args: list[Expr] = d.get("args") or []
        if mn == "println":
            return f"umig_rs::println({self._emit_format_str(args)})" if args else 'umig_rs::println("")'
        if mn == "print":
            return f"umig_rs::print({self._emit_format_str(args)})" if args else "void()"
        if mn == "eprintln":
            return f"umig_rs::eprintln({self._emit_format_str(args)})" if args else 'umig_rs::eprintln("")'
        if mn == "format":
            return self._emit_format_str(args)
        if mn == "vec":
            et = self._infer(args[0]) if args else TY_I64
            parts = [self._emit_expr(a, et) for a in args]
            return f"std::vector<{self._cpp_ty(et)}>{{{', '.join(parts)}}}"
        if mn == "vec_repeat":
            et = self._infer(args[0])
            return f"std::vector<{self._cpp_ty(et)}>(static_cast<std::size_t>({self._emit_expr(args[1])}), {self._emit_expr(args[0], et)})"
        if mn == "assert":
            msg = self._emit_format_str(args[1:]) if len(args) > 1 else '"assertion failed"'
            return f"([&]() {{ if (!({self._emit_expr(args[0], TY_BOOL)})) umig_rs::panic({msg}); }}())"
        if mn == "assert_eq":
            a_t = self._infer(args[0])
            b_t = self._infer(args[1])
            eff = a_t if a_t.is_int() else (b_t if b_t.is_int() else None)
            a_s = self._emit_expr(args[0], eff)
            b_s = self._emit_expr(args[1], eff)
            return f"([&]() {{ if (!(({a_s}) == ({b_s}))) umig_rs::panic(\"assertion failed: left != right\"); }}())"
        if mn == "assert_ne":
            a_s = self._emit_expr(args[0])
            b_s = self._emit_expr(args[1])
            return f"([&]() {{ if (({a_s}) == ({b_s})) umig_rs::panic(\"assertion failed: left == right\"); }}())"
        if mn in ("panic", "unreachable", "todo", "unimplemented"):
            msg = self._emit_format_str(args) if args else f'"{mn}"'
            return f"umig_rs::panic({msg})"
        if mn == "matches":
            target: Expr = d["target"]
            pat: Pattern = d["pattern"]
            tmp = self._fresh_tmp("_mt")
            cond, _ = self._emit_pattern_match(pat, tmp, self._infer(target))
            return f"([&]() {{ auto {tmp} = {self._emit_expr(target)}; return ({cond}); }}())"
        self.prog.traps[f"macro:{mn}!"] = f"unmapped macro {mn}!"
        return f"umig_rs::trap({_escape_cpp_str(f'unmapped macro {mn}!')})"
