"""Shared lowering base for the ISO C11 and C++17 emitters (`umig rust-c` / `umig rust-cpp`).

Target-specific syntax lives in small hooks on ``CEmitter`` and ``CppEmitter``;
name/scope tracking, type inference, constant/literal mapping, operator dispatch,
checked/wrapping/saturating/bitwise intrinsics, pattern matching, format parsing,
call/method dispatch, and signature emission live here once.
"""
from __future__ import annotations

import re

from .parser import Block, EnumDef, Expr, FnDef, Param, Pattern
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
    TY_U8,
    TY_U32,
    TY_UNIT,
    TY_UNKNOWN,
    TY_USIZE,
    Program,
    Ty,
)

_FMT_RE = re.compile(r"\{\{|\}\}|\{([^}:]*)(?::([^}]*))?\}")
_FMT_SPEC_RE = re.compile(r"^(?:(.)?([<^>]))?([+\- ])?(#)?(0)?(\d+)?(?:\.(\d+))?([xXobdeEfFp?])?$")


def _parse_fmt_spec(spec: str) -> tuple[str, str, bool, int, int | None, str]:
    """Parse a Rust format specifier into ``(fill, align, zero_pad, width, prec, kind)``."""
    m = _FMT_SPEC_RE.match(spec)
    if not m:
        return (" ", ">", False, 0, None, spec)
    fill = m.group(1) or " "
    align = m.group(2) or ">"
    zero_pad = bool(m.group(5))
    width = int(m.group(6)) if m.group(6) else 0
    prec = int(m.group(7)) if m.group(7) else None
    kind = m.group(8) or ""
    return (fill, align, zero_pad, width, prec, kind)


def _unwrap_pat_ident(pat: Pattern) -> str | None:
    """Unwrap ``&`` / ``&mut`` reference patterns to obtain the bound identifier name."""
    while pat.kind == "ref" and pat.sub:
        pat = pat.sub[0]
    return pat.name if pat.kind == "ident" and pat.name != "_" else None


def _is_mut_ref_param(p: Param) -> bool:
    """True for ``&mut T`` parameters (excluding ``&mut str``)."""
    if p.ty is None or p.ty.kind != "ref" or not p.ty.mutable or not p.ty.args:
        return False
    inner = p.ty.args[0]
    return not (inner.kind == "path" and inner.name == "str")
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
    "saturating_add", "saturating_sub", "saturating_mul",
    "saturating_pow", "saturating_neg",
})
_CHECKED_METHODS = frozenset({
    "checked_add", "checked_sub", "checked_mul", "checked_div", "checked_rem",
})
# The result has the type of the receiver.
_SAME_TYPE_METHODS = frozenset({
    *_WRAPPING_METHODS,
    *_SATURATING_METHODS,
    "abs", "min", "max", "clamp", "pow", "div_euclid", "rem_euclid", "signum", "next_power_of_two",
    "to_le", "to_be", "from_le", "from_be",
})
_KNOWN_UNMAPPED_STD = (
    "std::fs::", "std::io::", "std::env::", "std::net::", "std::thread::",
    "std::process::", "std::sync::", "std::time::", "std::path::",
)
_ARITH_OP_NAMES = {"+": "add", "-": "sub", "*": "mul", "/": "div", "%": "rem"}
_FLOAT_UNARY = frozenset({"floor", "ceil", "round", "sqrt", "trunc", "sin", "cos", "tan", "exp", "log2", "log10"})
_INT_LIMIT_NAMES = {
    "i8": ("INT8_MIN", "INT8_MAX", "std::int8_t"),
    "i16": ("INT16_MIN", "INT16_MAX", "std::int16_t"),
    "i32": ("INT32_MIN", "INT32_MAX", "std::int32_t"),
    "i64": ("INT64_MIN", "INT64_MAX", "std::int64_t"),
    "isize": ("PTRDIFF_MIN", "PTRDIFF_MAX", "std::ptrdiff_t"),
    "u8": ("0", "UINT8_MAX", "std::uint8_t"),
    "u16": ("0", "UINT16_MAX", "std::uint16_t"),
    "u32": ("0", "UINT32_MAX", "std::uint32_t"),
    "u64": ("0", "UINT64_MAX", "std::uint64_t"),
    "usize": ("0", "SIZE_MAX", "std::size_t"),
}
_PANIC_MACROS = frozenset({"panic", "unreachable", "todo", "unimplemented"})
_CTRL_KINDS = frozenset({"if", "if_let", "while", "while_let", "loop", "for", "match"})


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
            out.append("\\000")  # three digits, so that a digit after it stays a separate character
        elif 32 <= o < 127:
            out.append(ch)
        else:
            for b in ch.encode("utf-8"):
                # Use 3-digit octal escapes (never greedy like \xNN before hex letters a-f/A-F).
                out.append(f"\\{b:03o}")
    out.append('"')
    return "".join(out)


def _is_c_enum(edef: EnumDef) -> bool:
    return all(v.kind == "unit" for v in edef.variants)


class Emitter:
    KEYWORDS: frozenset[str] = frozenset()
    CHECKED: frozenset[str] = _CHECKED_METHODS
    FLOAT_METHODS: frozenset[str] = frozenset()
    NONE_OF: Ty = TY_UNKNOWN   # what a bare ``None`` holds
    INDEXED: tuple[str, ...] = ("vec",)
    EMPTY_PARAMS: str = ""
    MATH_PREFIX: str = ""
    BOOL_NOT_SIGNBIT: bool = False

    def __init__(self, prog: Program):
        self.prog = prog
        self._scopes: list[dict[str, tuple[str, Ty]]] = []
        self._mut_ref_params: set[str] = set()  # names in scope that stand for a `&mut` reference
        self._outer_mut_refs: list[set[str]] = []
        self._used_names: set[str] = set()
        self._tmp_id = 0
        self._cur_fn_ret: Ty = TY_UNIT
        self._cur_self_ty: str | None = None
        self._fn_sigs: dict[str, tuple[list[Ty], Ty]] = {}
        self._build_sigs()

    # ---- Names, scopes, signatures ----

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
        self._outer_mut_refs.append(set(self._mut_ref_params))

    def _pop_scope(self) -> None:
        self._scopes.pop()
        self._mut_ref_params = self._outer_mut_refs.pop()

    def _bind(self, rs_name: str, ty: Ty) -> str:
        if self._lookup(rs_name) is not None:
            self._mut_ref_params.discard(rs_name)  # a new variable hides the reference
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

    def _is_place(self, e: Expr) -> bool:
        """Whether ``e`` names storage that the output can take the address of."""
        if e.kind == "path":
            return self._lookup(e.data["name"]) is not None
        if e.kind in ("field", "tuple_field"):
            return self._is_place(e.data["obj"])
        return e.kind == "deref" and self._is_place(e.data["expr"])

    def _mut_ref_source(self, e: Expr | None) -> Expr | None:
        """The storage that ``&mut place``, or another `&mut` variable, refers to."""
        if e is None:
            return None
        if e.kind == "ref" and e.data.get("mutable"):
            return e.data["expr"]
        return e if e.kind == "path" and e.data["name"] in self._mut_ref_params else None

    def _range_ty(self, rng: Expr) -> Ty:
        """The type of a range's values, taken from a bound that is not a bare literal."""
        for side in ("end", "start"):
            bound = rng.data[side]
            if bound is None or (bound.kind == "int" and not bound.data.get("suffix")):
                continue
            ty = self._infer(bound)
            if ty.is_int():
                return ty
        return TY_I64

    # ---- Shared signature builders ----

    def _emit_fn_sig(self, fn: FnDef) -> str:
        rty = self.prog.resolve_ty(fn.ret_ty) if fn.ret_ty else TY_UNIT
        params = [self._param_decl(p, self._ident(p.pattern.name or f"arg_{i}"), self.prog.resolve_ty(p.ty)) for i, p in enumerate(fn.params)]
        return f"{self._target_ty(rty)} {self._ident(fn.name)}({', '.join(params) or self.EMPTY_PARAMS})"

    def _emit_method_sig(self, tname: str, fn: FnDef) -> str:
        rty = self.prog.resolve_ty(fn.ret_ty) if fn.ret_ty else TY_UNIT
        params: list[str] = []
        for i, p in enumerate(fn.params):
            if p.is_self:
                params.append(self._self_param_decl(tname, p.self_mut, "self_arg"))
            else:
                params.append(self._param_decl(p, self._ident(p.pattern.name or f"arg_{i}"), self.prog.resolve_ty(p.ty)))
        return f"{self._target_ty(rty)} {self._ident(tname)}__M__{self._ident(fn.name)}({', '.join(params) or self.EMPTY_PARAMS})"

    def _emit_destructure(self, pat: Pattern, val: str, ty: Ty, out: list[str], indent: str) -> None:
        _, binds = self._emit_pat_common(pat, val, ty)
        for bn, be, bty in binds:
            out.append(f"{indent}{self._target_ty(bty)} {self._bind(bn, bty)} = {be};")

    def _emit_param_patterns(self, fn: FnDef, names: list[str], lines: list[str]) -> None:
        for p, name in zip([p for p in fn.params if not p.is_self], names):
            if p.pattern.kind not in ("ident", "wild"):
                self._emit_destructure(p.pattern, name, self.prog.resolve_ty(p.ty), lines, "    ")

    def _emit_fn_def(self, fn: FnDef) -> list[str]:
        self._used_names = set()
        self._push_scope()
        is_main = fn.name == "main"
        rty = TY_UNIT if is_main else (self.prog.resolve_ty(fn.ret_ty) if fn.ret_ty else TY_UNIT)
        self._cur_fn_ret = rty
        self._cur_self_ty = None
        self._on_enter_fn(is_method=False, fn=fn)
        names: list[str] = []
        if is_main:
            hdr = f"int main({self.EMPTY_PARAMS})"
        else:
            pstrs = []
            for i, p in enumerate(fn.params):
                pty = self.prog.resolve_ty(p.ty)
                pn = self._bind(p.pattern.name or f"arg_{i}", pty)
                names.append(pn)
                pstrs.append(self._param_decl(p, pn, pty))
            hdr = f"{self._target_ty(rty)} {self._ident(fn.name)}({', '.join(pstrs) or self.EMPTY_PARAMS})"
        lines = [f"{hdr} {{"]
        assert fn.body is not None
        self._emit_param_patterns(fn, names, lines)
        self._emit_fn_body(fn.body, lines, return_tail=not is_main and rty.kind not in ("unit", "never"))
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
        self._on_enter_fn(is_method=True, fn=fn)
        self_ty = Ty("enum" if tname in self.prog.enums else "struct", name=tname)
        pstrs = []
        names: list[str] = []
        for i, p in enumerate(fn.params):
            if p.is_self:
                sn = self._bind("self", self_ty)
                pstrs.append(self._self_param_decl(tname, p.self_mut, sn))
            else:
                pty = self.prog.resolve_ty(p.ty)
                pn = self._bind(p.pattern.name or f"arg_{i}", pty)
                names.append(pn)
                pstrs.append(self._param_decl(p, pn, pty))
        hdr = f"{self._target_ty(rty)} {self._ident(tname)}__M__{self._ident(fn.name)}({', '.join(pstrs) or self.EMPTY_PARAMS})"
        lines = [f"{hdr} {{"]
        assert fn.body is not None
        self._emit_param_patterns(fn, names, lines)
        self._emit_fn_body(fn.body, lines, return_tail=rty.kind not in ("unit", "never"))
        lines.append("}")
        self._pop_scope()
        return lines

    def _infer_local_vec_elem(self, blk: Block, var_name: str) -> Ty | None:
        """Infer element type for an unannotated ``let mut v = Vec::new();`` from return type or ``.push()``."""
        def _walk_expr(e: Expr | None) -> Ty | None:
            if e is None:
                return None
            if e.kind == "method" and e.data["name"] in ("push", "push_back"):
                obj = e.data["obj"]
                if obj.kind == "path" and obj.data["name"] == var_name and e.data["args"]:
                    t = self._infer(e.data["args"][0])
                    if t.kind != "unknown":
                        return t
            for key in ("expr", "lhs", "rhs", "obj", "cond", "scrut", "iter", "index", "value"):
                v = e.data.get(key)
                if isinstance(v, Expr):
                    if found := _walk_expr(v):
                        return found
            for key in ("args", "elems"):
                for item in e.data.get(key) or ():
                    if isinstance(item, Expr):
                        if found := _walk_expr(item):
                            return found
            for key in ("then", "body"):
                sub = e.data.get(key)
                if isinstance(sub, Block):
                    if found := _walk_block(sub):
                        return found
            el = e.data.get("else")
            if isinstance(el, Expr):
                if found := _walk_expr(el):
                    return found
            elif isinstance(el, Block):
                if found := _walk_block(el):
                    return found
            for arm in e.data.get("arms") or ():
                if found := _walk_expr(arm.body):
                    return found
            return None

        def _walk_block(b: Block) -> Ty | None:
            for st in b.stmts:
                for key in ("expr", "init"):
                    v = st.data.get(key)
                    if isinstance(v, Expr):
                        if found := _walk_expr(v):
                            return found
            if b.tail is not None:
                if b.tail.kind == "path" and b.tail.data["name"] == var_name:
                    if self._cur_fn_ret.kind == "vec" and self._cur_fn_ret.args:
                        return self._cur_fn_ret.args[0]
                if b.tail.kind == "call" and b.tail.data["callee"].kind == "path" and b.tail.data["callee"].data["name"] == "Ok":
                    args = b.tail.data["args"]
                    if args and args[0].kind == "path" and args[0].data["name"] == var_name:
                        if (
                            self._cur_fn_ret.kind == "result"
                            and self._cur_fn_ret.args
                            and self._cur_fn_ret.args[0].kind == "vec"
                            and self._cur_fn_ret.args[0].args
                        ):
                            return self._cur_fn_ret.args[0].args[0]
                return _walk_expr(b.tail)
            return None

        return _walk_block(blk)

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
        if k == "str":
            return TY_STR
        if k == "bytes":
            return Ty("vec", args=(TY_U8,))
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
            if d["op"] == "+" and (lt.is_str_like() or rt.is_str_like()):
                return TY_STRING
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
            if d["index"].kind == "range":
                return ot
            if ot.kind in self.INDEXED and ot.args:
                return ot.args[0]
            if ot.kind == "map" and len(ot.args) > 1:
                return ot.args[1]
            return TY_UNKNOWN
        if k == "tuple":
            return Ty("tuple", args=tuple(self._infer(x) for x in d["elems"]))
        if k == "tuple_field":
            ot = self._infer(d["obj"])
            i = int(d["index"])
            if ot.kind == "tuple" and i < len(ot.args):
                return ot.args[i]
            if ot.kind == "struct" and ot.name in self.prog.structs and i < len(self.prog.structs[ot.name].fields):
                return self.prog.resolve_ty(self.prog.structs[ot.name].fields[i].ty)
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
            if mn in ("write", "writeln"):
                return Ty("result", args=(TY_UNIT, TY_STRING))
            if mn == "vec":
                return Ty("vec", args=(self._infer(d["args"][0]) if d["args"] else TY_I64,))
            if mn == "vec_repeat":
                return Ty("vec", args=(self._infer(d["args"][0]),))
            return TY_UNIT
        if k == "call":
            c = d["callee"]
            if c.kind == "path":
                nm = c.data["name"]
                if nm in self.prog.structs:
                    return Ty("struct", name=nm)
                if nm == "Some":
                    return Ty("option", args=(self._infer(d["args"][0]) if d["args"] else TY_I64,))
                if nm == "Ok":
                    return Ty("result", args=(self._infer(d["args"][0]) if d["args"] else TY_I64, TY_STRING))
                if nm == "Err":
                    return Ty("result", args=(TY_I64, self._infer(d["args"][0]) if d["args"] else TY_STRING))
                if nm in ("String::from", "String::new"):
                    return TY_STRING
                if nm in ("str::from_utf8", "std::str::from_utf8", "core::str::from_utf8"):
                    return Ty("result", args=(TY_STR, TY_STRING))
                if nm == "Vec::new":
                    return Ty("vec", args=(TY_I64,))
                if nm in ("HashMap::new", "BTreeMap::new", "std::collections::HashMap::new", "std::collections::BTreeMap::new"):
                    return Ty("map", name="sorted" if "BTreeMap" in nm else "", args=(TY_STRING, TY_I64))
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
            if d["then"].tail is not None:
                t = self._infer(d["then"].tail)
                if t.kind not in ("unknown", "never"):
                    return t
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
        if mn == "entry":
            return ot
        if mn == "or_insert" and ot.kind == "map" and len(ot.args) > 1:
            return ot.args[1]
        if ot.kind == "vec" and ot.args:
            if mn in ("iter", "rev", "to_vec"):
                return ot
            if mn == "enumerate":
                return Ty("vec", args=(Ty("tuple", args=(TY_USIZE, ot.args[0])),))
            if mn == "sum":
                return ot.args[0]
            if mn in ("first", "last", "get"):
                return Ty("option", args=(ot.args[0],))
        if mn == "chars" and ot.is_str_like():
            return Ty("vec", args=(TY_CHAR,))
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
        if mn == "as_str":
            return TY_STR
        if mn == "as_bytes":
            return Ty("vec", args=(TY_U8,))
        if mn in ("is_ascii_digit", "is_ascii_alphabetic", "is_ascii_alphanumeric", "is_ascii_whitespace"):
            return TY_BOOL
        if mn == "ok_or" and ot.kind == "option":
            return Ty("result", args=(ot.args[0] if ot.args else TY_I64, self._infer(d["args"][0])))
        if mn == "map_err" and ot.kind == "result":
            ok = ot.args[0] if ot.args else TY_I64
            return Ty("result", args=(ok, TY_STRING))
        if mn == "clone":
            return ot
        if mn == "parse":
            targs = d.get("targs") or []
            dst = self.prog.resolve_ty(targs[0]) if targs else TY_I64
            return Ty("result", args=(dst, TY_STRING))
        if mn == "get" and ot.kind == "map" and len(ot.args) > 1:
            return Ty("option", args=(ot.args[1],))
        if mn in ("unwrap", "unwrap_or", "expect") and ot.kind in ("option", "result") and ot.args:
            return ot.args[0]
        if mn in self.FLOAT_METHODS and ot.is_float():
            return ot
        if ot.kind in ("struct", "enum") and f"{ot.name}::{mn}" in self._fn_sigs:
            return self._fn_sigs[f"{ot.name}::{mn}"][1]
        return TY_UNKNOWN

    # ---- Shared integer / binary / path helpers ----

    def _fmt_int_lit(self, val: int, ty: Ty) -> str:
        kind = ty.kind if ty.kind in INT_TYPES else "i32"
        if kind == "i32" and val == -2147483648:
            return "(-2147483647 - 1)"
        if kind == "i64" and val == -9223372036854775808:
            return "(-9223372036854775807LL - 1)"
        if kind == "isize" and val == -9223372036854775808:
            return self._cast_val(self._target_ty(Ty("isize")), "(-9223372036854775807LL - 1)")
        raw = {
            "i8": f"{val}",
            "i16": f"{val}",
            "i32": f"{val}",
            "i64": f"{val}LL",
            "isize": f"{val}LL",
            "u8": f"{val}u",
            "u16": f"{val}u",
            "u32": f"{val}ULL",
            "u64": f"{val}ULL",
            "usize": f"{val}ULL",
        }[kind]
        return self._cast_val(self._target_ty(Ty(kind)), raw)

    def _resolve_int_eff(self, lhs: Expr, rhs: Expr, expected: Ty | None) -> Ty:
        lt, rt = self._infer(lhs), self._infer(rhs)
        if lt.is_int() and rhs.kind == "int" and not rhs.data.get("suffix"):
            return lt
        if rt.is_int() and lhs.kind == "int" and not lhs.data.get("suffix"):
            return rt
        if expected and expected.is_int():
            return expected
        return lt if lt.kind != "unknown" else rt

    def _const_path_expr(self, nm: str) -> str | None:
        if nm in ("std::f64::consts::PI", "f64::consts::PI", "std::f32::consts::PI", "f32::consts::PI"):
            return "3.14159265358979323846"
        if nm in ("std::f64::consts::E", "f64::consts::E", "std::f32::consts::E", "f32::consts::E"):
            return "2.7182818284590452354"
        if nm in ("std::f64::INFINITY", "f64::INFINITY", "std::f32::INFINITY", "f32::INFINITY"):
            return self._float_const("inf")
        if nm in ("std::f64::NEG_INFINITY", "f64::NEG_INFINITY", "std::f32::NEG_INFINITY", "f32::NEG_INFINITY"):
            return self._float_const("neg_inf")
        if nm in ("std::f64::NAN", "f64::NAN", "std::f32::NAN", "f32::NAN"):
            return self._float_const("nan")
        parts = nm.split("::")
        if len(parts) >= 2 and parts[-1] in ("MIN", "MAX") and parts[-2] in _INT_LIMIT_NAMES:
            return self._int_limit(parts[-2], parts[-1])
        return None

    # ---- Shared format-string parser ----

    def _format_parts(self, args: list[Expr], pre: list[str]) -> list[str] | None:
        """Parse Rust format arguments into target-formatted pieces, or ``None`` if empty."""
        if not args:
            return None
        fmt_e = args[0]
        if fmt_e.kind != "str":
            return [self._fmt_single_arg(fmt_e, "", pre)]
        fmt_text: str = fmt_e.data["value"]
        rest = args[1:]
        pos = 0
        arg_idx = 0
        parts: list[str] = []
        shown: list[tuple[int, Expr]] = []
        for m in _FMT_RE.finditer(fmt_text):
            if m.start() > pos:
                parts.append(self._str_lit_expr(fmt_text[pos:m.start()]))
            tok = m.group(0)
            if tok == "{{":
                parts.append(self._str_lit_expr("{"))
            elif tok == "}}":
                parts.append(self._str_lit_expr("}"))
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
                before = len(pre)
                part = self._fmt_single_arg(expr, spec, pre)
                self._hold_before(shown, expr, parts, pre, before)
                shown.append((len(parts), expr))
                parts.append(part)
            pos = m.end()
        if pos < len(fmt_text):
            parts.append(self._str_lit_expr(fmt_text[pos:]))
        return parts

    def _hold_before(self, shown: list[tuple[int, Expr]], expr: Expr, parts: list[str], pre: list[str], at: int) -> None:
        """Hook: put what was written so far into variables when the next operand could change it."""

    # ---- Shared pattern matcher ----

    def _emit_pat_common(self, pat: Pattern, scrut: str, sty: Ty) -> tuple[str, list[tuple[str, str, Ty]]]:
        binds: list[tuple[str, str, Ty]] = []
        if pat.kind == "wild":
            return "true", binds
        if pat.kind == "ref":
            return self._emit_pat_common(pat.sub[0], scrut, sty)
        if pat.kind == "ident":
            if sty.kind == "enum" and sty.name in self.prog.enums:
                edef = self.prog.enums[sty.name]
                for v in edef.variants:
                    if v.name == pat.name and v.kind == "unit":
                        return self._pat_enum_unit(sty.name, v.name, _is_c_enum(edef), scrut), binds
            binds.append((pat.name, scrut, sty))
            return "true", binds
        if pat.kind == "lit":
            v = pat.value
            if isinstance(v, bool):
                return f"({scrut} == {'true' if v else 'false'})", binds
            if isinstance(v, str) and sty.kind == "char" and len(v) == 1:
                return f"({scrut} == {ord(v)}u)", binds
            if isinstance(v, str):
                return self._pat_str_eq(scrut, v), binds
            if isinstance(v, float):
                return f"({scrut} == {v!r})", binds
            return f"({scrut} == {v})", binds
        if pat.kind == "range":
            op = "<=" if pat.inclusive else "<"
            lo = f"{ord(pat.value)}u" if isinstance(pat.value, str) else repr(pat.value)
            hi = f"{ord(pat.end)}u" if isinstance(pat.end, str) else repr(pat.end)
            return f"(({scrut}) >= {lo} && ({scrut}) {op} {hi})", binds
        if pat.kind == "or":
            parts = []
            found: list[tuple[str, dict[str, tuple[str, Ty]]]] = []
            for s in pat.sub:
                sc, sb = self._emit_pat_common(s, scrut, sty)
                parts.append(f"({sc})")
                found.append((sc, dict((n, (x, t)) for n, x, t in sb)))
            for n, (last, t) in found[-1][1].items():
                for sc, named in reversed(found[:-1]):
                    if named[n][0] != last:
                        last = f"(({sc}) ? {named[n][0]} : {last})"
                binds.append((n, last, t))
            return f"({' || '.join(parts)})", binds
        if pat.kind == "tuple":
            conds = []
            for i, sub in enumerate(pat.sub):
                sub_ty = sty.args[i] if (sty.kind == "tuple" and i < len(sty.args)) else TY_UNKNOWN
                sc, sb = self._emit_pat_common(sub, self._pat_tuple_get(scrut, i), sub_ty)
                conds.append(sc)
                binds.extend(sb)
            return f"({' && '.join(conds) or 'true'})", binds
        if pat.kind == "tuple_struct":
            short = pat.name.split("::")[-1]
            if short == "Some":
                sub_ty = sty.args[0] if sty.args else self.NONE_OF
                check = self._pat_opt_has(scrut)
                if pat.sub:
                    sc, sb = self._emit_pat_common(pat.sub[0], self._pat_opt_val(scrut), sub_ty)
                    binds.extend(sb)
                    return f"({check} && ({sc}))", binds
                return f"({check})", binds
            if short == "None":
                return f"(!({self._pat_opt_has(scrut)}))", binds
            if short == "Ok":
                sub_ty = sty.args[0] if sty.args else self.NONE_OF
                check = self._pat_res_ok_check(scrut)
                if pat.sub:
                    sc, sb = self._emit_pat_common(pat.sub[0], self._pat_res_ok_val(scrut), sub_ty)
                    binds.extend(sb)
                    return f"({check} && ({sc}))", binds
                return f"({check})", binds
            if short == "Err":
                sub_ty = sty.args[1] if len(sty.args) > 1 else TY_STRING
                check = self._pat_res_err_check(scrut)
                if pat.sub:
                    sc, sb = self._emit_pat_common(pat.sub[0], self._pat_res_err_val(scrut), sub_ty)
                    binds.extend(sb)
                    return f"({check} && ({sc}))", binds
                return f"({check})", binds
            en = pat.name.split("::")[0] if "::" in pat.name else sty.name
            if en in self.prog.enums:
                edef = self.prog.enums[en]
                if _is_c_enum(edef):
                    return self._pat_enum_unit(en, short, True, scrut), binds
                vdef = next((v for v in edef.variants if v.name == short), None)
                conds = [self._pat_enum_unit(en, short, False, scrut)]
                if vdef and vdef.kind == "tuple":
                    for i, sub in enumerate(pat.sub):
                        ft = self.prog.resolve_ty(vdef.tuple_types[i]) if i < len(vdef.tuple_types) else self.NONE_OF
                        sc, sb = self._emit_pat_common(sub, f"{scrut}.{self._ident(short)}_{i}", ft)
                        conds.append(sc)
                        binds.extend(sb)
                return f"({' && '.join(conds)})", binds
        if pat.kind == "struct":
            short = pat.name.split("::")[-1]
            if "::" in pat.name and pat.name.split("::")[0] in self.prog.enums:
                en = pat.name.split("::")[0]
                vdef = next((v for v in self.prog.enums[en].variants if v.name == short), None)
                conds = [self._pat_enum_unit(en, short, False, scrut)]
                for fn, fp in pat.fields:
                    ft = self.NONE_OF
                    if vdef:
                        for sf in vdef.struct_fields:
                            if sf.name == fn:
                                ft = self.prog.resolve_ty(sf.ty)
                    sc, sb = self._emit_pat_common(fp, f"{scrut}.{self._ident(short)}_{self._ident(fn)}", ft)
                    conds.append(sc)
                    binds.extend(sb)
                return f"({' && '.join(conds)})", binds
            conds = []
            for fn, fp in pat.fields:
                ft = self.NONE_OF
                if short in self.prog.structs:
                    for sf in self.prog.structs[short].fields:
                        if sf.name == fn:
                            ft = self.prog.resolve_ty(sf.ty)
                sc, sb = self._emit_pat_common(fp, f"{scrut}.{self._ident(fn)}", ft)
                conds.append(sc)
                binds.extend(sb)
            return f"({' && '.join(conds) or 'true'})", binds
        return "true", binds

    # ---- Shared numeric / float / string method lowering ----

    def _emit_numeric_method(self, mn: str, ot: Ty, os_s: str, args: list[Expr], pre: list[str]) -> str | None:
        if mn in _BIT_METHODS:
            if mn in ("rotate_left", "rotate_right"):
                return self._call_int_shift(mn, ot, os_s, self._emit_expr(args[0], None, pre))
            return self._call_int_unary(mn, ot, os_s)
        if mn in _WRAPPING_METHODS:
            if mn in ("wrapping_neg", "wrapping_abs"):
                return self._call_int_unary(mn, ot, os_s)
            if mn in ("wrapping_shl", "wrapping_shr", "wrapping_pow"):
                return self._call_int_shift(mn, ot, os_s, self._emit_expr(args[0], None, pre))
            return self._call_int_bin(mn, ot, os_s, self._emit_expr(args[0], ot, pre))
        if mn in _SATURATING_METHODS:
            if mn == "saturating_neg":
                return self._call_int_unary(mn, ot, os_s)
            if mn == "saturating_pow":
                return self._call_int_shift(mn, ot, os_s, self._emit_expr(args[0], None, pre))
            return self._call_int_bin(mn, ot, os_s, self._emit_expr(args[0], ot, pre))
        if mn in _CHECKED_METHODS:
            return self._call_int_bin(mn, ot, os_s, self._emit_expr(args[0], ot, pre))
        if mn in ("div_euclid", "rem_euclid", "abs_diff"):
            return self._call_int_bin(mn, ot, os_s, self._emit_expr(args[0], ot, pre))
        if mn in ("signum", "ilog2", "is_power_of_two", "next_power_of_two"):
            return self._call_int_unary(mn, ot, os_s)
        if mn in ("to_le_bytes", "to_be_bytes"):
            return self._call_to_endian_bytes(mn, ot, os_s)
        if mn in ("to_le", "from_le"):
            return f"({self._host_is_le()} ? ({os_s}) : {self._call_int_unary('swap_bytes', ot, os_s)})"
        if mn in ("to_be", "from_be"):
            return f"({self._host_is_le()} ? {self._call_int_unary('swap_bytes', ot, os_s)} : ({os_s}))"
        if mn == "to_bits" and ot.is_float():
            return self._call_float_bits(ot.kind, os_s)
        if mn == "abs":
            return f"{self.MATH_PREFIX}fabs({os_s})" if ot.is_float() else self._call_abs_int(ot, os_s)
        if mn == "pow" and ot.is_int():
            return self._call_pow_int(ot, os_s, self._emit_expr(args[0], None, pre))
        if mn in _FLOAT_UNARY and ot.is_float():
            return f"{self.MATH_PREFIX}{mn}({os_s})"
        if mn == "ln" and ot.is_float():
            return f"{self.MATH_PREFIX}log({os_s})"
        if mn == "fract" and ot.is_float():
            return f"(({os_s}) - {self.MATH_PREFIX}trunc({os_s}))"
        if mn == "recip" and ot.is_float():
            return f"(1.0 / ({os_s}))"
        if mn in ("hypot", "atan2") and ot.is_float():
            return f"{self.MATH_PREFIX}{mn}({os_s}, {self._emit_expr(args[0], ot, pre)})"
        if mn == "powf" and ot.is_float():
            return f"{self.MATH_PREFIX}pow({os_s}, {self._emit_expr(args[0], ot, pre)})"
        if mn == "powi" and ot.is_float():
            return f"{self.MATH_PREFIX}pow({os_s}, {self._cast_val('double', self._emit_expr(args[0], None, pre))})"
        if mn == "to_radians" and ot.is_float():
            return f"(({os_s}) * 0.017453292519943295769)"
        if mn == "to_degrees" and ot.is_float():
            return f"(({os_s}) * 57.295779513082320877)"
        if mn == "is_nan" and ot.is_float():
            return f"{self.MATH_PREFIX}isnan({os_s})"
        if mn == "is_infinite" and ot.is_float():
            return f"{self.MATH_PREFIX}isinf({os_s})"
        if mn == "is_finite" and ot.is_float():
            return f"{self.MATH_PREFIX}isfinite({os_s})"
        if mn == "is_sign_negative" and ot.is_float():
            expr = f"{self.MATH_PREFIX}signbit({os_s})"
            return f"((bool){expr})" if self.BOOL_NOT_SIGNBIT else expr
        if mn == "is_sign_positive" and ot.is_float():
            return f"(!{self.MATH_PREFIX}signbit({os_s}))"
        if mn == "min" and len(args) == 1:
            if ot.is_str_like() or (ot.kind == "unknown" and self._infer(args[0]).is_str_like()):
                return self._emit_minmax_str("min", os_s, args[0], ot, pre)
            a0 = self._emit_expr(args[0], ot, pre)
            return f"{self.MATH_PREFIX}fmin({os_s}, {a0})" if ot.is_float() else self._call_minmax_int("min", ot, os_s, a0)
        if mn == "max" and len(args) == 1:
            if ot.is_str_like() or (ot.kind == "unknown" and self._infer(args[0]).is_str_like()):
                return self._emit_minmax_str("max", os_s, args[0], ot, pre)
            a0 = self._emit_expr(args[0], ot, pre)
            return f"{self.MATH_PREFIX}fmax({os_s}, {a0})" if ot.is_float() else self._call_minmax_int("max", ot, os_s, a0)
        if mn == "clamp" and (ot.is_int() or ot.is_float()):
            return self._call_clamp(ot, os_s, self._emit_expr(args[0], ot, pre), self._emit_expr(args[1], ot, pre))
        return None

    # ---- Shared call / binop / unop / assign helpers ----

    def _emit_binop_expr(self, d: dict, expected: Ty | None, pre: list[str]) -> str:
        op = d["op"]
        lt, rt = self._infer(d["lhs"]), self._infer(d["rhs"])
        eff = self._resolve_int_eff(d["lhs"], d["rhs"], expected)
        if op in _ARITH_OP_NAMES and eff.is_int():
            ls = self._emit_expr(d["lhs"], eff, pre)
            rs = self._emit_expr(d["rhs"], eff, pre)
            return self._checked_arith(_ARITH_OP_NAMES[op], eff, ls, rs)
        if op in ("<<", ">>"):   # the amount has a type of its own and says nothing about the value
            open_literal = d["lhs"].kind == "int" and not d["lhs"].data.get("suffix")
            eff = expected if open_literal and expected and expected.is_int() else lt
            ls = self._emit_expr(d["lhs"], eff if eff.is_int() else None, pre)
            rs = self._emit_expr(d["rhs"], None, pre)
            return self._checked_shift("shl" if op == "<<" else "shr", eff, ls, rs)
        if op in ("&&", "||"):
            ls, more = self._emit_expr(d["lhs"], None, pre), []
            rs = self._emit_expr(d["rhs"], None, more)
            if not more:
                return f"(({ls}) {op} ({rs}))"
            tmp = self._fresh_tmp("_b")   # the right side runs only when the left one leaves it open
            pre.append(f"bool {tmp} = {ls}; if ({tmp if op == '&&' else '!' + tmp}) {{ {' '.join(more)} {tmp} = {rs}; }}")
            return tmp
        arg_ty = eff if (eff.is_int() and op in ("==", "!=", "<", "<=", ">", ">=", "&", "|", "^")) else None
        ls = self._emit_expr(d["lhs"], arg_ty, pre)
        rs = self._emit_expr(d["rhs"], arg_ty, pre)
        if lt.is_str_like() or rt.is_str_like():
            if op == "==":
                return self._str_eq_expr(ls, rs)
            if op == "!=":
                return self._str_ne_expr(ls, rs)
            if op in ("<", "<=", ">", ">="):
                return self._str_cmp_expr(op, ls, rs)
            if op == "+":
                return self._str_concat_expr(ls, rs)
        return f"(({ls}) {op} ({rs}))"

    def _emit_place(self, e: Expr, pre: list[str]) -> str:
        return self._emit_expr(e, None, pre)

    def _emit_assign_expr(self, d: dict, pre: list[str]) -> str:
        op = d["op"]
        if d["lhs"].kind == "index":
            if handled := self._emit_index_assign(d, pre):
                return handled
        lt = self._infer(d["lhs"])
        ls = self._emit_place(d["lhs"], pre)
        if op == "=":
            rs = self._emit_expr(d["rhs"], lt if lt.kind != "unknown" else None, pre)
            return f"({ls} = {rs})"
        base_op = op[:-1]
        rs = self._emit_expr(d["rhs"], lt if lt.is_int() else None, pre)
        if base_op in _ARITH_OP_NAMES and lt.is_int():
            return f"({ls} = {self._checked_arith(_ARITH_OP_NAMES[base_op], lt, ls, rs)})"
        if base_op in ("<<", ">>"):
            return f"({ls} = {self._checked_shift('shl' if base_op == '<<' else 'shr', lt, ls, rs)})"
        return f"({ls} {op} {rs})"

    def _emit_unop_expr(self, d: dict, expected: Ty | None, pre: list[str]) -> str:
        op = d["op"]
        t = self._infer(d["expr"])
        eff = expected if (op == "-" and expected and expected.is_int()) else t
        if op == "-" and d["expr"].kind == "int" and eff.is_signed():
            value, bits = int(d["expr"].data["value"]), {"i8": 8, "i16": 16, "i32": 32, "i64": 64, "isize": 64}.get(eff.kind)
            if bits and value == 1 << (bits - 1):   # the smallest number: without its sign it does not fit the type
                return self._cast_val(self._target_ty(eff), f"(-{value - 1}{'LL' if bits == 64 else ''} - 1)")
        inner = self._emit_expr(d["expr"], eff if op == "-" else expected, pre)
        if op == "-" and eff.is_int():
            return self._checked_neg(eff, inner)
        if op == "!":
            return f"(!({inner}))" if t.kind == "bool" else self._cast_val(self._target_ty(t), f"~({inner})")
        return f"({op}({inner}))"

    def _emit_cast_expr(self, d: dict, pre: list[str]) -> str:
        dst = self.prog.resolve_ty(d["ty"])
        src = self._infer(d["expr"])
        inner = self._emit_expr(d["expr"], dst if d["expr"].kind == "int" else None, pre)
        if src.is_float() and dst.is_int():
            return self._float_to_int(dst, inner)
        return self._cast_val(self._target_ty(dst), inner)

    def _emit_call_shared(self, nm: str, args: list[Expr], expected: Ty | None, pre: list[str]) -> str | None:
        if any(nm.startswith(p) for p in _KNOWN_UNMAPPED_STD):
            self.prog.traps[nm] = f"unmapped stdlib call {nm}"
            return self._emit_trap_expr(nm, pre)
        if "::" in nm:
            head, tail = nm.split("::")[-2], nm.split("::")[-1]
            if head == "Self" and self._cur_self_ty:
                head = self._cur_self_ty
            if tail in ("from_le_bytes", "from_be_bytes") and head in INT_TYPES:
                return self._call_from_endian_bytes(tail, head, self._emit_expr(args[0], Ty("vec", args=(Ty("u8"),)), pre))
            if tail == "from_bits" and head in ("f32", "f64"):
                bt = TY_U32 if head == "f32" else Ty("u64")
                return self._call_float_from_bits(head, self._emit_expr(args[0], bt, pre))
            if head in self.prog.enums:
                vdef = next((v for v in self.prog.enums[head].variants if v.name == tail), None)
                cargs = [self._emit_expr(a, self.prog.resolve_ty(vdef.tuple_types[i]) if (vdef and i < len(vdef.tuple_types)) else None, pre)
                         for i, a in enumerate(args)]
                return self._make_enum_call(head, tail, cargs)
            if (head, tail) in self.prog.methods:
                sig = self._fn_sigs.get(f"{head}::{tail}", ([], TY_UNIT))[0]
                cargs = [self._emit_expr(a, sig[i] if i < len(sig) else None, pre) for i, a in enumerate(args)]
                return f"{self._ident(head)}__M__{self._ident(tail)}({', '.join(cargs)})"
        return None

    # ---- Hooks implemented by CEmitter and CppEmitter ----

    def _on_enter_fn(self, *, is_method: bool, fn: FnDef) -> None: ...
    def _param_decl(self, p: Param, name: str, pty: Ty) -> str:
        return f"{self._target_ty(pty)} {name}"
    def _emit_index_assign(self, d: dict, pre: list[str]) -> str | None:
        return None
    def _target_ty(self, ty: Ty) -> str: raise NotImplementedError
    def _self_param_decl(self, tname: str, is_mut: bool, name: str) -> str: raise NotImplementedError
    def _emit_fn_body(self, blk, lines: list[str], *, return_tail: bool) -> None: raise NotImplementedError
    def _emit_expr(self, e: Expr, expected: Ty | None = None, pre: list[str] | None = None) -> str: raise NotImplementedError
    def _cast_val(self, ty_s: str, val_s: str) -> str: raise NotImplementedError
    def _float_const(self, which: str) -> str: raise NotImplementedError
    def _int_limit(self, kind: str, bound: str) -> str: raise NotImplementedError
    def _str_lit_expr(self, text: str) -> str: raise NotImplementedError
    def _fmt_single_arg(self, expr: Expr, spec: str, pre: list[str]) -> str: raise NotImplementedError
    def _pat_enum_unit(self, en: str, vn: str, is_c_enum: bool, scrut: str) -> str: raise NotImplementedError
    def _pat_str_eq(self, scrut: str, text: str) -> str: raise NotImplementedError
    def _pat_tuple_get(self, scrut: str, idx: int) -> str: return f"{scrut}._{idx}"
    def _pat_opt_has(self, scrut: str) -> str: raise NotImplementedError
    def _pat_opt_val(self, scrut: str) -> str: raise NotImplementedError
    def _pat_res_ok_check(self, scrut: str) -> str: raise NotImplementedError
    def _pat_res_err_check(self, scrut: str) -> str: raise NotImplementedError
    def _pat_res_ok_val(self, scrut: str) -> str: raise NotImplementedError
    def _pat_res_err_val(self, scrut: str) -> str: raise NotImplementedError
    def _call_int_unary(self, mn: str, ot: Ty, os_s: str) -> str: raise NotImplementedError
    def _call_int_bin(self, mn: str, ot: Ty, os_s: str, arg_s: str) -> str: raise NotImplementedError
    def _call_int_shift(self, mn: str, ot: Ty, os_s: str, arg_s: str) -> str: raise NotImplementedError
    def _call_to_endian_bytes(self, mn: str, ot: Ty, os_s: str) -> str: raise NotImplementedError
    def _call_from_endian_bytes(self, mn: str, int_kind: str, arg_s: str) -> str: raise NotImplementedError
    def _call_float_bits(self, flt_kind: str, os_s: str) -> str: raise NotImplementedError
    def _call_float_from_bits(self, flt_kind: str, arg_s: str) -> str: raise NotImplementedError
    def _call_abs_int(self, ot: Ty, os_s: str) -> str: raise NotImplementedError
    def _call_pow_int(self, ot: Ty, os_s: str, arg_s: str) -> str: raise NotImplementedError
    def _call_minmax_int(self, mn: str, ot: Ty, os_s: str, arg_s: str) -> str: raise NotImplementedError
    def _emit_minmax_str(self, mn: str, os_s: str, arg_e: Expr, ot: Ty, pre: list[str]) -> str:
        a0 = self._emit_expr(arg_e, ot, pre)
        return f"std::{mn}({os_s}, {a0})"
    def _call_clamp(self, ot: Ty, os_s: str, lo_s: str, hi_s: str) -> str: raise NotImplementedError
    def _host_is_le(self) -> str: raise NotImplementedError
    def _checked_arith(self, op_name: str, ty: Ty, ls: str, rs: str) -> str: raise NotImplementedError
    def _checked_shift(self, op_name: str, ty: Ty, ls: str, rs: str) -> str: raise NotImplementedError
    def _checked_neg(self, ty: Ty, inner: str) -> str: raise NotImplementedError
    def _float_to_int(self, dst: Ty, inner: str) -> str: raise NotImplementedError
    def _str_eq_expr(self, ls: str, rs: str) -> str: return f"(({ls}) == ({rs}))"
    def _str_ne_expr(self, ls: str, rs: str) -> str: return f"(({ls}) != ({rs}))"
    def _str_cmp_expr(self, op: str, ls: str, rs: str) -> str: return f"(({ls}) {op} ({rs}))"
    def _str_concat_expr(self, ls: str, rs: str) -> str: return f"({ls} + {rs})"
    def _emit_trap_expr(self, label: str, pre: list[str], ty: Ty | None = None) -> str: raise NotImplementedError
    def _make_enum_call(self, en: str, vn: str, cargs: list[str]) -> str: raise NotImplementedError
