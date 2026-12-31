"""Direct ISO C11 emitter for `umig rust-c`."""
from __future__ import annotations

from dataclasses import replace
from typing import NoReturn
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
from .parser import Block, EnumDef, Expr, FnDef, Param, Pattern, RustParseError, Stmt, StructDef
from .types import (
    TY_BOOL,
    TY_I32,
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
_ORDERING = Ty("ordering")
_CHANGING = frozenset({"sort_by", "sort_by_key", "sort_unstable", "sort_unstable_by", "push", "push_str", "pop", "insert", "remove", "swap", "resize", "dedup", "sort", "reverse", "clear", "extend", "copy_from_slice"})
_C_KEYWORDS = frozenset({
    "auto", "break", "case", "char", "const", "continue", "default", "do", "double",
    "else", "enum", "extern", "float", "for", "goto", "if", "inline", "int", "long",
    "register", "restrict", "return", "short", "signed", "sizeof", "static", "struct",
    "switch", "typedef", "union", "unsigned", "void", "volatile", "while", "_Bool",
    "main_rs",
    # what the C library already calls something else
    "abs", "abort", "accept", "acos", "asin", "atan", "atoi", "bind", "bsearch", "calloc", "ceil", "clock", "close", "connect",
    "cos", "exit", "exp", "floor", "fmod", "free", "gamma", "getenv", "index", "isalnum", "isalpha", "isdigit", "isspace", "j0", "j1",
    "labs", "listen", "log", "malloc", "memcmp", "memcpy", "memmove", "memset", "open", "pow", "printf", "puts", "qsort", "raise",
    "rand", "read", "realloc", "remove", "rename", "round", "select", "send", "signal", "sin", "sqrt", "srand", "strlen", "system",
    "tan", "time", "tolower", "toupper", "trunc", "write", "y0", "y1", "yn", "jn", "div", "pipe", "wait", "sleep", "link", "stdin", "stdout",
})


def _arrays_as_vecs(ty: Ty) -> Ty:
    """An array is a vector here, with a name that says a use of its value copies it."""
    args = tuple(_arrays_as_vecs(a) for a in ty.args)
    if ty.kind == "unknown" and ty.name == "VecDeque":
        return Ty("vec", args=(TY_UNKNOWN,))
    if ty.kind == "set":
        return Ty("vec", name="set", args=args)
    return Ty("vec", name="array", args=args) if ty.kind == "array" else replace(ty, args=args)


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
        prog.resolve_ty = lambda tref: _arrays_as_vecs(Program.resolve_ty(prog, tref))  # type: ignore[method-assign]
        super().__init__(prog)
        self._cur_self_is_ptr = False
        self._types: dict[str, tuple[str, list[str], str]] = {}  # name -> (definition, what it holds by value, functions)
        self._loops: list[dict] = []
        self._closures: dict[str, tuple[Expr, list[dict[str, tuple[str, Ty]]]]] = {}
        self._const_defs: dict[str, tuple[str, list[str]]] = {}
        names = {c.name: c for c in prog.consts}
        self._computed = {n: c for n, c in names.items() if c.value.kind not in ("int", "float", "bool", "char")}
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

    def _acts(self, e: object) -> bool:
        """Whether evaluating ``e`` can change something that another operand reads, or end the program."""
        if isinstance(e, (list, tuple)):
            return any(self._acts(x) for x in e)
        if isinstance(e, Block):
            return True
        if not isinstance(e, Expr):
            return False
        d = e.data
        if e.kind == "assign" or e.kind == "try" or e.kind == "macro" and d["name"] not in ("format", "vec", "vec_repeat"):
            return True
        if e.kind == "call" and d["callee"].kind == "path" and d["callee"].data["name"] not in ("Some", "Ok", "Err", "String::from", "String::new", "Vec::new"):
            return True
        if e.kind == "method":
            ot = self._infer(d["obj"])
            if d["name"] in _CHANGING or ot.kind in ("struct", "enum") and d["name"] != "clone":
                return True
        return any(self._acts(v) for k, v in d.items() if k != "targs")

    def _zero(self, ty: Ty | None, pre: list[str]) -> str:
        if ty is None or ty.kind in ("unknown", "unit", "never"):
            return "0"
        tmp = self._fresh_tmp("_none")
        pre.append(f"{self._c_ty(ty)} {tmp}; memset(&{tmp}, 0, sizeof({tmp}));")
        return tmp

    def _hold(self, val: str, e: Expr, pre: list[str], at: int | None = None) -> str:
        if not val or e.kind in ("int", "float", "bool", "char", "str"):
            return val
        tmp = self._fresh_tmp("_h")
        pre.insert(len(pre) if at is None else at, f"__typeof__({val}) {tmp} = {val};")
        return tmp

    def _same(self, a: str, b: str, ty: Ty, pre: list[str]) -> str:
        """Whether two values are equal, as a derived ``PartialEq`` tells it."""
        if ty.is_str_like():
            return f"umig_str_eq({a}, {b})"
        if self._is_plain(ty) or ty.kind == "ordering":
            return f"(({a}) == ({b}))"
        defn = self.prog.structs.get(ty.name) or self.prog.enums.get(ty.name) if ty.kind in ("struct", "enum") else None
        if ty.kind not in ("vec", "option", "tuple", "struct", "enum") or ty.kind in ("struct", "enum") and "PartialEq" not in getattr(defn, "derives", ()):
            return self._emit_trap_expr(f"unmapped == of {ty.kind} {ty.name}".rstrip(), pre, TY_BOOL)
        x, y, eq = self._fresh_tmp("_x"), self._fresh_tmp("_y"), self._fresh_tmp("_eq")
        pre.append(f"{self._c_ty(ty)} {x} = {a}, {y} = {b}; bool {eq} = true;")

        def part(at: str, t: Ty) -> str:
            sub: list[str] = []
            val = self._same(f"{x}.{at}", f"{y}.{at}", t, sub)
            return f"if ({eq}) {{ {' '.join(sub)} {eq} = {val}; }}"

        if ty.kind == "vec":
            i = self._fresh_tmp("_i")
            pre.append(f"{eq} = {x}.len == {y}.len; for (size_t {i} = 0; {eq} && {i} < {x}.len; ++{i}) {{ {part(f'data[{i}]', ty.args[0])} }}")
        elif ty.kind == "option":
            pre.append(f"{eq} = {x}.is_some == {y}.is_some; if ({x}.is_some) {{ {part('val', ty.args[0])} }}")
        elif ty.kind == "tuple":
            pre.extend(part(f"_{i}", t) for i, t in enumerate(ty.args))
        elif ty.kind == "struct":
            pre.extend(part(self._ident(n), t) for n, t in self._clone_fields(ty))
        else:
            pre.append(f"{eq} = {x}.tag == {y}.tag;")
            for v in self.prog.enums[ty.name].variants:
                vn = self._ident(v.name)
                held = [(f"{vn}_{i}", t) for i, t in enumerate(v.tuple_types)] + [(f"{vn}_{self._ident(f.name)}", f.ty) for f in v.struct_fields]
                if held:
                    pre.append(f"if ({x}.tag == {self._ident(ty.name)}Tag__{vn}) {{ {' '.join(part(at, self.prog.resolve_ty(t)) for at, t in held)} }}")
        return eq

    def _hold_before(self, shown: list[tuple[int, Expr]], expr: Expr, parts: list[str], pre: list[str], at: int) -> None:
        # C leaves the order of a call's arguments open
        if shown and (self._acts(expr) or self._acts(shown[-1][1])):
            for i, e in shown:
                if not parts[i].startswith("_h_"):
                    was = len(pre)
                    parts[i] = self._hold(parts[i], e, pre, at)
                    at += len(pre) - was

    def _emit_in_order(self, exprs: list[Expr], tys: list[Ty | None], pre: list[str]) -> list[str]:
        vals: list[str] = []
        shown: list[tuple[int, Expr]] = []
        for e, ty in zip(exprs, tys):
            at = len(pre)
            val = self._emit_expr(e, ty, pre)
            self._hold_before(shown, e, vals, pre, at)
            shown.append((len(vals), e))
            vals.append(val)
        return vals

    def _emit_binop_maybe_elided(self, e: Expr, expected: Ty | None, pre: list[str]) -> str:
        d = e.data
        if d["op"] not in ("&&", "||") and (self._acts(d["lhs"]) or self._acts(d["rhs"])) and d["lhs"].kind != "held":
            lt = self._infer(d["lhs"])
            eff = self._resolve_int_eff(d["lhs"], d["rhs"], expected)
            if d["lhs"].kind not in ("int", "float", "str", "char", "bool") and d["rhs"].kind not in ("int", "float", "str", "char", "bool") and lt.kind != "unknown":
                want = eff if d["op"] not in ("<<", ">>") and eff.is_int() else None
                val = self._hold(self._emit_expr(d["lhs"], want, pre), d["lhs"], pre)
                e = Expr("binop", e.line, {**d, "lhs": Expr("held", e.line, {"text": val, "ty": lt})})
                d = e.data
        op = d["op"]
        if op in ("+", "-", "*") and self._is_proved_non_overflow(e):
            eff = self._resolve_int_eff(d["lhs"], d["rhs"], expected)
            if eff.is_int():
                ls = self._emit_expr(d["lhs"], eff, pre)
                rs = self._emit_expr(d["rhs"], eff, pre)
                self.elided_overflow_checks += 1
                return self._cast_val(self._target_ty(eff), f"(({ls}) {op} ({rs}))")
        lt = self._infer(d["lhs"])
        if op in ("==", "!=") and lt.kind in ("vec", "option", "tuple", "struct", "enum") and not self._is_plain(lt):
            ls = self._emit_expr(d["lhs"], None, pre)
            same = self._same(ls, self._emit_expr(d["rhs"], lt, pre), lt, pre)
            return same if op == "==" else f"(!{same})"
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
        raw_obj = self._emit_place(obj_e, pre)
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
        if elem_ty.kind in ("unknown", "never"):
            return "UmigVecI64"
        c = self._c_value_ty(elem_ty)
        name = f"UmigVec_{c}"
        if name not in self._types:
            self._types[name] = ("", [], "")
            opt = self._opt_name_for(elem_ty)
            self._types[name] = (
                f"struct {name} {{ {c} *data; size_t len; size_t cap; }};", [],
                f"UMIG_VEC_FUNCS({name}, {c})\nUMIG_VEC_EXTRA({name}, {c}, {opt}, {'(a == x)' if self._is_plain(elem_ty) else 'umig_no_eq()'})",
            )
        return name

    def _c_value_ty(self, ty: Ty) -> str:
        """The C type of a value that is stored; ``()`` takes a byte."""
        return "uint8_t" if ty.kind in ("unit", "never") else self._target_ty(ty)

    def _is_plain(self, ty: Ty) -> bool:
        return ty.is_int() or ty.is_float() or ty.kind in ("bool", "char") or ty.kind == "enum" and _is_c_enum(self.prog.enums[ty.name])

    def _opt_name_for(self, ty: Ty) -> str:
        if ty.kind in _C_OPT_MAP:
            return _C_OPT_MAP[ty.kind]
        if ty.kind in ("unknown", "never"):
            return "UmigOptI64"
        c = self._c_value_ty(ty)
        name = f"UmigOpt_{c}"
        self._types.setdefault(name, (f"struct {name} {{ bool is_some; {c} val; }};", [c], f"UMIG_OPT_FUNCS({name}, {c})"))
        return name

    def _tuple_name_for(self, ty: Ty) -> str:
        parts = [self._c_value_ty(a) for a in ty.args]
        name = "UmigTup_" + "_".join(parts)
        self._types.setdefault(name, (f"struct {name} {{ {' '.join(f'{c} _{i};' for i, c in enumerate(parts))} }};", parts, ""))
        return name

    def _res_name_for(self, ok_ty: Ty, err_ty: Ty = TY_STRING) -> str:
        c_err = "UmigStr" if err_ty.kind == "unknown" else self._c_value_ty(err_ty)
        if ok_ty.kind in _C_RES_MAP and c_err == "UmigStr":
            return _C_RES_MAP[ok_ty.kind]
        c_ok = self._c_value_ty(ok_ty)
        name = f"UmigRes_{c_ok}" + ("" if c_err == "UmigStr" else f"__{c_err}")
        self._types.setdefault(name, (f"struct {name} {{ bool is_ok; {c_ok} ok; {c_err} err; }};", [c_ok, c_err], f"UMIG_RES_FUNCS({name}, {c_ok}, {c_err})"))
        return name

    def _res_name_of(self, ty: Ty) -> str:
        return self._res_name_for(ty.args[0] if ty.args else TY_I64, ty.args[1] if len(ty.args) > 1 else TY_STRING)

    def _refuse(self, what: str) -> NoReturn:
        raise RustParseError(f"unsupported Rust construct: {what}", (self.prog.source_files or ["main.rs"])[0])

    def _ordered_types(self) -> list[str]:
        """Definitions, each after the ones it holds by value."""
        out: list[str] = []
        state: dict[str, int] = {}

        def visit(name: str) -> None:
            if name not in self._types or state.get(name) == 2:
                return
            if state.get(name) == 1:
                self._refuse(f"type {name} that holds itself (Box)")
            state[name] = 1
            for dep in self._types[name][1]:
                visit(dep)
            state[name] = 2
            out.append(name)

        for name in list(self._types):
            visit(name)
        return out

    def _target_ty(self, ty: Ty) -> str:
        if ty.kind in _C_INT_MAP:
            return _C_INT_MAP[ty.kind]
        if ty.kind == "ordering":
            return "int"
        if ty.kind in ("unit", "never"):
            return "void"
        if ty.kind in ("str", "string"):
            return "UmigStr"
        if ty.kind in ("vec", "array"):
            return self._vec_name_for(ty.args[0] if ty.args else TY_I64)
        if ty.kind == "option":
            return self._opt_name_for(ty.args[0] if ty.args else TY_I64)
        if ty.kind == "result":
            return self._res_name_of(ty)
        if ty.kind == "tuple":
            return self._tuple_name_for(ty)
        if ty.kind == "map":
            k = ty.args[0].kind if ty.args else "str"
            v = ty.args[1].kind if len(ty.args) > 1 else "i64"
            for part in ty.args:
                if part.kind != "unknown" and not (part.is_str_like() or part.is_int() or part.kind in ("bool", "char")):
                    self._refuse(f"map with {part.kind} keys or values")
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

    def _infer(self, e: Expr) -> Ty:
        if e.kind == "held":
            return e.data["ty"]
        if e.kind == "call" and e.data["callee"].kind == "path" and (known := self._lookup(e.data["callee"].data["name"])) and known[1].kind == "closure":
            fn, scopes = self._closures[e.data["callee"].data["name"]]
            if fn.data["ret_ty"] is not None:
                return self.prog.resolve_ty(fn.data["ret_ty"])
            tys = [self.prog.resolve_ty(p.ty) if p.ty is not None else self._infer(a) for p, a in zip(fn.data["params"], e.data["args"])]
            here, self._scopes = self._scopes, [dict(s) for s in scopes]
            ty = self._closure_ty(fn, tys)
            self._scopes = here
            return ty
        if e.kind == "loop":
            return self._loop_ty(e)
        if e.kind == "range":
            return Ty("vec", args=(self._range_ty(e),))
        if e.kind == "method" and (t := self._infer_chain(e)) is not None:
            return t
        if e.kind == "path" and e.data["name"].split("::")[-2:-1] == ["Ordering"]:
            return _ORDERING
        ty = super()._infer(e)
        return replace(ty, name="array") if e.kind in ("array", "array_repeat") else ty

    def _copies(self, ty: Ty) -> bool:
        """Whether two values must not share a buffer: arrays, and what holds them."""
        if ty.kind == "vec" and ty.name == "array":
            return True
        if ty.kind == "struct" and ty.name in self.prog.structs:
            return any(self._copies(t) for _, t in self._clone_fields(ty) if t != ty)
        return ty.kind in ("tuple", "option") and any(self._copies(a) for a in ty.args)

    def _emit_place(self, e: Expr, pre: list[str]) -> str:
        """An expression that C can take the address of."""
        d = e.data
        if e.kind in ("ref", "deref"):
            return self._emit_place(d["expr"], pre)
        if e.kind == "method" and d["name"] == "or_insert" and d["obj"].kind == "method" and d["obj"].data["name"] == "entry":
            mt = self._infer(d["obj"].data["obj"])
            if mt.kind == "map" and len(mt.args) > 1:
                m, key, at = self._emit_place(d["obj"].data["obj"], pre), self._fresh_tmp("_key"), self._fresh_tmp("_at")
                pre.append(f"__auto_type {key} = {self._emit_expr(d['obj'].data['args'][0], mt.args[0], pre)};")
                pre.append(f"if (!{self._c_ty(mt)}_contains({m}, {key})) (void){self._c_ty(mt)}_insert(&{m}, {key}, {self._emit_expr(d['args'][0], mt.args[1], pre)});")
                same = f"umig_str_eq({m}.entries[{at}].key, {key})" if mt.args[0].is_str_like() else f"{m}.entries[{at}].key == {key}"
                pre.append(f"size_t {at} = 0; while (!({same})) ++{at};")
                return f"{m}.entries[{at}].val"
        if e.kind == "index" and d["index"].kind != "range" and (ot := self._infer(d["obj"])).kind == "vec":
            obj, idx = self._emit_place(d["obj"], pre), self._fresh_tmp("_at")
            pre.append(f"size_t {idx} = (size_t)({self._emit_expr(d['index'], TY_USIZE, pre)});")
            return f"(*{self._c_ty(ot)}_ref(&{obj}, {idx}))"
        if e.kind == "field" and not (d["obj"].kind == "path" and d["obj"].data["name"] == "self"):
            return f"{self._emit_place(d['obj'], pre)}.{self._ident(d['name'])}"
        if e.kind == "tuple_field" and not (d["obj"].kind == "path" and d["obj"].data["name"] == "self"):
            return f"{self._emit_place(d['obj'], pre)}._{d['index']}"
        return self._emit_expr(e, None, pre)

    # ---- Iterators ----
    # A chain is worked out step by step into vectors, which shows only when a step acts or can fail
    # and a later one stops early or acts too; those chains are left as traps.
    def _closure_ty(self, fn: Expr, tys: list[Ty]) -> Ty:
        scope: dict[str, tuple[str, Ty]] = {}
        for p, ty in zip(fn.data["params"], tys):
            for n, _, t in self._emit_pat_common(p.pattern, "x", ty)[1]:
                scope[n] = ("x", t)
        self._scopes.append(scope)
        try:
            return self._infer(fn.data["body"])
        finally:
            self._scopes.pop()

    def _inline(self, fn: Expr, vals: list[str], tys: list[Ty], pre: list[str], want: Ty | None = None) -> str:
        """The body of a closure for these arguments."""
        self._push_scope()
        refs, self._mut_ref_params = self._mut_ref_params, set(self._mut_ref_params)
        for p, val, ty in zip(fn.data["params"], vals, tys):
            self._emit_destructure(p.pattern, val, ty, pre, "")
        text = self._emit_expr(fn.data["body"], want, pre)
        self._mut_ref_params = refs
        self._pop_scope()
        return text

    def _infer_chain(self, e: Expr) -> Ty | None:
        d = e.data
        mn, args = d["name"], d["args"]
        ot = self._infer(d["obj"])
        if mn in ("cmp", "partial_cmp", "total_cmp") or ot.kind == "ordering":
            return _ORDERING
        if mn in ("split_whitespace", "lines") and ot.is_str_like():
            return Ty("vec", args=(TY_STRING,))
        if ot.kind == "map" and mn in ("iter", "into_iter") and len(ot.args) > 1:
            return Ty("vec", args=(Ty("tuple", args=ot.args),))
        if ot.kind == "map" and mn in ("keys", "values") and len(ot.args) > 1:
            return Ty("vec", args=(ot.args[mn == "values"],))
        if ot.kind != "vec" or not ot.args:
            return None
        el = ot.args[0]
        if ot.name == "set" and mn == "insert":
            return TY_BOOL
        if mn in ("pop_front", "pop_back", "front", "back"):
            return Ty("option", args=(el,))
        if mn == "chunks":
            return Ty("vec", args=(replace(ot, name=""),))
        if mn in ("into_iter", "filter", "skip", "take", "iter"):
            return replace(ot, name="")
        if mn == "count":
            return TY_USIZE
        if mn in ("any", "all"):
            return TY_BOOL
        if mn == "position":
            return Ty("option", args=(TY_USIZE,))
        if mn in ("max", "min") and not args:
            return Ty("option", args=(el,))
        if mn == "map" and args[0].kind == "closure":
            return Ty("vec", args=(self._closure_ty(args[0], [el]),))
        if mn == "zip":
            ot2 = self._infer(args[0])
            return Ty("vec", args=(Ty("tuple", args=(el, ot2.args[0] if ot2.args else TY_UNKNOWN)),))
        if mn == "fold" and len(args) == 2:
            return self._infer(args[0])
        if mn == "collect" and d.get("targs"):
            want = self.prog.resolve_ty(d["targs"][0])
            return replace(ot, name="") if want.kind == "vec" and (not want.args or want.args[0].kind == "unknown") else want
        return None

    def _fails(self, e: object) -> bool:
        """Whether leaving out or delaying this could be seen."""
        if isinstance(e, (list, tuple)):
            return any(self._fails(x) for x in e)
        if not isinstance(e, Expr):
            return isinstance(e, Block)
        return e.kind in ("index", "call", "macro") or e.kind == "binop" and e.data["op"] in ("+", "-", "*", "/", "%", "<<", ">>") or e.kind == "method" and e.data["name"] in ("unwrap", "expect") or any(self._fails(v) for v in e.data.values())

    def _chain_closures(self, e: Expr) -> list[Expr]:
        out: list[Expr] = []
        while e.kind == "method":
            out += [a for a in e.data["args"] if a.kind == "closure"]
            e = e.data["obj"]
        return out

    def _emit_chain(self, d: dict, expected: Ty | None, pre: list[str]) -> str | None:
        """An iterator method, or ``None`` if this is not one."""
        mn, args = d["name"], d["args"]
        ot = self._infer(d["obj"])
        rt = self._infer_chain(Expr("method", 1, d))
        if ot.kind == "ordering":
            src = self._emit_expr(d["obj"], None, pre)
            if mn == "unwrap":
                return src
            if mn == "reverse":
                return f"(-({src}))"
            if mn == "then":
                tmp = self._hold(src, d["obj"], pre)
                return f"({tmp} ? {tmp} : {self._emit_expr(args[0], None, pre)})"
            if mn == "then_with" and args[0].kind == "closure":
                tmp, more = self._fresh_tmp("_ord"), []
                val = self._inline(args[0], [], [], more)
                pre.append(f"int {tmp} = {src}; if (!{tmp}) {{ {' '.join(more)} {tmp} = {val}; }}")
                return tmp
            return None
        if mn in ("cmp", "partial_cmp") and len(args) == 1:
            a = self._hold(self._emit_expr(d["obj"], None, pre), d["obj"], pre)
            b = self._hold(self._emit_expr(args[0], ot, pre), args[0], pre)
            return self._order(a, b, ot, pre)
        if ot.kind == "map" and rt is not None:
            src, i, tmp = self._fresh_tmp("_map"), self._fresh_tmp("_i"), self._fresh_tmp("_seq")
            cty, val = self._c_ty(rt), self._emit_expr(d["obj"], None, pre)
            entry = f"{src}.entries[{i}]"
            item = f"({self._c_ty(rt.args[0])}){{ {entry}.key, {entry}.val }}" if mn in ("iter", "into_iter") else f"{entry}.{'key' if mn == 'keys' else 'val'}"
            pre.append(f"{self._c_ty(ot)} {src} = {val};")
            if ot.name == "sorted":
                kt, j, body = ot.args[0], self._fresh_tmp("_j"), []
                cast = "" if kt.is_str_like() else f"({self._c_ty(kt)})"
                more = self._order(f"{cast}{src}.entries[{j} - 1].key", f"{cast}_e.key", kt, body)
                pre.append(f"for (size_t {i} = 1; {i} < {src}.len; ++{i}) {{ __auto_type _e = {src}.entries[{i}]; size_t {j} = {i}; while ({j} > 0 && ({more}) > 0) {{ {src}.entries[{j}] = {src}.entries[{j} - 1]; --{j}; }} {src}.entries[{j}] = _e; }}")
            pre.append(f"{cty} {tmp} = {cty}_new(); for (size_t {i} = 0; {i} < {src}.len; ++{i}) {cty}_push(&{tmp}, {item});")
            return tmp
        if ot.kind != "vec" or not ot.args:
            return None
        el = ot.args[0]
        if mn in ("push_back", "pop_back", "front", "back"):
            return self._emit_method({**d, "name": {"push_back": "push", "pop_back": "pop", "front": "first", "back": "last"}[mn]}, expected, pre)
        if mn == "pop_front":
            place, tmp, cty = self._emit_place(d["obj"], pre), self._fresh_tmp("_front"), self._c_ty(rt)
            pre.append(f"{cty} {tmp} = {cty}_none(); if ({place}.len) {tmp} = {cty}_some({self._c_ty(ot)}_remove(&{place}, 0));")
            return tmp
        if ot.name == "set" and mn in ("insert", "contains"):
            place, item, tmp, i = self._emit_place(d["obj"], pre), self._fresh_tmp("_item"), self._fresh_tmp("_new"), self._fresh_tmp("_i")
            body: list[str] = []
            pre.append(f"{self._c_value_ty(el)} {item} = {self._emit_expr(args[0], el, pre)}; bool {tmp} = true;")
            same = self._same(f"{place}.data[{i}]", item, el, body)
            pre.append(f"for (size_t {i} = 0; {tmp} && {i} < {place}.len; ++{i}) {{ {' '.join(body)} if ({same}) {tmp} = false; }}")
            if mn == "contains":
                return f"(!{tmp})"
            pre.append(f"if ({tmp}) {self._c_ty(ot)}_push(&{place}, {item});")
            return tmp
        if ot.name == "set" and mn == "remove":
            return self._emit_trap_expr("unmapped set .remove()", pre, TY_BOOL)
        if mn == "chunks":
            src, i, tmp, one, cty = self._fresh_tmp("_seq"), self._fresh_tmp("_i"), self._fresh_tmp("_r"), self._c_ty(ot), self._c_ty(rt)
            n = self._fresh_tmp("_n")
            pre.append(f"{one} {src} = {self._emit_expr(d['obj'], None, pre)}; size_t {n} = {self._emit_expr(args[0], TY_USIZE, pre)}; {cty} {tmp} = {cty}_new();")
            pre.append(f'if (!{n}) umig_panic("chunk size must be non-zero");')
            pre.append(f"for (size_t {i} = 0; {i} < {src}.len; {i} += {n}) {{ size_t _m = {src}.len - {i} < {n} ? {src}.len - {i} : {n}; {one} _c = {{ {src}.data + {i}, _m, _m }}; {cty}_push(&{tmp}, _c); }}")
            return tmp
        if mn in ("sort", "sort_by", "sort_by_key", "sort_unstable", "sort_unstable_by"):
            return self._emit_sort(d, ot, pre)
        if mn == "collect":
            want = rt or (expected if expected and expected.kind not in ("unknown", "never") else replace(ot, name=""))
            src = self._emit_expr(d["obj"], None, pre)
            if want.kind == "vec":
                fresh = d["obj"].kind == "method" and d["obj"].data["name"] in ("map", "filter", "skip", "take", "zip", "enumerate", "rev", "chars", "split", "split_whitespace")
                return src if fresh else self._emit_clone(src, replace(ot, name=""), pre)
            i, tmp, held, cty = self._fresh_tmp("_i"), self._fresh_tmp("_all"), self._fresh_tmp("_seq"), self._c_ty(want)
            at = f"{held}.data[{i}]"
            if want.kind == "string" and (el.kind == "char" or el.is_str_like()):
                start, step = "umig_str_empty()", f"umig_str_push_{'char' if el.kind == 'char' else 'str'}(&{tmp}, {at});"
            elif want.kind == "map" and el.kind == "tuple":
                start, step = f"{cty}_new()", f"(void){cty}_insert(&{tmp}, {at}._0, {at}._1);"
            else:
                return self._emit_trap_expr(f"unmapped collect into {want.kind}", pre, want)
            pre.append(f"{self._c_ty(ot)} {held} = {src}; {cty} {tmp} = {start}; for (size_t {i} = 0; {i} < {held}.len; ++{i}) {step}")
            return tmp
        if rt is None or mn == "iter":
            return None
        if mn == "into_iter":
            return self._emit_expr(d["obj"], None, pre)
        fns = [a for a in args if a.kind == "closure"]
        earlier = self._chain_closures(d["obj"])
        if (mn in ("any", "all", "position", "take") and any(self._fails(f.data["body"]) or self._acts(f.data["body"]) for f in earlier)
                or sum(self._acts(f.data["body"]) for f in [*earlier, *fns]) > 1
                or mn in ("map", "filter", "any", "all", "position", "fold") and not fns):
            self.prog.traps[f"method:{mn}"] = f"unmapped chain at .{mn}()"
            return self._emit_trap_expr(f"unmapped chain at .{mn}()", pre, rt)
        src, i, tmp, cty = self._fresh_tmp("_seq"), self._fresh_tmp("_i"), self._fresh_tmp("_r"), self._c_ty(rt)
        pre.append(f"{self._c_ty(ot)} {src} = {self._emit_expr(d['obj'], None, pre)};")
        at, body = f"{src}.data[{i}]", []
        loop = f"for (size_t {i} = 0; {i} < {src}.len; ++{i})"
        if mn == "count":
            return f"{src}.len"
        if mn in ("skip", "take"):
            n = self._fresh_tmp("_n")
            pre.append(f"size_t {n} = {self._emit_expr(args[0], TY_USIZE, pre)}; {cty} {tmp} = {cty}_new(); {loop} if ({i} {'>=' if mn == 'skip' else '<'} {n}) {cty}_push(&{tmp}, {at});")
        elif mn == "zip":
            o2, other = self._infer(args[0]), self._fresh_tmp("_seq")
            pre.append(f"{self._c_ty(o2)} {other} = {self._emit_expr(args[0], None, pre)};")
            pre.append(f"{cty} {tmp} = {cty}_new(); {loop} {{ if ({i} >= {other}.len) break; {self._c_ty(rt.args[0])} p = {{ {at}, {other}.data[{i}] }}; {cty}_push(&{tmp}, p); }}")
        elif mn in ("max", "min"):
            cond = self._order(at, f"{tmp}.val", el, body)
            pre.append(f"{cty} {tmp} = {cty}_none(); {loop} {{ if (!{tmp}.is_some) {{ {tmp} = {cty}_some({at}); continue; }} {' '.join(body)} if (({cond}) {'>=' if mn == 'max' else '<'} 0) {tmp}.val = {at}; }}")
        elif mn == "map":
            want = expected.args[0] if expected and expected.kind == "vec" and expected.args and expected.args[0].kind != "unknown" else rt.args[0]
            val = self._inline(fns[0], [at], [el], body, want)
            cty = self._c_ty(Ty("vec", args=(want,)))
            pre.append(f"{cty} {tmp} = {cty}_new(); {loop} {{ {' '.join(body)} {cty}_push(&{tmp}, {val}); }}")
        elif mn == "filter":
            val = self._inline(fns[0], [at], [el], body, TY_BOOL)
            pre.append(f"{cty} {tmp} = {cty}_new(); {loop} {{ {' '.join(body)} if ({val}) {cty}_push(&{tmp}, {at}); }}")
        elif mn in ("any", "all", "position"):
            val = self._inline(fns[0], [at], [el], body, TY_BOOL)
            first = {"any": "false", "all": "true", "position": f"{cty}_none()"}[mn]
            hit = {"any": "true", "all": "false", "position": f"{cty}_some({i})"}[mn]
            pre.append(f"{cty} {tmp} = {first}; {loop} {{ {' '.join(body)} if ({'!' if mn == 'all' else ''}({val})) {{ {tmp} = {hit}; break; }} }}")
        else:
            start = self._emit_expr(args[0], expected if expected and expected.kind != "unknown" else rt, pre)
            val = self._inline(fns[0], [tmp, at], [rt, el], body, rt)
            pre.append(f"{cty} {tmp} = {start}; {loop} {{ {' '.join(body)} {tmp} = {val}; }}")
        return tmp

    def _order(self, a: str, b: str, ty: Ty, pre: list[str]) -> str:
        """Below, at or above zero as ``a`` is less than, equal to or greater than ``b``."""
        if ty.is_str_like():
            return f"umig_str_cmp({a}, {b})"
        if ty.is_float():
            pre.append(f"if (isnan({a}) || isnan({b})) umig_panic(\"called `Option::unwrap()` on a `None` value\");")
        if self._is_plain(ty) and (ty.kind != "enum" or "Ord" in self.prog.enums[ty.name].derives):
            return f"((({a}) > ({b})) - (({a}) < ({b})))"
        parts = [(f"_{i}", t) for i, t in enumerate(ty.args)] if ty.kind == "tuple" else [(self._ident(n), t) for n, t in self._clone_fields(ty)] if ty.kind == "struct" and "Ord" in self.prog.structs[ty.name].derives else []
        if not parts:
            return self._emit_trap_expr(f"unmapped order of {ty.kind} {ty.name}".rstrip(), pre, TY_I32)
        tmp = self._fresh_tmp("_ord")
        pre.append(f"int {tmp} = 0;")
        for n, t in parts:
            sub: list[str] = []
            val = self._order(f"({a}).{n}", f"({b}).{n}", t, sub)
            pre.append(f"if (!{tmp}) {{ {' '.join(sub)} {tmp} = {val}; }}")
        return tmp

    def _emit_parse_int(self, text: str, dst: Ty, pre: list[str]) -> str:
        got, tmp, name = self._fresh_tmp("_got"), self._fresh_tmp("_num"), self._res_name_for(dst)
        pre.append(f"UmigResI64 {got} = umig_str_parse_i64({text}); {name} {tmp} = {got}.is_ok ? {name}_ok(({self._c_ty(dst)}){got}.ok) : {name}_err({got}.err);")
        few = "invalid digit found in string" if dst.is_unsigned() else "number too small to fit in target type"
        least = "0" if dst.is_unsigned() else f"(int64_t){self._int_limit(dst.kind, 'MIN')}"
        pre.append(f'if ({got}.is_ok && {got}.ok < {least}) {tmp} = {name}_err(umig_str_new("{few}"));')
        if dst.kind not in ("u64", "usize", "isize"):
            pre.append(f'if ({got}.is_ok && {got}.ok > (int64_t){self._int_limit(dst.kind, "MAX")}) {tmp} = {name}_err(umig_str_new("number too large to fit in target type"));')
        return tmp

    def _loop_ty(self, loop: Expr) -> Ty:
        """The type of the values that a loop is left with."""
        def look(x: object, inner: bool) -> Ty | None:
            if isinstance(x, (list, tuple)):
                return next((t for y in x if (t := look(y, inner))), None)
            if isinstance(x, dict):
                return look(list(x.values()), inner)
            if isinstance(x, Expr):
                if x.kind == "break" and x.data.get("value") is not None and (x.data["label"] == loop.data["label"] if x.data["label"] else not inner):
                    ty = self._infer(x.data["value"])
                    return ty if ty.kind not in ("unknown", "never") else None
                return look(x.data, inner or x.kind in ("while", "while_let", "loop", "for"))
            return look(vars(x), inner) if isinstance(x, (Block, Stmt)) or hasattr(x, "guard") else None
        return look(loop.data["body"], False) or TY_UNKNOWN

    def _returns(self, e: object) -> bool:
        if isinstance(e, (list, tuple)):
            return any(self._returns(x) for x in e)
        if isinstance(e, dict):
            return any(self._returns(x) for x in e.values())
        if isinstance(e, Expr):
            return e.kind in ("return", "try") or self._returns(e.data)
        return any(self._returns(v) for v in vars(e).values()) if isinstance(e, (Block, Stmt)) or hasattr(e, "guard") else False

    def _emit_sort(self, d: dict, ot: Ty, pre: list[str]) -> str:
        """A merge sort in place, which keeps the order of equal elements as Rust's does."""
        mn, args, el = d["name"], d["args"], ot.args[0]
        if args and args[0].kind != "closure":
            return self._emit_trap_expr(f"unmapped .{mn}() with a named function", pre)
        v, buf, w, lo, i, j, k = (self._fresh_tmp(x) for x in ("_v", "_buf", "_w", "_lo", "_i", "_j", "_k"))
        a, b, right, c = self._fresh_tmp("_a"), self._fresh_tmp("_b"), self._fresh_tmp("_right"), self._c_value_ty(el)
        body: list[str] = []
        if mn == "sort_by_key":
            kt = self._closure_ty(args[0], [el])
            ka, kb = (self._inline(args[0], [x], [el], body, kt) for x in (a, b))
            less = self._order(ka, kb, kt, body)
        elif args:
            less = self._inline(args[0], [a, b], [el, el], body)
        else:
            less = self._order(a, b, el, body)
        pre.append(
            f"{{ {self._c_ty(ot)} *{v} = &{self._emit_place(d['obj'], pre)}; {c} *{buf} = ({c} *)umig_xmalloc({v}->len * sizeof({c}) + 1);"
            f" for (size_t {w} = 1; {w} < {v}->len; {w} *= 2) {{ for (size_t {lo} = 0; {lo} < {v}->len; {lo} += 2 * {w}) {{"
            f" size_t _mid = {lo} + {w} < {v}->len ? {lo} + {w} : {v}->len, _hi = {lo} + 2 * {w} < {v}->len ? {lo} + 2 * {w} : {v}->len, {i} = {lo}, {j} = _mid;"
            f" for (size_t {k} = {lo}; {k} < _hi; ++{k}) {{ bool {right} = {i} >= _mid;"
            f" if ({i} < _mid && {j} < _hi) {{ {c} {a} = {v}->data[{j}], {b} = {v}->data[{i}]; {' '.join(body)} {right} = ({less}) < 0; }}"
            f" {buf}[{k}] = {right} ? {v}->data[{j}++] : {v}->data[{i}++]; }} }}"
            f" memcpy({v}->data, {buf}, {v}->len * sizeof({c})); }} free({buf}); }}")
        return ""

    def _emit_pat_common(self, pat: Pattern, scrut: str, sty: Ty) -> tuple[str, list[tuple[str, str, Ty]]]:
        if sty.kind == "ordering" and pat.name.split("::")[-1] in ("Less", "Equal", "Greater"):
            return f"(({scrut}) {dict(Less='<', Equal='==', Greater='>')[pat.name.split('::')[-1]]} 0)", []
        return super()._emit_pat_common(pat, scrut, sty)

    # ---- Top-level emission ----
    def emit(self) -> tuple[str, str]:
        # Pre-pass headers & bodies so dynamically registered UmigVec_*/UmigRes_* macros are declared before prototypes.
        hdr = ["#ifndef UMIG_MIGRATED_H", "#define UMIG_MIGRATED_H", '#include "umig_rust_rt.h"', ""]
        src: list[str] = []
        for sdef in self.prog.structs.values():
            hdr.extend(self._emit_struct_def(sdef))
        for edef in self.prog.enums.values():
            hdr.extend(self._emit_enum_def(edef))
        top, hdr = hdr[:4], hdr[4:]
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
        order = self._ordered_types()
        top.extend(f"typedef struct {n} {n};" for n in order)
        top.extend(self._types[n][0] for n in order)
        # an option of an element comes before the vector that gives it
        for prefix in ("UmigOpt_", ""):
            top.extend(self._types[n][2] for n in order if self._types[n][2] and n.startswith("UmigOpt_") == bool(prefix))
        plain = [line for line in hdr if line.startswith(("typedef enum", "    ", "}")) and line]
        made = [line for line in hdr if line not in plain]
        hdr = [*top[:4], *plain, *top[4:], *made]
        consts = [line for proto, body in self._const_defs.values() for line in (*body, "")]
        hdr.extend(proto for proto, _ in self._const_defs.values())
        src = ['#include "migrated.h"', "", *consts, *src]
        hdr.extend(protos)
        hdr.extend(["", "#endif /* UMIG_MIGRATED_H */", ""])
        return "\n".join(hdr), "\n".join(src)

    def _emit_struct_def(self, sdef: StructDef) -> list[str]:
        nm = self._ident(sdef.name)
        held = [(self._c_value_ty(self.prog.resolve_ty(f.ty)), self._ident(f.name)) for f in sdef.fields]
        body = "".join(f"    {c} {n};\n" for c, n in held) or "    uint8_t _unit;\n"
        self._types[nm] = (f"struct {nm} {{\n{body}}};", [c for c, _ in held], "")
        return []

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
        lines.append(f"}} {nm}Tag;")
        held: list[tuple[str, str]] = []
        for v in edef.variants:
            vn = self._ident(v.name)
            if v.kind == "tuple":
                for i, tt in enumerate(v.tuple_types):
                    held.append((self._c_value_ty(self.prog.resolve_ty(tt)), f"{vn}_{i}"))
            elif v.kind == "struct":
                for sf in v.struct_fields:
                    held.append((self._c_value_ty(self.prog.resolve_ty(sf.ty)), f"{vn}_{self._ident(sf.name)}"))
        body = "".join(f"    {c} {n};\n" for c, n in held)
        self._types[nm] = (f"struct {nm} {{\n    {nm}Tag tag;\n{body}}};", [c for c, _ in held], "")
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
            elif stmt.kind == "next":
                if stmt.data["loop"].get("continue"):
                    out.append(f"{indent}{stmt.data['loop']['name']}_continue: ;")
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
                    self._emit_leave(e, out, indent)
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
                self._emit_leave(t, out, indent)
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
            and (init.kind == "call" and init.data["callee"].kind == "path" and init.data["callee"].data["name"] in ("Vec::new", "VecDeque::new") or init.kind == "macro" and init.data["name"] == "vec" and not init.data["args"] or init.kind == "macro" and init.data["name"] == "vec_repeat" and init.data["args"][0].kind == "path" and init.data["args"][0].data["name"] == "None")
        ):
            if elem_ty := self._infer_local_vec_elem(blk, pat.name):
                ann_ty = Ty("vec", args=(elem_ty,))
        if init is not None and init.kind == "closure" and pat.kind == "ident" and not pat.mutable and not init.data["is_move"] and not self._returns(init.data["body"]) and not self._acts(init.data["body"]):
            # Written out at each call, with the names as they are here.
            self._scopes[-1][pat.name] = ("", Ty("closure"))
            self._closures[pat.name] = (init, [dict(s) for s in self._scopes])
            return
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
        if pat.kind != "ident" and init is not None:
            tmp = self._fresh_tmp("_let")
            pre = []
            val = self._emit_expr(init, eff_ty, pre)
            self._flush_pre(pre, out, indent)
            out.append(f"{indent}{self._c_ty(eff_ty)} {tmp} = {val};")
            self._emit_destructure(pat, tmp, eff_ty, out, indent)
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

    def _emit_leave(self, e: Expr, out: list[str], indent: str) -> None:
        """``break`` and ``continue``, which C has for the innermost loop only."""
        label = e.data.get("label")
        loop = next((x for x in reversed(self._loops) if label is None or x["label"] == label), None)
        if loop is None:
            self._refuse(f"{e.kind} {label} out of a block")
        if e.data.get("value") is not None:
            if not loop["into"]:
                self._refuse("break with a value of a type that is not known here")
            pre: list[str] = []
            val = self._emit_expr(e.data["value"], loop["ty"], pre)
            self._flush_pre(pre, out, indent)
            out.append(f"{indent}{loop['into']} = {val};")
        if loop is self._loops[-1]:
            out.append(f"{indent}{e.kind};")
        else:
            loop[e.kind] = True
            out.append(f"{indent}goto {loop['name']}_{e.kind};")

    def _emit_ctrl(self, e: Expr, out: list[str], indent: str, into: str = "", into_ty: Ty | None = None) -> None:
        if e.kind not in ("while", "while_let", "loop", "for"):
            self._emit_ctrl_plain(e, out, indent)
            return
        loop = {"label": e.data.get("label"), "name": self._fresh_tmp("_loop"), "into": into, "ty": into_ty}
        self._loops.append(loop)
        body = e.data["body"]
        if loop["label"]:
            tail = [Stmt("semi", body.line, {"expr": body.tail})] if body.tail else []
            e = Expr(e.kind, e.line, {**e.data, "body": Block([*body.stmts, *tail, Stmt("next", body.line, {"loop": loop})], None, body.line)})
        self._emit_ctrl_plain(e, out, indent)
        self._loops.pop()
        if loop.get("break"):
            out.append(f"{indent}{loop['name']}_break: ;")

    def _emit_through(self, e: Expr, out: list[str], indent: str) -> bool:
        """``if let Some(x) = v.last_mut()`` and ``for x in v.iter_mut()``: ``x`` points into the vector."""
        d = e.data
        src = d["scrut"] if e.kind == "if_let" else d["iter"]
        if e.kind == "for" and src.kind == "ref" and src.data.get("mutable"):
            src = Expr("method", e.line, {"obj": src.data["expr"], "name": "iter_mut", "args": [], "targs": []})
        if src.kind != "method" or src.data["name"] not in (("iter_mut",) if e.kind == "for" else ("last_mut", "first_mut", "get_mut")):
            return False
        ty, pat = self._infer(src.data["obj"]), d["pattern"]
        if e.kind == "if_let":
            pat = pat.sub[0] if pat.kind == "tuple_struct" and pat.name.split("::")[-1] == "Some" and pat.sub else pat
        if ty.kind != "vec" or ty.name == "set" or pat.kind != "ident":
            return False
        pre: list[str] = []
        place, at = self._emit_place(src.data["obj"], pre), self._fresh_tmp("_at")
        first = f"(size_t)({self._emit_expr(src.data['args'][0], TY_USIZE, pre)})" if src.data["args"] else f"{place}.len - 1" if src.data["name"] == "last_mut" else "0"
        out.append(f"{indent}{{")
        self._flush_pre(pre, out, indent)
        out.append(f"{indent}size_t {at} = {first};")
        out.append(f"{indent}if ({at} < {place}.len) {{" if e.kind == "if_let" else f"{indent}for (; {at} < {place}.len; ++{at}) {{")
        refs, self._mut_ref_params = self._mut_ref_params, set(self._mut_ref_params)
        self._push_scope()
        name = self._bind(pat.name, ty.args[0])
        self._mut_ref_params.add(pat.name)
        out.append(f"{indent}    {self._c_value_ty(ty.args[0])}* {name} = &{place}.data[{at}];")
        self._emit_block(d["then"] if e.kind == "if_let" else d["body"], out, indent + "    ", False)
        self._pop_scope()
        self._mut_ref_params = refs
        if e.kind == "if_let" and d["else"] is not None:
            out.append(f"{indent}}} else {{")
            el = d["else"]
            if el.kind == "block":
                self._emit_block(el.data["block"], out, indent + "    ", False)
            else:
                self._emit_ctrl(el, out, indent + "    ")
        out.append(f"{indent}}} }}")
        return True

    def _emit_ctrl_plain(self, e: Expr, out: list[str], indent: str) -> None:
        if e.kind in ("if_let", "for") and self._emit_through(e, out, indent):
            return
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
            if pre:  # belongs to each test, not only to the first one
                out.append(f"{indent}while (true) {{")
                self._flush_pre(pre, out, indent + "    ")
                out.append(f"{indent}    if (!({cond})) break;")
            else:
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
            if self._infer(it).kind == "map":
                it = Expr("method", it.line, {"obj": it, "name": "iter", "args": [], "targs": []})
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
                and self._infer(it.data["obj"]).name != "sorted"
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
                if raw_name is None and pat.kind != "wild":
                    self._emit_destructure(pat, vn, et, out, indent + "    ")
                self._emit_block(d["body"], out, indent + "    ", False)
                out.append(f"{indent}}} }}")
            self._pop_scope()
        elif k == "match":
            self._emit_match_arms(d, out, indent, mode="stmt")

    # ---- Expressions ----
    def _emit_expr(self, e: Expr, expected: Ty | None = None, pre: list[str] | None = None) -> str:
        pre = [] if pre is None else pre
        k, d = e.kind, e.data
        if expected and k in ("path", "field", "tuple_field", "index", "deref") and self._copies(expected):
            return self._emit_clone(self._emit_expr(e, None, pre), expected, pre)
        if k == "ref" and d["expr"].kind in ("path", "field", "tuple_field", "index"):
            expected = None if expected and self._copies(expected) else expected
        if k == "held":
            return d["text"]
        if k == "path" and self._infer(e).kind == "ordering" and "::" in d["name"]:
            return str(("Less", "Equal", "Greater").index(d["name"].split("::")[-1]) - 1)
        if k == "range":
            if d["start"] is None or d["end"] is None:
                self._refuse("a range without an end as a value")
            ty, cty = self._infer(e), self._c_ty(self._infer(e))
            tmp, i, end = self._fresh_tmp("_rng"), self._fresh_tmp("_i"), self._fresh_tmp("_end")
            vals = [self._emit_expr(d[s], ty.args[0], pre) for s in ("start", "end")]
            one = self._c_ty(ty.args[0])
            pre.append(f"{cty} {tmp} = {cty}_new(); {{ {one} {i} = {vals[0]}, {end} = {vals[1]}; for (; {i} < {end}; ++{i}) {cty}_push(&{tmp}, {i});{f' if ({i} == {end}) {cty}_push(&{tmp}, {i});' if d['inclusive'] else ''} }}")
            return tmp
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
                return f"(*{found[0]})" if nm in self._mut_ref_params or nm == "self" and self._cur_self_is_ptr else found[0]
            if "::" in nm:
                en, vn = nm.split("::")[-2], nm.split("::")[-1]
                if en in self.prog.enums:
                    if _is_c_enum(self.prog.enums[en]):
                        return f"{self._ident(en)}__{self._ident(vn)}"
                    return f"{self._ident(en)}__make_{self._ident(vn)}()"
                if cexpr := self._const_path_expr(nm):
                    return cexpr
            if nm.split("::")[-1] in self._computed:
                return self._emit_computed_const(nm.split("::")[-1])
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
            if obj_e.kind == "path" and obj_e.data["name"] == "self" and self._cur_self_is_ptr:
                return f"{self._lookup('self')[0]}->{self._ident(d['name'])}"
            return f"{self._emit_expr(obj_e, None, pre)}.{self._ident(d['name'])}"
        if k == "tuple_field":
            if d["obj"].kind == "path" and d["obj"].data["name"] == "self" and self._cur_self_is_ptr:
                return f"{self._lookup('self')[0]}->_{d['index']}"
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
        if k == "tuple":
            ty = expected if expected and expected.kind == "tuple" and len(expected.args) == len(d["elems"]) else self._infer(e)
            tmp = self._fresh_tmp("_tup")
            vals = [self._emit_expr(x, t, pre) or "0" for x, t in zip(d["elems"], ty.args)]
            pre.append(f"{self._c_ty(ty)} {tmp} = {{ {', '.join(vals)} }};")
            return tmp
        if k == "loop":
            ty = expected if expected and expected.kind not in ("unknown", "unit", "never") else self._loop_ty(e)
            tmp = self._zero(ty, pre)
            self._emit_ctrl(e, pre, "", tmp if tmp != "0" else "", ty)
            return tmp
        if k in ("return", "break", "continue"):   # leaves before there is a value
            self._emit_block(Block([Stmt("semi", e.line, {"expr": e})]), pre, "", False)
            return self._zero(expected, pre)
        self.prog.traps[f"expr:{k}"] = f"unmapped {k}"
        return self._emit_trap_expr(f"unmapped {k}", pre, expected)

    def _emit_computed_const(self, name: str) -> str:
        """A constant that C cannot write as one: made when first asked for, and never changed."""
        fn = f"{self._ident(name)}__const"
        if name not in self._const_defs:
            c = self._computed[name]
            ty = self.prog.resolve_ty(c.ty)
            cty = self._c_ty(ty)
            self._const_defs[name] = (f"{cty} {fn}(void);", [])
            scopes, self._scopes = self._scopes, [{}]
            refs, self._mut_ref_params = self._mut_ref_params, set()
            pre: list[str] = []
            val = self._emit_expr(c.value, ty, pre)
            self._scopes, self._mut_ref_params = scopes, refs
            body = [f"{cty} {fn}(void) {{", "    static bool made = false;", f"    static {cty} it;", "    if (!made) {", *(f"        {p}" for p in pre), f"        it = {val};", "        made = true;", "    }", "    return it;", "}"]
            self._const_defs[name] = (f"{cty} {fn}(void);", body)
        return f"{fn}()"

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
        if (known := self._lookup(nm)) and known[1].kind == "closure":
            fn, scopes = self._closures[nm]
            tys = [self.prog.resolve_ty(p.ty) if p.ty is not None else self._infer(a) for p, a in zip(fn.data["params"], args)]
            vals = self._emit_in_order(args, tys, pre)
            here, self._scopes = self._scopes, [dict(s) for s in scopes]
            text = self._inline(fn, vals, tys, pre, expected)
            self._scopes = here
            return text
        if shared := self._emit_call_shared(nm, args, expected, pre):
            return shared
        if nm == "Some":
            et = expected.args[0] if (expected and expected.kind == "option" and expected.args) else (self._infer(args[0]) if args else TY_I64)
            return f"{self._opt_name_for(et)}_some({self._emit_expr(args[0], et, pre)})"
        if nm == "Ok":
            ot = expected.args[0] if (expected and expected.kind == "result" and expected.args) else (self._infer(args[0]) if args else TY_I64)
            name = self._res_name_of(expected) if expected and expected.kind == "result" else self._res_name_for(ot)
            return f"{name}_ok({self._emit_expr(args[0], ot, pre) or 0})"
        if nm == "Err":
            ot = expected.args[0] if (expected and expected.kind == "result" and expected.args) else TY_I64
            if expected and expected.kind == "result":
                return f"{self._res_name_of(expected)}_err({self._emit_expr(args[0], expected.args[1] if len(expected.args) > 1 else TY_STRING, pre)})"
            return f"{self._res_name_for(ot, self._infer(args[0]))}_err({self._emit_expr(args[0], TY_STRING, pre)})"
        if nm == "String::from":
            return f"umig_str_clone({self._emit_expr(args[0], None, pre)})" if args else "umig_str_empty()"
        if nm == "String::new":
            return "umig_str_empty()"
        if nm in ("str::from_utf8", "std::str::from_utf8", "core::str::from_utf8"):
            self.prog.traps[nm] = f"unmapped call {nm}"
            return f"UmigResStr_err(umig_str_new({_escape_str(nm)}))"
        if nm in ("HashSet::new", "BTreeSet::new") and expected and expected.kind == "vec":
            return f"{self._c_ty(expected)}_new()"
        if nm in ("Vec::new", "VecDeque::new"):
            et = expected.args[0] if (expected and expected.kind == "vec" and expected.args) else TY_I64
            return f"{self._vec_name_for(et)}_new()"
        if nm in ("HashMap::new", "BTreeMap::new", "std::collections::HashMap::new", "std::collections::BTreeMap::new"):
            return f"{self._c_ty(expected) if (expected and expected.kind == 'map') else 'UmigMapStrI64'}_new()"
        short = nm.split("::")[-1]
        if short in self.prog.structs and self.prog.structs[short].is_tuple:
            return self._emit_struct_lit({"name": short, "base": None, "fields": [(f"_{i}", a) for i, a in enumerate(args)]}, pre)
        sig = self._fn_sigs.get(nm, self._fn_sigs.get(short, ([], TY_UNIT)))[0]
        fn_def = self.prog.functions.get(nm) or self.prog.functions.get(short)
        cargs: list[str] = []
        if not (fn_def and any(_is_mut_ref_param(p) for p in fn_def.params)):
            return f"{self._ident(short)}({', '.join(self._emit_in_order(args, [sig[i] if i < len(sig) else None for i in range(len(args))], pre))})"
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
        if ty.kind == "tuple":
            pre.append(f"{cty} {tmp} = {val};")
            for n, fty in enumerate(ty.args):
                if self._owns_heap(fty):
                    pre.append(f"{tmp}._{n} = {self._emit_clone(f'{tmp}._{n}', fty, pre)};")
            return tmp
        if ty.kind == "struct":
            pre.append(f"{cty} {tmp} = {val};")
            for name, fty in self._clone_fields(ty):
                if self._owns_heap(fty):
                    at = f"{tmp}.{self._ident(name)}"
                    pre.append(f"{at} = {self._emit_clone(at, fty, pre)};")
            return tmp
        return self._emit_trap_expr(f"clone of {ty.kind}", pre, ty)

    def _emit_sequence(self, mn: str, ot: Ty, src: str, args: list[Expr], d: dict, pre: list[str]) -> str:
        if mn == "iter":
            return src
        if mn == "chars":
            return f"umig_str_chars({src})"
        if mn == "to_vec":
            return self._emit_clone(src, ot, pre)
        rt = self._infer_method(ot, mn, d)
        cty, cot = self._c_ty(rt), self._c_ty(ot)
        val, tmp, i = self._fresh_tmp("_seq"), self._fresh_tmp("_r"), self._fresh_tmp("_i")
        pre.append(f"{cot} {val} = {src};")
        if mn in ("first", "last", "get"):
            at = "0" if mn == "first" else f"{val}.len - 1" if mn == "last" else f"(size_t)({self._emit_expr(args[0], TY_USIZE, pre)})"
            pre.append(f"size_t {i} = {at}; {cty} {tmp} = {i} < {val}.len ? {cty}_some({val}.data[{i}]) : {cty}_none();")
            return tmp
        loop = f"for (size_t {i} = 0; {i} < {val}.len; ++{i})"
        if mn == "sum":
            item = f"{val}.data[{i}]"
            step = self._checked_arith("add", rt, tmp, item) if rt.is_int() else f"{tmp} + {item}"
            if not (rt.is_int() or rt.is_float()):
                self._refuse("sum of values that are not numbers")
            pre.append(f"{cty} {tmp} = {'-0.0' if rt.is_float() else '0'}; {loop} {tmp} = {step};")
            return tmp
        if mn == "rev":
            pre.append(f"{cty} {tmp} = {cty}_new(); {loop} {cty}_push(&{tmp}, {val}.data[{val}.len - 1 - {i}]);")
        else:
            pair = self._c_ty(rt.args[0])
            pre.append(f"{cty} {tmp} = {cty}_new(); {loop} {{ {pair} p = {{ {i}, {val}.data[{i}] }}; {cty}_push(&{tmp}, p); }}")
        return tmp

    def _emit_method(self, d: dict, expected: Ty | None, pre: list[str]) -> str:
        obj_e, mn, args = d["obj"], d["name"], d["args"]
        if (chained := self._emit_chain(d, expected, pre)) is not None:
            return chained
        ot = self._infer(obj_e)
        changes = mn in _CHANGING or ot.kind in ("struct", "enum") and any(p.is_self and p.self_mut for p in getattr(self.prog.methods.get((ot.name, mn)), "params", ()))
        os_s = self._emit_place(obj_e, pre) if changes else self._emit_expr(obj_e, None, pre)
        if ot.kind == "vec" and mn == "iter" or ot.is_str_like() and mn == "chars" or mn in ("enumerate", "rev", "sum", "to_vec", "first", "last", "get") and ot.kind == "vec":
            return self._emit_sequence(mn, ot, os_s, args, d, pre)
        if num := self._emit_numeric_method(mn, ot, os_s, args, pre):
            return num
        # Resolve user-defined struct/enum methods before container helpers so names like
        # .insert() / .get() / .remove() on user types never dispatch to Vec/Map helpers.
        if ot.kind in ("struct", "enum") and (ot.name, mn) in self.prog.methods:
            mfn = self.prog.methods[(ot.name, mn)]
            changes_self = any(p.is_self and p.self_mut for p in mfn.params)
            if changes_self and obj_e.kind in ("call", "method", "struct_lit"):
                os_s = self._hold(os_s, obj_e, pre)
            recv = f"&{os_s}" if changes_self else os_s
            sig = [self.prog.resolve_ty(p.ty) for p in mfn.params if not p.is_self]
            cargs = self._emit_in_order(args, [sig[i] if i < len(sig) else None for i in range(len(args))], pre)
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
        if mn == "split_whitespace":
            return f"umig_str_split_whitespace({os_s})"
        if mn in ("trim", "trim_start", "trim_end", "to_uppercase", "to_lowercase"):
            return f"umig_str_{mn}({os_s})"
        if ot.is_str_like() and args and mn in ("strip_prefix", "strip_suffix", "starts_with", "ends_with", "split", "find", "contains", "replace"):
            if args[0].kind == "closure":
                self.prog.traps[f"method:{mn}"] = f"unmapped method .{mn}() with a function"
                return self._emit_trap_expr(f"unmapped method .{mn}() with a function", pre, self._infer_method(ot, mn, d))
            if self._infer(args[0]).kind == "char":
                text = Expr("macro", args[0].line, {"name": "format", "args": [Expr("str", args[0].line, {"value": "{}"}), args[0]]})
                args = [text, *args[1:]]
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
            dst = self.prog.resolve_ty(targs[0]) if targs else expected.args[0] if expected and expected.kind == "result" and expected.args else TY_I64
            if dst.is_int() and dst.kind != "i64":
                return self._emit_parse_int(os_s, dst, pre)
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
            got = f"{self._c_ty(ot)}_get({os_s}, {self._emit_expr(args[0], ot.args[0] if ot.args else None, pre)})"
            if len(ot.args) < 2 or ot.args[1].is_str_like() or ot.args[1].kind == "i64":
                return got
            raw, tmp, cty = self._fresh_tmp("_got"), self._fresh_tmp("_val"), self._opt_name_for(ot.args[1])
            pre.append(f"UmigOptI64 {raw} = {got}; {cty} {tmp} = {raw}.is_some ? {cty}_some(({self._c_ty(ot.args[1])}){raw}.val) : {cty}_none();")
            return tmp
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
        if mn == "ok_or" and ot.kind == "option":
            rt = self._infer_method(ot, mn, d)
            tmp, name = self._fresh_tmp("_opt"), self._c_ty(rt)
            err = self._emit_expr(args[0], None, pre)
            pre.append(f"{self._c_ty(ot)} {tmp} = {os_s};")
            return f"({tmp}.is_some ? {name}_ok({tmp}.val) : {name}_err({err}))"
        if mn == "map_err":
            self.prog.traps["method:map_err"] = "unmapped method .map_err()"
            return self._emit_trap_expr("unmapped method .map_err()", pre, ot)
        self.prog.traps[f"method:{mn}"] = f"unmapped method .{mn}()"
        return self._emit_trap_expr(f"unmapped method .{mn}()", pre, expected)

    # ---- Format & Macros ----
    def _fmt_single_arg(self, expr: Expr, spec: str, pre: list[str]) -> str:
        val, ty = self._emit_expr(expr, None, pre), self._infer(expr)
        fill, align, zero_pad, width, prec, kind = _parse_fmt_spec(spec)
        flags = spec[:-1] if kind and kind in "xXob" else spec
        if kind not in ("", "x", "X", "o", "b", "f", "?") or "$" in spec or "*" in spec or "+" in flags or "#" in flags and fill != "#" or prec is not None and not ty.is_float():
            self.prog.traps[f"format:{spec}"] = f"unmapped format {{:{spec}}}"
            return self._emit_trap_expr(f"unmapped format {{:{spec}}}", pre, TY_STRING)
        if ty.is_str_like() or ty.kind in ("bool", "char"):
            align = align if any(c in spec for c in "<>^") else "<"
        if kind == "?" and ty.kind not in ("str", "string") and not ty.is_int() and ty.kind != "bool" or ty.kind in ("struct", "enum", "vec", "map", "option", "result", "tuple", "unit"):
            if kind == "?" and (width or prec is not None):
                return self._emit_trap_expr(f"unmapped format {{:{spec}}}", pre, TY_STRING)
            return self._show(val, ty, kind == "?", pre)
        if kind == "x":
            return f"umig_fmt_hex_padded((uint64_t)({val}), {width}, false, {'true' if zero_pad else 'false'})"
        if kind == "X":
            return f"umig_fmt_hex_padded((uint64_t)({val}), {width}, true, {'true' if zero_pad else 'false'})"
        if kind == "o":
            return f"umig_fmt_oct_padded((uint64_t)({val}), {width}, {'true' if zero_pad else 'false'})"
        if kind == "b":
            raw = f"umig_fmt_bin((uint64_t)({val}))"
            return f"umig_fmt_pad({raw}, {width}, '{'0' if zero_pad else fill}', '{align}')" if width > 0 else raw
        if ty.is_float() and prec is not None:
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
        if width and any(c in spec for c in "<>^") and not zero_pad:
            return f"umig_fmt_pad({self._show(val, ty, False, pre)}, {width}, '{fill}', '{align}')"
        if ty.is_unsigned():
            return f"umig_fmt_u64_padded((uint64_t)({val}), {width}, {'true' if zero_pad else 'false'})"
        return f"umig_fmt_i64_padded((int64_t)({val}), {width}, {'true' if zero_pad else 'false'})"

    def _show(self, val: str, ty: Ty, debug: bool, pre: list[str]) -> str:
        """The text of ``{}`` or ``{:?}`` for a value of any type."""
        own = ty.kind in ("struct", "enum") and (ty.name, "fmt") in self.prog.methods
        impls = self.prog.trait_impls.get(ty.name, []) if own else []
        if own and ("Debug" if debug else "Display") in impls:
            if "Debug" in impls and "Display" in impls:
                self._refuse(f"both Display and Debug written for {ty.name}")
            tmp = self._fresh_tmp("_text")
            pre.append(f"UmigStr {tmp} = umig_str_empty(); (void){self._ident(ty.name)}__M__fmt({val}, &{tmp});")
            return tmp
        if ty.is_str_like():
            return f"umig_fmt_debug_str({val})" if debug else val
        if ty.is_int():
            return f"umig_fmt_{'u' if ty.is_unsigned() else 'i'}64_padded(({'u' if ty.is_unsigned() else ''}int64_t)({val}), 0, false)"
        if ty.kind == "bool":
            return f"umig_fmt_bool({val})"
        if ty.kind == "char":
            return f"umig_fmt_debug_char({val})" if debug else f"umig_fmt_char({val})"
        if ty.is_float() and debug:
            return f"umig_fmt_debug_float(umig_fmt_{ty.kind}({val}))"
        if ty.kind == "unit" and debug:
            return self._str_lit_expr("()")
        if not debug or ty.kind not in ("vec", "option", "result", "tuple", "struct", "enum") or ty.kind in ("struct", "enum") and "Debug" not in (self.prog.structs.get(ty.name) or self.prog.enums[ty.name]).derives:
            what = f"unmapped {{{':?' if debug else ''}}} of {ty.kind} {ty.name}".rstrip()
            self.prog.traps[f"format:{ty.kind}"] = what
            return self._emit_trap_expr(what, pre, TY_STRING)
        tmp, src = self._fresh_tmp("_text"), self._fresh_tmp("_of")
        pre.append(f"UmigStr {tmp} = umig_str_empty(); {self._c_ty(ty)} {src} = {val};")

        def put(text: str) -> str:
            return f"umig_str_push_str(&{tmp}, {self._str_lit_expr(text)});"

        def part(at: str, t: Ty) -> str:
            sub: list[str] = []
            shown = self._show(at, t, True, sub)
            return f"{' '.join(sub)} umig_str_push_str(&{tmp}, {shown});"

        def fields(name: str, named: list[tuple[str, str, Ty]], loose: bool) -> str:
            if not named:
                return put(name)
            texts = [part(at, t) if loose else put(f"{n}: ") + part(at, t) for n, at, t in named]
            return put(name + ("(" if loose else " { ")) + put(", ").join(texts) + put(")" if loose else " }")

        if ty.kind == "vec":
            i = self._fresh_tmp("_i")
            pre.append(f"{put('[')} for (size_t {i} = 0; {i} < {src}.len; ++{i}) {{ if ({i}) {put(', ')} {part(f'{src}.data[{i}]', ty.args[0])} }} {put(']')}")
        elif ty.kind == "option":
            pre.append(f"if ({src}.is_some) {{ {fields('Some', [('', f'{src}.val', ty.args[0])], True)} }} else {put('None')}")
        elif ty.kind == "result":
            pre.append(f"if ({src}.is_ok) {{ {fields('Ok', [('', f'{src}.ok', ty.args[0])], True)} }} else {{ {fields('Err', [('', f'{src}.err', ty.args[1])], True)} }}")
        elif ty.kind == "tuple":
            pre.append(put("(") + put(", ").join(part(f"{src}._{i}", t) for i, t in enumerate(ty.args)) + put(",)" if len(ty.args) == 1 else ")"))
        elif ty.kind == "struct":
            sdef = self.prog.structs[ty.name]
            pre.append(fields(ty.name, [(f.name, f"{src}.{self._ident(f.name)}", self.prog.resolve_ty(f.ty)) for f in sdef.fields], sdef.is_tuple))
        else:
            edef, nm = self.prog.enums[ty.name], self._ident(ty.name)
            plain = _is_c_enum(edef)
            for v in edef.variants:
                vn = self._ident(v.name)
                named = [("", f"{src}.{vn}_{i}", self.prog.resolve_ty(t)) for i, t in enumerate(v.tuple_types)] or [(f.name, f"{src}.{vn}_{self._ident(f.name)}", self.prog.resolve_ty(f.ty)) for f in v.struct_fields]
                pre.append(f"if ({src + ' == ' + nm + '__' + vn if plain else src + '.tag == ' + nm + 'Tag__' + vn}) {{ {fields(v.name, named, bool(v.tuple_types))} }}")
        return tmp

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
        if mn in ("write", "writeln") and args and self._infer(args[0]).kind == "string":
            text = self._emit_fmt(args[1:], pre) if len(args) > 1 else "umig_str_empty()"
            pre.append(f"umig_str_push_str(&{self._emit_place(args[0], pre)}, {text});")
            if mn == "writeln":
                pre.append(f"umig_str_push_str(&{self._emit_place(args[0], pre)}, {self._str_lit_expr(chr(10))});")
            return f"{self._res_name_for(TY_UNIT)}_ok(0)"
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
            compound = a_t.kind in ("vec", "option", "tuple", "struct", "enum", "result")
            cmp = f"umig_str_eq({a_s}, {b_s})" if (a_t.is_str_like() or b_t.is_str_like()) else self._same(a_s, b_s, a_t, pre) if compound else f"(({a_s}) == ({b_s}))"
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
