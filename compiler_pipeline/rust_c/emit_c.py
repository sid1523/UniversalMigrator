"""Direct ISO C11 emitter for `umig rust-c`."""
from __future__ import annotations

import re

from .parser import Block, EnumDef, Expr, FnDef, Pattern, StructDef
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

_C_INT_MAP = {
    "i8": "int8_t", "i16": "int16_t", "i32": "int32_t", "i64": "int64_t", "isize": "ptrdiff_t",
    "u8": "uint8_t", "u16": "uint16_t", "u32": "uint32_t", "u64": "uint64_t", "usize": "size_t",
    "f32": "float", "f64": "double", "bool": "bool", "char": "uint32_t",
}
_C_VEC_MAP = {
    "i64": "UmigVecI64", "i32": "UmigVecI32", "u64": "UmigVecU64", "u32": "UmigVecU32",
    "u8": "UmigVecU8", "usize": "UmigVecUsize", "f64": "UmigVecF64", "bool": "UmigVecBool",
    "char": "UmigVecChar", "str": "UmigVecStr", "string": "UmigVecStr",
}
_C_OPT_MAP = {
    "i64": "UmigOptI64", "i32": "UmigOptI32", "u64": "UmigOptU64", "u32": "UmigOptU32",
    "usize": "UmigOptUsize", "f64": "UmigOptF64", "bool": "UmigOptBool", "char": "UmigOptChar",
    "str": "UmigOptStr", "string": "UmigOptStr",
}
_C_RES_MAP = {
    "i64": "UmigResI64", "i32": "UmigResI32", "u64": "UmigResU64", "u32": "UmigResU32",
    "f64": "UmigResF64", "bool": "UmigResBool", "str": "UmigResStr", "string": "UmigResStr",
}
_C_KEYWORDS = frozenset({
    "auto", "break", "case", "char", "const", "continue", "default", "do", "double",
    "else", "enum", "extern", "float", "for", "goto", "if", "inline", "int", "long",
    "register", "restrict", "return", "short", "signed", "sizeof", "static", "struct",
    "switch", "typedef", "union", "unsigned", "void", "volatile", "while", "_Bool",
    "main_rs",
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
    "wrapping_div", "wrapping_rem", "wrapping_abs",
})
_SATURATING_METHODS = frozenset({
    "saturating_add", "saturating_sub", "saturating_mul", "saturating_pow", "saturating_neg",
})
_CHECKED_METHODS = frozenset({
    "checked_add", "checked_sub", "checked_mul", "checked_div", "checked_rem",
})
_KNOWN_UNMAPPED_STD = (
    "std::fs::", "std::io::", "std::env::", "std::net::", "std::thread::",
    "std::process::", "std::sync::", "std::time::", "std::path::",
)


def _escape_c_str(s: str) -> str:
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
    return f"rs_{clean}" if clean in _C_KEYWORDS else clean


def _fmt_c_int(val: int, ty: Ty) -> str:
    kind = ty.kind if ty.kind in INT_TYPES else "i32"
    if kind == "i8":
        return f"((int8_t){val})"
    if kind == "i16":
        return f"((int16_t){val})"
    if kind == "i32":
        if val == -2147483648:
            return "(-2147483647 - 1)"
        return f"((int32_t){val})"
    if kind == "i64":
        if val == -9223372036854775808:
            return "(-9223372036854775807LL - 1)"
        return f"((int64_t){val}LL)"
    if kind == "isize":
        return f"((ptrdiff_t){val}LL)"
    if kind == "u8":
        return f"((uint8_t){val}u)"
    if kind == "u16":
        return f"((uint16_t){val}u)"
    if kind == "u32":
        return f"((uint32_t){val}ULL)"
    if kind == "u64":
        return f"((uint64_t){val}ULL)"
    if kind == "usize":
        return f"((size_t){val}ULL)"
    return str(val)


def _is_c_enum(edef: EnumDef) -> bool:
    return all(v.kind == "unit" for v in edef.variants)


class CEmitter:
    def __init__(self, prog: Program):
        self.prog = prog
        self._scopes: list[dict[str, tuple[str, Ty]]] = []
        self._used_names: set[str] = set()
        self._tmp_id = 0
        self._cur_fn_ret: Ty = TY_UNIT
        self._cur_self_ty: str | None = None
        self._cur_self_is_ptr: bool = False
        self._fn_sigs: dict[str, tuple[list[Ty], Ty]] = {}
        self._build_sigs()

    def _build_sigs(self) -> None:
        for fname, fn in self.prog.functions.items():
            self._fn_sigs[fname] = (
                [self.prog.resolve_ty(p.ty) for p in fn.params],
                self.prog.resolve_ty(fn.ret_ty) if fn.ret_ty else TY_UNIT,
            )
        for (tname, mname), fn in self.prog.methods.items():
            self._fn_sigs[f"{tname}::{mname}"] = (
                [self.prog.resolve_ty(p.ty) for p in fn.params if not p.is_self],
                self.prog.resolve_ty(fn.ret_ty) if fn.ret_ty else TY_UNIT,
            )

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

    def _c_ty(self, ty: Ty) -> str:
        if ty.kind in _C_INT_MAP:
            return _C_INT_MAP[ty.kind]
        if ty.kind in ("unit", "never"):
            return "void"
        if ty.kind in ("str", "string"):
            return "UmigStr"
        if ty.kind == "vec":
            inner = ty.args[0].kind if ty.args else "i64"
            return _C_VEC_MAP.get(inner, "UmigVecI64")
        if ty.kind == "option":
            inner = ty.args[0].kind if ty.args else "i64"
            return _C_OPT_MAP.get(inner, "UmigOptI64")
        if ty.kind == "result":
            inner = ty.args[0].kind if ty.args else "i64"
            return _C_RES_MAP.get(inner, "UmigResI64")
        if ty.kind == "map":
            k = ty.args[0].kind if ty.args else "str"
            v = ty.args[1].kind if len(ty.args) > 1 else "i64"
            if k in ("str", "string") and v in ("str", "string"):
                return "UmigMapStrStr"
            if k in ("str", "string"):
                return "UmigMapStrI64"
            if v in ("str", "string"):
                return "UmigMapI64Str"
            return "UmigMapI64I64"
        if ty.kind in ("struct", "enum"):
            return _safe_ident(ty.name)
        return "int64_t"

    # ---- Type inference ----
    def _infer(self, e: Expr) -> Ty:
        k, d = e.kind, e.data
        if k == "int":
            suf = d.get("suffix") or ""
            if suf in INT_TYPES:
                return Ty(suf)
            v = int(d["value"])
            return TY_I64 if (v > 2147483647 or v < -2147483648) else TY_I32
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
                return Ty("option", args=(TY_I64,))
            found = self._lookup(nm) or self._lookup(nm.split("::")[-1])
            if found:
                return found[1]
            if "::" in nm and nm.split("::")[0] in self.prog.enums:
                return Ty("enum", name=nm.split("::")[0])
            for c in self.prog.consts:
                if c.name == nm or c.name == nm.split("::")[-1]:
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
        if k in ("ref", "deref"):
            return self._infer(d["expr"])
        if k == "cast":
            return self.prog.resolve_ty(d["ty"])
        if k == "unop":
            t = self._infer(d["expr"])
            return TY_BOOL if (d["op"] == "!" and t.kind == "bool") else t
        if k == "binop":
            if d["op"] in ("==", "!=", "<", "<=", ">", ">=", "&&", "||"):
                return TY_BOOL
            lt, rt = self._infer(d["lhs"]), self._infer(d["rhs"])
            if lt.is_int() or lt.is_float():
                return lt
            if rt.is_int() or rt.is_float():
                return rt
            return TY_I32
        if k == "field":
            ot = self._infer(d["obj"])
            if ot.kind == "struct" and ot.name in self.prog.structs:
                for f in self.prog.structs[ot.name].fields:
                    if f.name == d["name"]:
                        return self.prog.resolve_ty(f.ty)
            return TY_UNKNOWN
        if k == "array_repeat":
            return Ty("vec", args=(self._infer(d["value"]),))
        if k == "array":
            return Ty("vec", args=(self._infer(d["elems"][0]) if d["elems"] else TY_I64,))
        if k == "index":
            ot = self._infer(d["obj"])
            if ot.kind == "vec" and ot.args:
                return ot.args[0]
            if ot.kind == "map" and len(ot.args) > 1:
                return ot.args[1]
            return TY_UNKNOWN
        if k == "struct_lit":
            nm = d["name"].split("::")[-1]
            if nm in self.prog.structs:
                return Ty("struct", name=nm)
            if "::" in d["name"] and d["name"].split("::")[0] in self.prog.enums:
                return Ty("enum", name=d["name"].split("::")[0])
            return TY_UNKNOWN
        if k == "macro":
            mn = d["name"]
            if mn == "format":
                return TY_STRING
            if mn == "matches":
                return TY_BOOL
            if mn == "vec":
                return Ty("vec", args=(self._infer(d["args"][0]) if d["args"] else TY_I64,))
            if mn == "vec_repeat":
                return Ty("vec", args=(self._infer(d["args"][0]),))
            return TY_UNIT
        if k == "call":
            c = d["callee"]
            if c.kind == "path":
                nm = c.data["name"]
                if nm == "Some":
                    return Ty("option", args=(self._infer(d["args"][0]) if d["args"] else TY_I64,))
                if nm == "Ok":
                    return Ty("result", args=(self._infer(d["args"][0]) if d["args"] else TY_I64, TY_STRING))
                if nm == "Err":
                    return Ty("result", args=(TY_I64, self._infer(d["args"][0]) if d["args"] else TY_STRING))
                if nm in ("String::from", "String::new"):
                    return TY_STRING
                if nm == "Vec::new":
                    return Ty("vec", args=(TY_I64,))
                if nm in ("HashMap::new", "BTreeMap::new", "std::collections::HashMap::new", "std::collections::BTreeMap::new"):
                    return Ty("map", args=(TY_STRING, TY_I64))
                if nm in self._fn_sigs:
                    return self._fn_sigs[nm][1]
                short = nm.split("::")[-1]
                if short in self._fn_sigs:
                    return self._fn_sigs[short][1]
                if "::" in nm:
                    head, tail = nm.split("::")[-2], nm.split("::")[-1]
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
            if mn in _WRAPPING_METHODS or mn in _SATURATING_METHODS or mn in ("abs", "min", "max", "clamp", "pow", "div_euclid", "rem_euclid", "signum", "next_power_of_two", "to_le", "to_be", "from_le", "from_be"):
                return ot
            if mn in _CHECKED_METHODS:
                return Ty("option", args=(ot,))
            if mn == "abs_diff":
                umap = {"i8": "u8", "i16": "u16", "i32": "u32", "i64": "u64", "isize": "usize"}
                return Ty(umap.get(ot.kind, ot.kind))
            if mn in ("to_le_bytes", "to_be_bytes"):
                return Ty("vec", args=(Ty("u8"),))
            if mn == "to_bits":
                return TY_U32 if ot.kind == "f32" else Ty("u64")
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
            if mn == "split":
                return Ty("vec", args=(TY_STRING,))
            if mn == "collect":
                return ot if ot.kind == "vec" else Ty("vec", args=(TY_STRING,))
            if mn in ("pop",) and ot.kind == "vec" and ot.args:
                return Ty("option", args=(ot.args[0],))
            if mn in ("unwrap", "unwrap_or", "expect") and ot.kind in ("option", "result") and ot.args:
                return ot.args[0]
            if mn in ("copied", "cloned"):
                return ot
            if mn == "parse":
                targs = d.get("targs") or []
                dst = self.prog.resolve_ty(targs[0]) if targs else TY_I64
                return Ty("result", args=(dst, TY_STRING))
            if mn == "get" and ot.kind == "map" and len(ot.args) > 1:
                return Ty("option", args=(ot.args[1],))
            if mn in ("floor", "ceil", "round", "sqrt", "trunc", "fract", "recip", "hypot", "atan2", "log2", "log10", "ln", "exp", "sin", "cos", "tan", "powf", "powi", "to_radians", "to_degrees") and ot.is_float():
                return ot
            if ot.kind in ("struct", "enum") and f"{ot.name}::{mn}" in self._fn_sigs:
                return self._fn_sigs[f"{ot.name}::{mn}"][1]
            return TY_UNKNOWN
        if k == "try":
            it = self._infer(d["expr"])
            return it.args[0] if (it.kind in ("option", "result") and it.args) else it
        if k == "block":
            return self._infer(d["block"].tail) if d["block"].tail else TY_UNIT
        if k == "if":
            return self._infer(d["then"].tail) if d["then"].tail else TY_UNIT
        if k == "match":
            for arm in d["arms"]:
                t = self._infer(arm.body)
                if t.kind not in ("never", "unknown"):
                    return t
            return TY_UNIT
        return TY_UNKNOWN

    # ---- Top-level emission ----
    def emit(self) -> tuple[str, str]:
        hdr: list[str] = [
            "#ifndef UMIG_MIGRATED_H",
            "#define UMIG_MIGRATED_H",
            '#include "umig_rust_rt.h"',
            "",
        ]
        src: list[str] = [
            '#include "migrated.h"',
            "",
        ]

        # Struct & enum typedefs
        for sdef in self.prog.structs.values():
            hdr.extend(self._emit_struct_def(sdef))
        for edef in self.prog.enums.values():
            hdr.extend(self._emit_enum_def(edef))

        # Constants
        for c in self.prog.consts:
            cty = self._c_ty(self.prog.resolve_ty(c.ty))
            if c.value.kind in ("int", "float", "bool", "char"):
                pre: list[str] = []
                val = self._emit_expr(c.value, self.prog.resolve_ty(c.ty), pre)
                hdr.append(f"static const {cty} {_safe_ident(c.name)} = {val};")
        if self.prog.consts:
            hdr.append("")

        # Prototypes
        for fname, fn in self.prog.functions.items():
            if "::" in fname or fn.body is None or fname == "main":
                continue
            hdr.append(self._emit_fn_sig(fn) + ";")
        for (tname, mname), fn in self.prog.methods.items():
            if fn.body is None:
                continue
            hdr.append(self._emit_method_sig(tname, fn) + ";")
        hdr.append("")
        hdr.append("#endif /* UMIG_MIGRATED_H */")
        hdr.append("")

        # Definitions
        for (tname, mname), fn in self.prog.methods.items():
            if fn.body is None:
                continue
            src.extend(self._emit_method_def(tname, fn))
            src.append("")
        for fname, fn in self.prog.functions.items():
            if "::" in fname or fn.body is None:
                continue
            src.extend(self._emit_fn_def(fn))
            src.append("")

        return "\n".join(hdr), "\n".join(src)

    def _emit_struct_def(self, sdef: StructDef) -> list[str]:
        nm = _safe_ident(sdef.name)
        lines = [f"typedef struct {nm} {{"]
        if not sdef.fields:
            lines.append("    uint8_t _unit;")
        for f in sdef.fields:
            lines.append(f"    {self._c_ty(self.prog.resolve_ty(f.ty))} {_safe_ident(f.name)};")
        lines.append(f"}} {nm};")
        lines.append("")
        return lines

    def _emit_enum_def(self, edef: EnumDef) -> list[str]:
        nm = _safe_ident(edef.name)
        if _is_c_enum(edef):
            lines = [f"typedef enum {nm} {{"]
            nxt = 0
            for v in edef.variants:
                if v.discriminant is not None and v.discriminant.kind == "int":
                    nxt = int(v.discriminant.data["value"])
                lines.append(f"    {nm}__{_safe_ident(v.name)} = {nxt},")
                nxt += 1
            lines.append(f"}} {nm};")
            lines.append("")
            return lines
        lines = [f"typedef enum {nm}Tag {{"]
        for i, v in enumerate(edef.variants):
            lines.append(f"    {nm}Tag__{_safe_ident(v.name)} = {i},")
        lines.append(f"}} {nm}Tag;")
        lines.append(f"typedef struct {nm} {{")
        lines.append(f"    {nm}Tag tag;")
        for v in edef.variants:
            vn = _safe_ident(v.name)
            if v.kind == "tuple":
                for i, tt in enumerate(v.tuple_types):
                    lines.append(f"    {self._c_ty(self.prog.resolve_ty(tt))} {vn}_{i};")
            elif v.kind == "struct":
                for sf in v.struct_fields:
                    lines.append(f"    {self._c_ty(self.prog.resolve_ty(sf.ty))} {vn}_{_safe_ident(sf.name)};")
        lines.append(f"}} {nm};")
        # Constructor helpers
        for v in edef.variants:
            vn = _safe_ident(v.name)
            if v.kind == "unit":
                lines.append(f"static inline {nm} {nm}__make_{vn}(void) {{ {nm} r; memset(&r, 0, sizeof(r)); r.tag = {nm}Tag__{vn}; return r; }}")
            elif v.kind == "tuple":
                args = [f"{self._c_ty(self.prog.resolve_ty(tt))} p{i}" for i, tt in enumerate(v.tuple_types)]
                assigns = "; ".join(f"r.{vn}_{i} = p{i}" for i in range(len(v.tuple_types)))
                lines.append(f"static inline {nm} {nm}__make_{vn}({', '.join(args)}) {{ {nm} r; memset(&r, 0, sizeof(r)); r.tag = {nm}Tag__{vn}; {assigns}; return r; }}")
            elif v.kind == "struct":
                args = [f"{self._c_ty(self.prog.resolve_ty(sf.ty))} {_safe_ident(sf.name)}" for sf in v.struct_fields]
                assigns = "; ".join(f"r.{vn}_{_safe_ident(sf.name)} = {_safe_ident(sf.name)}" for sf in v.struct_fields)
                lines.append(f"static inline {nm} {nm}__make_{vn}({', '.join(args)}) {{ {nm} r; memset(&r, 0, sizeof(r)); r.tag = {nm}Tag__{vn}; {assigns}; return r; }}")
        lines.append("")
        return lines

    def _emit_fn_sig(self, fn: FnDef) -> str:
        rty = self.prog.resolve_ty(fn.ret_ty) if fn.ret_ty else TY_UNIT
        params = [f"{self._c_ty(self.prog.resolve_ty(p.ty))} {_safe_ident(p.pattern.name or 'arg')}" for p in fn.params]
        return f"{self._c_ty(rty)} {_safe_ident(fn.name)}({', '.join(params) or 'void'})"

    def _emit_method_sig(self, tname: str, fn: FnDef) -> str:
        rty = self.prog.resolve_ty(fn.ret_ty) if fn.ret_ty else TY_UNIT
        params: list[str] = []
        for p in fn.params:
            if p.is_self:
                params.append(f"{_safe_ident(tname)}* self_arg" if p.self_mut else f"{_safe_ident(tname)} self_arg")
            else:
                params.append(f"{self._c_ty(self.prog.resolve_ty(p.ty))} {_safe_ident(p.pattern.name or 'arg')}")
        return f"{self._c_ty(rty)} {_safe_ident(tname)}__M__{_safe_ident(fn.name)}({', '.join(params) or 'void'})"

    def _emit_fn_def(self, fn: FnDef) -> list[str]:
        self._used_names = set()
        self._push_scope()
        is_main = fn.name == "main"
        rty = TY_UNIT if is_main else (self.prog.resolve_ty(fn.ret_ty) if fn.ret_ty else TY_UNIT)
        self._cur_fn_ret = rty
        self._cur_self_ty = None
        self._cur_self_is_ptr = False
        if is_main:
            hdr = "int main(void)"
        else:
            pstrs = []
            for p in fn.params:
                pty = self.prog.resolve_ty(p.ty)
                pn = self._bind(p.pattern.name or "arg", pty)
                pstrs.append(f"{self._c_ty(pty)} {pn}")
            hdr = f"{self._c_ty(rty)} {_safe_ident(fn.name)}({', '.join(pstrs) or 'void'})"
        lines = [f"{hdr} {{"]
        assert fn.body is not None
        self._emit_block(fn.body, lines, "    ", return_tail=not is_main and rty.kind not in ("unit", "never"))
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
        self._cur_self_is_ptr = any(p.is_self and p.self_mut for p in fn.params)
        self_ty = Ty("enum" if tname in self.prog.enums else "struct", name=tname)
        pstrs = []
        for p in fn.params:
            if p.is_self:
                sn = self._bind("self", self_ty)
                pstrs.append(f"{_safe_ident(tname)}* {sn}" if p.self_mut else f"{_safe_ident(tname)} {sn}")
            else:
                pty = self.prog.resolve_ty(p.ty)
                pn = self._bind(p.pattern.name or "arg", pty)
                pstrs.append(f"{self._c_ty(pty)} {pn}")
        hdr = f"{self._c_ty(rty)} {_safe_ident(tname)}__M__{_safe_ident(fn.name)}({', '.join(pstrs) or 'void'})"
        lines = [f"{hdr} {{"]
        assert fn.body is not None
        self._emit_block(fn.body, lines, "    ", return_tail=rty.kind not in ("unit", "never"))
        lines.append("}")
        self._pop_scope()
        return lines

    # ---- Statements & Blocks ----
    def _emit_block(self, blk: Block, out: list[str], indent: str, return_tail: bool, target_var: str | None = None, target_ty: Ty | None = None) -> None:
        self._push_scope()
        for stmt in blk.stmts:
            if stmt.kind == "let":
                self._emit_let(stmt.data, out, indent)
            elif stmt.kind in ("semi", "expr"):
                e: Expr = stmt.data["expr"]
                if e.kind in ("if", "if_let", "while", "while_let", "loop", "for", "match"):
                    self._emit_ctrl(e, out, indent)
                elif e.kind == "block":
                    out.append(f"{indent}{{")
                    self._emit_block(e.data["block"], out, indent + "    ", False)
                    out.append(f"{indent}}}")
                else:
                    pre: list[str] = []
                    ex = self._emit_expr(e, None, pre)
                    for ps in pre:
                        out.append(f"{indent}{ps}")
                    if ex:
                        out.append(f"{indent}{ex};")
        if blk.tail is not None:
            t = blk.tail
            if target_var is not None:
                if t.kind in ("if", "match"):
                    self._emit_ctrl_val(t, target_var, target_ty or TY_I64, out, indent)
                else:
                    pre = []
                    ex = self._emit_expr(t, target_ty, pre)
                    for ps in pre:
                        out.append(f"{indent}{ps}")
                    out.append(f"{indent}{target_var} = {ex};")
            elif return_tail:
                if t.kind == "return":
                    pre = []
                    rv = t.data["value"]
                    ex = self._emit_expr(rv, self._cur_fn_ret, pre) if rv else ""
                    for ps in pre:
                        out.append(f"{indent}{ps}")
                    out.append(f"{indent}return {ex};" if rv else f"{indent}return;")
                elif t.kind == "if":
                    self._emit_if_return(t, out, indent)
                elif t.kind == "match":
                    self._emit_match_return(t, out, indent)
                elif t.kind == "macro" and t.data["name"] in ("panic", "unreachable", "todo", "unimplemented"):
                    pre = []
                    ex = self._emit_expr(t, None, pre)
                    for ps in pre:
                        out.append(f"{indent}{ps}")
                    out.append(f"{indent}{ex};")
                else:
                    pre = []
                    ex = self._emit_expr(t, self._cur_fn_ret, pre)
                    for ps in pre:
                        out.append(f"{indent}{ps}")
                    out.append(f"{indent}return {ex};")
            elif t.kind in ("if", "if_let", "while", "while_let", "loop", "for", "match"):
                self._emit_ctrl(t, out, indent)
            else:
                pre = []
                ex = self._emit_expr(t, None, pre)
                for ps in pre:
                    out.append(f"{indent}{ps}")
                if ex:
                    out.append(f"{indent}{ex};")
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
                pre: list[str] = []
                ex = self._emit_expr(init, None, pre)
                for ps in pre:
                    out.append(f"{indent}{ps}")
                if ex:
                    out.append(f"{indent}(void)({ex});")
            return
        if pat.kind == "ident":
            cty = self._c_ty(eff_ty if eff_ty.kind != "unknown" else TY_I64)
            vname = self._bind(pat.name, eff_ty if eff_ty.kind != "unknown" else TY_I64)
            if init is not None:
                if init.kind == "try":
                    inner_e: Expr = init.data["expr"]
                    it = self._infer(inner_e)
                    pre = []
                    iv = self._emit_expr(inner_e, None, pre)
                    for ps in pre:
                        out.append(f"{indent}{ps}")
                    tmp = self._fresh_tmp("_try")
                    out.append(f"{indent}{self._c_ty(it)} {tmp} = {iv};")
                    if self._cur_fn_ret.kind == "result":
                        out.append(f"{indent}if (!{tmp}.is_ok) return {self._c_ty(self._cur_fn_ret)}_err({tmp}.err);")
                        out.append(f"{indent}{cty} {vname} = {tmp}.ok;")
                    elif self._cur_fn_ret.kind == "option":
                        out.append(f"{indent}if (!{tmp}.is_some) return {self._c_ty(self._cur_fn_ret)}_none();")
                        out.append(f"{indent}{cty} {vname} = {tmp}.val;")
                    else:
                        out.append(f'{indent}if (!{tmp}.is_ok) umig_panic({tmp}.err.data);')
                        out.append(f"{indent}{cty} {vname} = {tmp}.ok;")
                elif init.kind in ("if", "match", "block"):
                    out.append(f"{indent}{cty} {vname};")
                    out.append(f"{indent}memset(&{vname}, 0, sizeof({vname}));")
                    self._emit_ctrl_val(init, vname, eff_ty if eff_ty.kind != "unknown" else TY_I64, out, indent)
                else:
                    pre = []
                    val = self._emit_expr(init, eff_ty if eff_ty.kind != "unknown" else None, pre)
                    for ps in pre:
                        out.append(f"{indent}{ps}")
                    out.append(f"{indent}{cty} {vname} = {val};")
            else:
                out.append(f"{indent}{cty} {vname}; memset(&{vname}, 0, sizeof({vname}));")

    def _emit_if_return(self, e: Expr, out: list[str], indent: str) -> None:
        d = e.data
        pre: list[str] = []
        cond = self._emit_expr(d["cond"], TY_BOOL, pre)
        for ps in pre:
            out.append(f"{indent}{ps}")
        out.append(f"{indent}if ({cond}) {{")
        self._emit_block(d["then"], out, indent + "    ", True)
        if d["else"] is not None:
            out.append(f"{indent}}} else {{")
            el = d["else"]
            if el.kind == "block":
                self._emit_block(el.data["block"], out, indent + "    ", True)
            elif el.kind == "if":
                self._emit_if_return(el, out, indent + "    ")
            elif el.kind == "match":
                self._emit_match_return(el, out, indent + "    ")
            else:
                pre2: list[str] = []
                ev = self._emit_expr(el, self._cur_fn_ret, pre2)
                for ps in pre2:
                    out.append(f"{indent}    {ps}")
                out.append(f"{indent}    return {ev};")
        out.append(f"{indent}}}")

    def _emit_match_return(self, e: Expr, out: list[str], indent: str) -> None:
        d = e.data
        sty = self._infer(d["scrut"])
        pre: list[str] = []
        sv = self._emit_expr(d["scrut"], None, pre)
        for ps in pre:
            out.append(f"{indent}{ps}")
        tmp = self._fresh_tmp("_m")
        matched_var = self._fresh_tmp("_matched")
        out.append(f"{indent}{{ {self._c_ty(sty)} {tmp} = {sv}; bool {matched_var} = false;")
        for arm in d["arms"]:
            cond, binds = self._emit_pat(arm.pattern, tmp, sty)
            out.append(f"{indent}if (!{matched_var} && ({cond})) {{")
            self._push_scope()
            for bn, be, bty in binds:
                cn = self._bind(bn, bty)
                out.append(f"{indent}    {self._c_ty(bty)} {cn} = {be};")
            g_indent = indent + "    "
            if arm.guard is not None:
                gp: list[str] = []
                g_expr = self._emit_expr(arm.guard, TY_BOOL, gp)
                for ps in gp:
                    out.append(f"{g_indent}{ps}")
                out.append(f"{g_indent}if ({g_expr}) {{")
                g_indent += "    "
            out.append(f"{g_indent}{matched_var} = true;")
            if arm.body.kind == "block":
                self._emit_block(arm.body.data["block"], out, g_indent, True)
            elif arm.body.kind == "macro" and arm.body.data["name"] in ("panic", "unreachable", "todo", "unimplemented"):
                pre2: list[str] = []
                ex = self._emit_expr(arm.body, None, pre2)
                for ps in pre2:
                    out.append(f"{g_indent}{ps}")
                out.append(f"{g_indent}{ex};")
            else:
                pre2 = []
                ex = self._emit_expr(arm.body, self._cur_fn_ret, pre2)
                for ps in pre2:
                    out.append(f"{g_indent}{ps}")
                out.append(f"{g_indent}return {ex};")
            if arm.guard is not None:
                out.append(f"{indent}    }}")
            self._pop_scope()
            out.append(f"{indent}}}")
        out.append(f'{indent}if (!{matched_var}) umig_panic("non-exhaustive match");')
        out.append(f"{indent}}}")

    def _emit_ctrl_val(self, e: Expr, dst: str, dst_ty: Ty, out: list[str], indent: str) -> None:
        if e.kind == "block":
            self._emit_block(e.data["block"], out, indent, False, target_var=dst, target_ty=dst_ty)
            return
        if e.kind == "if":
            d = e.data
            pre: list[str] = []
            cond = self._emit_expr(d["cond"], TY_BOOL, pre)
            for ps in pre:
                out.append(f"{indent}{ps}")
            out.append(f"{indent}if ({cond}) {{")
            self._emit_block(d["then"], out, indent + "    ", False, target_var=dst, target_ty=dst_ty)
            if d["else"] is not None:
                out.append(f"{indent}}} else {{")
                el = d["else"]
                if el.kind == "block":
                    self._emit_block(el.data["block"], out, indent + "    ", False, target_var=dst, target_ty=dst_ty)
                else:
                    self._emit_ctrl_val(el, dst, dst_ty, out, indent + "    ")
            out.append(f"{indent}}}")
            return
        if e.kind == "match":
            d = e.data
            sty = self._infer(d["scrut"])
            pre = []
            sv = self._emit_expr(d["scrut"], None, pre)
            for ps in pre:
                out.append(f"{indent}{ps}")
            tmp = self._fresh_tmp("_m")
            matched_var = self._fresh_tmp("_matched")
            out.append(f"{indent}{{ {self._c_ty(sty)} {tmp} = {sv}; bool {matched_var} = false;")
            for arm in d["arms"]:
                cond, binds = self._emit_pat(arm.pattern, tmp, sty)
                out.append(f"{indent}if (!{matched_var} && ({cond})) {{")
                self._push_scope()
                for bn, be, bty in binds:
                    cn = self._bind(bn, bty)
                    out.append(f"{indent}    {self._c_ty(bty)} {cn} = {be};")
                g_indent = indent + "    "
                if arm.guard is not None:
                    gp: list[str] = []
                    g_expr = self._emit_expr(arm.guard, TY_BOOL, gp)
                    for ps in gp:
                        out.append(f"{g_indent}{ps}")
                    out.append(f"{g_indent}if ({g_expr}) {{")
                    g_indent += "    "
                out.append(f"{g_indent}{matched_var} = true;")
                if arm.body.kind == "block":
                    self._emit_block(arm.body.data["block"], out, g_indent, False, target_var=dst, target_ty=dst_ty)
                else:
                    pre2: list[str] = []
                    ex = self._emit_expr(arm.body, dst_ty, pre2)
                    for ps in pre2:
                        out.append(f"{g_indent}{ps}")
                    out.append(f"{g_indent}{dst} = {ex};")
                if arm.guard is not None:
                    out.append(f"{indent}    }}")
                self._pop_scope()
                out.append(f"{indent}}}")
            out.append(f"{indent}}}")
            return
        pre = []
        ex = self._emit_expr(e, dst_ty, pre)
        for ps in pre:
            out.append(f"{indent}{ps}")
        out.append(f"{indent}{dst} = {ex};")

    def _emit_ctrl(self, e: Expr, out: list[str], indent: str) -> None:
        k, d = e.kind, e.data
        if k == "if":
            pre: list[str] = []
            cond = self._emit_expr(d["cond"], TY_BOOL, pre)
            for ps in pre:
                out.append(f"{indent}{ps}")
            out.append(f"{indent}if ({cond}) {{")
            self._emit_block(d["then"], out, indent + "    ", False)
            if d["else"] is not None:
                out.append(f"{indent}}} else {{")
                el = d["else"]
                if el.kind == "block":
                    self._emit_block(el.data["block"], out, indent + "    ", False)
                else:
                    self._emit_ctrl(el, out, indent + "    ")
            out.append(f"{indent}}}")
            return
        if k == "if_let":
            sty = self._infer(d["scrut"])
            pre = []
            sv = self._emit_expr(d["scrut"], None, pre)
            for ps in pre:
                out.append(f"{indent}{ps}")
            tmp = self._fresh_tmp("_ifl")
            cond, binds = self._emit_pat(d["pattern"], tmp, sty)
            out.append(f"{indent}{{ {self._c_ty(sty)} {tmp} = {sv};")
            out.append(f"{indent}if ({cond}) {{")
            self._push_scope()
            for bn, be, bty in binds:
                cn = self._bind(bn, bty)
                out.append(f"{indent}    {self._c_ty(bty)} {cn} = {be};")
            self._emit_block(d["then"], out, indent + "    ", False)
            self._pop_scope()
            if d["else"] is not None:
                out.append(f"{indent}}} else {{")
                el = d["else"]
                if el.kind == "block":
                    self._emit_block(el.data["block"], out, indent + "    ", False)
                else:
                    self._emit_ctrl(el, out, indent + "    ")
            out.append(f"{indent}}} }}")
            return
        if k == "while":
            pre = []
            cond = self._emit_expr(d["cond"], TY_BOOL, pre)
            for ps in pre:
                out.append(f"{indent}{ps}")
            out.append(f"{indent}while ({cond}) {{")
            self._emit_block(d["body"], out, indent + "    ", False)
            out.append(f"{indent}}}")
            return
        if k == "while_let":
            sty = self._infer(d["scrut"])
            tmp = self._fresh_tmp("_wl")
            out.append(f"{indent}while (true) {{")
            pre = []
            sv = self._emit_expr(d["scrut"], None, pre)
            for ps in pre:
                out.append(f"{indent}    {ps}")
            out.append(f"{indent}    {self._c_ty(sty)} {tmp} = {sv};")
            cond, binds = self._emit_pat(d["pattern"], tmp, sty)
            out.append(f"{indent}    if (!({cond})) break;")
            self._push_scope()
            for bn, be, bty in binds:
                cn = self._bind(bn, bty)
                out.append(f"{indent}    {self._c_ty(bty)} {cn} = {be};")
            self._emit_block(d["body"], out, indent + "    ", False)
            self._pop_scope()
            out.append(f"{indent}}}")
            return
        if k == "loop":
            out.append(f"{indent}while (true) {{")
            self._emit_block(d["body"], out, indent + "    ", False)
            out.append(f"{indent}}}")
            return
        if k == "for":
            it: Expr = d["iter"]
            pat: Pattern = d["pattern"]
            self._push_scope()
            if it.kind == "range":
                pre = []
                lo = self._emit_expr(it.data["start"], TY_I64, pre) if it.data["start"] else "0"
                hi = self._emit_expr(it.data["end"], TY_I64, pre) if it.data["end"] else "0"
                for ps in pre:
                    out.append(f"{indent}{ps}")
                op = "<=" if it.data["inclusive"] else "<"
                vn = self._bind(pat.name, TY_I64) if pat.kind == "ident" else self._fresh_tmp("_i")
                end_t = self._fresh_tmp("_end")
                out.append(f"{indent}{{ int64_t {end_t} = {hi};")
                out.append(f"{indent}for (int64_t {vn} = {lo}; {vn} {op} {end_t}; ++{vn}) {{")
                self._emit_block(d["body"], out, indent + "    ", False)
                out.append(f"{indent}}} }}")
            else:
                it_ty = self._infer(it)
                et = it_ty.args[0] if it_ty.args else TY_I64
                pre = []
                iv = self._emit_expr(it, None, pre)
                for ps in pre:
                    out.append(f"{indent}{ps}")
                tmp = self._fresh_tmp("_vec")
                idx_t = self._fresh_tmp("_idx")
                vn = self._bind(pat.name, et) if pat.kind == "ident" else self._fresh_tmp("_el")
                out.append(f"{indent}{{ {self._c_ty(it_ty)} {tmp} = {iv};")
                out.append(f"{indent}for (size_t {idx_t} = 0; {idx_t} < {tmp}.len; ++{idx_t}) {{")
                out.append(f"{indent}    {self._c_ty(et)} {vn} = {tmp}.data[{idx_t}];")
                self._emit_block(d["body"], out, indent + "    ", False)
                out.append(f"{indent}}} }}")
            self._pop_scope()
            return
        if k == "match":
            sty = self._infer(d["scrut"])
            pre = []
            sv = self._emit_expr(d["scrut"], None, pre)
            for ps in pre:
                out.append(f"{indent}{ps}")
            tmp = self._fresh_tmp("_m")
            matched_var = self._fresh_tmp("_matched")
            out.append(f"{indent}{{ {self._c_ty(sty)} {tmp} = {sv}; bool {matched_var} = false;")
            for arm in d["arms"]:
                cond, binds = self._emit_pat(arm.pattern, tmp, sty)
                out.append(f"{indent}if (!{matched_var} && ({cond})) {{")
                self._push_scope()
                for bn, be, bty in binds:
                    cn = self._bind(bn, bty)
                    out.append(f"{indent}    {self._c_ty(bty)} {cn} = {be};")
                g_indent = indent + "    "
                if arm.guard is not None:
                    gp: list[str] = []
                    g_expr = self._emit_expr(arm.guard, TY_BOOL, gp)
                    for ps in gp:
                        out.append(f"{g_indent}{ps}")
                    out.append(f"{g_indent}if ({g_expr}) {{")
                    g_indent += "    "
                out.append(f"{g_indent}{matched_var} = true;")
                if arm.body.kind == "block":
                    self._emit_block(arm.body.data["block"], out, g_indent, False)
                elif arm.body.kind in ("if", "if_let", "while", "while_let", "loop", "for", "match"):
                    self._emit_ctrl(arm.body, out, g_indent)
                else:
                    pre2: list[str] = []
                    ex = self._emit_expr(arm.body, None, pre2)
                    for ps in pre2:
                        out.append(f"{g_indent}{ps}")
                    if ex:
                        out.append(f"{g_indent}{ex};")
                if arm.guard is not None:
                    out.append(f"{indent}    }}")
                self._pop_scope()
                out.append(f"{indent}}}")
            out.append(f"{indent}}}")

    def _emit_pat(self, pat: Pattern, scrut: str, sty: Ty) -> tuple[str, list[tuple[str, str, Ty]]]:
        binds: list[tuple[str, str, Ty]] = []
        if pat.kind == "wild":
            return "true", binds
        if pat.kind == "ref":
            return self._emit_pat(pat.sub[0], scrut, sty)
        if pat.kind == "ident":
            if sty.kind == "enum" and sty.name in self.prog.enums:
                edef = self.prog.enums[sty.name]
                for v in edef.variants:
                    if v.name == pat.name and v.kind == "unit":
                        if _is_c_enum(edef):
                            return f"({scrut} == {_safe_ident(sty.name)}__{_safe_ident(v.name)})", binds
                        return f"({scrut}.tag == {_safe_ident(sty.name)}Tag__{_safe_ident(v.name)})", binds
            binds.append((pat.name, scrut, sty))
            return "true", binds
        if pat.kind == "lit":
            v = pat.value
            if isinstance(v, bool):
                return f"({scrut} == {'true' if v else 'false'})", binds
            if isinstance(v, str):
                return f"umig_str_eq({scrut}, umig_str_new({_escape_c_str(v)}))", binds
            return f"({scrut} == {v})", binds
        if pat.kind == "range":
            op = "<=" if pat.inclusive else "<"
            lo = f"'{pat.value}'" if isinstance(pat.value, str) else repr(pat.value)
            hi = f"'{pat.end}'" if isinstance(pat.end, str) else repr(pat.end)
            return f"(({scrut}) >= {lo} && ({scrut}) {op} {hi})", binds
        if pat.kind == "or":
            parts = []
            for s in pat.sub:
                sc, sb = self._emit_pat(s, scrut, sty)
                parts.append(f"({sc})")
                if not binds:
                    binds.extend(sb)
            return f"({' || '.join(parts)})", binds
        if pat.kind == "tuple_struct":
            short = pat.name.split("::")[-1]
            if short == "Some":
                sub_ty = sty.args[0] if sty.args else TY_I64
                if pat.sub:
                    sc, sb = self._emit_pat(pat.sub[0], f"{scrut}.val", sub_ty)
                    binds.extend(sb)
                    return f"({scrut}.is_some && ({sc}))", binds
                return f"({scrut}.is_some)", binds
            if short == "None":
                return f"(!{scrut}.is_some)", binds
            if short == "Ok":
                sub_ty = sty.args[0] if sty.args else TY_I64
                if pat.sub:
                    sc, sb = self._emit_pat(pat.sub[0], f"{scrut}.ok", sub_ty)
                    binds.extend(sb)
                    return f"({scrut}.is_ok && ({sc}))", binds
                return f"({scrut}.is_ok)", binds
            if short == "Err":
                sub_ty = sty.args[1] if len(sty.args) > 1 else TY_STRING
                if pat.sub:
                    sc, sb = self._emit_pat(pat.sub[0], f"{scrut}.err", sub_ty)
                    binds.extend(sb)
                    return f"(!{scrut}.is_ok && ({sc}))", binds
                return f"(!{scrut}.is_ok)", binds
            en = pat.name.split("::")[0] if "::" in pat.name else sty.name
            if en in self.prog.enums:
                edef = self.prog.enums[en]
                if _is_c_enum(edef):
                    return f"({scrut} == {_safe_ident(en)}__{_safe_ident(short)})", binds
                vdef = next((v for v in edef.variants if v.name == short), None)
                conds = [f"({scrut}.tag == {_safe_ident(en)}Tag__{_safe_ident(short)})"]
                if vdef and vdef.kind == "tuple":
                    for i, sub in enumerate(pat.sub):
                        ft = self.prog.resolve_ty(vdef.tuple_types[i]) if i < len(vdef.tuple_types) else TY_I64
                        sc, sb = self._emit_pat(sub, f"{scrut}.{_safe_ident(short)}_{i}", ft)
                        conds.append(sc)
                        binds.extend(sb)
                return f"({' && '.join(conds)})", binds
        if pat.kind == "struct":
            short = pat.name.split("::")[-1]
            if "::" in pat.name and pat.name.split("::")[0] in self.prog.enums:
                en = pat.name.split("::")[0]
                vdef = next((v for v in self.prog.enums[en].variants if v.name == short), None)
                conds = [f"({scrut}.tag == {_safe_ident(en)}Tag__{_safe_ident(short)})"]
                for fn, fp in pat.fields:
                    ft = TY_I64
                    if vdef:
                        for sf in vdef.struct_fields:
                            if sf.name == fn:
                                ft = self.prog.resolve_ty(sf.ty)
                    sc, sb = self._emit_pat(fp, f"{scrut}.{_safe_ident(short)}_{_safe_ident(fn)}", ft)
                    conds.append(sc)
                    binds.extend(sb)
                return f"({' && '.join(conds)})", binds
            conds = []
            for fn, fp in pat.fields:
                ft = TY_I64
                if short in self.prog.structs:
                    for sf in self.prog.structs[short].fields:
                        if sf.name == fn:
                            ft = self.prog.resolve_ty(sf.ty)
                sc, sb = self._emit_pat(fp, f"{scrut}.{_safe_ident(fn)}", ft)
                conds.append(sc)
                binds.extend(sb)
            return f"({' && '.join(conds) or 'true'})", binds
        return "true", binds

    # ---- Expressions ----
    def _emit_expr(self, e: Expr, expected: Ty | None, pre: list[str]) -> str:
        k, d = e.kind, e.data
        if k == "int":
            ty = expected if (expected and expected.is_int()) else self._infer(e)
            suf = d.get("suffix") or ""
            if suf in INT_TYPES:
                ty = Ty(suf)
            return _fmt_c_int(int(d["value"]), ty)
        if k == "float":
            v = float(d["value"])
            if (expected and expected.kind == "f32") or d.get("suffix") == "f32":
                return f"((float){v!r})"
            return repr(v)
        if k == "bool":
            return "true" if d["value"] else "false"
        if k == "char":
            cv = d["value"]
            code = cv if isinstance(cv, int) else ord(cv)
            return f"((uint32_t){code}u)"
        if k == "str":
            return f"umig_str_new({_escape_c_str(d['value'])})"
        if k == "bytes":
            tmp = self._fresh_tmp("_bytes")
            pre.append(f"UmigVecU8 {tmp} = UmigVecU8_new();")
            for b in d["value"].encode("latin-1", errors="replace"):
                pre.append(f"UmigVecU8_push(&{tmp}, (uint8_t){b}u);")
            return tmp
        if k == "unit":
            return ""
        if k == "path":
            nm = d["name"]
            if nm == "None":
                ot = self._c_ty(expected) if (expected and expected.kind == "option") else "UmigOptI64"
                return f"{ot}_none()"
            found = self._lookup(nm)
            if found:
                return found[0]
            if "::" in nm:
                en, vn = nm.split("::")[-2], nm.split("::")[-1]
                if en in self.prog.enums:
                    edef = self.prog.enums[en]
                    if _is_c_enum(edef):
                        return f"{_safe_ident(en)}__{_safe_ident(vn)}"
                    return f"{_safe_ident(en)}__make_{_safe_ident(vn)}()"
                if nm.endswith("i8::MAX"):
                    return "INT8_MAX"
                if nm.endswith("i8::MIN"):
                    return "INT8_MIN"
                if nm.endswith("i16::MAX"):
                    return "INT16_MAX"
                if nm.endswith("i16::MIN"):
                    return "INT16_MIN"
                if nm.endswith("i32::MAX"):
                    return "INT32_MAX"
                if nm.endswith("i32::MIN"):
                    return "INT32_MIN"
                if nm.endswith("i64::MAX"):
                    return "INT64_MAX"
                if nm.endswith("i64::MIN"):
                    return "INT64_MIN"
                if nm.endswith("isize::MAX"):
                    return "PTRDIFF_MAX"
                if nm.endswith("isize::MIN"):
                    return "PTRDIFF_MIN"
                if nm.endswith("u8::MAX"):
                    return "UINT8_MAX"
                if nm.endswith("u16::MAX"):
                    return "UINT16_MAX"
                if nm.endswith("u32::MAX"):
                    return "UINT32_MAX"
                if nm.endswith("u64::MAX"):
                    return "UINT64_MAX"
                if nm.endswith("usize::MAX"):
                    return "SIZE_MAX"
                if nm in ("std::f64::consts::PI", "f64::consts::PI", "std::f32::consts::PI", "f32::consts::PI"):
                    return "3.14159265358979323846"
                if nm in ("std::f64::consts::E", "f64::consts::E", "std::f32::consts::E", "f32::consts::E"):
                    return "2.7182818284590452354"
                if nm in ("std::f64::INFINITY", "f64::INFINITY", "std::f32::INFINITY", "f32::INFINITY"):
                    return "INFINITY"
                if nm in ("std::f64::NEG_INFINITY", "f64::NEG_INFINITY", "std::f32::NEG_INFINITY", "f32::NEG_INFINITY"):
                    return "(-INFINITY)"
                if nm in ("std::f64::NAN", "f64::NAN", "std::f32::NAN", "f32::NAN"):
                    return "NAN"
            return _safe_ident(nm.split("::")[-1])
        if k in ("ref", "deref"):
            return self._emit_expr(d["expr"], expected, pre)
        if k == "cast":
            dst = self.prog.resolve_ty(d["ty"])
            src = self._infer(d["expr"])
            inner = self._emit_expr(d["expr"], dst if d["expr"].kind == "int" else None, pre)
            if src.is_float() and dst.is_int():
                return f"umig_f64_to_{dst.kind}((double)({inner}))"
            return f"(({self._c_ty(dst)})({inner}))"
        if k == "unop":
            op = d["op"]
            t = self._infer(d["expr"])
            eff = expected if (op == "-" and expected and expected.is_int()) else t
            inner = self._emit_expr(d["expr"], eff if op == "-" else expected, pre)
            if op == "-" and eff.is_int():
                return f"umig_neg_{eff.c_int_suffix()}({inner})"
            if op == "!":
                return f"(!({inner}))" if t.kind == "bool" else f"(({self._c_ty(t)})(~({inner})))"
            return f"({op}({inner}))"
        if k == "binop":
            op = d["op"]
            lt, rt = self._infer(d["lhs"]), self._infer(d["rhs"])
            if lt.is_int() and d["rhs"].kind == "int" and not d["rhs"].data.get("suffix"):
                eff = lt
            elif rt.is_int() and d["lhs"].kind == "int" and not d["lhs"].data.get("suffix"):
                eff = rt
            elif expected and expected.is_int():
                eff = expected
            else:
                eff = lt if lt.kind != "unknown" else rt
            if op in ("+", "-", "*", "/", "%") and eff.is_int():
                ls = self._emit_expr(d["lhs"], eff, pre)
                rs = self._emit_expr(d["rhs"], eff, pre)
                fn = {"+": "add", "-": "sub", "*": "mul", "/": "div", "%": "rem"}[op]
                return f"umig_{fn}_{eff.c_int_suffix()}({ls}, {rs})"
            if op in ("<<", ">>"):
                ls = self._emit_expr(d["lhs"], eff if eff.is_int() else None, pre)
                rs = self._emit_expr(d["rhs"], None, pre)
                fn = "shl" if op == "<<" else "shr"
                return f"umig_{fn}_{eff.c_int_suffix()}({ls}, (uint32_t)({rs}))"
            ls = self._emit_expr(d["lhs"], eff if (eff.is_int() and op in ("==", "!=", "<", "<=", ">", ">=", "&", "|", "^")) else None, pre)
            rs = self._emit_expr(d["rhs"], eff if (eff.is_int() and op in ("==", "!=", "<", "<=", ">", ">=", "&", "|", "^")) else None, pre)
            if op == "==" and (lt.is_str_like() or rt.is_str_like()):
                return f"umig_str_eq({ls}, {rs})"
            if op == "!=" and (lt.is_str_like() or rt.is_str_like()):
                return f"(!umig_str_eq({ls}, {rs}))"
            if op == "+" and (lt.is_str_like() or rt.is_str_like()):
                return f"umig_str_concat({ls}, {rs})"
            return f"(({ls}) {op} ({rs}))"
        if k == "assign":
            op = d["op"]
            lt = self._infer(d["lhs"])
            ls = self._emit_expr(d["lhs"], None, pre)
            if op == "=":
                rs = self._emit_expr(d["rhs"], lt if lt.kind != "unknown" else None, pre)
                return f"({ls} = {rs})"
            base_op = op[:-1]
            rs = self._emit_expr(d["rhs"], lt if lt.is_int() else None, pre)
            if base_op in ("+", "-", "*", "/", "%") and lt.is_int():
                fn = {"+": "add", "-": "sub", "*": "mul", "/": "div", "%": "rem"}[base_op]
                return f"({ls} = umig_{fn}_{lt.c_int_suffix()}({ls}, {rs}))"
            if base_op in ("<<", ">>"):
                fn = "shl" if base_op == "<<" else "shr"
                return f"({ls} = umig_{fn}_{lt.c_int_suffix()}({ls}, (uint32_t)({rs})))"
            return f"({ls} {op} {rs})"
        if k == "field":
            obj_e = d["obj"]
            if obj_e.kind == "path" and obj_e.data["name"] == "self" and self._cur_self_is_ptr:
                return f"{self._emit_expr(obj_e, None, pre)}->{_safe_ident(d['name'])}"
            return f"{self._emit_expr(obj_e, None, pre)}.{_safe_ident(d['name'])}"
        if k == "tuple_field":
            return f"{self._emit_expr(d['obj'], None, pre)}._{d['index']}"
        if k == "index":
            ot = self._infer(d["obj"])
            os_s = self._emit_expr(d["obj"], None, pre)
            idx_s = self._emit_expr(d["index"], None, pre)
            if ot.kind == "map":
                return f"{self._c_ty(ot)}_get_or({os_s}, {idx_s}, 0)"
            return f"{self._c_ty(ot)}_get({os_s}, (size_t)({idx_s}))"
        if k == "struct_lit":
            return self._emit_struct_lit(d, pre)
        if k == "macro":
            return self._emit_macro(d, pre)
        if k == "call":
            return self._emit_call(d, expected, pre)
        if k == "method":
            return self._emit_method(d, expected, pre)
        if k == "array":
            et = expected.args[0] if (expected and expected.args) else (self._infer(d["elems"][0]) if d["elems"] else TY_I64)
            vty = _C_VEC_MAP.get(et.kind, "UmigVecI64")
            tmp = self._fresh_tmp("_vec")
            pre.append(f"{vty} {tmp} = {vty}_new();")
            for x in d["elems"]:
                pre.append(f"{vty}_push(&{tmp}, {self._emit_expr(x, et, pre)});")
            return tmp
        if k == "array_repeat":
            et = expected.args[0] if (expected and expected.args) else self._infer(d["value"])
            vty = _C_VEC_MAP.get(et.kind, "UmigVecI64")
            tmp = self._fresh_tmp("_vec")
            val_s = self._emit_expr(d["value"], et, pre)
            cnt_s = self._emit_expr(d["count"], TY_USIZE, pre)
            ri = self._fresh_tmp("_ri")
            rn = self._fresh_tmp("_rn")
            pre.append(f"{vty} {tmp} = {vty}_new();")
            pre.append(f"for (size_t {ri} = 0, {rn} = (size_t)({cnt_s}); {ri} < {rn}; ++{ri}) {vty}_push(&{tmp}, {val_s});")
            return tmp
        if k == "try":
            it = self._infer(d["expr"])
            val = self._emit_expr(d["expr"], None, pre)
            tmp = self._fresh_tmp("_try")
            pre.append(f"{self._c_ty(it)} {tmp} = {val};")
            if self._cur_fn_ret.kind == "result":
                pre.append(f"if (!{tmp}.is_ok) return {self._c_ty(self._cur_fn_ret)}_err({tmp}.err);")
            elif self._cur_fn_ret.kind == "option":
                pre.append(f"if (!{tmp}.is_some) return {self._c_ty(self._cur_fn_ret)}_none();")
                return f"{tmp}.val"
            else:
                pre.append(f'if (!{tmp}.is_ok) umig_panic({tmp}.err.data);')
            return f"{tmp}.ok"
        if k in ("if", "match", "block"):
            rt = expected if (expected and expected.kind not in ("unknown", "unit")) else self._infer(e)
            tmp = self._fresh_tmp("_v")
            pre.append(f"{self._c_ty(rt)} {tmp}; memset(&{tmp}, 0, sizeof({tmp}));")
            self._emit_ctrl_val(e, tmp, rt, pre, "")
            return tmp
        return "0"

    def _emit_struct_lit(self, d: dict, pre: list[str]) -> str:
        nm = d["name"]
        short = nm.split("::")[-1]
        if "::" in nm and nm.split("::")[0] in self.prog.enums:
            en = nm.split("::")[0]
            vdef = next((v for v in self.prog.enums[en].variants if v.name == short), None)
            if vdef:
                fmap = dict(d["fields"])
                args = [self._emit_expr(fmap[sf.name], self.prog.resolve_ty(sf.ty), pre) for sf in vdef.struct_fields]
                return f"{_safe_ident(en)}__make_{_safe_ident(short)}({', '.join(args)})"
        sdef = self.prog.structs.get(short)
        tmp = self._fresh_tmp("_st")
        if d["base"]:
            pre.append(f"{_safe_ident(short)} {tmp} = {self._emit_expr(d['base'], None, pre)};")
        else:
            pre.append(f"{_safe_ident(short)} {tmp}; memset(&{tmp}, 0, sizeof({tmp}));")
        for fn, fv in d["fields"]:
            fty = next((self.prog.resolve_ty(sf.ty) for sf in sdef.fields if sf.name == fn), None) if sdef else None
            pre.append(f"{tmp}.{_safe_ident(fn)} = {self._emit_expr(fv, fty, pre)};")
        return tmp

    def _emit_call(self, d: dict, expected: Ty | None, pre: list[str]) -> str:
        c: Expr = d["callee"]
        args: list[Expr] = d["args"]
        if c.kind == "path":
            nm = c.data["name"]
            if any(nm.startswith(p) for p in _KNOWN_UNMAPPED_STD):
                self.prog.traps[nm] = f"unmapped stdlib call {nm}"
                pre.append(f"umig_trap({_escape_c_str(nm)});")
                return "0"
            if nm == "Some":
                et = expected.args[0] if (expected and expected.kind == "option" and expected.args) else (self._infer(args[0]) if args else TY_I64)
                oty = _C_OPT_MAP.get(et.kind, "UmigOptI64")
                return f"{oty}_some({self._emit_expr(args[0], et, pre)})"
            if nm == "Ok":
                ot = expected.args[0] if (expected and expected.kind == "result" and expected.args) else (self._infer(args[0]) if args else TY_I64)
                rty = _C_RES_MAP.get(ot.kind, "UmigResI64")
                return f"{rty}_ok({self._emit_expr(args[0], ot, pre)})"
            if nm == "Err":
                ot = expected.args[0] if (expected and expected.kind == "result" and expected.args) else TY_I64
                rty = _C_RES_MAP.get(ot.kind, "UmigResI64")
                return f"{rty}_err({self._emit_expr(args[0], TY_STRING, pre)})"
            if nm == "String::from":
                return f"umig_str_clone({self._emit_expr(args[0], None, pre)})" if args else "umig_str_empty()"
            if nm == "String::new":
                return "umig_str_empty()"
            if nm == "Vec::new":
                et = expected.args[0] if (expected and expected.kind == "vec" and expected.args) else TY_I64
                return f"{_C_VEC_MAP.get(et.kind, 'UmigVecI64')}_new()"
            if nm in ("HashMap::new", "BTreeMap::new", "std::collections::HashMap::new", "std::collections::BTreeMap::new"):
                mty = self._c_ty(expected) if (expected and expected.kind == "map") else "UmigMapStrI64"
                return f"{mty}_new()"
            if "::" in nm:
                head, tail = nm.split("::")[-2], nm.split("::")[-1]
                if head == "Self" and self._cur_self_ty:
                    head = self._cur_self_ty
                if tail in ("from_le_bytes", "from_be_bytes") and head in INT_TYPES:
                    return f"umig_{tail}_{head}({self._emit_expr(args[0], Ty('vec', args=(Ty('u8'),)), pre)})"
                if tail == "from_bits" and head in ("f32", "f64"):
                    bt = TY_U32 if head == "f32" else Ty("u64")
                    return f"umig_{head}_from_bits({self._emit_expr(args[0], bt, pre)})"
                if head in self.prog.enums:
                    vdef = next((v for v in self.prog.enums[head].variants if v.name == tail), None)
                    cargs = [self._emit_expr(a, self.prog.resolve_ty(vdef.tuple_types[i]) if (vdef and i < len(vdef.tuple_types)) else None, pre) for i, a in enumerate(args)]
                    return f"{_safe_ident(head)}__make_{_safe_ident(tail)}({', '.join(cargs)})"
                if (head, tail) in self.prog.methods:
                    sig = self._fn_sigs.get(f"{head}::{tail}", ([], TY_UNIT))[0]
                    cargs = [self._emit_expr(a, sig[i] if i < len(sig) else None, pre) for i, a in enumerate(args)]
                    return f"{_safe_ident(head)}__M__{_safe_ident(tail)}({', '.join(cargs)})"
            short = nm.split("::")[-1]
            sig = self._fn_sigs.get(nm, self._fn_sigs.get(short, ([], TY_UNIT)))[0]
            cargs = [self._emit_expr(a, sig[i] if i < len(sig) else None, pre) for i, a in enumerate(args)]
            return f"{_safe_ident(short)}({', '.join(cargs)})"
        return "0"

    def _emit_method(self, d: dict, expected: Ty | None, pre: list[str]) -> str:
        obj_e: Expr = d["obj"]
        mn: str = d["name"]
        args: list[Expr] = d["args"]
        ot = self._infer(obj_e)
        os_s = self._emit_expr(obj_e, None, pre)
        suf = ot.c_int_suffix()
        if mn in _BIT_METHODS:
            if mn in ("rotate_left", "rotate_right"):
                return f"umig_{mn}_{suf}({os_s}, (uint32_t)({self._emit_expr(args[0], None, pre)}))"
            return f"umig_{mn}_{suf}({os_s})"
        if mn in _WRAPPING_METHODS:
            if mn in ("wrapping_neg", "wrapping_abs"):
                return f"umig_{mn}_{suf}({os_s})"
            if mn in ("wrapping_shl", "wrapping_shr", "wrapping_pow"):
                return f"umig_{mn}_{suf}({os_s}, (uint32_t)({self._emit_expr(args[0], None, pre)}))"
            return f"umig_{mn}_{suf}({os_s}, {self._emit_expr(args[0], ot, pre)})"
        if mn in _SATURATING_METHODS:
            if mn == "saturating_neg":
                return f"umig_saturating_neg_{suf}({os_s})"
            if mn == "saturating_pow":
                return f"umig_saturating_pow_{suf}({os_s}, (uint32_t)({self._emit_expr(args[0], None, pre)}))"
            return f"umig_{mn}_{suf}({os_s}, {self._emit_expr(args[0], ot, pre)})"
        if mn in _CHECKED_METHODS:
            return f"umig_{mn}_{suf}({os_s}, {self._emit_expr(args[0], ot, pre)})"
        if mn in ("div_euclid", "rem_euclid", "abs_diff"):
            return f"umig_{mn}_{suf}({os_s}, {self._emit_expr(args[0], ot, pre)})"
        if mn in ("signum", "ilog2", "is_power_of_two", "next_power_of_two"):
            return f"umig_{mn}_{suf}({os_s})"
        if mn in ("to_le_bytes", "to_be_bytes"):
            ut = {"i16": "u16", "u16": "u16", "i32": "u32", "u32": "u32", "i64": "u64", "u64": "u64"}.get(suf, "u32")
            return f"umig_{mn}_{ut}(({self._c_ty(Ty(ut))})({os_s}))"
        if mn in ("to_le", "from_le"):
            return f"(umig_host_is_le() ? ({os_s}) : umig_swap_bytes_{suf}({os_s}))"
        if mn in ("to_be", "from_be"):
            return f"(umig_host_is_le() ? umig_swap_bytes_{suf}({os_s}) : ({os_s}))"
        if mn == "to_bits" and ot.is_float():
            return f"umig_{ot.kind}_to_bits({os_s})"
        if mn == "abs":
            return f"fabs({os_s})" if ot.is_float() else f"umig_abs_{suf}({os_s})"
        if mn == "pow" and ot.is_int():
            return f"umig_pow_{suf}({os_s}, (uint32_t)({self._emit_expr(args[0], None, pre)}))"
        if mn in ("floor", "ceil", "round", "sqrt", "trunc", "sin", "cos", "tan", "exp", "log2", "log10") and ot.is_float():
            return f"{mn}({os_s})"
        if mn == "ln" and ot.is_float():
            return f"log({os_s})"
        if mn == "fract" and ot.is_float():
            return f"(({os_s}) - trunc({os_s}))"
        if mn == "recip" and ot.is_float():
            return f"(1.0 / ({os_s}))"
        if mn in ("hypot", "atan2") and ot.is_float():
            return f"{mn}({os_s}, {self._emit_expr(args[0], ot, pre)})"
        if mn == "powf" and ot.is_float():
            return f"pow({os_s}, {self._emit_expr(args[0], ot, pre)})"
        if mn == "powi" and ot.is_float():
            return f"pow({os_s}, (double)({self._emit_expr(args[0], None, pre)}))"
        if mn == "to_radians" and ot.is_float():
            return f"(({os_s}) * 0.017453292519943295769)"
        if mn == "to_degrees" and ot.is_float():
            return f"(({os_s}) * 57.295779513082320877)"
        if mn == "is_nan" and ot.is_float():
            return f"isnan({os_s})"
        if mn == "is_infinite" and ot.is_float():
            return f"isinf({os_s})"
        if mn == "is_finite" and ot.is_float():
            return f"isfinite({os_s})"
        if mn == "is_sign_negative" and ot.is_float():
            return f"((bool)signbit({os_s}))"
        if mn == "is_sign_positive" and ot.is_float():
            return f"(!signbit({os_s}))"
        if mn == "min":
            return f"fmin({os_s}, {self._emit_expr(args[0], ot, pre)})" if ot.is_float() else f"umig_min_{suf}({os_s}, {self._emit_expr(args[0], ot, pre)})"
        if mn == "max":
            return f"fmax({os_s}, {self._emit_expr(args[0], ot, pre)})" if ot.is_float() else f"umig_max_{suf}({os_s}, {self._emit_expr(args[0], ot, pre)})"
        if mn == "clamp" and ot.is_int():
            return f"umig_clamp_{suf}({os_s}, {self._emit_expr(args[0], ot, pre)}, {self._emit_expr(args[1], ot, pre)})"
        # Strings
        if mn in ("to_string", "to_owned"):
            return self._fmt_single(obj_e, "", pre)
        if mn in ("as_str", "clone", "copied", "cloned"):
            return os_s
        if mn == "trim":
            return f"umig_str_trim({os_s})"
        if mn == "trim_start":
            return f"umig_str_trim_start({os_s})"
        if mn == "trim_end":
            return f"umig_str_trim_end({os_s})"
        if mn == "strip_prefix":
            return f"umig_str_strip_prefix({os_s}, {self._emit_expr(args[0], None, pre)})"
        if mn == "strip_suffix":
            return f"umig_str_strip_suffix({os_s}, {self._emit_expr(args[0], None, pre)})"
        if mn == "find":
            return f"umig_str_find_opt({os_s}, {self._emit_expr(args[0], None, pre)})"
        if mn == "split":
            return f"umig_str_split({os_s}, {self._emit_expr(args[0], None, pre)})"
        if mn == "join":
            return f"umig_vec_str_join({os_s}, {self._emit_expr(args[0], None, pre)})"
        if mn == "collect":
            return os_s
        if mn == "to_uppercase":
            return f"umig_str_to_uppercase({os_s})"
        if mn == "to_lowercase":
            return f"umig_str_to_lowercase({os_s})"
        if mn == "starts_with":
            return f"umig_str_starts_with({os_s}, {self._emit_expr(args[0], None, pre)})"
        if mn == "ends_with":
            return f"umig_str_ends_with({os_s}, {self._emit_expr(args[0], None, pre)})"
        if mn == "contains" and ot.is_str_like():
            return f"umig_str_contains({os_s}, {self._emit_expr(args[0], None, pre)})"
        if mn == "replace":
            return f"umig_str_replace({os_s}, {self._emit_expr(args[0], None, pre)}, {self._emit_expr(args[1], None, pre)})"
        if mn == "repeat":
            return f"umig_str_repeat({os_s}, (size_t)({self._emit_expr(args[0], None, pre)}))"
        if mn == "push_str":
            return f"umig_str_push_str(&{os_s}, {self._emit_expr(args[0], None, pre)})"
        if mn == "parse":
            targs = d.get("targs") or []
            dst = self.prog.resolve_ty(targs[0]) if targs else TY_I64
            if dst.is_float():
                return f"umig_str_parse_f64({os_s})"
            if dst.kind == "bool":
                return f"umig_str_parse_bool({os_s})"
            return f"umig_str_parse_i64({os_s})"
        # Option / Result
        if mn == "is_some":
            return f"({os_s}).is_some"
        if mn == "is_none":
            return f"(!({os_s}).is_some)"
        if mn == "is_ok":
            return f"({os_s}).is_ok"
        if mn == "is_err":
            return f"(!({os_s}).is_ok)"
        if mn == "unwrap":
            return f"{self._c_ty(ot)}_unwrap({os_s})"
        if mn == "unwrap_or":
            inner_et = ot.args[0] if ot.args else None
            return f"{self._c_ty(ot)}_unwrap_or({os_s}, {self._emit_expr(args[0], inner_et, pre)})"
        if mn == "expect":
            return f"{self._c_ty(ot)}_expect({os_s}, {self._emit_expr(args[0], None, pre)})"
        # Vec / Map
        if mn == "len":
            return f"({os_s}).len"
        if mn == "is_empty":
            return f"(({os_s}).len == 0)"
        if mn == "push":
            return f"{self._c_ty(ot)}_push(&{os_s}, {self._emit_expr(args[0], ot.args[0] if ot.args else None, pre)})"
        if mn == "insert" and ot.kind == "map":
            return f"{self._c_ty(ot)}_insert(&{os_s}, {self._emit_expr(args[0], ot.args[0] if ot.args else None, pre)}, {self._emit_expr(args[1], ot.args[1] if len(ot.args) > 1 else None, pre)})"
        if mn == "get" and ot.kind == "map":
            return f"{self._c_ty(ot)}_get({os_s}, {self._emit_expr(args[0], ot.args[0] if ot.args else None, pre)})"
        if mn == "contains_key" and ot.kind == "map":
            return f"{self._c_ty(ot)}_contains({os_s}, {self._emit_expr(args[0], ot.args[0] if ot.args else None, pre)})"
        if mn == "contains" and ot.kind == "vec":
            return f"{self._c_ty(ot)}_contains({os_s}, {self._emit_expr(args[0], ot.args[0] if ot.args else None, pre)})"
        if mn == "pop" and ot.kind == "vec":
            return f"{self._c_ty(ot)}_pop(&{os_s})"
        if mn == "remove" and ot.kind == "vec":
            return f"{self._c_ty(ot)}_remove(&{os_s}, (size_t)({self._emit_expr(args[0], None, pre)}))"
        if mn == "insert" and ot.kind == "vec":
            return f"{self._c_ty(ot)}_insert(&{os_s}, (size_t)({self._emit_expr(args[0], None, pre)}), {self._emit_expr(args[1], ot.args[0] if ot.args else None, pre)})"
        if mn == "swap" and ot.kind == "vec":
            return f"{self._c_ty(ot)}_swap(&{os_s}, (size_t)({self._emit_expr(args[0], None, pre)}), (size_t)({self._emit_expr(args[1], None, pre)}))"
        if mn == "resize" and ot.kind == "vec":
            return f"{self._c_ty(ot)}_resize(&{os_s}, (size_t)({self._emit_expr(args[0], None, pre)}), {self._emit_expr(args[1], ot.args[0] if ot.args else None, pre)})"
        if mn == "dedup" and ot.kind == "vec":
            return f"{self._c_ty(ot)}_dedup(&{os_s})"
        if mn == "extend" and ot.kind == "vec":
            return f"{self._c_ty(ot)}_extend(&{os_s}, {self._emit_expr(args[0], None, pre)})"
        if mn == "copy_from_slice" and ot.kind == "vec":
            return f"{self._c_ty(ot)}_copy_from_slice(&{os_s}, {self._emit_expr(args[0], None, pre)})"
        if mn == "sort":
            return f"{self._c_ty(ot)}_sort(&{os_s})"
        if mn == "reverse":
            return f"{self._c_ty(ot)}_reverse(&{os_s})"
        if mn == "clear":
            return f"{self._c_ty(ot)}_clear(&{os_s})"
        if ot.kind in ("struct", "enum") and (ot.name, mn) in self.prog.methods:
            mfn = self.prog.methods[(ot.name, mn)]
            is_mut_self = any(p.is_self and p.self_mut for p in mfn.params)
            recv = f"&{os_s}" if is_mut_self else os_s
            sig = [self.prog.resolve_ty(p.ty) for p in mfn.params if not p.is_self]
            cargs = [self._emit_expr(a, sig[i] if i < len(sig) else None, pre) for i, a in enumerate(args)]
            return f"{_safe_ident(ot.name)}__M__{_safe_ident(mn)}({', '.join([recv, *cargs])})"
        self.prog.traps[f"method:{mn}"] = f"unmapped method .{mn}()"
        pre.append(f"umig_trap({_escape_c_str(f'unmapped method .{mn}()')});")
        return "0"

    # ---- Format & Macros ----
    def _fmt_single(self, expr: Expr, spec: str, pre: list[str]) -> str:
        val = self._emit_expr(expr, None, pre)
        ty = self._infer(expr)
        if spec == "x":
            return f"umig_fmt_hex((uint64_t)({val}))"
        if spec == "X":
            return f"umig_fmt_HEX((uint64_t)({val}))"
        if spec == "o":
            return f"umig_fmt_oct((uint64_t)({val}))"
        if spec == "b":
            return f"umig_fmt_bin((uint64_t)({val}))"
        if spec.startswith(".") and spec.endswith("f") and spec[1:-1].isdigit():
            return f"umig_fmt_f64_prec((double)({val}), {int(spec[1:-1])})"
        if spec == "?" and ty.is_str_like():
            return f"umig_fmt_debug_str({val})"
        if ty.kind == "bool":
            return f"umig_fmt_bool({val})"
        if ty.kind == "char":
            return f"umig_fmt_char((uint32_t)({val}))"
        if ty.is_str_like():
            return f"umig_fmt_str({val})"
        if ty.is_float():
            return f"umig_fmt_f64((double)({val}))"
        if ty.is_unsigned():
            return f"umig_fmt_u64((uint64_t)({val}))"
        return f"umig_fmt_i64((int64_t)({val}))"

    def _emit_fmt(self, args: list[Expr], pre: list[str]) -> str:
        if not args:
            return "umig_str_empty()"
        fmt_e = args[0]
        if fmt_e.kind != "str":
            return self._fmt_single(fmt_e, "", pre)
        fmt_text: str = fmt_e.data["value"]
        rest = args[1:]
        pos = 0
        arg_idx = 0
        parts: list[str] = []
        for m in _FMT_RE.finditer(fmt_text):
            if m.start() > pos:
                parts.append(f"umig_str_new({_escape_c_str(fmt_text[pos:m.start()])})")
            tok = m.group(0)
            if tok == "{{":
                parts.append('umig_str_new("{")')
            elif tok == "}}":
                parts.append('umig_str_new("}")')
            else:
                name_part = (m.group(1) or "").strip()
                spec = (m.group(2) or "").strip()
                if not name_part:
                    expr = rest[arg_idx]
                    arg_idx += 1
                elif name_part.isdigit():
                    expr = rest[int(name_part)]
                else:
                    expr = Expr("path", fmt_e.line, {"name": name_part, "targs": []})
                parts.append(self._fmt_single(expr, spec, pre))
            pos = m.end()
        if pos < len(fmt_text):
            parts.append(f"umig_str_new({_escape_c_str(fmt_text[pos:])})")
        if not parts:
            return "umig_str_empty()"
        if len(parts) == 1:
            return parts[0]
        return f"umig_fmt_join({len(parts)}, {', '.join(parts)})"

    def _emit_macro(self, d: dict, pre: list[str]) -> str:
        mn = d["name"]
        args: list[Expr] = d.get("args") or []
        if mn == "println":
            return f"umig_println_str({self._emit_fmt(args, pre)})"
        if mn == "print":
            return f"umig_print_str({self._emit_fmt(args, pre)})"
        if mn == "eprintln":
            return f"umig_eprintln_str({self._emit_fmt(args, pre)})"
        if mn == "format":
            return self._emit_fmt(args, pre)
        if mn == "vec":
            et = self._infer(args[0]) if args else TY_I64
            vty = _C_VEC_MAP.get(et.kind, "UmigVecI64")
            tmp = self._fresh_tmp("_vec")
            pre.append(f"{vty} {tmp} = {vty}_new();")
            for a in args:
                pre.append(f"{vty}_push(&{tmp}, {self._emit_expr(a, et, pre)});")
            return tmp
        if mn == "vec_repeat":
            et = self._infer(args[0])
            vty = _C_VEC_MAP.get(et.kind, "UmigVecI64")
            tmp = self._fresh_tmp("_vec")
            val_s = self._emit_expr(args[0], et, pre)
            cnt_s = self._emit_expr(args[1], TY_USIZE, pre)
            ri = self._fresh_tmp("_ri")
            rn = self._fresh_tmp("_rn")
            pre.append(f"{vty} {tmp} = {vty}_new();")
            pre.append(f"for (size_t {ri} = 0, {rn} = (size_t)({cnt_s}); {ri} < {rn}; ++{ri}) {vty}_push(&{tmp}, {val_s});")
            return tmp
        if mn == "assert":
            cond = self._emit_expr(args[0], TY_BOOL, pre)
            msg = self._emit_fmt(args[1:], pre) if len(args) > 1 else 'umig_str_new("assertion failed")'
            pre.append(f"if (!({cond})) umig_panic(({msg}).data);")
            return ""
        if mn == "assert_eq":
            a_t, b_t = self._infer(args[0]), self._infer(args[1])
            eff = a_t if a_t.is_int() else (b_t if b_t.is_int() else None)
            a_s = self._emit_expr(args[0], eff, pre)
            b_s = self._emit_expr(args[1], eff, pre)
            cmp = f"umig_str_eq({a_s}, {b_s})" if (a_t.is_str_like() or b_t.is_str_like()) else f"(({a_s}) == ({b_s}))"
            pre.append(f'if (!({cmp})) umig_panic("assertion failed: left != right");')
            return ""
        if mn in ("panic", "unreachable", "todo", "unimplemented"):
            msg = self._emit_fmt(args, pre) if args else f'umig_str_new("{mn}")'
            pre.append(f"umig_panic(({msg}).data);")
            return "0"
        if mn == "matches":
            target: Expr = d["target"]
            tt = self._infer(target)
            tmp = self._fresh_tmp("_mt")
            pre.append(f"{self._c_ty(tt)} {tmp} = {self._emit_expr(target, None, pre)};")
            cond, _ = self._emit_pat(d["pattern"], tmp, tt)
            return f"({cond})"
        self.prog.traps[f"macro:{mn}!"] = f"unmapped macro {mn}!"
        pre.append(f"umig_trap({_escape_c_str(f'unmapped macro {mn}!')});")
        return "0"
