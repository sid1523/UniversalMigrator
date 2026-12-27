"""What the C11 and C++17 emitters have in common: names, scopes and types of Rust expressions."""
from __future__ import annotations

import re

from .parser import EnumDef, Expr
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

_FMT_RE = re.compile(r"\{\{|\}\}|\{([^}:]*)(?::([^}]*))?\}")
_BIT_METHODS = frozenset({
    "leading_zeros", "trailing_zeros", "count_ones", "count_zeros",
    "leading_ones", "trailing_ones", "rotate_left", "rotate_right",
    "swap_bytes", "reverse_bits",
})
# The result has the type of the receiver.
_SAME_TYPE_METHODS = frozenset({
    "wrapping_add", "wrapping_sub", "wrapping_mul", "wrapping_neg", "wrapping_shl", "wrapping_shr",
    "wrapping_pow", "wrapping_div", "wrapping_rem", "wrapping_abs",
    "saturating_add", "saturating_sub", "saturating_mul", "saturating_pow", "saturating_neg",
    "abs", "min", "max", "clamp", "pow", "div_euclid", "rem_euclid", "signum", "next_power_of_two",
    "to_le", "to_be", "from_le", "from_be",
})
_KNOWN_UNMAPPED_STD = (
    "std::fs::", "std::io::", "std::env::", "std::net::", "std::thread::",
    "std::process::", "std::sync::", "std::time::", "std::path::",
)



def _escape_str(s: str) -> str:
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


def _is_c_enum(edef: EnumDef) -> bool:
    return all(v.kind == "unit" for v in edef.variants)


class Emitter:
    KEYWORDS: frozenset[str] = frozenset()
    CHECKED: frozenset[str] = frozenset()
    FLOAT_METHODS: frozenset[str] = frozenset()
    NONE_OF: Ty = TY_UNKNOWN   # what a bare ``None`` holds
    INDEXED: tuple[str, ...] = ("vec",)

    def __init__(self, prog: Program):
        self.prog = prog
        self._scopes: list[dict[str, tuple[str, Ty]]] = []
        self._used_names: set[str] = set()
        self._tmp_id = 0
        self._cur_fn_ret: Ty = TY_UNIT
        self._cur_self_ty: str | None = None
        self._fn_sigs: dict[str, tuple[list[Ty], Ty]] = {}
        self._build_sigs()

    @classmethod
    def _ident(cls, name: str) -> str:
        clean = name.replace("::", "__")
        return f"rs_{clean}" if clean in cls.KEYWORDS else clean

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
        base = self._ident(rs_name)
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
                return Ty("option", args=(self.NONE_OF,))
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
            if ot.kind in self.INDEXED and ot.args:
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
            return self._infer_method(self._infer(d["obj"]), d["name"], d)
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

    def _infer_method(self, ot: Ty, mn: str, d: dict) -> Ty:
        if mn in _BIT_METHODS or mn == "ilog2":
            return TY_U32 if mn in ("leading_zeros", "trailing_zeros", "count_ones", "count_zeros", "leading_ones", "trailing_ones", "ilog2") else ot
        if mn in _SAME_TYPE_METHODS:
            return ot
        if mn in self.CHECKED:
            return Ty("option", args=(ot,))
        if mn == "abs_diff":
            umap = {"i8": "u8", "i16": "u16", "i32": "u32", "i64": "u64", "isize": "usize"}
            return Ty(umap.get(ot.kind, ot.kind))
        if mn in ("to_le_bytes", "to_be_bytes"):
            return Ty("vec", args=(Ty("u8"),))
        if mn == "to_bits":
            return TY_U32 if ot.kind == "f32" else Ty("u64")
        if mn == "len":
            return TY_USIZE
        if mn in ("is_empty", "is_some", "is_none", "is_ok", "is_err", "contains", "contains_key", "starts_with", "ends_with", "is_power_of_two", "is_nan", "is_infinite", "is_finite", "is_sign_positive", "is_sign_negative"):
            return TY_BOOL
        if mn in ("to_string", "to_uppercase", "to_lowercase", "trim", "trim_start", "trim_end", "replace", "repeat", "join"):
            return TY_STRING
        if mn in ("strip_prefix", "strip_suffix"):
            return Ty("option", args=(TY_STRING,))
        if mn == "find":
            return Ty("option", args=(TY_USIZE,))
        if mn == "pop" and ot.kind == "vec" and ot.args:
            return Ty("option", args=(ot.args[0],))
        if mn in ("copied", "cloned"):
            return ot
        if mn == "parse":
            targs = d.get("targs") or []
            dst = self.prog.resolve_ty(targs[0]) if targs else TY_I64
            return Ty("result", args=(dst, TY_STRING))
        if mn == "get" and ot.kind == "map" and len(ot.args) > 1:
            return Ty("option", args=(ot.args[1],))
        if mn in self.FLOAT_METHODS and ot.is_float():
            return ot
        if ot.kind in ("struct", "enum") and f"{ot.name}::{mn}" in self._fn_sigs:
            return self._fn_sigs[f"{ot.name}::{mn}"][1]
        return TY_UNKNOWN
