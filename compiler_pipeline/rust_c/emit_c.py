"""Direct ISO C11 emitter for `umig rust-c`."""
from __future__ import annotations

from .emit_common import (
    _ARITH_OP_NAMES,
    _CTRL_KINDS,
    _INT_LIMIT_NAMES,
    _PANIC_MACROS,
    Emitter,
    _escape_str,
    _is_c_enum,
    _is_mut_ref_param,
    _parse_fmt_spec,
    _unwrap_pat_ident,
)
from .interval_opt import analyze_rust_intervals
from .parser import Block, EnumDef, Expr, FnDef, Param, Pattern, StructDef
from .types import (
    TY_BOOL,
    TY_I64,
    TY_STRING,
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


class CEmitter(Emitter):
    KEYWORDS = _C_KEYWORDS
    FLOAT_METHODS = frozenset((
        "floor", "ceil", "round", "sqrt", "trunc", "fract", "recip", "hypot", "atan2",
        "log2", "log10", "ln", "exp", "sin", "cos", "tan", "powf", "powi", "to_radians", "to_degrees",
    ))
    NONE_OF = TY_I64
    EMPTY_PARAMS = "void"
    MATH_PREFIX = ""
    BOOL_NOT_SIGNBIT = True

    def __init__(self, prog: Program, *, elide_proved_checks: bool = False):
        super().__init__(prog)
        self._cur_self_is_ptr = False
        self._extra_vecs: dict[str, str] = {}
        self._extra_results: dict[str, str] = {}
        self.elide_proved_checks = elide_proved_checks
        self.elided_overflow_checks = 0
        self._proved_non_overflow: dict[str, set[int]] = analyze_rust_intervals(prog) if elide_proved_checks else {}
        self._cur_fn_key: str = ""

    # ---- Target hooks ----
    def _on_enter_fn(self, *, is_method: bool, fn: FnDef) -> None:
        self._cur_self_is_ptr = is_method and any(p.is_self and p.self_mut for p in fn.params)
        self._mut_ref_params = {
            p.pattern.name
            for p in fn.params
            if not p.is_self and p.pattern.name and _is_mut_ref_param(p)
        }
        self._cur_fn_key = f"{self._cur_self_ty}::{fn.name}" if (is_method and self._cur_self_ty) else fn.name

    def _is_proved_non_overflow(self, e: Expr) -> bool:
        return self.elide_proved_checks and id(e) in self._proved_non_overflow.get(self._cur_fn_key, ())

    def _emit_binop_maybe_elided(self, e: Expr, expected: Ty | None, pre: list[str]) -> str:
        d = e.data
        op = d["op"]
        if op in ("+", "-", "*") and self._is_proved_non_overflow(e):
            eff = self._resolve_int_eff(d["lhs"], d["rhs"], expected)
            if eff.is_int():
                ls = self._emit_expr(d["lhs"], eff, pre)
                rs = self._emit_expr(d["rhs"], eff, pre)
                self.elided_overflow_checks += 1
                return self._cast_val(self._target_ty(eff), f"(({ls}) {op} ({rs}))")
        return self._emit_binop_expr(d, expected, pre)

    def _emit_assign_maybe_elided(self, e: Expr, pre: list[str]) -> str:
        d = e.data
        op = d["op"]
        if op == "=" and d["lhs"].kind == "path" and d["lhs"].data["name"] in self._mut_ref_params:
            place = self._mut_ref_source(d["rhs"])  # `r = &mut y` moves the reference; `*r = y` writes through it
            if place is None or not self._is_place(place):
                return self._emit_trap_expr("assignment to a mutable reference", pre)
            return f"({self._lookup(d['lhs'].data['name'])[0]} = &({self._emit_expr(place, None, pre)}))"
        if op in ("+=", "-=", "*=") and d["lhs"].kind != "index" and self._is_proved_non_overflow(e):
            lt = self._infer(d["lhs"])
            if lt.is_int():
                base_op = op[:-1]
                ls = self._emit_expr(d["lhs"], None, pre)
                rs = self._emit_expr(d["rhs"], lt, pre)
                self.elided_overflow_checks += 1
                return f"({ls} = {self._cast_val(self._target_ty(lt), f'(({ls}) {base_op} ({rs}))')})"
        return self._emit_assign_expr(d, pre)

    def _param_decl(self, p: Param, name: str, pty: Ty) -> str:
        base = self._target_ty(pty)
        return f"{base}* {name}" if _is_mut_ref_param(p) else f"{base} {name}"

    def _recv_ptr(self, obj_e: Expr, os_s: str) -> str:
        if obj_e.kind == "path" and obj_e.data["name"] in self._mut_ref_params:
            return os_s
        return f"&{os_s}"

    def _recv_val(self, obj_e: Expr, os_s: str) -> str:
        if obj_e.kind == "path" and obj_e.data["name"] in self._mut_ref_params:
            return f"(*{os_s})"
        return os_s

    def _emit_index_assign(self, d: dict, pre: list[str]) -> str | None:
        lhs = d["lhs"]
        obj_e, idx_e = lhs.data["obj"], lhs.data["index"]
        ot = self._infer(obj_e)
        if ot.kind not in ("vec", "map"):
            return None
        op = d["op"]
        et = ot.args[0] if ot.args else TY_I64
        raw_obj = self._emit_expr(obj_e, None, pre)
        # Strip outer (*name) if it's a mut ref param so we pass the pointer cleanly.
        if obj_e.kind == "path" and obj_e.data["name"] in self._mut_ref_params:
            ptr_name = self._lookup(obj_e.data["name"])[0]
            val_expr = f"(*{ptr_name})"
        else:
            ptr_name = f"&{raw_obj}"
            val_expr = raw_obj
        idx_s = self._emit_expr(idx_e, None, pre)
        if ot.kind == "map":
            vt = ot.args[1] if len(ot.args) > 1 else TY_I64
            rs = self._emit_expr(d["rhs"], vt, pre)
            return f"{self._c_ty(ot)}_insert({ptr_name}, {idx_s}, {rs})"
        vty = self._c_ty(ot)
        if op == "=":
            rs = self._emit_expr(d["rhs"], et, pre)
            return f"{vty}_set({ptr_name}, (size_t)({idx_s}), {rs})"
        idx_tmp = self._fresh_tmp("_idx")
        pre.append(f"size_t {idx_tmp} = (size_t)({idx_s});")
        cur = f"{vty}_get({val_expr}, {idx_tmp})"
        base_op = op[:-1]
        rs = self._emit_expr(d["rhs"], et if et.is_int() else None, pre)
        if base_op in _ARITH_OP_NAMES and et.is_int():
            new_val = self._checked_arith(_ARITH_OP_NAMES[base_op], et, cur, rs)
        elif base_op in ("<<", ">>") and et.is_int():
            new_val = self._checked_shift("shl" if base_op == "<<" else "shr", et, cur, rs)
        else:
            new_val = f"(({cur}) {base_op} ({rs}))"
        return f"{vty}_set({ptr_name}, {idx_tmp}, {new_val})"

    def _vec_name_for(self, elem_ty: Ty) -> str:
        if elem_ty.kind in _C_VEC_MAP:
            return _C_VEC_MAP[elem_ty.kind]
        if elem_ty.kind in ("struct", "enum") and elem_ty.name:
            name = f"UmigVec_{self._ident(elem_ty.name)}"
            self._extra_vecs[name] = self._ident(elem_ty.name)
            return name
        return "UmigVecI64"

    def _res_name_for(self, ok_ty: Ty) -> str:
        if ok_ty.kind in _C_RES_MAP:
            return _C_RES_MAP[ok_ty.kind]
        c_ok = self._target_ty(ok_ty)
        safe = c_ok.replace("*", "Ptr").replace(" ", "_")
        name = f"UmigRes_{safe}"
        self._extra_results[name] = c_ok
        return name

    def _target_ty(self, ty: Ty) -> str:
        if ty.kind in _C_INT_MAP:
            return _C_INT_MAP[ty.kind]
        if ty.kind in ("unit", "never"):
            return "void"
        if ty.kind in ("str", "string"):
            return "UmigStr"
        if ty.kind == "vec":
            return self._vec_name_for(ty.args[0] if ty.args else TY_I64)
        if ty.kind == "option":
            return _C_OPT_MAP.get(ty.args[0].kind if ty.args else "i64", "UmigOptI64")
        if ty.kind == "result":
            return self._res_name_for(ty.args[0] if ty.args else TY_I64)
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
            return self._ident(ty.name)
        return "int64_t"

    _c_ty = _target_ty

    def _self_param_decl(self, tname: str, is_mut: bool, name: str) -> str:
        return f"{self._ident(tname)}* {name}" if is_mut else f"{self._ident(tname)} {name}"

    def _emit_fn_body(self, blk: Block, lines: list[str], *, return_tail: bool) -> None:
        self._emit_block(blk, lines, "    ", return_tail=return_tail)

    def _cast_val(self, ty_s: str, val_s: str) -> str:
        return f"(({ty_s})({val_s}))"

    def _float_const(self, which: str) -> str:
        return {"inf": "INFINITY", "neg_inf": "(-INFINITY)", "nan": "NAN"}[which]

    def _int_limit(self, kind: str, bound: str) -> str:
        lo, hi, _ = _INT_LIMIT_NAMES[kind]
        return lo if bound == "MIN" else hi

    def _str_lit_expr(self, text: str) -> str:
        if "\0" in text:
            return f"umig_str_from_len({_escape_str(text)}, {len(text.encode('utf-8'))})"
        return f"umig_str_new({_escape_str(text)})"

    def _pat_enum_unit(self, en: str, vn: str, is_c_enum: bool, scrut: str) -> str:
        if is_c_enum:
            return f"({scrut} == {self._ident(en)}__{self._ident(vn)})"
        return f"({scrut}.tag == {self._ident(en)}Tag__{self._ident(vn)})"

    def _pat_str_eq(self, scrut: str, text: str) -> str:
        return f"umig_str_eq({scrut}, {self._str_lit_expr(text)})"

    def _pat_opt_has(self, scrut: str) -> str:
        return f"{scrut}.is_some"

    def _pat_opt_val(self, scrut: str) -> str:
        return f"{scrut}.val"

    def _pat_res_ok_check(self, scrut: str) -> str:
        return f"{scrut}.is_ok"

    def _pat_res_err_check(self, scrut: str) -> str:
        return f"(!{scrut}.is_ok)"

    def _pat_res_ok_val(self, scrut: str) -> str:
        return f"{scrut}.ok"

    def _pat_res_err_val(self, scrut: str) -> str:
        return f"{scrut}.err"

    def _call_int_unary(self, mn: str, ot: Ty, os_s: str) -> str:
        return f"umig_{mn}_{ot.c_int_suffix()}({os_s})"

    def _call_int_bin(self, mn: str, ot: Ty, os_s: str, arg_s: str) -> str:
        return f"umig_{mn}_{ot.c_int_suffix()}({os_s}, {arg_s})"

    def _call_int_shift(self, mn: str, ot: Ty, os_s: str, arg_s: str) -> str:
        return f"umig_{mn}_{ot.c_int_suffix()}({os_s}, (uint32_t)({arg_s}))"

    def _call_to_endian_bytes(self, mn: str, ot: Ty, os_s: str) -> str:
        ut = {"i16": "u16", "u16": "u16", "i32": "u32", "u32": "u32", "i64": "u64", "u64": "u64"}.get(ot.c_int_suffix(), "u32")
        return f"umig_{mn}_{ut}(({self._c_ty(Ty(ut))})({os_s}))"

    def _call_from_endian_bytes(self, mn: str, int_kind: str, arg_s: str) -> str:
        return f"umig_{mn}_{int_kind}({arg_s})"

    def _call_float_bits(self, flt_kind: str, os_s: str) -> str:
        return f"umig_{flt_kind}_to_bits({os_s})"

    def _call_float_from_bits(self, flt_kind: str, arg_s: str) -> str:
        return f"umig_{flt_kind}_from_bits({arg_s})"

    def _call_abs_int(self, ot: Ty, os_s: str) -> str:
        return f"umig_abs_{ot.c_int_suffix()}({os_s})"

    def _call_pow_int(self, ot: Ty, os_s: str, arg_s: str) -> str:
        return f"umig_pow_{ot.c_int_suffix()}({os_s}, (uint32_t)({arg_s}))"

    def _call_minmax_int(self, mn: str, ot: Ty, os_s: str, arg_s: str) -> str:
        return f"umig_{mn}_{ot.c_int_suffix()}({os_s}, {arg_s})"

    def _emit_minmax_str(self, mn: str, os_s: str, arg_e: Expr, ot: Ty, pre: list[str]) -> str:
        t1 = self._fresh_tmp("_sa")
        pre.append(f"UmigStr {t1} = {os_s};")
        a0 = self._emit_expr(arg_e, ot, pre)
        t2 = self._fresh_tmp("_sb")
        pre.append(f"UmigStr {t2} = {a0};")
        return f"umig_str_{mn}({t1}, {t2})"

    def _call_clamp(self, ot: Ty, os_s: str, lo_s: str, hi_s: str) -> str:
        return f"umig_clamp_{ot.c_int_suffix()}({os_s}, {lo_s}, {hi_s})"

    def _host_is_le(self) -> str:
        return "umig_host_is_le()"

    def _checked_arith(self, op_name: str, ty: Ty, ls: str, rs: str) -> str:
        return f"umig_{op_name}_{ty.c_int_suffix()}({ls}, {rs})"

    def _checked_shift(self, op_name: str, ty: Ty, ls: str, rs: str) -> str:
        return f"umig_{op_name}_{ty.c_int_suffix()}({ls}, (uint32_t)({rs}))"

    def _checked_neg(self, ty: Ty, inner: str) -> str:
        return f"umig_neg_{ty.c_int_suffix()}({inner})"

    def _float_to_int(self, dst: Ty, inner: str) -> str:
        return f"umig_f64_to_{dst.kind}((double)({inner}))"

    def _str_eq_expr(self, ls: str, rs: str) -> str:
        return f"umig_str_eq({ls}, {rs})"

    def _str_ne_expr(self, ls: str, rs: str) -> str:
        return f"(!umig_str_eq({ls}, {rs}))"

    def _str_cmp_expr(self, op: str, ls: str, rs: str) -> str:
        return f"(umig_str_cmp({ls}, {rs}) {op} 0)"

    def _str_concat_expr(self, ls: str, rs: str) -> str:
        return f"umig_str_concat({ls}, {rs})"

    def _emit_trap_expr(self, label: str, pre: list[str], ty: Ty | None = None) -> str:
        pre.append(f"umig_trap({_escape_str(label)});")
        if ty is not None and ty.kind not in ("unknown", "unit", "never"):
            cty = self._target_ty(ty)
            tmp = self._fresh_tmp("_trv")
            pre.append(f"{cty} {tmp}; memset(&{tmp}, 0, sizeof({tmp}));")
            return tmp
        return "0"

    def _make_enum_call(self, en: str, vn: str, cargs: list[str]) -> str:
        return f"{self._ident(en)}__make_{self._ident(vn)}({', '.join(cargs)})"

    def _infer_method(self, ot: Ty, mn: str, d: dict) -> Ty:
        if mn == "split":
            return Ty("vec", args=(TY_STRING,))
        if mn == "collect":
            return ot if ot.kind == "vec" else Ty("vec", args=(TY_STRING,))
        return super()._infer_method(ot, mn, d)

    # ---- Top-level emission ----
    def emit(self) -> tuple[str, str]:
        # Pre-pass headers & bodies so dynamically registered UmigVec_*/UmigRes_* macros are declared before prototypes.
        hdr = ["#ifndef UMIG_MIGRATED_H", "#define UMIG_MIGRATED_H", '#include "umig_rust_rt.h"', ""]
        src = ['#include "migrated.h"', ""]
        for sdef in self.prog.structs.values():
            hdr.extend(self._emit_struct_def(sdef))
        for edef in self.prog.enums.values():
            hdr.extend(self._emit_enum_def(edef))
        for c in self.prog.consts:
            cty = self._c_ty(self.prog.resolve_ty(c.ty))
            if c.value.kind in ("int", "float", "bool", "char"):
                pre: list[str] = []
                val = self._emit_expr(c.value, self.prog.resolve_ty(c.ty), pre)
                hdr.append(f"static const {cty} {self._ident(c.name)} = {val};")
        if self.prog.consts:
            hdr.append("")
        protos: list[str] = []
        for fname, fn in self.prog.functions.items():
            if "::" not in fname and fn.body is not None and fname != "main":
                protos.append(self._emit_fn_sig(fn) + ";")
        for (tname, _), fn in self.prog.methods.items():
            if fn.body is not None:
                protos.append(self._emit_method_sig(tname, fn) + ";")
        for (tname, _), fn in self.prog.methods.items():
            if fn.body is not None:
                src.extend(self._emit_method_def(tname, fn))
                src.append("")
        for fname, fn in self.prog.functions.items():
            if "::" not in fname and fn.body is not None:
                src.extend(self._emit_fn_def(fn))
                src.append("")
        for vname, elem_c in self._extra_vecs.items():
            hdr.append(f"UMIG_VEC_DECL({vname}, {elem_c})")
        for rname, ok_c in self._extra_results.items():
            hdr.append(f"UMIG_RES_DECL({rname}, {ok_c}, UmigStr)")
        if self._extra_vecs or self._extra_results:
            hdr.append("")
        hdr.extend(protos)
        hdr.extend(["", "#endif /* UMIG_MIGRATED_H */", ""])
        return "\n".join(hdr), "\n".join(src)

    def _emit_struct_def(self, sdef: StructDef) -> list[str]:
        nm = self._ident(sdef.name)
        lines = [f"typedef struct {nm} {{"]
        if not sdef.fields:
            lines.append("    uint8_t _unit;")
        for f in sdef.fields:
            lines.append(f"    {self._c_ty(self.prog.resolve_ty(f.ty))} {self._ident(f.name)};")
        lines.extend([f"}} {nm};", ""])
        return lines

    def _emit_enum_def(self, edef: EnumDef) -> list[str]:
        nm = self._ident(edef.name)
        if _is_c_enum(edef):
            lines = [f"typedef enum {nm} {{"]
            nxt = 0
            for v in edef.variants:
                if v.discriminant is not None and v.discriminant.kind == "int":
                    nxt = int(v.discriminant.data["value"])
                lines.append(f"    {nm}__{self._ident(v.name)} = {nxt},")
                nxt += 1
            lines.extend([f"}} {nm};", ""])
            return lines
        lines = [f"typedef enum {nm}Tag {{"]
        for i, v in enumerate(edef.variants):
            lines.append(f"    {nm}Tag__{self._ident(v.name)} = {i},")
        lines.extend([f"}} {nm}Tag;", f"typedef struct {nm} {{", f"    {nm}Tag tag;"])
        for v in edef.variants:
            vn = self._ident(v.name)
            if v.kind == "tuple":
                for i, tt in enumerate(v.tuple_types):
                    lines.append(f"    {self._c_ty(self.prog.resolve_ty(tt))} {vn}_{i};")
            elif v.kind == "struct":
                for sf in v.struct_fields:
                    lines.append(f"    {self._c_ty(self.prog.resolve_ty(sf.ty))} {vn}_{self._ident(sf.name)};")
        lines.append(f"}} {nm};")
        for v in edef.variants:
            vn = self._ident(v.name)
            if v.kind == "unit":
                lines.append(f"static inline {nm} {nm}__make_{vn}(void) {{ {nm} r; memset(&r, 0, sizeof(r)); r.tag = {nm}Tag__{vn}; return r; }}")
            elif v.kind == "tuple":
                args = [f"{self._c_ty(self.prog.resolve_ty(tt))} p{i}" for i, tt in enumerate(v.tuple_types)]
                assigns = "; ".join(f"r.{vn}_{i} = p{i}" for i in range(len(v.tuple_types)))
                lines.append(f"static inline {nm} {nm}__make_{vn}({', '.join(args)}) {{ {nm} r; memset(&r, 0, sizeof(r)); r.tag = {nm}Tag__{vn}; {assigns}; return r; }}")
            elif v.kind == "struct":
                args = [f"{self._c_ty(self.prog.resolve_ty(sf.ty))} {self._ident(sf.name)}" for sf in v.struct_fields]
                assigns = "; ".join(f"r.{vn}_{self._ident(sf.name)} = {self._ident(sf.name)}" for sf in v.struct_fields)
                lines.append(f"static inline {nm} {nm}__make_{vn}({', '.join(args)}) {{ {nm} r; memset(&r, 0, sizeof(r)); r.tag = {nm}Tag__{vn}; {assigns}; return r; }}")
        lines.append("")
        return lines

    # ---- Statements & Blocks ----
    def _flush_pre(self, pre: list[str], out: list[str], indent: str) -> None:
        for ps in pre:
            out.append(f"{indent}{ps}")

    def _emit_block(self, blk: Block, out: list[str], indent: str, return_tail: bool, target_var: str | None = None, target_ty: Ty | None = None) -> None:
        self._push_scope()
        for stmt in blk.stmts:
            if stmt.kind == "let":
                self._emit_let(stmt.data, out, indent, blk=blk)
            elif stmt.kind in ("semi", "expr"):
                e: Expr = stmt.data["expr"]
                if e.kind in _CTRL_KINDS:
                    self._emit_ctrl(e, out, indent)
                elif e.kind == "return":
                    pre = []
                    rv = e.data["value"]
                    ex = self._emit_expr(rv, self._cur_fn_ret, pre) if rv else ""
                    self._flush_pre(pre, out, indent)
                    out.append(f"{indent}return {ex};" if rv else f"{indent}return;")
                elif e.kind in ("break", "continue"):
                    out.append(f"{indent}{e.kind};")
                elif e.kind == "block":
                    out.append(f"{indent}{{")
                    self._emit_block(e.data["block"], out, indent + "    ", False)
                    out.append(f"{indent}}}")
                else:
                    pre: list[str] = []
                    ex = self._emit_expr(e, None, pre)
                    self._flush_pre(pre, out, indent)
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
                    self._flush_pre(pre, out, indent)
                    out.append(f"{indent}{target_var} = {ex};")
            elif return_tail:
                if t.kind == "return":
                    pre = []
                    rv = t.data["value"]
                    ex = self._emit_expr(rv, self._cur_fn_ret, pre) if rv else ""
                    self._flush_pre(pre, out, indent)
                    out.append(f"{indent}return {ex};" if rv else f"{indent}return;")
                elif t.kind == "if":
                    self._emit_if_return(t, out, indent)
                elif t.kind == "match":
                    self._emit_match_return(t, out, indent)
                elif t.kind == "macro" and t.data["name"] in _PANIC_MACROS:
                    pre = []
                    ex = self._emit_expr(t, None, pre)
                    self._flush_pre(pre, out, indent)
                    out.append(f"{indent}{ex};")
                else:
                    pre = []
                    ex = self._emit_expr(t, self._cur_fn_ret, pre)
                    self._flush_pre(pre, out, indent)
                    out.append(f"{indent}return {ex};")
            elif t.kind in _CTRL_KINDS:
                self._emit_ctrl(t, out, indent)
            elif t.kind == "return":
                pre = []
                rv = t.data["value"]
                ex = self._emit_expr(rv, self._cur_fn_ret, pre) if rv else ""
                self._flush_pre(pre, out, indent)
                out.append(f"{indent}return {ex};" if rv else f"{indent}return;")
            elif t.kind in ("break", "continue"):
                out.append(f"{indent}{t.kind};")
            else:
                pre = []
                ex = self._emit_expr(t, None, pre)
                self._flush_pre(pre, out, indent)
                if ex:
                    out.append(f"{indent}{ex};")
        self._pop_scope()

    def _emit_let(self, data: dict, out: list[str], indent: str, *, blk: Block | None = None) -> None:
        pat: Pattern = data["pattern"]
        tref, init = data["ty"], data["init"]
        ann_ty = self.prog.resolve_ty(tref) if tref is not None else TY_UNKNOWN
        if (
            ann_ty.kind == "unknown"
            and blk is not None
            and pat.kind == "ident"
            and init is not None
            and init.kind == "call"
            and init.data["callee"].kind == "path"
            and init.data["callee"].data["name"] == "Vec::new"
        ):
            if elem_ty := self._infer_local_vec_elem(blk, pat.name):
                ann_ty = Ty("vec", args=(elem_ty,))
        inf_ty = self._infer(init) if init is not None else TY_UNKNOWN
        eff_ty = ann_ty if ann_ty.kind != "unknown" else inf_ty
        if pat.kind == "wild" or (pat.kind == "ident" and pat.name == "_"):
            if init is not None:
                pre: list[str] = []
                ex = self._emit_expr(init, None, pre)
                self._flush_pre(pre, out, indent)
                if ex:
                    out.append(f"{indent}(void)({ex});")
            return
        if pat.kind == "ident" and (place := self._mut_ref_source(init)) is not None:
            pre = []
            use_ty = eff_ty if eff_ty.kind != "unknown" else TY_I64
            if self._is_place(place):
                target = f"&({self._emit_expr(place, None, pre)})"
            else:
                target = f"&{self._emit_trap_expr('mutable reference to a temporary or an element', pre, use_ty)}"
            self._flush_pre(pre, out, indent)
            out.append(f"{indent}{self._c_ty(use_ty)}* {self._bind(pat.name, use_ty)} = {target};")
            self._mut_ref_params.add(pat.name)
            return
        if pat.kind == "ident":
            use_ty = eff_ty if eff_ty.kind != "unknown" else TY_I64
            cty = self._c_ty(use_ty)
            vname = self._bind(pat.name, use_ty)
            if init is None:
                out.append(f"{indent}{cty} {vname}; memset(&{vname}, 0, sizeof({vname}));")
            elif init.kind == "try":
                inner_e: Expr = init.data["expr"]
                it = self._infer(inner_e)
                pre = []
                iv = self._emit_expr(inner_e, None, pre)
                self._flush_pre(pre, out, indent)
                tmp = self._fresh_tmp("_try")
                out.append(f"{indent}{self._c_ty(it)} {tmp} = {iv};")
                if self._cur_fn_ret.kind == "result":
                    out.append(f"{indent}if (!{tmp}.is_ok) return {self._c_ty(self._cur_fn_ret)}_err({tmp}.err);")
                    out.append(f"{indent}{cty} {vname} = {tmp}.ok;")
                elif self._cur_fn_ret.kind == "option":
                    out.append(f"{indent}if (!{tmp}.is_some) return {self._c_ty(self._cur_fn_ret)}_none();")
                    out.append(f"{indent}{cty} {vname} = {tmp}.val;")
                else:
                    out.append(f"{indent}if (!{tmp}.is_ok) umig_panic({tmp}.err.data);")
                    out.append(f"{indent}{cty} {vname} = {tmp}.ok;")
            elif init.kind in ("if", "match", "block"):
                out.append(f"{indent}{cty} {vname};")
                out.append(f"{indent}memset(&{vname}, 0, sizeof({vname}));")
                self._emit_ctrl_val(init, vname, use_ty, out, indent)
            else:
                pre = []
                val = self._emit_expr(init, eff_ty if eff_ty.kind != "unknown" else None, pre)
                self._flush_pre(pre, out, indent)
                out.append(f"{indent}{cty} {vname} = {val};")

    def _emit_match_arms(self, d: dict, out: list[str], indent: str, *, mode: str, dst: str = "", dst_ty: Ty = TY_I64) -> None:
        sty = self._infer(d["scrut"])
        pre: list[str] = []
        sv = self._emit_expr(d["scrut"], None, pre)
        self._flush_pre(pre, out, indent)
        tmp = self._fresh_tmp("_m")
        matched_var = self._fresh_tmp("_matched")
        out.append(f"{indent}{{ {self._c_ty(sty)} {tmp} = {sv}; bool {matched_var} = false;")
        for arm in d["arms"]:
            cond, binds = self._emit_pat_common(arm.pattern, tmp, sty)
            out.append(f"{indent}if (!{matched_var} && ({cond})) {{")
            self._push_scope()
            for bn, be, bty in binds:
                cn = self._bind(bn, bty)
                out.append(f"{indent}    {self._c_ty(bty)} {cn} = {be};")
            g_indent = indent + "    "
            if arm.guard is not None:
                gp: list[str] = []
                g_expr = self._emit_expr(arm.guard, TY_BOOL, gp)
                self._flush_pre(gp, out, g_indent)
                out.append(f"{g_indent}if ({g_expr}) {{")
                g_indent += "    "
            out.append(f"{g_indent}{matched_var} = true;")
            if arm.body.kind == "block":
                self._emit_block(
                    arm.body.data["block"], out, g_indent,
                    return_tail=(mode == "return"),
                    target_var=dst if mode == "val" else None,
                    target_ty=dst_ty if mode == "val" else None,
                )
            elif mode == "return":
                pre2: list[str] = []
                if arm.body.kind == "macro" and arm.body.data["name"] in _PANIC_MACROS:
                    ex = self._emit_expr(arm.body, None, pre2)
                    self._flush_pre(pre2, out, g_indent)
                    out.append(f"{g_indent}{ex};")
                else:
                    ex = self._emit_expr(arm.body, self._cur_fn_ret, pre2)
                    self._flush_pre(pre2, out, g_indent)
                    out.append(f"{g_indent}return {ex};")
            elif mode == "val":
                pre2 = []
                ex = self._emit_expr(arm.body, dst_ty, pre2)
                self._flush_pre(pre2, out, g_indent)
                out.append(f"{g_indent}{dst} = {ex};")
            elif arm.body.kind in _CTRL_KINDS:
                self._emit_ctrl(arm.body, out, g_indent)
            else:
                pre2 = []
                ex = self._emit_expr(arm.body, None, pre2)
                self._flush_pre(pre2, out, g_indent)
                if ex:
                    out.append(f"{g_indent}{ex};")
            if arm.guard is not None:
                out.append(f"{indent}    }}")
            self._pop_scope()
            out.append(f"{indent}}}")
        if mode == "return":
            out.append(f'{indent}if (!{matched_var}) umig_panic("non-exhaustive match");')
        out.append(f"{indent}}}")

    def _emit_if_return(self, e: Expr, out: list[str], indent: str) -> None:
        d = e.data
        pre: list[str] = []
        cond = self._emit_expr(d["cond"], TY_BOOL, pre)
        self._flush_pre(pre, out, indent)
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
                self._flush_pre(pre2, out, indent + "    ")
                out.append(f"{indent}    return {ev};")
        out.append(f"{indent}}}")

    def _emit_match_return(self, e: Expr, out: list[str], indent: str) -> None:
        self._emit_match_arms(e.data, out, indent, mode="return")

    def _emit_ctrl_val(self, e: Expr, dst: str, dst_ty: Ty, out: list[str], indent: str) -> None:
        if e.kind == "block":
            self._emit_block(e.data["block"], out, indent, False, target_var=dst, target_ty=dst_ty)
            return
        if e.kind == "if":
            d = e.data
            pre: list[str] = []
            cond = self._emit_expr(d["cond"], TY_BOOL, pre)
            self._flush_pre(pre, out, indent)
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
            self._emit_match_arms(e.data, out, indent, mode="val", dst=dst, dst_ty=dst_ty)
            return
        pre = []
        ex = self._emit_expr(e, dst_ty, pre)
        self._flush_pre(pre, out, indent)
        out.append(f"{indent}{dst} = {ex};")

    def _emit_ctrl(self, e: Expr, out: list[str], indent: str) -> None:
        k, d = e.kind, e.data
        if k == "if":
            pre: list[str] = []
            cond = self._emit_expr(d["cond"], TY_BOOL, pre)
            self._flush_pre(pre, out, indent)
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
        elif k == "if_let":
            sty = self._infer(d["scrut"])
            pre = []
            sv = self._emit_expr(d["scrut"], None, pre)
            self._flush_pre(pre, out, indent)
            tmp = self._fresh_tmp("_ifl")
            cond, binds = self._emit_pat_common(d["pattern"], tmp, sty)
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
        elif k == "while":
            pre = []
            cond = self._emit_expr(d["cond"], TY_BOOL, pre)
            self._flush_pre(pre, out, indent)
            out.append(f"{indent}while ({cond}) {{")
            self._emit_block(d["body"], out, indent + "    ", False)
            out.append(f"{indent}}}")
        elif k == "while_let":
            sty = self._infer(d["scrut"])
            tmp = self._fresh_tmp("_wl")
            out.append(f"{indent}while (true) {{")
            pre = []
            sv = self._emit_expr(d["scrut"], None, pre)
            self._flush_pre(pre, out, indent + "    ")
            out.append(f"{indent}    {self._c_ty(sty)} {tmp} = {sv};")
            cond, binds = self._emit_pat_common(d["pattern"], tmp, sty)
            out.append(f"{indent}    if (!({cond})) break;")
            self._push_scope()
            for bn, be, bty in binds:
                cn = self._bind(bn, bty)
                out.append(f"{indent}    {self._c_ty(bty)} {cn} = {be};")
            self._emit_block(d["body"], out, indent + "    ", False)
            self._pop_scope()
            out.append(f"{indent}}}")
        elif k == "loop":
            out.append(f"{indent}while (true) {{")
            self._emit_block(d["body"], out, indent + "    ", False)
            out.append(f"{indent}}}")
        elif k == "for":
            it, pat = d["iter"], d["pattern"]
            self._push_scope()
            if it.kind == "range":
                pre = []
                rty = self._range_ty(it)
                cty = self._c_ty(rty)
                lo = self._emit_expr(it.data["start"], rty, pre) if it.data["start"] else "0"
                hi = self._emit_expr(it.data["end"], rty, pre) if it.data["end"] else "0"
                self._flush_pre(pre, out, indent)
                vn = self._bind(pat.name, rty) if pat.kind == "ident" else self._fresh_tmp("_i")
                end_t = self._fresh_tmp("_end")
                out.append(f"{indent}{{ {cty} {end_t} = {hi};")
                if it.data["inclusive"]:  # stop before the step that would pass the type's largest value
                    more = self._fresh_tmp("_more")
                    out.append(f"{indent}{cty} {vn} = {lo};")
                    out.append(f"{indent}for (bool {more} = {vn} <= {end_t}; {more}; {more} = {vn} < {end_t}, {vn} = ({cty})({vn} + {more})) {{")
                else:
                    out.append(f"{indent}for ({cty} {vn} = {lo}; {vn} < {end_t}; ++{vn}) {{")
                self._emit_block(d["body"], out, indent + "    ", False)
                out.append(f"{indent}}} }}")
            elif (
                it.kind == "method"
                and it.data["name"] == "step_by"
                and it.data["obj"].kind == "range"
                and len(it.data["args"]) == 1
            ):
                rng = it.data["obj"]
                pre = []
                rty = self._range_ty(rng)
                cty = self._c_ty(rty)
                lo = self._emit_expr(rng.data["start"], rty, pre) if rng.data["start"] else "0"
                hi = self._emit_expr(rng.data["end"], rty, pre) if rng.data["end"] else "0"
                step_s = self._emit_expr(it.data["args"][0], TY_USIZE, pre)
                self._flush_pre(pre, out, indent)
                inc = bool(rng.data["inclusive"])
                cmp_op = "<=" if inc else "<"
                done_op = "<" if inc else "<="
                raw_name = _unwrap_pat_ident(pat)
                vn = self._bind(raw_name, rty) if raw_name is not None else self._fresh_tmp("_i")
                cur_t = self._fresh_tmp("_cur")
                end_t = self._fresh_tmp("_end")
                step_t = self._fresh_tmp("_step")
                done_t = self._fresh_tmp("_done")
                out.append(f"{indent}{{ {cty} {cur_t} = {lo}; {cty} {end_t} = {hi}; size_t {step_t} = (size_t)({step_s});")
                out.append(f'{indent}if ({step_t} == 0) umig_trap("step_by(0)");')
                out.append(
                    f"{indent}for (bool {done_t} = !({cur_t} {cmp_op} {end_t}); !{done_t}; "
                    f"{done_t} = (((uint64_t){end_t} - (uint64_t){cur_t}) {done_op} (uint64_t){step_t}), "
                    f"{cur_t} = {done_t} ? {cur_t} : ({cty})((uint64_t){cur_t} + (uint64_t){step_t})) {{"
                )
                out.append(f"{indent}    {cty} {vn} = {cur_t};")
                self._emit_block(d["body"], out, indent + "    ", False)
                out.append(f"{indent}}} }}")
            elif (
                it.kind == "method"
                and it.data["name"] in ("values", "keys")
                and not it.data["args"]
                and self._infer(it.data["obj"]).kind == "map"
            ):
                map_e = it.data["obj"]
                map_ty = self._infer(map_e)
                is_vals = it.data["name"] == "values"
                et = (map_ty.args[1] if len(map_ty.args) > 1 else TY_I64) if is_vals else (map_ty.args[0] if map_ty.args else TY_STRING)
                field = "val" if is_vals else "key"
                pre = []
                mv = self._emit_expr(map_e, None, pre)
                self._flush_pre(pre, out, indent)
                tmp, idx_t = self._fresh_tmp("_map"), self._fresh_tmp("_idx")
                raw_name = _unwrap_pat_ident(pat)
                vn = self._bind(raw_name, et) if raw_name is not None else self._fresh_tmp("_el")
                out.append(f"{indent}{{ {self._c_ty(map_ty)} {tmp} = {mv};")
                out.append(f"{indent}for (size_t {idx_t} = 0; {idx_t} < {tmp}.len; ++{idx_t}) {{")
                out.append(f"{indent}    {self._c_ty(et)} {vn} = {tmp}.entries[{idx_t}].{field};")
                self._emit_block(d["body"], out, indent + "    ", False)
                out.append(f"{indent}}} }}")
            else:
                it_ty = self._infer(it)
                et = it_ty.args[0] if it_ty.args else TY_I64
                pre = []
                iv = self._emit_expr(it, None, pre)
                self._flush_pre(pre, out, indent)
                tmp, idx_t = self._fresh_tmp("_vec"), self._fresh_tmp("_idx")
                raw_name = _unwrap_pat_ident(pat)
                vn = self._bind(raw_name, et) if raw_name is not None else self._fresh_tmp("_el")
                out.append(f"{indent}{{ {self._c_ty(it_ty)} {tmp} = {iv};")
                out.append(f"{indent}for (size_t {idx_t} = 0; {idx_t} < {tmp}.len; ++{idx_t}) {{")
                out.append(f"{indent}    {self._c_ty(et)} {vn} = {tmp}.data[{idx_t}];")
                self._emit_block(d["body"], out, indent + "    ", False)
                out.append(f"{indent}}} }}")
            self._pop_scope()
        elif k == "match":
            self._emit_match_arms(d, out, indent, mode="stmt")

    # ---- Expressions ----
    def _emit_expr(self, e: Expr, expected: Ty | None = None, pre: list[str] | None = None) -> str:
        pre = [] if pre is None else pre
        k, d = e.kind, e.data
        if k == "int":
            ty = expected if (expected and expected.is_int()) else self._infer(e)
            suf = d.get("suffix") or ""
            if suf in ("i8", "i16", "i32", "i64", "isize", "u8", "u16", "u32", "u64", "usize"):
                ty = Ty(suf)
            return self._fmt_int_lit(int(d["value"]), ty)
        if k == "float":
            v = float(d["value"])
            return f"((float){v!r})" if ((expected and expected.kind == "f32") or d.get("suffix") == "f32") else repr(v)
        if k == "bool":
            return "true" if d["value"] else "false"
        if k == "char":
            cv = d["value"]
            return f"((uint32_t){cv if isinstance(cv, int) else ord(cv)}u)"
        if k == "str":
            return self._str_lit_expr(d["value"])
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
            if found := self._lookup(nm):
                return f"(*{found[0]})" if nm in self._mut_ref_params else found[0]
            if "::" in nm:
                en, vn = nm.split("::")[-2], nm.split("::")[-1]
                if en in self.prog.enums:
                    if _is_c_enum(self.prog.enums[en]):
                        return f"{self._ident(en)}__{self._ident(vn)}"
                    return f"{self._ident(en)}__make_{self._ident(vn)}()"
                if cexpr := self._const_path_expr(nm):
                    return cexpr
            return self._ident(nm.split("::")[-1])
        if k == "ref" and d.get("mutable"):
            return self._emit_trap_expr("mutable reference used as a value", pre, self._infer(e))
        if k in ("ref", "deref"):
            return self._emit_expr(d["expr"], expected, pre)
        if k == "cast":
            return self._emit_cast_expr(d, pre)
        if k == "unop":
            return self._emit_unop_expr(d, expected, pre)
        if k == "binop":
            return self._emit_binop_maybe_elided(e, expected, pre)
        if k == "assign":
            return self._emit_assign_maybe_elided(e, pre)
        if k == "field":
            obj_e = d["obj"]
            sep = "->" if (obj_e.kind == "path" and obj_e.data["name"] == "self" and self._cur_self_is_ptr) else "."
            return f"{self._emit_expr(obj_e, None, pre)}{sep}{self._ident(d['name'])}"
        if k == "tuple_field":
            return f"{self._emit_expr(d['obj'], None, pre)}._{d['index']}"
        if k == "index":
            ot = self._infer(d["obj"])
            if d["index"].kind == "range":
                self.prog.traps["op:slice"] = "unmapped slice indexing"
                return self._emit_trap_expr("unmapped slice indexing", pre, ot)
            os_s, idx_s = self._emit_expr(d["obj"], None, pre), self._emit_expr(d["index"], None, pre)
            if ot.kind == "map":
                return f"{self._c_ty(ot)}_at({os_s}, {idx_s})"
            return f"{self._c_ty(ot)}_get({os_s}, (size_t)({idx_s}))"
        if k == "struct_lit":
            return self._emit_struct_lit(d, pre)
        if k == "macro":
            return self._emit_macro(d, pre, expected)
        if k == "call":
            return self._emit_call(d, expected, pre)
        if k == "method":
            return self._emit_method(d, expected, pre)
        if k == "array":
            et = expected.args[0] if (expected and expected.args) else (self._infer(d["elems"][0]) if d["elems"] else TY_I64)
            vty = self._vec_name_for(et)
            tmp = self._fresh_tmp("_vec")
            pre.append(f"{vty} {tmp} = {vty}_new();")
            for x in d["elems"]:
                pre.append(f"{vty}_push(&{tmp}, {self._emit_expr(x, et, pre)});")
            return tmp
        if k == "array_repeat":
            return self._emit_vec_repeat(d["value"], d["count"], expected.args[0] if (expected and expected.args) else self._infer(d["value"]), pre)
        if k == "try":
            it = self._infer(d["expr"])
            tmp = self._fresh_tmp("_try")
            pre.append(f"{self._c_ty(it)} {tmp} = {self._emit_expr(d['expr'], None, pre)};")
            if self._cur_fn_ret.kind == "result":
                pre.append(f"if (!{tmp}.is_ok) return {self._c_ty(self._cur_fn_ret)}_err({tmp}.err);")
            elif self._cur_fn_ret.kind == "option":
                pre.append(f"if (!{tmp}.is_some) return {self._c_ty(self._cur_fn_ret)}_none();")
                return f"{tmp}.val"
            else:
                pre.append(f"if (!{tmp}.is_ok) umig_panic({tmp}.err.data);")
            return f"{tmp}.ok"
        if k in ("if", "match", "block"):
            rt = expected if (expected and expected.kind not in ("unknown", "unit")) else self._infer(e)
            tmp = self._fresh_tmp("_v")
            pre.append(f"{self._c_ty(rt)} {tmp}; memset(&{tmp}, 0, sizeof({tmp}));")
            self._emit_ctrl_val(e, tmp, rt, pre, "")
            return tmp
        return "0"

    def _emit_vec_repeat(self, val_e: Expr, cnt_e: Expr, et: Ty, pre: list[str]) -> str:
        vty = self._vec_name_for(et)
        tmp = self._fresh_tmp("_vec")
        val_s, cnt_s = self._emit_expr(val_e, et, pre), self._emit_expr(cnt_e, TY_USIZE, pre)
        ri, rn = self._fresh_tmp("_ri"), self._fresh_tmp("_rn")
        pre.append(f"{vty} {tmp} = {vty}_new();")
        body: list[str] = []
        item = self._emit_clone(val_s, et, body)
        pre.append(f"for (size_t {ri} = 0, {rn} = (size_t)({cnt_s}); {ri} < {rn}; ++{ri}) {{ {' '.join(body)} {vty}_push(&{tmp}, {item}); }}")
        return tmp

    def _emit_struct_lit(self, d: dict, pre: list[str]) -> str:
        nm = d["name"]
        short = nm.split("::")[-1]
        if "::" in nm and nm.split("::")[0] in self.prog.enums:
            en = nm.split("::")[0]
            vdef = next((v for v in self.prog.enums[en].variants if v.name == short), None)
            if vdef:
                fmap = dict(d["fields"])
                args = [self._emit_expr(fmap[sf.name], self.prog.resolve_ty(sf.ty), pre) for sf in vdef.struct_fields]
                return f"{self._ident(en)}__make_{self._ident(short)}({', '.join(args)})"
        sdef = self.prog.structs.get(short)
        tmp = self._fresh_tmp("_st")
        if d["base"]:
            pre.append(f"{self._ident(short)} {tmp} = {self._emit_expr(d['base'], None, pre)};")
        else:
            pre.append(f"{self._ident(short)} {tmp}; memset(&{tmp}, 0, sizeof({tmp}));")
        for fn, fv in d["fields"]:
            fty = next((self.prog.resolve_ty(sf.ty) for sf in sdef.fields if sf.name == fn), None) if sdef else None
            pre.append(f"{tmp}.{self._ident(fn)} = {self._emit_expr(fv, fty, pre)};")
        return tmp

    def _emit_call(self, d: dict, expected: Ty | None, pre: list[str]) -> str:
        c, args = d["callee"], d["args"]
        if c.kind != "path":
            return "0"
        nm = c.data["name"]
        if shared := self._emit_call_shared(nm, args, expected, pre):
            return shared
        if nm == "Some":
            et = expected.args[0] if (expected and expected.kind == "option" and expected.args) else (self._infer(args[0]) if args else TY_I64)
            return f"{_C_OPT_MAP.get(et.kind, 'UmigOptI64')}_some({self._emit_expr(args[0], et, pre)})"
        if nm == "Ok":
            ot = expected.args[0] if (expected and expected.kind == "result" and expected.args) else (self._infer(args[0]) if args else TY_I64)
            return f"{self._res_name_for(ot)}_ok({self._emit_expr(args[0], ot, pre)})"
        if nm == "Err":
            ot = expected.args[0] if (expected and expected.kind == "result" and expected.args) else TY_I64
            return f"{self._res_name_for(ot)}_err({self._emit_expr(args[0], TY_STRING, pre)})"
        if nm == "String::from":
            return f"umig_str_clone({self._emit_expr(args[0], None, pre)})" if args else "umig_str_empty()"
        if nm == "String::new":
            return "umig_str_empty()"
        if nm in ("str::from_utf8", "std::str::from_utf8", "core::str::from_utf8"):
            self.prog.traps[nm] = f"unmapped call {nm}"
            return f"UmigResStr_err(umig_str_new({_escape_str(nm)}))"
        if nm == "Vec::new":
            et = expected.args[0] if (expected and expected.kind == "vec" and expected.args) else TY_I64
            return f"{self._vec_name_for(et)}_new()"
        if nm in ("HashMap::new", "BTreeMap::new", "std::collections::HashMap::new", "std::collections::BTreeMap::new"):
            return f"{self._c_ty(expected) if (expected and expected.kind == 'map') else 'UmigMapStrI64'}_new()"
        short = nm.split("::")[-1]
        sig = self._fn_sigs.get(nm, self._fn_sigs.get(short, ([], TY_UNIT)))[0]
        fn_def = self.prog.functions.get(nm) or self.prog.functions.get(short)
        cargs = []
        for i, a in enumerate(args):
            pty = sig[i] if i < len(sig) else None
            if fn_def and i < len(fn_def.params) and _is_mut_ref_param(fn_def.params[i]):
                if a.kind == "ref":
                    inner = a.data["expr"]
                    if inner.kind == "path" and inner.data["name"] in self._mut_ref_params:
                        cargs.append(self._lookup(inner.data["name"])[0])
                    else:
                        cargs.append(f"&({self._emit_expr(inner, pty, pre)})")
                elif a.kind == "path" and a.data["name"] in self._mut_ref_params:
                    cargs.append(self._lookup(a.data["name"])[0])
                else:
                    cargs.append(f"&({self._emit_expr(a, pty, pre)})")
            else:
                cargs.append(self._emit_expr(a, pty, pre))
        return f"{self._ident(short)}({', '.join(cargs)})"

    def _owns_heap(self, ty: Ty) -> bool:
        if ty.kind == "struct":
            return any(self._owns_heap(fty) for _, fty in self._clone_fields(ty))
        return ty.kind in ("string", "vec", "map", "set", "enum") or any(self._owns_heap(a) for a in ty.args)

    def _clone_fields(self, ty: Ty) -> list[tuple[str, Ty]]:
        fields = self.prog.structs[ty.name].fields
        return [(f.name, self.prog.resolve_ty(f.ty)) for f in fields]

    def _emit_clone(self, val: str, ty: Ty, pre: list[str]) -> str:
        """A copy that shares no buffer with ``val``: a push to one must not move the other's data."""
        if ty.is_str_like():
            return f"umig_str_clone({val})"
        if ty.kind == "enum" and _is_c_enum(self.prog.enums[ty.name]) or not self._owns_heap(ty):
            return val
        tmp, src, i = self._fresh_tmp("_cl"), self._fresh_tmp("_src"), self._fresh_tmp("_ci")
        cty = self._c_ty(ty)
        if ty.kind == "vec":
            body: list[str] = []
            item = self._emit_clone(f"{src}.data[{i}]", ty.args[0], body)
            pre.append(f"{cty} {src} = {val}; {cty} {tmp} = {cty}_new();")
            pre.append(f"for (size_t {i} = 0; {i} < {src}.len; ++{i}) {{ {' '.join(body)} {cty}_push(&{tmp}, {item}); }}")
            return tmp
        if ty.kind == "map":
            body = []
            key = self._emit_clone(f"{src}.entries[{i}].key", ty.args[0], body)
            item = self._emit_clone(f"{src}.entries[{i}].val", ty.args[1], body)
            pre.append(f"{cty} {src} = {val}; {cty} {tmp} = {cty}_new();")
            pre.append(f"for (size_t {i} = 0; {i} < {src}.len; ++{i}) {{ {' '.join(body)} (void){cty}_insert(&{tmp}, {key}, {item}); }}")
            return tmp
        if ty.kind == "option":
            body = []
            item = self._emit_clone(f"{tmp}.val", ty.args[0], body)
            pre.append(f"{cty} {tmp} = {val}; if ({tmp}.is_some) {{ {' '.join(body)} {tmp}.val = {item}; }}")
            return tmp
        if ty.kind == "struct":
            pre.append(f"{cty} {tmp} = {val};")
            for name, fty in self._clone_fields(ty):
                if self._owns_heap(fty):
                    at = f"{tmp}.{self._ident(name)}"
                    pre.append(f"{at} = {self._emit_clone(at, fty, pre)};")
            return tmp
        return self._emit_trap_expr(f"clone of {ty.kind}", pre, ty)

    def _emit_method(self, d: dict, expected: Ty | None, pre: list[str]) -> str:
        obj_e, mn, args = d["obj"], d["name"], d["args"]
        ot = self._infer(obj_e)
        os_s = self._emit_expr(obj_e, None, pre)
        if num := self._emit_numeric_method(mn, ot, os_s, args, pre):
            return num
        # Resolve user-defined struct/enum methods before container helpers so names like
        # .insert() / .get() / .remove() on user types never dispatch to Vec/Map helpers.
        if ot.kind in ("struct", "enum") and (ot.name, mn) in self.prog.methods:
            mfn = self.prog.methods[(ot.name, mn)]
            recv = f"&{os_s}" if any(p.is_self and p.self_mut for p in mfn.params) else os_s
            sig = [self.prog.resolve_ty(p.ty) for p in mfn.params if not p.is_self]
            cargs = [self._emit_expr(a, sig[i] if i < len(sig) else None, pre) for i, a in enumerate(args)]
            return f"{self._ident(ot.name)}__M__{self._ident(mn)}({', '.join([recv, *cargs])})"
        if mn in ("to_string", "to_owned"):
            return self._fmt_single_arg(obj_e, "", pre)
        if mn in ("clone", "cloned"):
            return self._emit_clone(os_s, ot, pre)
        if mn in ("as_str", "copied", "collect"):
            return os_s
        if mn == "as_bytes":
            return f"umig_str_as_bytes({os_s})"
        if mn in ("is_ascii_digit", "is_ascii_alphabetic", "is_ascii_alphanumeric", "is_ascii_whitespace"):
            return f"umig_u8_{mn}((uint8_t)({os_s}))"
        if mn in ("trim", "trim_start", "trim_end", "to_uppercase", "to_lowercase"):
            return f"umig_str_{mn}({os_s})"
        if mn in ("strip_prefix", "strip_suffix", "starts_with", "ends_with", "split"):
            return f"umig_str_{mn}({os_s}, {self._emit_expr(args[0], None, pre)})"
        if mn == "find":
            return f"umig_str_find_opt({os_s}, {self._emit_expr(args[0], None, pre)})"
        if mn == "join":
            return f"umig_vec_str_join({os_s}, {self._emit_expr(args[0], None, pre)})"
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
            return f"umig_str_parse_{'f64' if dst.is_float() else 'bool' if dst.kind == 'bool' else 'i64'}({os_s})"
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
            return f"{self._c_ty(ot)}_unwrap_or({os_s}, {self._emit_expr(args[0], ot.args[0] if ot.args else None, pre)})"
        if mn == "expect":
            return f"{self._c_ty(ot)}_expect({os_s}, {self._emit_expr(args[0], None, pre)})"
        if mn == "len":
            return f"({os_s}).len"
        if mn == "is_empty":
            return f"(({os_s}).len == 0)"
        if mn == "push":
            if ot.is_str_like():
                return f"umig_str_push_char({self._recv_ptr(obj_e, os_s)}, (uint32_t)({self._emit_expr(args[0], None, pre)}))"
            ptr_expr = self._lookup(obj_e.data["name"])[0] if (obj_e.kind == "path" and obj_e.data["name"] in self._mut_ref_params) else f"&{os_s}"
            return f"{self._c_ty(ot)}_push({ptr_expr}, {self._emit_expr(args[0], ot.args[0] if ot.args else None, pre)})"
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
        if mn in ("dedup", "sort", "reverse", "clear"):
            return f"{self._c_ty(ot)}_{mn}(&{os_s})"
        if mn in ("extend", "copy_from_slice") and ot.kind == "vec":
            return f"{self._c_ty(ot)}_{mn}(&{os_s}, {self._emit_expr(args[0], None, pre)})"
        if mn == "map_err":
            self.prog.traps["method:map_err"] = "unmapped method .map_err()"
            return self._emit_trap_expr("unmapped method .map_err()", pre, ot)
        self.prog.traps[f"method:{mn}"] = f"unmapped method .{mn}()"
        return self._emit_trap_expr(f"unmapped method .{mn}()", pre, expected)

    # ---- Format & Macros ----
    def _fmt_single_arg(self, expr: Expr, spec: str, pre: list[str]) -> str:
        val, ty = self._emit_expr(expr, None, pre), self._infer(expr)
        fill, align, zero_pad, width, prec, kind = _parse_fmt_spec(spec)
        if kind == "x":
            return f"umig_fmt_hex_padded((uint64_t)({val}), {width}, false, {'true' if zero_pad else 'false'})"
        if kind == "X":
            return f"umig_fmt_hex_padded((uint64_t)({val}), {width}, true, {'true' if zero_pad else 'false'})"
        if kind == "o":
            return f"umig_fmt_oct_padded((uint64_t)({val}), {width}, {'true' if zero_pad else 'false'})"
        if kind == "b":
            raw = f"umig_fmt_bin((uint64_t)({val}))"
            return f"umig_fmt_pad({raw}, {width}, '{'0' if zero_pad else fill}', '{align}')" if width > 0 else raw
        if kind == "f" and prec is not None:
            raw = f"umig_fmt_f64_prec((double)({val}), {prec})"
            return f"umig_fmt_pad({raw}, {width}, '{fill}', '{align}')" if width > 0 else raw
        if kind == "?" and ty.is_str_like():
            return f"umig_fmt_debug_str({val})"
        if ty.kind == "bool":
            raw = f"umig_fmt_bool({val})"
            return f"umig_fmt_pad({raw}, {width}, '{fill}', '{align}')" if width > 0 else raw
        if ty.kind == "char":
            raw = f"umig_fmt_char((uint32_t)({val}))"
            return f"umig_fmt_pad({raw}, {width}, '{fill}', '{align}')" if width > 0 else raw
        if ty.is_str_like():
            raw = f"umig_fmt_str({val})"
            return f"umig_fmt_pad({raw}, {width}, '{fill}', '{align}')" if width > 0 else raw
        if ty.is_float():
            raw = f"umig_fmt_f32({val})" if ty.kind == "f32" else f"umig_fmt_f64({val})"
            return f"umig_fmt_pad({raw}, {width}, '{fill}', '{align}')" if width > 0 else raw
        if ty.is_unsigned():
            return f"umig_fmt_u64_padded((uint64_t)({val}), {width}, {'true' if zero_pad else 'false'})"
        return f"umig_fmt_i64_padded((int64_t)({val}), {width}, {'true' if zero_pad else 'false'})"

    def _emit_fmt(self, args: list[Expr], pre: list[str]) -> str:
        parts = self._format_parts(args, pre)
        if not parts:
            return "umig_str_empty()"
        return parts[0] if len(parts) == 1 else f"umig_fmt_join({len(parts)}, {', '.join(parts)})"

    def _emit_macro(self, d: dict, pre: list[str], expected: Ty | None = None) -> str:
        mn, args = d["name"], d.get("args") or []
        vec_elem = expected.args[0] if expected and expected.kind == "vec" and expected.args else None
        if mn in ("println", "print", "eprintln"):
            return f"umig_{mn}_str({self._emit_fmt(args, pre)})"
        if mn == "format":
            return self._emit_fmt(args, pre)
        if mn == "vec":
            et = vec_elem or (self._infer(args[0]) if args else TY_I64)
            vty = self._vec_name_for(et)
            tmp = self._fresh_tmp("_vec")
            pre.append(f"{vty} {tmp} = {vty}_new();")
            for a in args:
                pre.append(f"{vty}_push(&{tmp}, {self._emit_expr(a, et, pre)});")
            return tmp
        if mn == "vec_repeat":
            return self._emit_vec_repeat(args[0], args[1], vec_elem or self._infer(args[0]), pre)
        if mn == "assert":
            cond = self._emit_expr(args[0], TY_BOOL, pre)
            msg = self._emit_fmt(args[1:], pre) if len(args) > 1 else 'umig_str_new("assertion failed")'
            pre.append(f"if (!({cond})) umig_panic(({msg}).data);")
            return ""
        if mn == "assert_eq":
            a_t, b_t = self._infer(args[0]), self._infer(args[1])
            eff = a_t if a_t.is_int() else (b_t if b_t.is_int() else None)
            a_s, b_s = self._emit_expr(args[0], eff, pre), self._emit_expr(args[1], eff, pre)
            cmp = f"umig_str_eq({a_s}, {b_s})" if (a_t.is_str_like() or b_t.is_str_like()) else f"(({a_s}) == ({b_s}))"
            pre.append(f'if (!({cmp})) umig_panic("assertion failed: left != right");')
            return ""
        if mn in _PANIC_MACROS:
            msg = self._emit_fmt(args, pre) if args else f'umig_str_new("{mn}")'
            pre.append(f"umig_panic(({msg}).data);")
            return "0"
        if mn == "matches":
            target: Expr = d["target"]
            tt = self._infer(target)
            tmp = self._fresh_tmp("_mt")
            pre.append(f"{self._c_ty(tt)} {tmp} = {self._emit_expr(target, None, pre)};")
            cond, _ = self._emit_pat_common(d["pattern"], tmp, tt)
            return f"({cond})"
        self.prog.traps[f"macro:{mn}!"] = f"unmapped macro {mn}!"
        return self._emit_trap_expr(f"unmapped macro {mn}!", pre)
