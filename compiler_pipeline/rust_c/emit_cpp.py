"""Direct C++17 emitter for `umig rust-cpp`."""
from __future__ import annotations

from .emit_common import (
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
from .parser import Block, EnumDef, Expr, FnDef, MatchArm, Param, Pattern, StructDef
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

_CPP_INT_MAP = {
    "i8": "std::int8_t", "i16": "std::int16_t", "i32": "std::int32_t", "i64": "std::int64_t",
    "isize": "std::ptrdiff_t", "u8": "std::uint8_t", "u16": "std::uint16_t", "u32": "std::uint32_t",
    "u64": "std::uint64_t", "usize": "std::size_t", "f32": "float", "f64": "double",
    "bool": "bool", "char": "char32_t",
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
_CPP_ARITH_NAMES = {"add": "add_checked", "sub": "sub_checked", "mul": "mul_checked", "div": "div_checked", "rem": "rem_checked"}


class CppEmitter(Emitter):
    KEYWORDS = _CPP_KEYWORDS
    FLOAT_METHODS = frozenset(("sqrt", "floor", "ceil", "round", "abs", "sin", "cos", "tan", "ln", "exp", "powf", "powi"))
    INDEXED = ("vec", "array")
    EMPTY_PARAMS = ""
    MATH_PREFIX = "std::"
    BOOL_NOT_SIGNBIT = False

    def __init__(self, prog: Program, *, elide_proved_checks: bool = False):
        super().__init__(prog)
        self.elide_proved_checks = elide_proved_checks
        self.elided_overflow_checks = 0
        self._proved_non_overflow: dict[str, set[int]] = analyze_rust_intervals(prog) if elide_proved_checks else {}
        self._cur_fn_key: str = ""

    # ---- Target hooks ----
    def _on_enter_fn(self, *, is_method: bool, fn: FnDef) -> None:
        self._cur_fn_key = f"{self._cur_self_ty}::{fn.name}" if (is_method and self._cur_self_ty) else fn.name
        self._mut_ref_params = {p.pattern.name for p in fn.params if not p.is_self and p.pattern.name and _is_mut_ref_param(p)}
        self._closure_depth = 0
        self._leaves_early = False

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
        if op in ("+=", "-=", "*=") and d["lhs"].kind != "index" and self._is_proved_non_overflow(e):
            lt = self._infer(d["lhs"])
            if lt.is_int():
                base_op = op[:-1]
                ls = self._emit_expr(d["lhs"], None, pre)
                rs = self._emit_expr(d["rhs"], lt, pre)
                self.elided_overflow_checks += 1
                return f"({ls} = {self._cast_val(self._target_ty(lt), f'(({ls}) {base_op} ({rs}))')})"
        return self._emit_assign_expr(d, pre)
    def _target_ty(self, ty: Ty) -> str:
        if ty.kind in _CPP_INT_MAP:
            return _CPP_INT_MAP[ty.kind]
        if ty.kind in ("unit", "never"):
            return "void"
        if ty.kind in ("str", "string"):
            return "std::string"
        if ty.kind in ("vec", "array"):
            return f"std::vector<{self._cpp_ty(ty.args[0]) if ty.args else 'std::int64_t'}>"
        if ty.kind == "option":
            return f"std::optional<{self._cpp_ty(ty.args[0]) if ty.args else 'std::int64_t'}>"
        if ty.kind == "result":
            ok = self._cpp_ty(ty.args[0]) if ty.args else "std::int64_t"
            err = self._cpp_ty(ty.args[1]) if len(ty.args) > 1 else "std::string"
            return f"umig_rs::Result<{ok}, {err}>"
        if ty.kind == "map":
            k = self._cpp_ty(ty.args[0]) if ty.args else "std::string"
            v = self._cpp_ty(ty.args[1]) if len(ty.args) > 1 else "std::int64_t"
            return f"std::map<{k}, {v}>"
        if ty.kind == "set":
            return f"std::set<{self._cpp_ty(ty.args[0]) if ty.args else 'std::int64_t'}>"
        if ty.kind == "tuple":
            return "void" if not ty.args else f"std::tuple<{', '.join(self._cpp_ty(a) for a in ty.args)}>"
        if ty.kind in ("struct", "enum"):
            return self._ident(ty.name)
        return "std::int64_t"

    _cpp_ty = _target_ty

    def _self_param_decl(self, tname: str, is_mut: bool, name: str) -> str:
        return f"{'' if is_mut else 'const '}{self._ident(tname)}& {name}"

    def _param_decl(self, p: Param, name: str, pty: Ty) -> str:
        base = self._target_ty(pty)
        return f"{base}& {name}" if _is_mut_ref_param(p) else f"{base} {name}"

    def _emit_fn_body(self, blk: Block, lines: list[str], *, return_tail: bool) -> None:
        body: list[str] = []
        self._emit_block_body(blk, body, indent="    ", return_tail=return_tail)
        if self._leaves_early:  # `?` inside an expression returns from the function, not from its lambda
            ret = self._cpp_ty(self._cur_fn_ret)
            body = ["    try {", *(f"    {ln}" for ln in body), f"    }} catch (umig_rs::EarlyReturn<{ret}> &early) {{ return std::move(early.value); }}"]
        lines += body

    def _cast_val(self, ty_s: str, val_s: str) -> str:
        return f"static_cast<{ty_s}>({val_s})"

    def _float_const(self, which: str) -> str:
        return {
            "inf": "std::numeric_limits<double>::infinity()",
            "neg_inf": "(-std::numeric_limits<double>::infinity())",
            "nan": "std::numeric_limits<double>::quiet_NaN()",
        }[which]

    def _int_limit(self, kind: str, bound: str) -> str:
        _, _, cpp_ty = _INT_LIMIT_NAMES[kind]
        return f"std::numeric_limits<{cpp_ty}>::{'min' if bound == 'MIN' else 'max'}()"

    def _str_lit_expr(self, text: str) -> str:
        if "\0" in text:
            return f"std::string({_escape_str(text)}, {len(text.encode('utf-8'))})"
        return f"std::string({_escape_str(text)})"

    def _pat_enum_unit(self, en: str, vn: str, is_c_enum: bool, scrut: str) -> str:
        sep = "::" if is_c_enum else "::Tag::"
        return f"({scrut}{'.tag' if not is_c_enum else ''} == {self._ident(en)}{sep}{self._ident(vn)})"

    def _pat_str_eq(self, scrut: str, text: str) -> str:
        return f"({scrut} == {self._str_lit_expr(text) if chr(0) in text else _escape_str(text)})"

    def _pat_tuple_get(self, scrut: str, idx: int) -> str:
        return f"std::get<{idx}>({scrut})"

    def _pat_opt_has(self, scrut: str) -> str:
        return f"({scrut}).has_value()"

    def _pat_opt_val(self, scrut: str) -> str:
        return f"(*({scrut}))"

    def _pat_res_ok_check(self, scrut: str) -> str:
        return f"({scrut}).is_ok()"

    def _pat_res_err_check(self, scrut: str) -> str:
        return f"({scrut}).is_err()"

    def _pat_res_ok_val(self, scrut: str) -> str:
        return f"(({scrut}).ok_val)"

    def _pat_res_err_val(self, scrut: str) -> str:
        return f"(({scrut}).err_val)"

    def _call_int_unary(self, mn: str, ot: Ty, os_s: str) -> str:
        return f"umig_rs::{mn}<{self._cpp_ty(ot if ot.is_int() else TY_I64)}>({os_s})"

    def _call_int_bin(self, mn: str, ot: Ty, os_s: str, arg_s: str) -> str:
        return f"umig_rs::{mn}<{self._cpp_ty(ot if ot.is_int() else TY_I64)}>({os_s}, {arg_s})"

    def _call_int_shift(self, mn: str, ot: Ty, os_s: str, arg_s: str) -> str:
        return f"umig_rs::{mn}<{self._cpp_ty(ot if ot.is_int() else TY_I64)}>({os_s}, static_cast<std::uint32_t>({arg_s}))"

    def _call_to_endian_bytes(self, mn: str, ot: Ty, os_s: str) -> str:
        return f"umig_rs::{mn}<{self._cpp_ty(ot)}>({os_s})"

    def _call_from_endian_bytes(self, mn: str, int_kind: str, arg_s: str) -> str:
        return f"umig_rs::{mn}<{self._cpp_ty(Ty(int_kind))}>({arg_s})"

    def _call_float_bits(self, flt_kind: str, os_s: str) -> str:
        return f"umig_rs::{flt_kind}_to_bits({os_s})"

    def _call_float_from_bits(self, flt_kind: str, arg_s: str) -> str:
        return f"umig_rs::{flt_kind}_from_bits({arg_s})"

    def _call_abs_int(self, ot: Ty, os_s: str) -> str:
        return f"umig_rs::abs_checked<{self._cpp_ty(ot)}>({os_s})"

    def _call_pow_int(self, ot: Ty, os_s: str, arg_s: str) -> str:
        return f"umig_rs::pow_int<{self._cpp_ty(ot)}>({os_s}, static_cast<std::uint32_t>({arg_s}))"

    def _call_minmax_int(self, mn: str, ot: Ty, os_s: str, arg_s: str) -> str:
        return f"std::{mn}({os_s}, {arg_s})"

    def _emit_minmax_str(self, mn: str, os_s: str, arg_e: Expr, ot: Ty, pre: list[str]) -> str:
        a0 = self._emit_expr(arg_e, ot, pre)
        t1 = self._fresh_tmp("_sa")
        t2 = self._fresh_tmp("_sb")
        return f"([&]() -> std::string {{ std::string {t1} = {os_s}; std::string {t2} = {a0}; return std::{mn}({t1}, {t2}); }}())"

    def _call_clamp(self, ot: Ty, os_s: str, lo_s: str, hi_s: str) -> str:
        return f"umig_rs::clamp({os_s}, {lo_s}, {hi_s})"

    def _host_is_le(self) -> str:
        return "umig_rs::host_is_le()"

    def _checked_arith(self, op_name: str, ty: Ty, ls: str, rs: str) -> str:
        return f"umig_rs::{_CPP_ARITH_NAMES[op_name]}<{self._cpp_ty(ty)}>({ls}, {rs})"

    def _checked_shift(self, op_name: str, ty: Ty, ls: str, rs: str) -> str:
        return f"umig_rs::{op_name}_checked<{self._cpp_ty(ty)}>({ls}, static_cast<std::uint32_t>({rs}))"

    def _checked_neg(self, ty: Ty, inner: str) -> str:
        return f"umig_rs::neg_checked<{self._cpp_ty(ty)}>({inner})"

    def _float_to_int(self, dst: Ty, inner: str) -> str:
        return f"umig_rs::float_to_int<{self._cpp_ty(dst)}>({inner})"

    def _emit_trap_expr(self, label: str, pre: list[str], ty: Ty | None = None) -> str:
        cpp_ty = self._cpp_ty(ty) if (ty is not None and ty.kind not in ("unknown", "unit", "never")) else "std::int64_t"
        return f"umig_rs::trap_val<{cpp_ty}>({_escape_str(label)})"

    def _make_enum_call(self, en: str, vn: str, cargs: list[str]) -> str:
        return f"{self._ident(en)}::make_{self._ident(vn)}({', '.join(cargs)})"

    # ---- C++-specific inference ----
    def _infer(self, e: Expr) -> Ty:
        k, d = e.kind, e.data
        if k == "tuple":
            return Ty("tuple", args=tuple(self._infer(x) for x in d["elems"]))
        if k == "tuple_field":
            ot, idx = self._infer(d["obj"]), d["index"]
            if ot.kind == "tuple" and idx < len(ot.args):
                return ot.args[idx]
            if ot.kind == "struct" and ot.name in self.prog.structs and idx < len(self.prog.structs[ot.name].fields):
                return self.prog.resolve_ty(self.prog.structs[ot.name].fields[idx].ty)
            return TY_UNKNOWN
        if k == "call" and d["callee"].kind == "path" and d["callee"].data["name"] in ("HashSet::new", "BTreeSet::new"):
            return Ty("set", args=(TY_I64,))
        return super()._infer(e)

    def _infer_method(self, ot: Ty, mn: str, d: dict) -> Ty:
        if mn == "unwrap_err" and ot.kind == "result" and len(ot.args) > 1:
            return ot.args[1]
        if mn == "get" and ot.kind == "vec" and ot.args:
            return Ty("option", args=(ot.args[0],))
        if mn == "sum":
            if targs := d.get("targs"):
                return self.prog.resolve_ty(targs[0])
            return ot.args[0] if ot.args else TY_I64
        if mn == "collect":
            return Ty("vec", args=(TY_I64,))
        return super()._infer_method(ot, mn, d)

    # ---- Top-level emission ----
    def emit(self) -> tuple[str, str]:
        hpp = ["#ifndef UMIG_MIGRATED_HPP", "#define UMIG_MIGRATED_HPP", '#include "umig_rust_rt.hpp"', ""]
        cpp = ['#include "migrated.hpp"', ""]
        for name in self.prog.structs:
            hpp.append(f"struct {self._ident(name)};")
        for name, edef in self.prog.enums.items():
            hpp.append(f"enum class {self._ident(name)} : std::int64_t;" if _is_c_enum(edef) else f"struct {self._ident(name)};")
        if self.prog.structs or self.prog.enums:
            hpp.append("")
        for sdef in self.prog.structs.values():
            hpp.extend(self._emit_struct_def(sdef))
        for edef in self.prog.enums.values():
            hpp.extend(self._emit_enum_def(edef))
        for c in self.prog.consts:
            cty = self._cpp_ty(self.prog.resolve_ty(c.ty))
            qual = "" if (c.is_static and c.is_mut) else "const "
            hpp.append(f"inline {qual}{cty} {self._ident(c.name)} = {self._emit_expr(c.value, self.prog.resolve_ty(c.ty))};")
        if self.prog.consts:
            hpp.append("")
        for fname, fn in self.prog.functions.items():
            if "::" not in fname and fn.body is not None and fname != "main":
                hpp.append(self._emit_fn_sig(fn) + ";")
        for (tname, _), fn in self.prog.methods.items():
            if fn.body is not None:
                hpp.append(self._emit_method_sig(tname, fn) + ";")
        hpp.extend(["", "#endif  // UMIG_MIGRATED_HPP", ""])
        for (tname, _), fn in self.prog.methods.items():
            if fn.body is not None:
                cpp.extend(self._emit_method_def(tname, fn))
                cpp.append("")
        for fname, fn in self.prog.functions.items():
            if "::" not in fname and fn.body is not None:
                cpp.extend(self._emit_fn_def(fn))
                cpp.append("")
        return "\n".join(hpp), "\n".join(cpp)

    def _emit_struct_def(self, sdef: StructDef) -> list[str]:
        nm = self._ident(sdef.name)
        lines = [f"struct {nm} {{"]
        for f in sdef.fields:
            lines.append(f"    {self._cpp_ty(self.prog.resolve_ty(f.ty))} {self._ident(f.name)}{{}};")
        lines.append("};")
        if "PartialEq" in sdef.derives or "Eq" in sdef.derives:
            cond = " && ".join(f"a.{self._ident(f.name)} == b.{self._ident(f.name)}" for f in sdef.fields) or "true"
            lines.append(f"inline bool operator==(const {nm}& a, const {nm}& b) {{ return {cond}; }}")
            lines.append(f"inline bool operator!=(const {nm}& a, const {nm}& b) {{ return !(a == b); }}")
        lines.append("")
        return lines

    def _emit_enum_def(self, edef: EnumDef) -> list[str]:
        nm = self._ident(edef.name)
        if _is_c_enum(edef):
            lines = [f"enum class {nm} : std::int64_t {{"]
            nxt = 0
            for v in edef.variants:
                if v.discriminant is not None and v.discriminant.kind == "int":
                    nxt = int(v.discriminant.data["value"])
                lines.append(f"    {self._ident(v.name)} = {nxt},")
                nxt += 1
            lines.extend(["};", ""])
            return lines
        lines = [f"struct {nm} {{", f"    enum class Tag {{ {', '.join(self._ident(v.name) for v in edef.variants)} }};", "    Tag tag{};"]
        for v in edef.variants:
            vn = self._ident(v.name)
            if v.kind == "tuple":
                for idx, tt in enumerate(v.tuple_types):
                    lines.append(f"    {self._cpp_ty(self.prog.resolve_ty(tt))} {vn}_{idx}{{}};")
            elif v.kind == "struct":
                for sf in v.struct_fields:
                    lines.append(f"    {self._cpp_ty(self.prog.resolve_ty(sf.ty))} {vn}_{self._ident(sf.name)}{{}};")
        for v in edef.variants:
            vn = self._ident(v.name)
            if v.kind == "unit":
                lines.append(f"    static {nm} make_{vn}() {{ {nm} r; r.tag = Tag::{vn}; return r; }}")
            elif v.kind == "tuple":
                args = [f"{self._cpp_ty(self.prog.resolve_ty(tt))} p{i}" for i, tt in enumerate(v.tuple_types)]
                assigns = "; ".join(f"r.{vn}_{i} = std::move(p{i})" for i in range(len(v.tuple_types)))
                lines.append(f"    static {nm} make_{vn}({', '.join(args)}) {{ {nm} r; r.tag = Tag::{vn}; {assigns}; return r; }}")
            elif v.kind == "struct":
                args = [f"{self._cpp_ty(self.prog.resolve_ty(sf.ty))} {self._ident(sf.name)}" for sf in v.struct_fields]
                assigns = "; ".join(f"r.{vn}_{self._ident(sf.name)} = std::move({self._ident(sf.name)})" for sf in v.struct_fields)
                lines.append(f"    static {nm} make_{vn}({', '.join(args)}) {{ {nm} r; r.tag = Tag::{vn}; {assigns}; return r; }}")
        lines.extend(["};", ""])
        return lines

    # ---- Statements & Blocks ----
    def _emit_block_body(
        self,
        blk: Block,
        out: list[str],
        indent: str,
        return_tail: bool,
        ret_ty: Ty | None = None,
    ) -> None:
        eff_ret = self._cur_fn_ret if ret_ty is None else ret_ty
        self._push_scope()
        for stmt in blk.stmts:
            if stmt.kind == "let":
                self._emit_let(stmt.data, out, indent, blk=blk)
            elif stmt.kind in ("semi", "expr"):
                e: Expr = stmt.data["expr"]
                if e.kind in _CTRL_KINDS:
                    self._emit_ctrl_stmt(e, out, indent)
                elif e.kind == "block":
                    out.append(f"{indent}{{")
                    self._emit_block_body(e.data["block"], out, indent + "    ", return_tail=False)
                    out.append(f"{indent}}}")
                else:
                    out.append(f"{indent}{self._emit_expr(e)};")
        if blk.tail is not None:
            t = blk.tail
            if return_tail:
                if t.kind == "return":
                    rv = t.data["value"]
                    out.append(f"{indent}return {self._emit_expr(rv, self._cur_fn_ret)};" if rv else f"{indent}return;")
                elif t.kind == "macro" and t.data["name"] in _PANIC_MACROS:
                    out.append(f"{indent}{self._emit_expr(t)};")
                else:
                    out.append(f"{indent}return {self._emit_expr(t, eff_ret)};")
            elif t.kind in _CTRL_KINDS:
                self._emit_ctrl_stmt(t, out, indent)
            else:
                out.append(f"{indent}{self._emit_expr(t)};")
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
                val = self._emit_expr(init)
                out.append(f"{indent}{val};" if (inf_ty.kind in ("unit", "never") or "umig_rs::trap(" in val or "umig_rs::trap_val<" in val) else f"{indent}(void)({val});")
            return
        if pat.kind == "ident" and (place := self._mut_ref_source(init)) is not None:
            val = self._emit_expr(place)
            if not self._is_place(place):
                val = self._emit_trap_expr("mutable reference to a temporary or an element", [], eff_ty)
                out.append(f"{indent}{val};")
                out.append(f"{indent}{self._cpp_ty(eff_ty) if eff_ty.kind not in ('unknown', 'unit', 'never') else 'std::int64_t'} {self._bind(pat.name, eff_ty)}{{}};")
                return
            out.append(f"{indent}auto &{self._bind(pat.name, eff_ty)} = {val};")
            self._mut_ref_params.add(pat.name)
            return
        if pat.kind == "ident":
            vname = self._bind(pat.name, eff_ty)
            if init is None:
                out.append(f"{indent}{self._cpp_ty(ann_ty) if ann_ty.kind != 'unknown' else 'std::int64_t'} {vname}{{}};")
            elif init.kind == "try":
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
            else:
                val = self._emit_expr(init, ann_ty if ann_ty.kind != "unknown" else None)
                if val.startswith("umig_rs::trap(") or val.startswith("umig_rs::trap_val<"):
                    out.append(f"{indent}{val};")
                    out.append(f"{indent}{self._cpp_ty(eff_ty) if eff_ty.kind not in ('unknown', 'unit', 'never') else 'std::int64_t'} {vname}{{}};")
                elif ann_ty.kind != "unknown":
                    out.append(f"{indent}{self._cpp_ty(ann_ty)} {vname} = {val};")
                elif inf_ty.kind not in ("unknown", "unit", "never"):
                    out.append(f"{indent}{self._cpp_ty(inf_ty)} {vname} = {val};")
                else:
                    out.append(f"{indent}auto {vname} = {val};")
            return
        if pat.kind == "tuple" and init is not None:
            tmp = self._fresh_tmp("_tup")
            out.append(f"{indent}auto {tmp} = {self._emit_expr(init)};")
            for idx, sub in enumerate(pat.sub):
                if sub.kind == "ident":
                    sty = inf_ty.args[idx] if (inf_ty.kind == "tuple" and idx < len(inf_ty.args)) else TY_UNKNOWN
                    out.append(f"{indent}auto {self._bind(sub.name, sty)} = std::get<{idx}>({tmp});")
            return
        if init is not None:
            out.append(f"{indent}(void)({self._emit_expr(init)});")

    def _guard_cond(self, arm: MatchArm, cond: str, binds: list[tuple[str, str, Ty]]) -> str:
        if arm.guard is None:
            return cond
        self._push_scope()
        bds = [f"auto {self._bind(bn, bty)} = {be};" for bn, be, bty in binds]
        g_s = self._emit_expr(arm.guard, TY_BOOL)
        self._pop_scope()
        return f"({cond}) && ([&]() {{ {' '.join(bds)} return ({g_s}); }}())"

    def _emit_ctrl_stmt(self, e: Expr, out: list[str], indent: str) -> None:
        k, d = e.kind, e.data
        if k == "if":
            out.append(f"{indent}if ({self._emit_expr(d['cond'], TY_BOOL)}) {{")
            self._emit_block_body(d["then"], out, indent + "    ", return_tail=False)
            if d["else"] is not None:
                out.append(f"{indent}}} else {{")
                el = d["else"]
                if el.kind in ("if", "if_let"):
                    self._emit_ctrl_stmt(el, out, indent + "    ")
                else:
                    self._emit_block_body(el.data["block"], out, indent + "    ", return_tail=False)
            out.append(f"{indent}}}")
        elif k == "if_let":
            scrut_ty = self._infer(d["scrut"])
            tmp = self._fresh_tmp("_ifl")
            out.append(f"{indent}{{ auto {tmp} = {self._emit_expr(d['scrut'])};")
            cond, binds = self._emit_pat_common(d["pattern"], tmp, scrut_ty)
            out.append(f"{indent}if ({cond}) {{")
            self._push_scope()
            for bn, be, bty in binds:
                out.append(f"{indent}    auto {self._bind(bn, bty)} = {be};")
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
        elif k == "while":
            out.append(f"{indent}while ({self._emit_expr(d['cond'], TY_BOOL)}) {{")
            self._emit_block_body(d["body"], out, indent + "    ", return_tail=False)
            out.append(f"{indent}}}")
        elif k == "while_let":
            scrut_ty = self._infer(d["scrut"])
            tmp = self._fresh_tmp("_wl")
            out.append(f"{indent}while (true) {{")
            out.append(f"{indent}    auto {tmp} = {self._emit_expr(d['scrut'])};")
            cond, binds = self._emit_pat_common(d["pattern"], tmp, scrut_ty)
            out.append(f"{indent}    if (!({cond})) break;")
            self._push_scope()
            for bn, be, bty in binds:
                out.append(f"{indent}    auto {self._bind(bn, bty)} = {be};")
            self._emit_block_body(d["body"], out, indent + "    ", return_tail=False)
            self._pop_scope()
            out.append(f"{indent}}}")
        elif k == "loop":
            out.append(f"{indent}while (true) {{")
            self._emit_block_body(d["body"], out, indent + "    ", return_tail=False)
            out.append(f"{indent}}}")
        elif k == "for":
            it, pat = d["iter"], d["pattern"]
            self._push_scope()
            if it.kind == "range":
                rty = self._range_ty(it)
                cty = self._cpp_ty(rty)
                lo = self._emit_expr(it.data["start"], rty) if it.data["start"] else "0"
                hi = self._emit_expr(it.data["end"], rty) if it.data["end"] else "0"
                vn = self._bind(pat.name, rty) if pat.kind == "ident" else self._fresh_tmp("_i")
                end_tmp = self._fresh_tmp("_end")
                out.append(f"{indent}{{ {cty} {end_tmp} = {hi};")
                if it.data["inclusive"]:  # stop before the step that would pass the type's largest value
                    more = self._fresh_tmp("_more")
                    out.append(f"{indent}{cty} {vn} = {lo};")
                    out.append(f"{indent}for (bool {more} = {vn} <= {end_tmp}; {more}; {more} = {vn} < {end_tmp}, {vn} = static_cast<{cty}>({vn} + {more})) {{")
                else:
                    out.append(f"{indent}for ({cty} {vn} = {lo}; {vn} < {end_tmp}; ++{vn}) {{")
                self._emit_block_body(d["body"], out, indent + "    ", return_tail=False)
                out.append(f"{indent}}} }}")
            elif (
                it.kind == "method"
                and it.data["name"] == "step_by"
                and it.data["obj"].kind == "range"
                and len(it.data["args"]) == 1
            ):
                rng = it.data["obj"]
                rty = self._range_ty(rng)
                cty = self._cpp_ty(rty)
                lo = self._emit_expr(rng.data["start"], rty) if rng.data["start"] else "0"
                hi = self._emit_expr(rng.data["end"], rty) if rng.data["end"] else "0"
                step_s = self._emit_expr(it.data["args"][0], TY_USIZE)
                inc = bool(rng.data["inclusive"])
                cmp_op = "<=" if inc else "<"
                done_op = "<" if inc else "<="
                raw_name = _unwrap_pat_ident(pat)
                vn = self._bind(raw_name, rty) if raw_name is not None else self._fresh_tmp("_i")
                cur_t = self._fresh_tmp("_cur")
                end_t = self._fresh_tmp("_end")
                step_t = self._fresh_tmp("_step")
                done_t = self._fresh_tmp("_done")
                out.append(f"{indent}{{ {cty} {cur_t} = {lo}; {cty} {end_t} = {hi}; std::size_t {step_t} = static_cast<std::size_t>({step_s});")
                out.append(f'{indent}if ({step_t} == 0) umig_rs::trap("step_by(0)");')
                out.append(
                    f"{indent}for (bool {done_t} = !({cur_t} {cmp_op} {end_t}); !{done_t}; "
                    f"{done_t} = ((static_cast<std::uint64_t>({end_t}) - static_cast<std::uint64_t>({cur_t})) {done_op} static_cast<std::uint64_t>({step_t})), "
                    f"{cur_t} = {done_t} ? {cur_t} : static_cast<{cty}>(static_cast<std::uint64_t>({cur_t}) + static_cast<std::uint64_t>({step_t}))) {{"
                )
                out.append(f"{indent}    {cty} {vn} = {cur_t};")
                self._emit_block_body(d["body"], out, indent + "    ", return_tail=False)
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
                member = "second" if is_vals else "first"
                mv = self._emit_expr(map_e)
                tmp, kv_t = self._fresh_tmp("_map"), self._fresh_tmp("_kv")
                raw_name = _unwrap_pat_ident(pat)
                vn = self._bind(raw_name, et) if raw_name is not None else self._fresh_tmp("_el")
                out.append(f"{indent}{{ auto {tmp} = {mv};")
                out.append(f"{indent}for (const auto& {kv_t} : {tmp}) {{")
                out.append(f"{indent}    {self._cpp_ty(et)} {vn} = {kv_t}.{member};")
                self._emit_block_body(d["body"], out, indent + "    ", return_tail=False)
                out.append(f"{indent}}} }}")
            else:
                it_expr, it_ty = self._emit_expr(it), self._infer(it)
                elem_ty = it_ty.args[0] if it_ty.args else TY_UNKNOWN
                raw_name = _unwrap_pat_ident(pat)
                vn = self._bind(raw_name, elem_ty) if raw_name is not None else self._fresh_tmp("_el")
                out.append(f"{indent}for (auto {vn} : {it_expr}) {{")
                self._emit_block_body(d["body"], out, indent + "    ", return_tail=False)
                out.append(f"{indent}}}")
            self._pop_scope()
        elif k == "match":
            scrut_ty = self._infer(d["scrut"])
            tmp = self._fresh_tmp("_m")
            out.append(f"{indent}{{ auto {tmp} = {self._emit_expr(d['scrut'])};")
            for idx, arm in enumerate(d["arms"]):
                cond, binds = self._emit_pat_common(arm.pattern, tmp, scrut_ty)
                kw = "if" if idx == 0 else "else if"
                out.append(f"{indent}{kw} ({self._guard_cond(arm, cond, binds)}) {{")
                self._push_scope()
                for bn, be, bty in binds:
                    out.append(f"{indent}    auto {self._bind(bn, bty)} = {be};")
                if arm.body.kind == "block":
                    self._emit_block_body(arm.body.data["block"], out, indent + "    ", return_tail=False)
                elif arm.body.kind in _CTRL_KINDS:
                    self._emit_ctrl_stmt(arm.body, out, indent + "    ")
                else:
                    out.append(f"{indent}    {self._emit_expr(arm.body)};")
                self._pop_scope()
                out.append(f"{indent}}}")
            out.append(f"{indent}}}")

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
            return f"static_cast<float>({v!r})" if ((expected and expected.kind == "f32") or d.get("suffix") == "f32") else repr(v)
        if k == "bool":
            return "true" if d["value"] else "false"
        if k == "char":
            cv = d["value"]
            return f"static_cast<char32_t>({cv if isinstance(cv, int) else ord(cv)}u)"
        if k == "str":
            return self._str_lit_expr(d["value"])
        if k == "bytes":
            return f"std::vector<std::uint8_t>{{{', '.join(str(b) for b in d['value'].encode('latin-1', errors='replace'))}}}"
        if k == "unit":
            return "void()"
        if k == "path":
            nm = d["name"]
            if nm == "None":
                return f"{self._cpp_ty(expected)}(std::nullopt)" if (expected and expected.kind == "option") else "std::nullopt"
            if found := self._lookup(nm):
                return found[0]
            if "::" in nm:
                en, vn = nm.split("::")[-2], nm.split("::")[-1]
                if en in self.prog.enums:
                    if _is_c_enum(self.prog.enums[en]):
                        return f"{self._ident(en)}::{self._ident(vn)}"
                    return f"{self._ident(en)}::make_{self._ident(vn)}()"
                if cexpr := self._const_path_expr(nm):
                    return cexpr
            return self._ident(nm.split("::")[-1])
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
        if k == "tuple":
            parts = [self._emit_expr(x, expected.args[i] if (expected and expected.kind == "tuple" and i < len(expected.args)) else None) for i, x in enumerate(d["elems"])]
            return f"std::make_tuple({', '.join(parts)})"
        if k == "tuple_field":
            return f"{self._emit_expr(d['obj'])}._{d['index']}" if self._infer(d["obj"]).kind == "struct" else f"std::get<{d['index']}>({self._emit_expr(d['obj'])})"
        if k == "field":
            return f"{self._emit_expr(d['obj'])}.{self._ident(d['name'])}"
        if k == "array":
            et = expected.args[0] if (expected and expected.args) else (self._infer(d["elems"][0]) if d["elems"] else TY_I64)
            return f"std::vector<{self._cpp_ty(et)}>{{{', '.join(self._emit_expr(x, et) for x in d['elems'])}}}"
        if k == "array_repeat":
            et = expected.args[0] if (expected and expected.args) else self._infer(d["value"])
            return f"std::vector<{self._cpp_ty(et)}>(static_cast<std::size_t>({self._emit_expr(d['count'])}), {self._emit_expr(d['value'], et)})"
        if k == "index":
            ot = self._infer(d["obj"])
            os_s = self._emit_expr(d["obj"])
            idx_e = d["index"]
            if idx_e.kind == "range":
                lo_e, hi_e = idx_e.data.get("start"), idx_e.data.get("end")
                pfx = "str_slice" if ot.is_str_like() else "vec_slice"
                if lo_e is not None and hi_e is not None:
                    hi_s = self._emit_expr(hi_e)
                    if idx_e.data.get("inclusive"):
                        hi_s = f"(static_cast<std::size_t>({hi_s}) + 1u)"
                    return f"umig_rs::{pfx}({os_s}, static_cast<std::size_t>({self._emit_expr(lo_e)}), static_cast<std::size_t>({hi_s}))"
                if lo_e is not None:
                    return f"umig_rs::{pfx}_from({os_s}, static_cast<std::size_t>({self._emit_expr(lo_e)}))"
                if hi_e is not None:
                    hi_s = self._emit_expr(hi_e)
                    if idx_e.data.get("inclusive"):
                        hi_s = f"(static_cast<std::size_t>({hi_s}) + 1u)"
                    return f"umig_rs::{pfx}_to({os_s}, static_cast<std::size_t>({hi_s}))"
                return os_s
            idx_s = self._emit_expr(idx_e)
            return f"({os_s}.at({idx_s}))" if ot.kind == "map" else f"umig_rs::vec_at({os_s}, static_cast<std::size_t>({idx_s}))"
        if k == "struct_lit":
            return self._emit_struct_lit(d)
        if k == "macro":
            return self._emit_macro(d, expected)
        if k == "call":
            return self._emit_call(d, expected, pre)
        if k == "method":
            return self._emit_method(d, expected, pre)
        if k == "try":
            inner_e: Expr = d["expr"]
            it, tmp = self._infer(inner_e), self._fresh_tmp("_try")
            if it.kind == self._cur_fn_ret.kind in ("option", "result"):
                if self._closure_depth:
                    return self._emit_trap_expr("? inside a closure", [], it.args[0])
                self._leaves_early = True
                ret = self._cpp_ty(self._cur_fn_ret)
                failed, early, value = (
                    (f"!{tmp}.has_value()", f"{ret}(std::nullopt)", f"*{tmp}") if it.kind == "option"
                    else (f"{tmp}.is_err()", f"{ret}::Err({tmp}.err_val)", f"{tmp}.ok_val")
                )
                return f"([&]() {{ auto {tmp} = {self._emit_expr(inner_e)}; if ({failed}) throw umig_rs::EarlyReturn<{ret}>{{{early}}}; return {value}; }}())"
            if it.kind == "option":
                return f"{self._emit_expr(inner_e)}.value()"
            return f"([&]() {{ auto {tmp} = {self._emit_expr(inner_e)}; if ({tmp}.is_err()) umig_rs::panic({tmp}.err_val); return {tmp}.ok_val; }}())"
        if k == "closure":
            self._push_scope()
            pstrs = []
            for p in d["params"]:
                pty = self.prog.resolve_ty(p.ty)
                pname = _unwrap_pat_ident(p.pattern) or self._fresh_tmp("_arg")
                pstrs.append(f"{self._cpp_ty(pty) if pty.kind != 'unknown' else 'auto'} {self._bind(pname, pty)}")
            self._closure_depth += 1
            body_s = self._emit_expr(d["body"])
            self._closure_depth -= 1
            self._pop_scope()
            return f"[&]({', '.join(pstrs)}) {{ return {body_s}; }}"
        if k == "block":
            rty = expected if (expected and expected.kind not in ("unknown", "unit")) else self._infer(e)
            ret_annot = f" -> {self._cpp_ty(rty)}" if rty.kind not in ("unknown", "unit", "never") else ""
            buf: list[str] = []
            self._emit_block_body(d["block"], buf, indent="", return_tail=rty.kind not in ("unit", "never"), ret_ty=rty)
            return f"([&](){ret_annot} {{ {' '.join(buf)} }}())"
        if k == "if":
            rty = expected if (expected and expected.kind not in ("unknown", "unit")) else self._infer(e)
            ret_annot = f" -> {self._cpp_ty(rty)}" if rty.kind not in ("unknown", "unit", "never") else ""
            want_ret = rty.kind not in ("unit", "never")
            buf = [f"if ({self._emit_expr(d['cond'], TY_BOOL)}) {{"]
            self._emit_block_body(d["then"], buf, indent="", return_tail=want_ret, ret_ty=rty)
            buf.append("}")
            if d["else"] is not None:
                buf.append("else {")
                el = d["else"]
                if el.kind == "block":
                    self._emit_block_body(el.data["block"], buf, indent="", return_tail=want_ret, ret_ty=rty)
                elif want_ret:
                    buf.append(f"return {self._emit_expr(el, rty)};")
                else:
                    buf.append(f"{self._emit_expr(el, rty)};")
                buf.append("}")
            return f"([&](){ret_annot} {{ {' '.join(buf)} }}())"
        if k == "match":
            return self._emit_match_expr(d, expected if (expected and expected.kind not in ("unknown", "unit")) else self._infer(e))
        if k == "return":
            return f"return {self._emit_expr(d['value'], self._cur_fn_ret)}" if d["value"] else "return"
        if k in ("break", "continue") and (d.get("label") or d.get("value") is not None):
            self.prog.traps[f"expr:{k}"] = f"unmapped {k} with a label or a value"
            return self._emit_trap_expr(f"unmapped {k} with a label or a value", [])
        return k if k in ("break", "continue") else "0"

    def _emit_struct_lit(self, d: dict) -> str:
        nm = d["name"]
        short = nm.split("::")[-1]
        if "::" in nm and nm.split("::")[0] in self.prog.enums:
            en = nm.split("::")[0]
            vdef = next((v for v in self.prog.enums[en].variants if v.name == short), None)
            if vdef:
                fmap = dict(d["fields"])
                args = [self._emit_expr(fmap[sf.name], self.prog.resolve_ty(sf.ty)) for sf in vdef.struct_fields]
                return f"{self._ident(en)}::make_{self._ident(short)}({', '.join(args)})"
        sdef, tmp = self.prog.structs.get(short), self._fresh_tmp("_st")
        init = f"{self._ident(short)} {tmp} = {self._emit_expr(d['base'])};" if d["base"] else f"{self._ident(short)} {tmp}{{}};"
        assigns = [f"{tmp}.{self._ident(fn)} = {self._emit_expr(fv, next((self.prog.resolve_ty(sf.ty) for sf in sdef.fields if sf.name == fn), None) if sdef else None)};" for fn, fv in d["fields"]]
        return f"([&]() {{ {init} {' '.join(assigns)} return {tmp}; }}())"

    def _emit_match_expr(self, d: dict, rty: Ty) -> str:
        scrut_ty, tmp = self._infer(d["scrut"]), self._fresh_tmp("_m")
        ret_annot = f" -> {self._cpp_ty(rty)}" if rty.kind not in ("unknown", "unit", "never") else ""
        parts = [f"auto {tmp} = {self._emit_expr(d['scrut'])};"]
        for arm in d["arms"]:
            cond, binds = self._emit_pat_common(arm.pattern, tmp, scrut_ty)
            parts.append(f"if ({self._guard_cond(arm, cond, binds)}) {{")
            self._push_scope()
            for bn, be, bty in binds:
                parts.append(f"auto {self._bind(bn, bty)} = {be};")
            if arm.body.kind == "block":
                self._emit_block_body(arm.body.data["block"], parts, indent="", return_tail=rty.kind not in ("unit", "never"), ret_ty=rty)
            elif arm.body.kind == "macro" and arm.body.data["name"] in _PANIC_MACROS:
                parts.append(f"{self._emit_expr(arm.body)};")
            else:
                parts.append(f"return {self._emit_expr(arm.body, rty)};")
            self._pop_scope()
            parts.append("}")
        parts.append('umig_rs::panic("non-exhaustive match");')
        return f"([&](){ret_annot} {{ {' '.join(parts)} }}())"

    def _emit_call(self, d: dict, expected: Ty | None, pre: list[str]) -> str:
        c, args = d["callee"], d["args"]
        if c.kind != "path":
            return f"{self._emit_expr(c)}({', '.join(self._emit_expr(a) for a in args)})"
        nm = c.data["name"]
        if shared := self._emit_call_shared(nm, args, expected, pre):
            return shared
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
        if nm in ("str::from_utf8", "std::str::from_utf8", "core::str::from_utf8"):
            return f"umig_rs::str_from_utf8({self._emit_expr(args[0])})"
        if nm == "Vec::new":
            return f"std::vector<{self._cpp_ty(expected.args[0] if (expected and expected.args) else TY_I64)}>{{}}"
        if nm in ("HashMap::new", "BTreeMap::new", "std::collections::HashMap::new", "std::collections::BTreeMap::new"):
            kt = expected.args[0] if (expected and expected.kind == "map" and expected.args) else TY_STRING
            vt = expected.args[1] if (expected and expected.kind == "map" and len(expected.args) > 1) else TY_I64
            return f"std::map<{self._cpp_ty(kt)}, {self._cpp_ty(vt)}>{{}}"
        if nm in ("HashSet::new", "BTreeSet::new", "std::collections::HashSet::new", "std::collections::BTreeSet::new"):
            return f"std::set<{self._cpp_ty(expected.args[0] if (expected and expected.args) else TY_I64)}>{{}}"
        if "::" in nm:
            head, tail = nm.split("::")[-2], nm.split("::")[-1]
            if head == "Self" and self._cur_self_ty:
                head = self._cur_self_ty
            if head in self.prog.structs and (head, tail) not in self.prog.methods:
                sdef = self.prog.structs[head]
                cargs = [self._emit_expr(a, self.prog.resolve_ty(sdef.fields[i].ty) if i < len(sdef.fields) else None) for i, a in enumerate(args)]
                return f"{self._ident(head)}{{{', '.join(cargs)}}}"
        short = nm.split("::")[-1]
        sig = self._fn_sigs.get(nm, self._fn_sigs.get(short, ([], TY_UNIT)))[0]
        return f"{self._ident(short)}({', '.join(self._emit_expr(a, sig[i] if i < len(sig) else None) for i, a in enumerate(args))})"

    def _emit_method(self, d: dict, expected: Ty | None, pre: list[str]) -> str:
        obj_e, mn, args = d["obj"], d["name"], d["args"]
        ot = self._infer(obj_e)
        os_s = self._emit_expr(obj_e)
        if num := self._emit_numeric_method(mn, ot, os_s, args, pre):
            return num
        # Resolve user-defined struct/enum methods before container helpers so names like
        # .insert() / .get() / .remove() on user types never dispatch to Vec/Map helpers.
        if ot.kind in ("struct", "enum") and (ot.name, mn) in self.prog.methods:
            mfn = self.prog.methods[(ot.name, mn)]
            sig = [self.prog.resolve_ty(p.ty) for p in mfn.params if not p.is_self]
            return f"{self._ident(ot.name)}__M__{self._ident(mn)}({', '.join([os_s, *(self._emit_expr(a, sig[i] if i < len(sig) else None) for i, a in enumerate(args))])})"
        if mn in ("to_string", "to_owned"):
            return f"umig_rs::fmt_display({os_s})"
        if mn in ("as_str", "clone", "copied", "cloned", "iter", "into_iter", "collect"):
            return os_s
        if mn == "as_bytes":
            return f"umig_rs::str_as_bytes({os_s})"
        if mn in ("is_ascii_digit", "is_ascii_alphabetic", "is_ascii_alphanumeric", "is_ascii_whitespace"):
            return f"umig_rs::{mn}(static_cast<std::uint8_t>({os_s}))"
        if mn == "sort_by_key":
            return f"umig_rs::vec_sort_by_key({os_s}, {self._emit_expr(args[0])})"
        if mn == "map_err":
            return f"umig_rs::map_err({os_s}, {self._emit_expr(args[0])})"
        if mn in ("trim", "trim_start", "trim_end", "to_uppercase", "to_lowercase"):
            short = {"to_uppercase": "str_to_upper", "to_lowercase": "str_to_lower"}.get(mn, f"str_{mn}")
            return f"umig_rs::{short}({os_s})"
        if mn in ("strip_prefix", "strip_suffix", "starts_with", "ends_with", "find", "join", "split"):
            return f"umig_rs::str_{mn}({os_s}, {self._emit_expr(args[0])})"
        if mn == "contains":
            if ot.is_str_like():
                return f"umig_rs::str_contains({os_s}, {self._emit_expr(args[0])})"
            if ot.kind == "set":
                return f"({os_s}.count({self._emit_expr(args[0])}) > 0)"
            return f"umig_rs::vec_contains({os_s}, {self._emit_expr(args[0])})"
        if mn == "contains_key":
            return f"({os_s}.count({self._emit_expr(args[0])}) > 0)"
        if mn == "replace":
            return f"umig_rs::str_replace({os_s}, {self._emit_expr(args[0])}, {self._emit_expr(args[1])})"
        if mn == "repeat":
            return f"umig_rs::str_repeat({os_s}, static_cast<std::size_t>({self._emit_expr(args[0])}))"
        if mn == "push_str":
            return f"({os_s} += {self._emit_expr(args[0])})"
        if mn == "parse":
            targs = d.get("targs") or []
            dst = self.prog.resolve_ty(targs[0]) if targs else (expected.args[0] if (expected and expected.kind == "result" and expected.args) else TY_I64)
            return f"umig_rs::parse_{'f64' if dst.is_float() else 'bool' if dst.kind == 'bool' else 'i64'}({os_s})"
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
            a0 = self._emit_expr(args[0], ot.args[0] if ot.args else None)
            return f"({os_s}).unwrap_or({a0})" if ot.kind == "result" else f"umig_rs::opt_unwrap_or({os_s}, {a0})"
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
                vt = self._cpp_ty(ot.args[1])
                return f"([&]() {{ auto _it = {os_s}.find({self._emit_expr(args[0])}); if (_it == {os_s}.end()) return std::optional<{vt}>(std::nullopt); auto _v = _it->second; {os_s}.erase(_it); return std::optional<{vt}>(_v); }}())"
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
        if mn in ("sort", "reverse", "dedup"):
            return f"umig_rs::vec_{mn}({os_s})"
        if mn == "resize":
            return f"umig_rs::vec_resize({os_s}, static_cast<std::size_t>({self._emit_expr(args[0])}), {self._emit_expr(args[1], ot.args[0] if ot.args else None)})"
        if mn in ("extend", "copy_from_slice"):
            return f"umig_rs::vec_{mn}({os_s}, {self._emit_expr(args[0])})"
        if mn == "sum":
            targs = d.get("targs") or []
            rt = self._cpp_ty(self.prog.resolve_ty(targs[0])) if targs else "std::int64_t"
            return f"std::accumulate({os_s}.begin(), {os_s}.end(), {rt}{{0}})"
        self.prog.traps[f"method:{mn}"] = f"unmapped method .{mn}()"
        return self._emit_trap_expr(f"unmapped method .{mn}()", pre, expected)

    # ---- Macros ----
    def _emit_format_str(self, args: list[Expr]) -> str:
        parts = self._format_parts(args, [])
        return 'std::string("")' if not parts else "(" + " + ".join(parts) + ")"

    def _fmt_single_arg(self, expr: Expr, spec: str, pre: list[str]) -> str:
        val, ty = self._emit_expr(expr), self._infer(expr)
        fill, align, zero_pad, width, prec, kind = _parse_fmt_spec(spec)
        if kind == "?":
            return f"umig_rs::fmt_debug({val})"
        if kind == "x":
            return f"umig_rs::fmt_hex({val}, false, {width}, {'true' if zero_pad else 'false'})"
        if kind == "X":
            return f"umig_rs::fmt_hex({val}, true, {width}, {'true' if zero_pad else 'false'})"
        if kind == "o":
            return f"umig_rs::fmt_oct({val}, {width}, {'true' if zero_pad else 'false'})"
        if kind == "b":
            return f"umig_rs::fmt_bin({val}, {width}, {'true' if zero_pad else 'false'})"
        if kind == "f" and prec is not None:
            raw = f"umig_rs::fmt_prec(static_cast<double>({val}), {prec})"
            return f"umig_rs::fmt_pad({raw}, {width}, '{fill}', '{align}')" if width > 0 else raw
        if ty.kind == "char":
            raw = f"umig_rs::fmt_char_u32(static_cast<std::uint32_t>({val}))"
            return f"umig_rs::fmt_pad({raw}, {width}, '{fill}', '{align}')" if width > 0 else raw
        if width > 0 and (ty.is_int() or zero_pad):
            return f"umig_rs::fmt_int_spec({val}, {width}, {'true' if zero_pad else 'false'}, '{fill}', '{align}')"
        raw = f"umig_rs::fmt_display({val})"
        return f"umig_rs::fmt_pad({raw}, {width}, '{fill}', '{align}')" if width > 0 else raw

    def _emit_macro(self, d: dict, expected: Ty | None = None) -> str:
        mn, args = d["name"], d.get("args") or []
        vec_elem = expected.args[0] if expected and expected.kind == "vec" and expected.args else None
        if mn == "println":
            return f"umig_rs::println({self._emit_format_str(args)})" if args else 'umig_rs::println("")'
        if mn == "print":
            return f"umig_rs::print({self._emit_format_str(args)})" if args else "void()"
        if mn == "eprintln":
            return f"umig_rs::eprintln({self._emit_format_str(args)})" if args else 'umig_rs::eprintln("")'
        if mn == "format":
            return self._emit_format_str(args)
        if mn == "vec":
            et = vec_elem or (self._infer(args[0]) if args else TY_I64)
            return f"std::vector<{self._cpp_ty(et)}>{{{', '.join(self._emit_expr(a, et) for a in args)}}}"
        if mn == "vec_repeat":
            et = vec_elem or self._infer(args[0])
            return f"std::vector<{self._cpp_ty(et)}>(static_cast<std::size_t>({self._emit_expr(args[1])}), {self._emit_expr(args[0], et)})"
        if mn == "assert":
            msg = self._emit_format_str(args[1:]) if len(args) > 1 else '"assertion failed"'
            return f"([&]() {{ if (!({self._emit_expr(args[0], TY_BOOL)})) umig_rs::panic({msg}); }}())"
        if mn == "assert_eq":
            a_t, b_t = self._infer(args[0]), self._infer(args[1])
            eff = a_t if a_t.is_int() else (b_t if b_t.is_int() else None)
            a_s, b_s = self._emit_expr(args[0], eff), self._emit_expr(args[1], eff)
            return f'([&]() {{ if (!(({a_s}) == ({b_s}))) umig_rs::panic("assertion failed: left != right"); }}())'
        if mn == "assert_ne":
            return f'([&]() {{ if (({self._emit_expr(args[0])}) == ({self._emit_expr(args[1])})) umig_rs::panic("assertion failed: left == right"); }}())'
        if mn in _PANIC_MACROS:
            msg = self._emit_format_str(args) if args else f'"{mn}"'
            return f"umig_rs::panic({msg})"
        if mn == "matches":
            target, tmp = d["target"], self._fresh_tmp("_mt")
            cond, _ = self._emit_pat_common(d["pattern"], tmp, self._infer(target))
            return f"([&]() {{ auto {tmp} = {self._emit_expr(target)}; return ({cond}); }}())"
        self.prog.traps[f"macro:{mn}!"] = f"unmapped macro {mn}!"
        return self._emit_trap_expr(f"unmapped macro {mn}!", [])
