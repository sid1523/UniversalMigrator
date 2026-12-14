"""Type inference and normalization pass over UIR modules."""
from __future__ import annotations

from dataclasses import fields as dc_fields

from universal_migrator.uir.nodes import (
    Assign, AugAssign, Binary, Call, Cast, Decl, DictLit,
    DoWhile, ExprStmt, FieldAccess, ForEach, ForRange, If, Index, Intrinsic,
    ListLit, Lit, MethodCall, NewStruct, Print, Return, Slice, StaticCall,
    Switch, T_ANY, T_BOOL, T_BYTES, T_F64, T_I32, T_I64, T_STR,
    T_U8, T_U16, T_U32, T_U64, T_VOID, Ternary, Throw, TryCatch, TupleLit,
    UIRExpr, UIRFunc, UIRModule, UIRStmt, UIRStruct, UIRType,
    Unary, Var, While, t_dict, t_list, t_struct, t_tuple,
)

INTRINSIC_RETURN_TYPES: dict[str, UIRType] = {
    # Bitwise / wrapping
    "wrap_add32": T_U32, "wrap_sub32": T_U32, "wrap_mul32": T_U32,
    "wrap_add64": T_U64, "wrap_sub64": T_U64, "wrap_mul64": T_U64,
    "rotl32": T_U32, "rotr32": T_U32, "rotl64": T_U64, "rotr64": T_U64,
    "clz32": T_I64, "ctz32": T_I64, "clz64": T_I64, "ctz64": T_I64,
    "popcount32": T_I64, "popcount64": T_I64,
    "bswap32": T_U32, "bswap64": T_U64,
    "ushr32": T_U32, "ushr64": T_U64,
    # Math
    "sqrt": T_F64, "cbrt": T_F64, "pow": T_F64, "exp": T_F64, "expm1": T_F64,
    "log": T_F64, "log1p": T_F64, "log2": T_F64, "log10": T_F64,
    "sin": T_F64, "cos": T_F64, "tan": T_F64, "asin": T_F64, "acos": T_F64,
    "atan": T_F64, "atan2": T_F64, "sinh": T_F64, "cosh": T_F64, "tanh": T_F64,
    "floor": T_F64, "ceil": T_F64, "round": T_F64, "trunc": T_F64, "fabs": T_F64,
    "fmod": T_F64, "hypot": T_F64, "copysign": T_F64,
    "isnan": T_BOOL, "isinf": T_BOOL, "isfinite": T_BOOL,
    "gcd": T_I64, "lcm": T_I64, "isqrt": T_I64,
    "fdiv": T_I64, "fmod_py": T_I64,
    # String
    "str_len": T_I64, "str_byte_len": T_I64, "str_utf16_len": T_I64, "str_char_at": T_STR, "str_byte_at": T_U8,
    "str_slice": T_STR, "str_concat": T_STR, "str_repeat": T_STR, "str_reverse": T_STR,
    "str_find": T_I64, "str_rfind": T_I64, "str_count": T_I64, "str_contains": T_BOOL,
    "str_starts": T_BOOL, "str_ends": T_BOOL, "str_replace": T_STR,
    "str_split": t_list(T_STR), "str_join": T_STR,
    "str_strip": T_STR, "str_lstrip": T_STR, "str_rstrip": T_STR,
    "str_lower": T_STR, "str_upper": T_STR,
    "str_from_int": T_STR, "str_from_uint": T_STR, "str_from_float": T_STR,
    "str_from_bool": T_STR, "str_from_char": T_STR,
    "str_to_int": T_I64, "str_to_int_base": T_I64, "str_to_float": T_F64,
    "str_hex_lower": T_STR, "str_hex_upper": T_STR,
    "str_is_digit": T_BOOL, "str_is_alpha": T_BOOL, "str_is_alnum": T_BOOL,
    "str_is_space": T_BOOL, "str_is_upper": T_BOOL, "str_is_lower": T_BOOL,
    "str_to_chars": t_list(T_STR), "auto_len": T_I64, "bisect_left": T_I64, "bisect_right": T_I64,
    "str_filter_not_in": T_STR, "str_dedup": T_STR, "c_str_byte": T_I64,
    "char_is_digit": T_BOOL, "char_is_alpha": T_BOOL, "char_is_alnum": T_BOOL,
    "char_is_space": T_BOOL, "char_to_lower": T_I64, "char_to_upper": T_I64,
    "ord": T_I64, "chr": T_STR,
    # Bytes
    "str_to_bytes": T_BYTES, "bytes_to_str": T_STR, "bytes_new": T_BYTES,
    "bytes_len": T_I64, "bytes_get": T_U8, "bytes_set": T_VOID,
    "bytes_push": T_VOID, "bytes_append": T_VOID, "bytes_slice": T_BYTES,
    "bytes_eq": T_BOOL, "bytes_fill": T_VOID, "bytes_copy": T_BYTES,
    "bytes_to_hex": T_STR, "bytes_concat": T_BYTES,
    # List
    "list_len": T_I64, "list_push": T_VOID, "list_clear": T_VOID,
    "list_sort": T_VOID, "list_reverse": T_VOID, "list_contains": T_BOOL,
    "list_find": T_I64, "list_extend": T_VOID, "list_fill": T_VOID,
    # Dict
    "dict_len": T_I64, "dict_set": T_VOID, "dict_has": T_BOOL, "dict_del": T_VOID,
    # CLI / IO
    "assert": T_VOID,
    "cli_argc": T_I64, "cli_arg": T_STR, "cli_exit": T_VOID,
    "file_read": T_STR, "file_write": T_VOID, "file_exists": T_BOOL,
    "file_size": T_I64, "stdin_read": T_STR,
}


_INT_ORDER = {"u8": 1, "u16": 2, "i32": 3, "u32": 4, "i64": 5, "u64": 6}


def promote_numeric(a: UIRType, b: UIRType) -> UIRType:
    if a == T_F64 or b == T_F64:
        return T_F64
    if a == b and a.is_int:
        return a
    if a.is_int and b.is_int:
        # Preserve signedness if mixing signed with smaller unsigned
        if (a == T_I64 and b != T_U64) or (b == T_I64 and a != T_U64):
            return T_I64
        if (a == T_I32 and b in (T_U8, T_U16)) or (b == T_I32 and a in (T_U8, T_U16)):
            return T_I32
        return a if _INT_ORDER.get(a.kind, 5) >= _INT_ORDER.get(b.kind, 5) else b
    if a != T_ANY:
        return a
    if b != T_ANY:
        return b
    return T_I64


_DC_FIELDS: dict[type, tuple[str, ...]] = {}


def _dc_field_names(node) -> tuple[str, ...] | None:
    cls = type(node)
    names = _DC_FIELDS.get(cls)
    if names is not None:
        return names
    if hasattr(cls, "__dataclass_fields__"):
        names = tuple(f.name for f in dc_fields(cls))
        _DC_FIELDS[cls] = names
        return names
    return None


def _iter_stmts(body: list[UIRStmt]):
    """Iterate all statements in a UIR statement tree (depth-first)."""
    todo = list(body)
    while todo:
        st = todo.pop()
        yield st
        cls = type(st)
        if cls is If:
            todo.extend(st.then_body)
            todo.extend(st.else_body)
        elif cls is While or cls is DoWhile or cls is ForRange or cls is ForEach:
            todo.extend(st.body)
        elif cls is Switch:
            for c in st.cases:
                todo.extend(c.body)
        elif cls is TryCatch:
            todo.extend(st.try_body)
            todo.extend(st.catch_body)
            todo.extend(st.finally_body)


class TypeInferencer:
    def __init__(self, mod: UIRModule) -> None:
        self.mod = mod
        self.consts: dict[str, UIRType] = {}
        self.enums: dict[str, set[str]] = {}
        self.structs: dict[str, UIRStruct] = {}
        self.funcs: dict[str, UIRFunc] = {}

    def run(self) -> UIRModule:
        for e in self.mod.enums:
            self.enums[e.name] = {v for v, _ in e.variants}
        for s in self.mod.structs:
            self.structs[s.name] = s
        for f in self.mod.functions:
            self.funcs[f.name] = f
        for c in self.mod.constants:
            inferred = self._infer_expr(c.value, {})
            if c.ty == T_ANY and inferred != T_ANY:
                c.ty = inferred
            self.consts[c.name] = c.ty

        if self.mod.source_lang in ("c", "cpp"):
            self._promote_mutated_c_char_buffers()
        self._qualify_struct_members()
        self._normalize_const_lits()
        funcs_with_any = {
            name: fn for name, fn in self.funcs.items()
            if any(p.ty == T_ANY for p in fn.params)
        }
        call_sites = self._collect_calls_to_funcs(funcs_with_any) if funcs_with_any else ()
        all_funcs = list(self.mod.functions)
        for s in self.mod.structs:
            all_funcs.extend(s.methods)
            all_funcs.extend(s.static_methods)
        # Multiple passes so forward calls, call-site param types, and return types converge
        call_arg_types: dict[tuple[int, int], set[UIRType]] = {}
        for call_node, fn in call_sites:
            for pidx, (p, a) in enumerate(zip(fn.params, call_node.args)):
                if a.ty != T_ANY:
                    call_arg_types.setdefault((id(fn), pidx), set()).add(a.ty)
        for _ in range(4):
            sig_changed = False
            # Propagate argument types from call sites to unannotated (T_ANY) parameters
            for call_node, fn in call_sites:
                for pidx, (p, a) in enumerate(zip(fn.params, call_node.args)):
                    if p.ty == T_ANY and a.ty != T_ANY:
                        seen_types = call_arg_types.get((id(fn), pidx), set())
                        if self.mod.source_lang == "python" and len(seen_types) > 1:
                            continue
                        p.ty = a.ty
                        sig_changed = True
            prev_ret = [f.return_ty for f in all_funcs]
            prev_params = [[p.ty for p in f.params] for f in all_funcs]
            for s in self.mod.structs:
                s_consts: dict[str, UIRType] = {}
                for c in s.constants:
                    prev_cty = c.ty
                    it = self._infer_expr(c.value, s_consts)
                    if c.ty == T_ANY and it != T_ANY:
                        c.ty = it
                    if c.ty != prev_cty:
                        sig_changed = True
                    s_consts[c.name] = c.ty
                for m in s.methods:
                    self._infer_func(m, owner=s)
                for m in s.static_methods:
                    self._infer_func(m, owner=s, is_static=True)
            for f in self.mod.functions:
                self._infer_func(f)
            main_env: dict[str, UIRType] = {}
            self._infer_stmts(self.mod.main_body, main_env, None)
            if not sig_changed:
                for idx, f in enumerate(all_funcs):
                    if f.return_ty != prev_ret[idx] or [p.ty for p in f.params] != prev_params[idx]:
                        sig_changed = True
                        break
            if not sig_changed and not any(
                p.ty == T_ANY and a.ty != T_ANY
                and not (self.mod.source_lang == "python" and len(call_arg_types.get((id(fn), pidx), set())) > 1)
                for call_node, fn in call_sites
                for pidx, (p, a) in enumerate(zip(fn.params, call_node.args))
            ):
                break

        # Final fallback: replace any remaining T_ANY params with T_I64 (except Python where T_ANY maps dynamically in C++), then normalize
        if self.mod.source_lang != "python":
            for f in self.mod.functions:
                for p in f.params:
                    if p.ty == T_ANY:
                        p.ty = T_I64
            for s in self.mod.structs:
                for m in s.methods:
                    for p in m.params:
                        if p.ty == T_ANY:
                            p.ty = T_I64
                for m in s.static_methods:
                    for p in m.params:
                        if p.ty == T_ANY:
                            p.ty = T_I64
        for c in self.mod.constants:
            c.value = self._normalize_expr(c.value)
        for f in self.mod.functions:
            for p in f.params:
                if p.default is not None:
                    p.default = self._normalize_expr(p.default)
            self._infer_func(f)
            self._normalize_stmts(f.body, f.return_ty)
        for s in self.mod.structs:
            for c in s.constants:
                c.value = self._normalize_expr(c.value)
            for m in s.methods:
                for p in m.params:
                    if p.default is not None:
                        p.default = self._normalize_expr(p.default)
                self._infer_func(m, owner=s)
                self._normalize_stmts(m.body, m.return_ty)
            for m in s.static_methods:
                for p in m.params:
                    if p.default is not None:
                        p.default = self._normalize_expr(p.default)
                self._infer_func(m, owner=s, is_static=True)
                self._normalize_stmts(m.body, m.return_ty)
        main_env = {}
        self._infer_stmts(self.mod.main_body, main_env, None)
        self._normalize_stmts(self.mod.main_body, T_VOID)
        return self.mod

    def _normalize_const_lits(self) -> None:
        all_consts = list(self.mod.constants)
        for s in self.mod.structs:
            all_consts.extend(s.constants)
        for c in all_consts:
            if isinstance(c.value, ListLit):
                if c.ty == T_BYTES:
                    c.value.elem_ty = T_U8
                    c.value.ty = T_BYTES
                    for it in c.value.items:
                        if isinstance(it, Lit) and it.ty.is_int:
                            it.ty = T_U8
                elif c.ty.kind == "list" and c.ty.params:
                    et = c.ty.params[0]
                    c.value.elem_ty = et
                    c.value.ty = c.ty
                    for it in c.value.items:
                        if isinstance(it, Lit) and it.ty.is_int and et.is_int:
                            it.ty = et

    def _qualify_struct_members(self) -> None:
        """Qualify bare static-method calls & struct-const references inside struct methods."""
        for s in self.mod.structs:
            st_methods = {m.name for m in s.static_methods}
            st_consts = {c.name: c.ty for c in s.constants}
            if not st_methods and not st_consts:
                continue
            for fn in (*s.methods, *s.static_methods):
                local_names = {p.name for p in fn.params}
                for st in _iter_stmts(fn.body):
                    if type(st) is Decl:
                        local_names.add(st.name)

                def rewrite(node):
                    if node is None:
                        return node
                    cls = type(node)
                    if cls is Lit or cls is UIRType:
                        return node
                    if cls is Var:
                        if node.name in st_consts and node.name not in local_names:
                            return FieldAccess(Var(s.name, t_struct(s.name)), node.name, st_consts[node.name])
                        return node
                    if cls is Call and node.callee in st_methods:
                        return StaticCall(s.name, node.callee, [rewrite(a) for a in node.args], node.ty)
                    if cls is FieldAccess:
                        # Don't rewrite field_name, only receiver
                        node.receiver = rewrite(node.receiver)
                        return node
                    fnames = _dc_field_names(node)
                    if fnames is not None:
                        for fname in fnames:
                            val = getattr(node, fname)
                            vcls = type(val)
                            if vcls is list:
                                setattr(node, fname, [rewrite(x) for x in val])
                            elif vcls is not UIRType and _dc_field_names(val) is not None:
                                setattr(node, fname, rewrite(val))
                    return node

                fn.body = [rewrite(st) for st in fn.body]

    def _promote_mutated_c_char_buffers(self) -> None:
        """Promote C `char*` parameters/locals mutated via `p[i] = ...` from immutable T_STR to T_BYTES."""
        def check_fn(fn: UIRFunc) -> None:
            if not any(p.ty == T_STR for p in fn.params):
                return
            mutated: set[str] = set()
            for st in _iter_stmts(fn.body):
                if type(st) is Assign:
                    tgt = st.target
                    if type(tgt) is Index and type(tgt.receiver) is Var:
                        mutated.add(tgt.receiver.name)
            if not mutated:
                return
            promoted: set[str] = set()
            for p in fn.params:
                if p.name in mutated and p.ty == T_STR:
                    p.ty = T_BYTES
                    promoted.add(p.name)
            # If function returns a promoted buffer, update return type too
            if promoted and fn.return_ty == T_STR:
                for st in fn.body:
                    if isinstance(st, Return) and isinstance(st.value, Var) and st.value.name in promoted:
                        fn.return_ty = T_BYTES
                        break

        for f in self.mod.functions:
            check_fn(f)
        for s in self.mod.structs:
            for m in s.methods:
                check_fn(m)
            for m in s.static_methods:
                check_fn(m)

    def _collect_calls_to_funcs(self, funcs_with_any: dict[str, UIRFunc]) -> list[tuple[Call, UIRFunc]]:
        found: list[tuple[Call, UIRFunc]] = []
        todo: list[object] = [
            *(c.value for c in self.mod.constants),
            *self.mod.functions,
            *self.mod.structs,
            *self.mod.main_body,
        ]
        while todo:
            node = todo.pop()
            if node is None:
                continue
            cls = type(node)
            if cls is Lit or cls is Var or cls is UIRType:
                continue
            if cls is Call:
                fn = funcs_with_any.get(node.callee)
                if fn is not None:
                    found.append((node, fn))
            fnames = _dc_field_names(node)
            if fnames is None:
                continue
            for fname in fnames:
                val = getattr(node, fname)
                vcls = type(val)
                if vcls is list:
                    for item in val:
                        if type(item) is tuple:
                            todo.extend(item)
                        else:
                            todo.append(item)
                elif vcls is dict:
                    todo.extend(val.values())
                elif vcls is not UIRType and _dc_field_names(val) is not None:
                    todo.append(val)
        return found

    def _propagate_call_sites(self) -> None:
        funcs_with_any = {
            name: fn for name, fn in self.funcs.items()
            if any(p.ty == T_ANY for p in fn.params)
        }
        if not funcs_with_any:
            return
        for call_node, fn in self._collect_calls_to_funcs(funcs_with_any):
            for p, a in zip(fn.params, call_node.args):
                if p.ty == T_ANY and a.ty != T_ANY:
                    p.ty = a.ty

    def _coerce_bool(self, e: UIRExpr) -> UIRExpr:
        if e.ty == T_BOOL or e.ty == T_ANY:
            return e
        if e.ty.is_int:
            return Binary("!=", e, Lit(e.ty, 0), T_BOOL)
        if e.ty == T_F64:
            return Binary("!=", e, Lit(T_F64, 0.0), T_BOOL)
        if e.ty == T_STR:
            return Binary("!=", Intrinsic("str_len", [e], T_I64), Lit(T_I64, 0), T_BOOL)
        if e.ty == T_BYTES:
            return Binary("!=", Intrinsic("bytes_len", [e], T_I64), Lit(T_I64, 0), T_BOOL)
        if e.ty.kind == "list":
            return Binary("!=", Intrinsic("list_len", [e], T_I64), Lit(T_I64, 0), T_BOOL)
        if e.ty.kind == "dict":
            return Binary("!=", Intrinsic("dict_len", [e], T_I64), Lit(T_I64, 0), T_BOOL)
        return e

    def _condition(self, e: UIRExpr) -> UIRExpr:
        if isinstance(e, Binary) and e.op in ("and", "or"):
            return Binary("&&" if e.op == "and" else "||", self._condition(e.left), self._condition(e.right), T_BOOL)
        return self._coerce_bool(self._normalize_expr(e))

    def _normalize_expr(self, e: UIRExpr) -> UIRExpr:
        if isinstance(e, Unary):
            if e.op == "!":
                e.operand = self._condition(e.operand)
                return e
            e.operand = self._normalize_expr(e.operand)
            if e.op in ("-", "+", "~") and e.operand.ty == T_BOOL:
                e.operand = Cast(e.operand, T_I64)
                e.ty = T_I64
            return e
        if isinstance(e, Binary):
            e.left = self._normalize_expr(e.left)
            e.right = self._normalize_expr(e.right)
            if e.op in ("and", "or"):
                if isinstance(e.left, Lit):
                    return e.left if bool(e.left.value) == (e.op == "or") else e.right
                if e.left.ty == e.right.ty == T_BOOL:
                    return Binary("&&" if e.op == "and" else "||", e.left, e.right, T_BOOL)
                if not isinstance(e.left, Var) or e.left.ty != e.right.ty or e.left.ty == T_ANY:
                    raise ValueError("unsupported operand-valued short circuit: expected a local and matching types")
                yes, no = (e.left, e.right) if e.op == "or" else (e.right, e.left)
                return Ternary(self._coerce_bool(e.left), yes, no, e.ty)
            if e.op == "/" and self.mod.source_lang in ("python", "javascript", "typescript"):
                if e.left.ty.is_int:
                    e.left = Cast(e.left, T_F64)
                if e.right.ty.is_int:
                    e.right = Cast(e.right, T_F64)
            if self.mod.source_lang in ("c", "cpp") and e.op in ("!=", "=="):
                if e.left.ty == T_STR and isinstance(e.right, Lit) and e.right.value == 0:
                    return Lit(T_BOOL, e.op == "!=")
                if e.right.ty == T_STR and isinstance(e.left, Lit) and e.left.value == 0:
                    return Lit(T_BOOL, e.op == "!=")
            if e.op in ("&&", "||"):
                e.left = self._coerce_bool(e.left)
                e.right = self._coerce_bool(e.right)
            elif e.op in ("+", "-", "*") and (e.left.ty == T_BOOL or e.right.ty == T_BOOL):
                if e.left.ty == T_BOOL:
                    e.left = Ternary(e.left, Lit(T_I64, 1), Lit(T_I64, 0), T_I64)
                if e.right.ty == T_BOOL:
                    e.right = Ternary(e.right, Lit(T_I64, 1), Lit(T_I64, 0), T_I64)
                e.ty = T_I64
            if self.mod.source_lang == "python" and e.op == "%" and e.left.ty.is_int and e.right.ty.is_int:
                return Intrinsic("fmod_py", [e.left, e.right], e.ty if e.ty != T_ANY else T_I64)
            return e
        if isinstance(e, Ternary):
            e.cond = self._condition(e.cond)
            e.then_expr = self._normalize_expr(e.then_expr)
            e.else_expr = self._normalize_expr(e.else_expr)
            return e
        if isinstance(e, Call):
            e.args = [self._normalize_expr(a) for a in e.args]
            if (fn := self.funcs.get(e.callee)) and self.mod.source_lang in ("java", "csharp", "rust", "python", "typescript", "javascript"):
                for param in fn.params[len(e.args):]:
                    if isinstance(param.default, Lit):
                        e.args.append(param.default)
                    else:
                        break
                if self.mod.source_lang in ("java", "csharp", "rust"):
                    for idx, (arg, param) in enumerate(zip(e.args, fn.params)):
                        if arg.ty.is_numeric and param.ty.is_numeric and arg.ty != param.ty:
                            e.args[idx] = Cast(arg, param.ty)
        elif isinstance(e, StaticCall):
            e.args = [self._normalize_expr(a) for a in e.args]
        elif isinstance(e, MethodCall):
            e.receiver = self._normalize_expr(e.receiver)
            e.args = [self._normalize_expr(a) for a in e.args]
        elif isinstance(e, FieldAccess):
            e.receiver = self._normalize_expr(e.receiver)
        elif isinstance(e, ListLit):
            e.items = [self._normalize_expr(it) for it in e.items]
        elif isinstance(e, DictLit):
            e.pairs = [(self._normalize_expr(k), self._normalize_expr(v)) for k, v in e.pairs]
        elif isinstance(e, TupleLit):
            e.items = [self._normalize_expr(it) for it in e.items]
        elif isinstance(e, NewStruct):
            e.args = [self._normalize_expr(a) for a in e.args]
            e.named_args = {k: self._normalize_expr(v) for k, v in e.named_args.items()}
        elif isinstance(e, Intrinsic):
            e.args = [self._normalize_expr(a) for a in e.args]
            if e.name == "auto_len" and e.args:
                at = e.args[0].ty
                if at == T_STR: e.name = "str_len"
                elif at == T_BYTES: e.name = "bytes_len"
                elif at.kind == "dict": e.name = "dict_len"
                else: e.name = "list_len"
            if e.name in ("str_len", "list_len") and e.args and e.args[0].ty == T_STR:
                if self.mod.source_lang in ("rust", "c", "cpp"):
                    e.name = "str_byte_len"
                elif self.mod.source_lang in ("java", "csharp", "javascript", "typescript"):
                    e.name = "str_utf16_len"
        elif isinstance(e, Cast):
            e.expr = self._normalize_expr(e.expr)
        elif isinstance(e, Index):
            e.receiver = self._normalize_expr(e.receiver)
            e.index = self._normalize_expr(e.index)
            if self.mod.source_lang in ("c", "cpp") and e.receiver.ty == T_STR:
                return Intrinsic("c_str_byte", [e.receiver, e.index], T_I64)
        elif isinstance(e, Slice):
            e.receiver = self._normalize_expr(e.receiver)
            if e.start is not None: e.start = self._normalize_expr(e.start)
            if e.stop is not None: e.stop = self._normalize_expr(e.stop)
            if e.step is not None: e.step = self._normalize_expr(e.step)
        return e

    def _normalize_target(self, tgt: UIRExpr) -> UIRExpr:
        if isinstance(tgt, Index):
            tgt.receiver = self._normalize_expr(tgt.receiver)
            tgt.index = self._normalize_expr(tgt.index)
            return tgt
        if isinstance(tgt, FieldAccess):
            tgt.receiver = self._normalize_expr(tgt.receiver)
            return tgt
        return self._normalize_expr(tgt)

    def _normalize_stmts(self, stmts: list[UIRStmt], ret_ty: UIRType = T_ANY) -> None:
        for idx, st in enumerate(stmts):
            if isinstance(st, Decl) and st.init is not None:
                st.init = self._normalize_expr(st.init)
                if isinstance(st.init, ListLit) and st.ty == T_BYTES:
                    st.init.elem_ty = T_U8
                    st.init.ty = T_BYTES
                    for item in st.init.items:
                        if isinstance(item, Lit) and item.ty.is_int:
                            item.ty = T_U8
            elif isinstance(st, Assign):
                st.target = self._normalize_target(st.target)
                st.value = self._normalize_expr(st.value)
            elif isinstance(st, AugAssign):
                st.target = self._normalize_target(st.target)
                st.value = self._normalize_expr(st.value)
                if (
                    self.mod.source_lang == "python"
                    and st.op == "%"
                    and isinstance(st.target, Var)
                    and st.target.ty.is_int
                    and st.value.ty.is_int
                ):
                    stmts[idx] = Assign(
                        st.target,
                        Intrinsic("fmod_py", [Var(st.target.name, st.target.ty), st.value], st.target.ty),
                    )
            elif isinstance(st, If):
                st.cond = self._condition(st.cond)
                self._normalize_stmts(st.then_body, ret_ty)
                self._normalize_stmts(st.else_body, ret_ty)
            elif isinstance(st, While):
                st.cond = self._condition(st.cond)
                self._normalize_stmts(st.body, ret_ty)
            elif isinstance(st, DoWhile):
                self._normalize_stmts(st.body, ret_ty)
                st.cond = self._condition(st.cond)
            elif isinstance(st, ForRange):
                st.start = self._normalize_expr(st.start)
                st.stop = self._normalize_expr(st.stop)
                if st.step is not None: st.step = self._normalize_expr(st.step)
                self._normalize_stmts(st.body, ret_ty)
            elif isinstance(st, ForEach):
                st.iterable = self._normalize_expr(st.iterable)
                self._normalize_stmts(st.body, ret_ty)
            elif isinstance(st, Switch):
                st.expr = self._normalize_expr(st.expr)
                for c in st.cases:
                    c.values = [self._normalize_expr(v) for v in c.values]
                    self._normalize_stmts(c.body, ret_ty)
            elif isinstance(st, TryCatch):
                self._normalize_stmts(st.try_body, ret_ty)
                self._normalize_stmts(st.catch_body, ret_ty)
                self._normalize_stmts(st.finally_body, ret_ty)
            elif isinstance(st, Throw):
                st.message = self._normalize_expr(st.message)
            elif isinstance(st, Return) and st.value is not None:
                st.value = self._normalize_expr(st.value)
                if ret_ty != T_ANY and ret_ty != T_VOID and st.value.ty != ret_ty:
                    if st.value.ty == T_BOOL and ret_ty.is_numeric:
                        one = Lit(ret_ty, 1.0 if ret_ty == T_F64 else 1)
                        zero = Lit(ret_ty, 0.0 if ret_ty == T_F64 else 0)
                        st.value = Ternary(st.value, one, zero, ret_ty)
                    elif st.value.ty.is_numeric and ret_ty.is_numeric:
                        st.value = Cast(st.value, ret_ty)
            elif isinstance(st, ExprStmt):
                st.expr = self._normalize_expr(st.expr)
            elif isinstance(st, Print):
                st.args = [self._normalize_expr(a) for a in st.args]

    def _widen_vars_in_stmts(self, stmts: list[UIRStmt], widened: set[str]) -> None:
        for st in stmts:
            if isinstance(st, Decl) and st.name in widened:
                st.ty = T_ANY
            elif isinstance(st, If):
                self._widen_vars_in_stmts(st.then_body, widened)
                self._widen_vars_in_stmts(st.else_body, widened)
            elif isinstance(st, (While, DoWhile, ForRange, ForEach)):
                self._widen_vars_in_stmts(st.body, widened)
            elif isinstance(st, Switch):
                for c in st.cases:
                    self._widen_vars_in_stmts(c.body, widened)
            elif isinstance(st, TryCatch):
                self._widen_vars_in_stmts(st.try_body, widened)
                self._widen_vars_in_stmts(st.catch_body, widened)
                self._widen_vars_in_stmts(st.finally_body, widened)

    def _infer_func(self, fn: UIRFunc, owner: UIRStruct | None = None, is_static: bool = False) -> None:
        env: dict[str, UIRType] = {}
        self._widened_vars: set[str] = set()
        if owner is not None and not is_static:
            env["self"] = t_struct(owner.name)
            env["this"] = t_struct(owner.name)
            for fld in owner.fields:
                env[fld.name] = fld.ty
        for p in fn.params:
            if p.default is not None:
                dt = self._infer_expr(p.default, env)
                if p.ty == T_ANY and dt != T_ANY:
                    p.ty = dt
            env[p.name] = p.ty
        ret_types: list[UIRType] = []
        self._infer_stmts(fn.body, env, ret_types)
        if self._widened_vars:
            for p in fn.params:
                if p.name in self._widened_vars:
                    p.ty = T_ANY
            self._widen_vars_in_stmts(fn.body, self._widened_vars)
        if fn.return_ty == T_ANY:
            if self.mod.source_lang == "python" and any(t == T_ANY for t in ret_types):
                fn.return_ty = T_ANY
                return
            non_void = [t for t in ret_types if t != T_VOID and t != T_ANY]
            if non_void:
                rt = non_void[0]
                for t in non_void[1:]:
                    if t != rt:
                        if t.is_numeric and rt.is_numeric:
                            rt = promote_numeric(rt, t)
                        elif self.mod.source_lang == "python":
                            rt = T_ANY
                            break
                fn.return_ty = rt
            elif ret_types:
                fn.return_ty = T_VOID if all(t == T_VOID for t in ret_types) else T_ANY
            else:
                fn.return_ty = T_VOID

    @staticmethod
    def _merge_branch_env(parent: dict[str, UIRType], *branches: dict[str, UIRType]) -> None:
        """Propagate newly bound branch variables back to parent env (Python/function-scoped vars)."""
        for branch in branches:
            for k, v in branch.items():
                if k not in parent and v != T_ANY:
                    parent[k] = v
                elif k in parent and parent[k] == T_ANY and v != T_ANY:
                    parent[k] = v

    def _infer_stmts(self, stmts: list[UIRStmt], env: dict[str, UIRType], ret_types: list[UIRType] | None) -> None:
        for st in stmts:
            if isinstance(st, Decl):
                init_ty = self._infer_expr(st.init, env) if st.init is not None else T_ANY
                if st.ty == T_ANY and init_ty != T_ANY:
                    st.ty = init_ty
                if st.ty == T_ANY and self.mod.source_lang != "python":
                    st.ty = T_I64
                env[st.name] = st.ty
            elif isinstance(st, Assign):
                vt = self._infer_expr(st.value, env)
                if isinstance(st.target, Var):
                    if st.target.name not in env:
                        env[st.target.name] = vt
                    elif self.mod.source_lang == "python":
                        prev = env[st.target.name]
                        if prev == T_ANY:
                            env[st.target.name] = vt
                        elif vt != T_ANY and prev != vt and not (prev.is_numeric and vt.is_numeric):
                            env[st.target.name] = T_ANY
                            if hasattr(self, "_widened_vars"):
                                self._widened_vars.add(st.target.name)
                    st.target.ty = env.get(st.target.name, vt)
                else:
                    self._infer_expr(st.target, env)
            elif isinstance(st, AugAssign):
                tt = self._infer_expr(st.target, env)
                vt = self._infer_expr(st.value, env)
                if isinstance(st.target, Var) and st.target.name not in env:
                    env[st.target.name] = vt if vt != T_ANY else T_I64
                elif tt == T_ANY and vt != T_ANY:
                    st.target.ty = vt
            elif isinstance(st, If):
                self._infer_expr(st.cond, env)
                t_env, e_env = dict(env), dict(env)
                self._infer_stmts(st.then_body, t_env, ret_types)
                self._infer_stmts(st.else_body, e_env, ret_types)
                if self.mod.source_lang == "python":
                    self._merge_branch_env(env, t_env, e_env)
            elif isinstance(st, While):
                self._infer_expr(st.cond, env)
                b_env = dict(env)
                self._infer_stmts(st.body, b_env, ret_types)
                if self.mod.source_lang == "python":
                    self._merge_branch_env(env, b_env)
            elif isinstance(st, DoWhile):
                b_env = dict(env)
                self._infer_stmts(st.body, b_env, ret_types)
                self._infer_expr(st.cond, b_env)
            elif isinstance(st, ForRange):
                st_ty = self._infer_expr(st.start, env)
                sp_ty = self._infer_expr(st.stop, env)
                if st.step is not None:
                    self._infer_expr(st.step, env)
                if st.var_ty == T_ANY:
                    st.var_ty = promote_numeric(st_ty, sp_ty) if (st_ty.is_int or sp_ty.is_int) else T_I64
                inner = dict(env)
                inner[st.var] = st.var_ty
                self._infer_stmts(st.body, inner, ret_types)
                if self.mod.source_lang == "python":
                    self._merge_branch_env(env, inner)
            elif isinstance(st, ForEach):
                it_ty = self._infer_expr(st.iterable, env)
                if st.var_ty == T_ANY:
                    if it_ty.kind == "list" and it_ty.params:
                        st.var_ty = it_ty.params[0]
                    elif it_ty == T_STR:
                        st.var_ty = T_STR
                    elif it_ty == T_BYTES:
                        st.var_ty = T_U8
                    elif it_ty.kind == "dict" and it_ty.params:
                        st.var_ty = it_ty.params[0]
                    elif self.mod.source_lang != "python":
                        st.var_ty = T_I64
                inner = dict(env)
                inner[st.var] = st.var_ty
                if st.index_var:
                    inner[st.index_var] = T_I64
                self._infer_stmts(st.body, inner, ret_types)
                if self.mod.source_lang == "python":
                    self._merge_branch_env(env, inner)
            elif isinstance(st, Switch):
                self._infer_expr(st.expr, env)
                for c in st.cases:
                    for v in c.values:
                        self._infer_expr(v, env)
                    self._infer_stmts(c.body, dict(env), ret_types)
            elif isinstance(st, TryCatch):
                t_env = dict(env)
                self._infer_stmts(st.try_body, t_env, ret_types)
                cenv = dict(env)
                if st.catch_var:
                    cenv[st.catch_var] = T_STR
                self._infer_stmts(st.catch_body, cenv, ret_types)
                f_env = dict(env)
                self._infer_stmts(st.finally_body, f_env, ret_types)
                if self.mod.source_lang == "python":
                    self._merge_branch_env(env, t_env, cenv, f_env)
            elif isinstance(st, Throw):
                self._infer_expr(st.message, env)
            elif isinstance(st, Return):
                if st.value is not None:
                    rt = self._infer_expr(st.value, env)
                    if ret_types is not None:
                        ret_types.append(rt)
                elif ret_types is not None:
                    ret_types.append(T_VOID)
            elif isinstance(st, ExprStmt):
                self._infer_expr(st.expr, env)
            elif isinstance(st, Print):
                for a in st.args:
                    self._infer_expr(a, env)
        if self.mod.source_lang == "python":
            for st in stmts:
                if isinstance(st, Decl) and st.init is None and st.ty == T_ANY:
                    st.ty = env.get(st.name, T_ANY)

    def _infer_expr(self, expr: UIRExpr, env: dict[str, UIRType]) -> UIRType:
        if isinstance(expr, Lit):
            return expr.ty
        if isinstance(expr, Var):
            if expr.name in env:
                expr.ty = env[expr.name]
            elif expr.name in self.consts:
                expr.ty = self.consts[expr.name]
            elif expr.name in self.structs:
                expr.ty = t_struct(expr.name)
            return expr.ty
        if isinstance(expr, Unary):
            ot = self._infer_expr(expr.operand, env)
            expr.ty = T_BOOL if expr.op == "!" else ot
            return expr.ty
        if isinstance(expr, Binary):
            lt = self._infer_expr(expr.left, env)
            rt = self._infer_expr(expr.right, env)
            if expr.op in ("and", "or"):
                if isinstance(expr.left, Lit):
                    expr.ty = lt if bool(expr.left.value) == (expr.op == "or") else rt
                else:
                    expr.ty = lt if lt == rt else T_ANY
            elif expr.op in ("==", "!=", "<", "<=", ">", ">=", "&&", "||", "in", "not_in"):
                expr.ty = T_BOOL
            elif expr.op == "+" and (lt == T_STR or rt == T_STR):
                expr.ty = T_STR
            elif expr.op == "+" and lt == T_BYTES:
                expr.ty = T_BYTES
            elif expr.op == "+" and lt.kind == "list":
                expr.ty = lt
            elif expr.op == "*" and lt == T_STR:
                expr.ty = T_STR
            elif expr.op == "*" and lt == T_BYTES:
                expr.ty = T_BYTES
            elif expr.op == "*" and lt.kind == "list":
                expr.ty = lt
            elif expr.op == "%" and lt == T_STR:
                expr.ty = T_STR
            elif expr.op == "/" and (lt == T_F64 or rt == T_F64 or self.mod.source_lang in ("python", "javascript", "typescript")):
                expr.ty = T_F64
            elif expr.op in ("<<", ">>", ">>>"):
                if lt in (T_U8, T_U16):
                    expr.ty = T_U32
                else:
                    expr.ty = lt if lt.is_int else T_I64
            else:
                if self.mod.source_lang == "python" and (lt == T_ANY or rt == T_ANY):
                    expr.ty = T_ANY
                else:
                    expr.ty = promote_numeric(lt, rt)
            return expr.ty
        if isinstance(expr, Ternary):
            self._infer_expr(expr.cond, env)
            tt = self._infer_expr(expr.then_expr, env)
            et = self._infer_expr(expr.else_expr, env)
            if self.mod.source_lang == "python" and (tt == T_ANY or et == T_ANY or (tt != et and not (tt.is_numeric and et.is_numeric))):
                expr.ty = T_ANY
            else:
                expr.ty = tt if tt != T_ANY else et
            return expr.ty
        if isinstance(expr, Cast):
            self._infer_expr(expr.expr, env)
            expr.ty = expr.target_ty
            return expr.ty
        if isinstance(expr, Call):
            for a in expr.args:
                self._infer_expr(a, env)
            if expr.callee in self.funcs:
                expr.ty = self.funcs[expr.callee].return_ty
            elif expr.callee in self.structs:
                expr.ty = t_struct(expr.callee)
            return expr.ty
        if isinstance(expr, StaticCall):
            for a in expr.args:
                self._infer_expr(a, env)
            s = self.structs.get(expr.owner)
            if s:
                for m in s.static_methods:
                    if m.name == expr.method:
                        expr.ty = m.return_ty
                        return expr.ty
                for m in s.methods:
                    if m.name == expr.method:
                        expr.ty = m.return_ty
                        return expr.ty
            return expr.ty
        if isinstance(expr, MethodCall):
            rt = self._infer_expr(expr.receiver, env)
            for a in expr.args:
                self._infer_expr(a, env)
            if rt.kind == "struct" and rt.name in self.structs:
                s = self.structs[rt.name]
                for m in s.methods:
                    if m.name == expr.method:
                        expr.ty = m.return_ty
                        return expr.ty
                for m in s.static_methods:
                    if m.name == expr.method:
                        expr.ty = m.return_ty
                        return expr.ty
            return expr.ty
        if isinstance(expr, FieldAccess):
            rt = self._infer_expr(expr.receiver, env)
            if rt.kind == "struct" and rt.name in self.structs:
                for f in self.structs[rt.name].fields:
                    if f.name == expr.field_name:
                        expr.ty = f.ty
                        return expr.ty
                for c in self.structs[rt.name].constants:
                    if c.name == expr.field_name:
                        expr.ty = c.ty
                        return expr.ty
            if isinstance(expr.receiver, Var) and expr.receiver.name in self.structs:
                for c in self.structs[expr.receiver.name].constants:
                    if c.name == expr.field_name:
                        expr.ty = c.ty
                        return expr.ty
            if isinstance(expr.receiver, Var) and expr.receiver.name in self.enums:
                expr.ty = T_I64
            return expr.ty
        if isinstance(expr, Index):
            rt = self._infer_expr(expr.receiver, env)
            self._infer_expr(expr.index, env)
            if rt.kind == "list" and rt.params:
                expr.ty = rt.params[0]
            elif rt == T_STR:
                expr.ty = T_STR
            elif rt == T_BYTES:
                expr.ty = T_U8
            elif rt.kind == "dict" and len(rt.params) == 2:
                expr.ty = rt.params[1]
            elif rt.kind == "tuple" and isinstance(expr.index, Lit) and isinstance(expr.index.value, int):
                idx = expr.index.value
                if 0 <= idx < len(rt.params):
                    expr.ty = rt.params[idx]
            return expr.ty
        if isinstance(expr, Slice):
            rt = self._infer_expr(expr.receiver, env)
            if expr.start:
                self._infer_expr(expr.start, env)
            if expr.stop:
                self._infer_expr(expr.stop, env)
            if expr.step:
                self._infer_expr(expr.step, env)
            expr.ty = rt
            return expr.ty
        if isinstance(expr, ListLit):
            elem_ty = expr.elem_ty
            for it in expr.items:
                t = self._infer_expr(it, env)
                if elem_ty == T_ANY and t != T_ANY:
                    elem_ty = t
                elif self.mod.source_lang == "python" and elem_ty != T_ANY and t != T_ANY and t != elem_ty and not (t.is_numeric and elem_ty.is_numeric):
                    elem_ty = T_ANY
                    break
            if elem_ty == T_ANY and self.mod.source_lang != "python":
                elem_ty = T_I64
            expr.elem_ty = elem_ty
            expr.ty = t_list(elem_ty)
            return expr.ty
        if isinstance(expr, DictLit):
            kt, vt = expr.key_ty, expr.val_ty
            for k, v in expr.pairs:
                t1 = self._infer_expr(k, env)
                t2 = self._infer_expr(v, env)
                if kt == T_ANY and t1 != T_ANY:
                    kt = t1
                elif self.mod.source_lang == "python" and kt != T_ANY and t1 != T_ANY and t1 != kt:
                    kt = T_ANY
                if vt == T_ANY and t2 != T_ANY:
                    vt = t2
                elif self.mod.source_lang == "python" and vt != T_ANY and t2 != T_ANY and t2 != vt:
                    vt = T_ANY
            if kt == T_ANY and self.mod.source_lang != "python":
                kt = T_STR
            if vt == T_ANY and self.mod.source_lang != "python":
                vt = T_I64
            expr.key_ty = kt
            expr.val_ty = vt
            expr.ty = t_dict(kt, vt)
            return expr.ty
        if isinstance(expr, TupleLit):
            ts = tuple(self._infer_expr(it, env) for it in expr.items)
            expr.ty = t_tuple(*ts)
            return expr.ty
        if isinstance(expr, NewStruct):
            for a in expr.args:
                self._infer_expr(a, env)
            for a in expr.named_args.values():
                self._infer_expr(a, env)
            return expr.ty
        if isinstance(expr, Intrinsic):
            arg_tys = [self._infer_expr(a, env) for a in expr.args]
            if expr.ty == T_ANY:
                if expr.name in INTRINSIC_RETURN_TYPES:
                    expr.ty = INTRINSIC_RETURN_TYPES[expr.name]
                elif expr.name in ("abs", "min", "max", "clamp"):
                    expr.ty = arg_tys[0] if arg_tys else T_I64
                elif expr.name in ("list_get", "list_pop"):
                    if arg_tys and arg_tys[0].kind == "list" and arg_tys[0].params:
                        expr.ty = arg_tys[0].params[0]
                    else:
                        expr.ty = T_ANY if self.mod.source_lang == "python" else T_I64
                elif expr.name in ("list_slice", "list_concat", "list_copy"):
                    expr.ty = arg_tys[0] if arg_tys else (T_ANY if self.mod.source_lang == "python" else t_list(T_I64))
                elif expr.name == "list_zeros":
                    expr.ty = t_list(T_I64)
                elif expr.name in ("dict_get", "dict_get_or"):
                    if arg_tys and arg_tys[0].kind == "dict" and len(arg_tys[0].params) == 2:
                        expr.ty = arg_tys[0].params[1]
                    elif len(arg_tys) >= 3:
                        expr.ty = arg_tys[2]
                    else:
                        expr.ty = T_ANY if self.mod.source_lang == "python" else T_I64
                elif expr.name in ("dict_keys", "dict_values", "dict_items"):
                    if expr.name == "dict_keys":
                        expr.ty = t_list(arg_tys[0].params[0]) if (arg_tys and arg_tys[0].kind == "dict" and arg_tys[0].params) else t_list(T_ANY if self.mod.source_lang == "python" else T_STR)
                    elif expr.name == "dict_values":
                        expr.ty = t_list(arg_tys[0].params[1]) if (arg_tys and arg_tys[0].kind == "dict" and len(arg_tys[0].params) >= 2) else t_list(T_ANY)
                    else:
                        expr.ty = t_list(t_tuple(arg_tys[0].params[0], arg_tys[0].params[1])) if (arg_tys and arg_tys[0].kind == "dict" and len(arg_tys[0].params) >= 2) else t_list(T_ANY)
            elif expr.name in ("dict_keys", "dict_values", "dict_items") and arg_tys and arg_tys[0].kind == "dict" and arg_tys[0].params:
                if expr.name == "dict_keys":
                    expr.ty = t_list(arg_tys[0].params[0])
                elif expr.name == "dict_values" and len(arg_tys[0].params) >= 2:
                    expr.ty = t_list(arg_tys[0].params[1])
                elif expr.name == "dict_items" and len(arg_tys[0].params) >= 2:
                    expr.ty = t_list(t_tuple(arg_tys[0].params[0], arg_tys[0].params[1]))
            return expr.ty
        return expr.ty


def infer_types(mod: UIRModule) -> UIRModule:
    return TypeInferencer(mod).run()
