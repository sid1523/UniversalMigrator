"""Idiomatic standalone C++17 emitter from UIR."""
from __future__ import annotations

import re

from compiler_pipeline.lir_emit.base import BaseUIREmitter, emit_c_style_char_intrinsic
from compiler_pipeline.lir_emit.common import (
    C_SCALAR_TYPE_MAP,
    C_STD_MATH_INTRINSICS,
    C_WRAP_USHR_TEMPLATES,
    escape_c_str,
)
from universal_migrator.graph import reverse_postorder
from universal_migrator.uir.closure import symbol_refs, walk_ir
from universal_migrator.uir.nodes import (
    T_ANY,
    T_BOOL,
    T_BYTES,
    T_CHAR,
    T_F64,
    T_I32,
    T_I64,
    T_STR,
    T_U8,
    T_U32,
    T_U64,
    T_VOID,
    Assign,
    AugAssign,
    Binary,
    Call,
    Cast,
    Decl,
    DictLit,
    DoWhile,
    FieldAccess,
    ForEach,
    ForRange,
    If,
    Index,
    Intrinsic,
    ListLit,
    Lit,
    MethodCall,
    NewStruct,
    Print,
    Return,
    Slice,
    StaticCall,
    Switch,
    Ternary,
    Throw,
    TryCatch,
    TupleLit,
    UIRExpr,
    UIRFunc,
    UIRModule,
    UIRStmt,
    UIRStruct,
    UIRType,
    Unary,
    Var,
    While,
)

from .cpp_runtime import CPP_RUNTIME

_EXCEPTION_TYPES = {
    "IndexError": "std::out_of_range",
    "ValueError": "std::invalid_argument",
    "ZeroDivisionError": "std::domain_error",
}


_CPP_GLOBAL_COLLISIONS = frozenset({
    "main", "round", "pow", "time", "signal", "index", "div", "abs", "min", "max",
    "log", "log2", "log10", "exp", "sqrt", "floor", "ceil", "sin", "cos", "tan",
    "asin", "acos", "atan", "atan2", "sinh", "cosh", "tanh", "fabs", "fmod", "hypot",
    "stat", "open", "close", "read", "write", "free", "malloc", "calloc", "realloc",
    "exit", "abort", "getenv", "system", "remove", "rename", "clock", "rand", "srand",
    "atoi", "atol", "atof", "strlen", "strcmp", "strcpy", "memcpy", "memset", "memcmp",
    "stdin", "stdout", "stderr", "EOF", "NULL", "raise", "errno", "str", "int", "float",
    "bool", "tuple", "list", "dict", "set", "bytes", "object", "type", "len", "sum",
    "any", "all", "zip", "map", "filter", "iter", "next", "repr", "hash", "callable",
    "super", "getattr", "setattr", "hasattr", "divmod", "sorted", "reversed",
})


def _dependency_order(declarations, references):
    """Stable iterative DFS postorder. Forward declarations cover struct cycles."""
    by_name = {d.name: d for d in declarations}
    order = {name: i for i, name in enumerate(by_name)}

    def dependencies(name):
        if name is None:
            return by_name
        return sorted((ref for ref in references[name] if ref in by_name), key=order.get)

    traversal = reverse_postorder(None, dependencies)
    return [by_name[name] for name in reversed(traversal[1:])]


_CPP_STR_INTRINSICS = frozenset({
    "str_slice", "str_repeat", "str_find", "str_rfind", "str_starts", "str_ends",
    "str_replace", "str_strip", "str_lstrip", "str_rstrip", "str_lower",
    "str_upper", "str_count", "str_reverse", "str_is_digit", "str_is_alpha",
    "str_is_alnum", "str_is_space", "str_is_upper", "str_is_lower",
    "str_partition", "str_filter_not_in", "str_dedup", "str_to_bytes", "str_to_chars",
    "str_to_int", "str_to_int_base", "str_to_float", "str_contains", "str_concat",
    "str_char_at", "str_byte_at", "c_str_byte", "ord",
})
_CPP_STR_INT_ARG_INTRINSICS = frozenset({
    "str_slice", "str_repeat", "str_char_at", "str_byte_at", "c_str_byte", "str_to_int_base",
})


# Python's repr of a float: the fewest digits that read back as the same number.
_PY_FLOAT = r"""
static std::string _um_py_float(double v) {
    if (std::isnan(v)) return "nan";
    if (std::isinf(v)) return v < 0 ? "-inf" : "inf";
    char t[40], r[40]; int p = 0;
    for (; p < 17; p++) { snprintf(t, sizeof t, "%.*e", p, v); if (strtod(t, nullptr) == v) break; }
    char* mark = t; while (*mark != 'e') mark++; int e = atoi(mark + 1);
    if (v != 0 && (e < -4 || e >= 16)) { *mark = 0; snprintf(r, sizeof r, "%se%c%02d", t, e < 0 ? '-' : '+', abs(e)); }
    else snprintf(r, sizeof r, "%.*f", p - e > 0 ? p - e : 1, v);
    return r;
}
"""


class CppEmitter(BaseUIREmitter):
    LANG = "cpp"

    def id(self, name: str) -> str:
        res = super().id(name)
        if res == "this":
            return "_this"
        return res

    def cpp_type(self, ty: UIRType, allow_void: bool = True) -> str:
        if ty == T_ANY: return "_um_any"
        if mapped := C_SCALAR_TYPE_MAP.get(ty.kind): return mapped
        if ty == T_STR: return "std::string"
        if ty == T_BYTES: return "std::vector<uint8_t>"
        if ty == T_VOID: return "void" if allow_void else "_um_any"
        if ty.kind == "list":
            elem = self.cpp_type(ty.params[0], allow_void=False) if ty.params else "int64_t"
            return f"std::vector<{elem}>"
        if ty.kind == "dict":
            k = self.cpp_type(ty.params[0], allow_void=False) if len(ty.params) >= 1 else "std::string"
            v = self.cpp_type(ty.params[1], allow_void=False) if len(ty.params) >= 2 else "int64_t"
            return f"std::map<{k}, {v}>"
        if ty.kind == "tuple":
            if getattr(self, "_source_lang", "") == "python" or not ty.params:
                return "_um_any"
            return f"std::tuple<{', '.join(self.cpp_type(p, allow_void=False) for p in ty.params)}>"
        if ty.kind == "opt":
            return self.cpp_type(ty.params[0], allow_void=False) if ty.params else "_um_any"
        if ty.kind in ("struct", "enum"):
            if ty.kind == "struct" and getattr(self, "_source_lang", "") == "python" and ty.name not in getattr(self, "struct_names", ()):
                return "_um_any"
            return self.id(ty.name)
        return "_um_any"

    def default_val(self, ty: UIRType) -> str:
        if ty == T_ANY: return "_um_any(nullptr)"
        if ty.is_int: return "0"
        if ty == T_F64: return "0.0"
        if ty == T_BOOL: return "false"
        if ty == T_STR: return '""'
        return "{}"

    def _is_cpp_any(self, e: UIRExpr) -> bool:
        if e.ty == T_ANY:
            return True
        if e.ty.kind == "tuple" and getattr(self, "_source_lang", "") == "python":
            return True
        if isinstance(e, Var):
            if self._var_types.get(e.name) == T_ANY:
                return True
            if self._var_types.get(e.name, T_VOID).kind == "tuple" and getattr(self, "_source_lang", "") == "python":
                return True
        if e.ty.kind == "struct" and getattr(self, "_source_lang", "") == "python" and e.ty.name not in getattr(self, "struct_names", ()):
            return True
        if isinstance(e, MethodCall):
            if e.method in ("pop",) and e.receiver.ty.kind in ("list", "bytes"):
                return e.receiver.ty == T_ANY
            if e.method in ("pop",) and e.receiver.ty.kind == "dict":
                return True
            if isinstance(e.receiver, Var) and e.receiver.name in ("self", "this"):
                if getattr(self, "_cur_struct_methods", None) is not None and e.method not in self._cur_struct_methods:
                    return True
                cur_s = getattr(self, "_cur_struct_name", "")
                if cur_s and (cur_s, e.method) in getattr(self, "_void_struct_methods", ()):
                    return True
            elif e.receiver.ty == T_ANY:
                return True
            elif e.receiver.ty.kind == "struct":
                if e.method not in getattr(self, "_struct_methods", {}).get(e.receiver.ty.name, ()):
                    return True
                if (e.receiver.ty.name, e.method) in getattr(self, "_void_struct_methods", ()):
                    return True
            elif getattr(self, "_source_lang", "") == "python" and e.receiver.ty.kind not in ("struct", "enum"):
                return True
        elif isinstance(e, Index) and getattr(self, "_source_lang", "") == "python" and self._is_cpp_any(e.receiver):
            return True   # an item of a tuple
        elif isinstance(e, StaticCall):
            if e.owner not in getattr(self, "struct_names", ()) or e.method not in getattr(self, "_struct_methods", {}).get(e.owner, ()):
                return True
        elif isinstance(e, FieldAccess):
            if isinstance(e.receiver, Var) and e.receiver.name in ("self", "this"):
                if getattr(self, "_cur_struct_fields", None) is not None and e.field_name not in self._cur_struct_fields:
                    return True
            elif isinstance(e.receiver, Var) and e.receiver.name in getattr(self, "struct_names", ()):
                if e.field_name not in getattr(self, "_struct_members", {}).get(e.receiver.name, ()):
                    return True
            elif e.receiver.ty == T_ANY:
                return True
            elif e.receiver.ty.kind == "struct" and e.field_name not in getattr(self, "_struct_members", {}).get(e.receiver.ty.name, ()):
                return True
            elif getattr(self, "_source_lang", "") == "python" and e.receiver.ty.kind not in ("struct", "enum"):
                return True
        elif isinstance(e, Intrinsic):
            n = e.name
            if n in ("dict_items", "str_partition") and getattr(self, "_source_lang", "") == "python":
                return True
            if n.startswith(("list_", "dict_")) and e.args and (e.args[0].ty.kind == "struct" or e.args[0].ty == T_ANY) and n != "list_extend":
                return n not in ("list_len", "dict_len")
            if n in ("abs", "min", "max") and any(self._is_cpp_any(x) for x in e.args):
                return True
        elif isinstance(e, Binary):
            if getattr(self, "_source_lang", "") == "python" and e.op not in ("==", "!=", "<", "<=", ">", ">=", "&&", "||", "in", "not_in"):
                if self._is_cpp_any(e.left) or self._is_cpp_any(e.right):
                    return True
        elif isinstance(e, Call):
            if e.callee in getattr(self, "_value_void_funcs", ()):
                return True
        return False

    def _coerce_to_type(self, expr_node: UIRExpr, target_ty: UIRType, rendered: str | None = None) -> str:
        if target_ty == T_VOID:
            target_ty = T_ANY
        if target_ty == T_I64 and isinstance(expr_node, Lit) and isinstance(expr_node.value, int):
            if expr_node.value > (1 << 63) - 1 or expr_node.value < -(1 << 63):
                return f"(int64_t)({rendered if rendered is not None else self.expr(expr_node)})"
        if target_ty != T_ANY:
            if isinstance(expr_node, Lit) and expr_node.value is None:
                return self.default_val(target_ty)
            if isinstance(expr_node, TupleLit) and not expr_node.items:
                return self.default_val(target_ty)
            if (isinstance(expr_node, ListLit) and not expr_node.items and target_ty.kind in ("list", "tuple")) or (isinstance(expr_node, ListLit) and not expr_node.items and target_ty == T_BYTES):
                return self.default_val(target_ty)
            if isinstance(expr_node, DictLit) and not expr_node.pairs and target_ty.kind == "dict":
                return self.default_val(target_ty)
            if isinstance(expr_node, DictLit) and target_ty.kind == "dict" and len(target_ty.params) == 2:
                kt, vt = target_ty.params
                pairs = ", ".join(f"{{{self._coerce_to_type(k, kt)}, {self._coerce_to_type(v, vt)}}}" for k, v in expr_node.pairs)
                return f"std::map<{self.cpp_type(kt, allow_void=False)}, {self.cpp_type(vt, allow_void=False)}>{{{pairs}}}"
            if isinstance(expr_node, ListLit) and target_ty.kind == "list" and target_ty.params:
                et = target_ty.params[0]
                return f"std::vector<{self.cpp_type(et, allow_void=False)}>{{{', '.join(self._coerce_to_type(x, et) for x in expr_node.items)}}}"
            if isinstance(expr_node, ListLit) and target_ty == T_BYTES:
                return "std::vector<uint8_t>{" + ", ".join(self._coerce_to_type(x, T_U8) for x in expr_node.items) + "}"
        if rendered is None:
            rendered = self.expr(expr_node)
        is_any = self._is_cpp_any(expr_node)
        if target_ty == T_ANY or (expr_node.ty == target_ty and not is_any):
            return rendered
        if target_ty == T_BYTES and expr_node.ty == T_STR and not is_any:
            return f"_um_str_to_bytes({rendered})"
        if target_ty == T_STR and expr_node.ty == T_BYTES and not is_any:
            return f"_um_bytes_to_str({rendered})"
        if is_any:
            if target_ty.kind in ("list", "dict", "tuple") or target_ty.kind == "struct":
                if target_ty == T_BYTES:
                    return f"_um_as<std::vector<uint8_t>>({rendered})"
                if target_ty.kind == "struct":
                    return f"_um_as<{self.cpp_type(target_ty, allow_void=False)}>({rendered})"
                return rendered if isinstance(expr_node, Lit) else f"_um_as<{self.cpp_type(target_ty, allow_void=False)}>({rendered})"
            return f"_um_as<{self.cpp_type(target_ty, allow_void=False)}>({rendered})"
        if target_ty.kind == "list" and target_ty.params and expr_node.ty.kind == "list" and expr_node.ty.params and target_ty.params[0] != expr_node.ty.params[0]:
            return f"_um_vec_cast<{self.cpp_type(target_ty.params[0], allow_void=False)}>({rendered})"
        if target_ty.is_numeric and expr_node.ty.is_numeric and target_ty != expr_node.ty:
            return f"({self.cpp_type(target_ty, allow_void=False)})({rendered})"
        return rendered

    def _collect_external_symbols(self, mod: UIRModule) -> list[str]:
        defined = {
            "self", "this", "true", "false", "nullptr", "null", "NULL",
            *(e.name for e in mod.enums),
            *(v for e in mod.enums for v, _ in e.variants),
            *(s.name for s in mod.structs),
            *(f.name for f in mod.functions),
            *(c.name for c in mod.constants),
        }
        ext: list[str] = []
        seen: set[str] = set()

        def add_ext(nm: str) -> None:
            if nm and nm not in defined and nm not in seen and nm.isidentifier():
                seen.add(nm)
                ext.append(nm)

        def walk_expr(e: object, locals_set: set[str]) -> None:
            for item in walk_ir(e):
                if isinstance(item, Var):
                    name = item.name
                elif isinstance(item, Call):
                    name = item.callee
                elif isinstance(item, StaticCall):
                    name = item.owner
                elif isinstance(item, NewStruct):
                    name = item.struct_name
                else:
                    continue
                if name not in locals_set:
                    add_ext(name)

        def walk_stmts(stmts: list[UIRStmt], locals_set: set[str]) -> None:
            added: list[str] = []
            for st in stmts:
                if isinstance(st, Decl):
                    if st.init is not None:
                        walk_expr(st.init, locals_set)
                    if st.name not in locals_set:
                        locals_set.add(st.name)
                        added.append(st.name)
                elif isinstance(st, Assign):
                    walk_expr(st.value, locals_set)
                    walk_expr(st.target, locals_set)
                elif isinstance(st, ForRange):
                    walk_expr(st.start, locals_set)
                    walk_expr(st.stop, locals_set)
                    if st.step is not None:
                        walk_expr(st.step, locals_set)
                    var_added = st.var not in locals_set
                    if var_added:
                        locals_set.add(st.var)
                    walk_stmts(st.body, locals_set)
                    if var_added:
                        locals_set.discard(st.var)
                elif isinstance(st, ForEach):
                    walk_expr(st.iterable, locals_set)
                    v_added = st.var not in locals_set
                    if v_added:
                        locals_set.add(st.var)
                    iv_added = bool(st.index_var) and st.index_var not in locals_set
                    if iv_added:
                        locals_set.add(st.index_var)
                    walk_stmts(st.body, locals_set)
                    if iv_added:
                        locals_set.discard(st.index_var)
                    if v_added:
                        locals_set.discard(st.var)
                elif isinstance(st, If):
                    walk_expr(st.cond, locals_set)
                    walk_stmts(st.then_body, locals_set)
                    walk_stmts(st.else_body, locals_set)
                elif isinstance(st, (While, DoWhile)):
                    walk_expr(st.cond, locals_set)
                    walk_stmts(st.body, locals_set)
                elif isinstance(st, Switch):
                    walk_expr(st.expr, locals_set)
                    for c in st.cases:
                        for v in c.values:
                            walk_expr(v, locals_set)
                        walk_stmts(c.body, locals_set)
                elif isinstance(st, TryCatch):
                    walk_stmts(st.try_body, locals_set)
                    caught = {n for n in (st.catch_var, st.kind_var) if n and n not in locals_set}
                    locals_set |= caught
                    walk_stmts(st.catch_body, locals_set)
                    locals_set -= caught
                    walk_stmts(st.finally_body, locals_set)
                else:
                    walk_expr(st, locals_set)
            for nm in added:
                locals_set.discard(nm)

        for c in mod.constants:
            walk_expr(c.value, set())
        for s in mod.structs:
            s_locals = {f.name for f in s.fields} | {c.name for c in s.constants}
            for c in s.constants:
                walk_expr(c.value, s_locals)
            for f in s.fields:
                if f.default is not None:
                    walk_expr(f.default, s_locals)
            for m in (*s.methods, *s.static_methods):
                ml = set(s_locals) | {p.name for p in m.params}
                for p in m.params:
                    if p.default is not None:
                        walk_expr(p.default, set())
                walk_stmts(m.body, ml)
        for fn in mod.functions:
            fl = {p.name for p in fn.params}
            for p in fn.params:
                if p.default is not None:
                    walk_expr(p.default, set())
            walk_stmts(fn.body, fl)
        walk_stmts(mod.main_body, set())
        return ext

    def emit(self, mod: UIRModule, *, include_main: bool = True) -> str:
        from universal_migrator.uir.contracts import mutable_parameters
        self._source_lang = mod.source_lang
        self._set: UIRExpr | None = None   # what the statement being written assigns to
        self._mutates = mutable_parameters(mod) if mod.source_lang == "python" else set()
        self.struct_names = {s.name for s in mod.structs}
        self.enum_names = {e.name for e in mod.enums}
        self._struct_members: dict[str, set[str]] = {
            s.name: ({f.name for f in s.fields} | {c.name for c in s.constants})
            for s in mod.structs
        }
        self._struct_methods: dict[str, set[str]] = {
            s.name: ({m.name for m in s.methods} | {m.name for m in s.static_methods})
            for s in mod.structs
        }
        self._void_struct_methods: set[tuple[str, str]] = set()
        self._struct_method_param_types: dict[tuple[str, str], list[UIRType]] = {}
        for s in mod.structs:
            for m in (*s.methods, *s.static_methods):
                self._struct_method_param_types[(s.name, m.name)] = [
                    p.ty for p in m.params if m.is_static or p.name not in ("self", "this")
                ]
        if mod.source_lang == "python":
            self._void_struct_methods = {
                (s.name, m.name)
                for s in mod.structs
                for m in (*s.methods, *s.static_methods)
                if not m.is_ctor and m.return_ty == T_VOID
            }
        self._cur_struct_name: str = ""
        self._var_types: dict[str, UIRType] = {}
        self._struct_ctor_types: dict[str, list[UIRType]] = {}
        for s in mod.structs:
            ctors = [m for m in s.methods if m.is_ctor]
            if ctors:
                self._struct_ctor_types[s.name] = [p.ty for p in ctors[0].params if p.name not in ("self", "this")]
            else:
                self._struct_ctor_types[s.name] = [f.ty for f in s.fields]
        self._value_void_funcs: set[str] = set()
        if mod.source_lang == "python":
            self._value_void_funcs = {f.name for f in mod.functions if not f.is_ctor and f.return_ty == T_VOID}

        self._func_param_types: dict[str, list[UIRType]] = {f.name: [p.ty for p in f.params] for f in mod.functions}
        self._cur_struct_fields: set[str] | None = None
        self._cur_struct_methods: set[str] | None = None
        self._local_names: set[str] = set()
        self._cur_ret_ty: UIRType = T_VOID
        self._rename_main = (mod.source_lang == "python" and any(f.name == "main" for f in mod.functions))
        self._const_rename: dict[str, str] = {
            c.name: f"_um_const_{c.name}" for c in mod.constants if c.name in _CPP_GLOBAL_COLLISIONS
        }
        ext_syms = self._collect_external_symbols(mod)
        if ext_syms:
            raise ValueError("unresolved C++ output symbols: " + ", ".join(ext_syms[:5]))

        # A dependency precedes its users, so placement propagates in one pass.
        const_refs = {c.name: symbol_refs(c) for c in mod.constants}
        after_struct = self.struct_names.copy()
        pre_struct_consts, post_struct_consts = [], []
        for c in _dependency_order(mod.constants, const_refs):
            refs = const_refs[c.name]
            if not refs.isdisjoint(after_struct):
                after_struct.add(c.name)
                post_struct_consts.append(c)
            else:
                pre_struct_consts.append(c)

        lines: list[str] = [CPP_RUNTIME]
        if mod.source_lang != "python" and any(isinstance(n, Intrinsic) and n.name == "str_from_py_float" for n in walk_ir([mod.functions, mod.structs, mod.main_body])):
            lines.append(_PY_FLOAT)
        if mod.source_lang == "python":
            from compiler_pipeline.lir_emit.cpp_python import RUNTIME
            lines.append(RUNTIME)
        for enum in mod.enums:
            lines.append(f"namespace {self.id(enum.name)} {{")
            for vname, val in enum.variants:
                lines.append(f"    constexpr int64_t {self.id(vname)} = {val};")
            lines.append("}")
            lines.append("")

        missing_bases = [s.base for s in mod.structs if s.base and s.base not in self.struct_names]
        if missing_bases:
            raise ValueError(f"unresolved C++ base class: {missing_bases[0]}")

        if self.typed_errors(mod):
            lines.append("struct _um_error : std::runtime_error { std::string kind; _um_error(std::string k, const std::string& message) : std::runtime_error(message), kind(std::move(k)) {} };")
        for s in mod.structs:
            lines.append(f"struct {self.id(s.name)};")
        if mod.structs:
            lines.append("")

        references = {s.name: symbol_refs(s) for s in mod.structs}
        ordered_structs = _dependency_order(mod.structs, references)
        held = {s.name: {t.name for f in s.fields for t in [f.ty] if t.kind == "struct"} for s in mod.structs}
        place = {s.name: i for i, s in enumerate(ordered_structs)}
        if any(place.get(other, -1) > place[name] for name, others in held.items() for other in others):   # a method above names a record that holds this one
            ordered_structs = _dependency_order(mod.structs, held)
            place = {s.name: i for i, s in enumerate(ordered_structs)}
        apart = {name for name, others in references.items() if any(place.get(other, -1) > place[name] for other in others)}
        bodies_below: list[str] = []

        # Place default arguments at the earliest declaration with all dependencies in scope.
        tier1_fns, tier2_fns, funcs_with_defaults = set(), [], []
        for fn in mod.functions:
            if not ((mod.source_lang == "python" and fn.params) or any(p.default is not None for p in fn.params)):
                continue
            refs = symbol_refs(fn.params)
            if not refs.isdisjoint(after_struct):
                funcs_with_defaults.append(fn)
            elif any(ref in const_refs for ref in refs):
                tier2_fns.append(fn)
            else:
                tier1_fns.add(fn.name)
        for fn in mod.functions:
            lines.append(self._func_sig(fn, is_method=False, include_defaults=(fn.name in tier1_fns)) + ";")
        if mod.functions:
            lines.append("")

        for c in pre_struct_consts:
            cname = self._const_rename.get(c.name, self.id(c.name))
            lines.append(f"static {self.cpp_type(c.ty, allow_void=False)} {cname} = {self._coerce_to_type(c.value, c.ty)};")
        if pre_struct_consts:
            lines.append("")

        # Tier 2: defaulted functions referencing only pre_struct_consts (before ordered_structs)
        for fn in tier2_fns:
            lines.append(self._func_sig(fn, is_method=False, include_defaults=True) + ";")
        if tier2_fns:
            lines.append("")

        for s in ordered_structs:
            lines.extend(self.emit_struct(s, bodies_below if s.name in apart else None))
            lines.append("")

        for c in post_struct_consts:
            cname = self._const_rename.get(c.name, self.id(c.name))
            lines.append(f"static {self.cpp_type(c.ty, allow_void=False)} {cname} = {self._coerce_to_type(c.value, c.ty)};")
        if post_struct_consts:
            lines.append("")

        lines.extend(bodies_below)

        # Tier 3: remaining defaulted functions (referencing structs/post_struct_consts)
        for fn in funcs_with_defaults:
            lines.append(self._func_sig(fn, is_method=False, include_defaults=True) + ";")
        if funcs_with_defaults:
            lines.append("")

        for fn in mod.functions:
            lines.extend(self.emit_func(fn, indent=0))
            lines.append("")

        if include_main and mod.main_body:
            self._cur_ret_ty = T_I32
            lines.append("int main(int argc, char** argv) {")
            lines.append("    _um_argc = argc; _um_argv = argv;")
            lines.append("    static const std::terminate_handler _um_stop = std::set_terminate([] { std::cout.flush(); _um_stop(); });")   # what was printed before an error stays printed
            self._in_main = True
            lines.extend(self.stmts(mod.main_body, indent=1))
            self._in_main = False
            lines.append("    return 0;")
            lines.append("}")
            lines.append("")

        return "\n".join(lines)

    def _ext_id(self, name: str) -> str:
        if name in getattr(self, "_local_names", ()):
            return self.id(name)
        if name in getattr(self, "_const_rename", {}):
            return self._const_rename[name]
        return self.id(name)

    def _apart(self, st: UIRStruct, made: list[str], below: list[str]) -> list[str]:
        """The method ``made`` as a declaration. Its body goes below all records, since it names one that is not complete yet."""
        head = made[0].strip()
        below.append(re.sub(r"(\w+)\(", rf"{self.id(st.name)}::\1(", head.removeprefix("static ").removeprefix("virtual "), count=1))
        below.extend([line.removeprefix("    ") for line in made[1:]] + [""])
        return [f"    {head.removesuffix('{').rstrip()};"]

    def emit_struct(self, st: UIRStruct, below: list[str] | None = None) -> list[str]:
        base = f" : public {self.id(st.base)}" if st.base else ""
        lines = [f"struct {self.id(st.name)}{base} {{"]
        for c in st.constants:
            lines.append(f"    static inline {self.cpp_type(c.ty)} {self.id(c.name)} = {self._coerce_to_type(c.value, c.ty)};")
        for f in st.fields:
            dv = self._coerce_to_type(f.default, f.ty) if f.default is not None else self.array_field(f) or self.default_val(f.ty)
            lines.append(f"    {self.cpp_type(f.ty)} {self.id(f.name)} = {dv};")
        has_ctor = any(m.is_ctor for m in st.methods)
        if not has_ctor and st.fields:
            if getattr(self, "_source_lang", "") == "python":
                plist = ", ".join(f"{self.cpp_type(f.ty)} _{self.id(f.name)} = {self.default_val(f.ty)}" for f in st.fields)
                inits = ", ".join(f"{self.id(f.name)}(_{self.id(f.name)})" for f in st.fields)
                lines.append(f"    {self.id(st.name)}({plist}) : {inits} {{}}")
            else:
                lines.append(f"    {self.id(st.name)}() = default;")
                plist = ", ".join(f"{self.cpp_type(f.ty)} _{self.id(f.name)}" for f in st.fields)
                inits = ", ".join(f"{self.id(f.name)}(_{self.id(f.name)})" for f in st.fields)
                lines.append(f"    {self.id(st.name)}({plist}) : {inits} {{}}")
        self._cur_struct_name = st.name
        self._cur_struct_fields = {f.name for f in st.fields} | {c.name for c in st.constants}
        self._cur_struct_methods = {m.name for m in st.methods} | {m.name for m in st.static_methods}
        for m in st.methods:
            made = self.emit_func(m, indent=1, is_method=True, struct_name=st.name)
            lines.extend(made if below is None or m.is_ctor or not made[0].endswith("{") else self._apart(st, made, below))
        for m in st.static_methods:
            made = self.emit_func(m, indent=1, is_method=False, is_static=True, struct_name=st.name)
            lines.extend(made if below is None or not made[0].endswith("{") else self._apart(st, made, below))
        if getattr(self, "_source_lang", "") == "python":
            lines.append("    explicit operator bool() const { return true; }")
            if "__eq__" not in self._cur_struct_methods:
                lines.append(f"    bool operator==(const {self.id(st.name)}&) const {{ return false; }}")
        self._cur_struct_name = ""
        self._cur_struct_fields = None
        self._cur_struct_methods = None
        lines.append("};")
        return lines

    def _fn_id(self, name: str) -> str:
        if getattr(self, "_rename_main", False) and name == "main":
            return "_um_user_main"
        return self.id(name)

    def _func_sig(self, fn: UIRFunc, is_method: bool = False, is_static: bool = False, struct_name: str = "", include_defaults: bool = True) -> str:
        params: list[str] = []
        for index, p in enumerate(fn.params):
            if p.name in ("self", "this") and is_method:
                continue
            pt = self.cpp_type(p.ty, allow_void=False)
            key = f"{struct_name}.{fn.name}" if struct_name else fn.name
            if p.is_ref or (key, index) in self._mutates:
                pt += "&"
            decl = f"{pt} {self.id(p.name)}"
            if include_defaults and p.default is not None:
                if pt.endswith("&"):
                    raise ValueError(f"mutable default parameter {p.name} requires shared storage")
                decl += f" = {self._coerce_to_type(p.default, p.ty)}"
            params.append(decl)
        if fn.is_ctor:
            return f"{self.id(struct_name)}({', '.join(params)})"
        prefix = "static " if is_static else ""
        fname = self.id(fn.name) if (is_method or is_static) else self._fn_id(fn.name)
        promote_any = getattr(self, "_source_lang", "") == "python" and not fn.is_ctor and fn.return_ty == T_VOID
        ret_ty = T_ANY if promote_any else fn.return_ty
        return f"{prefix}{self.cpp_type(ret_ty)} {fname}({', '.join(params)})"

    def emit_func(self, fn: UIRFunc, indent: int, is_method: bool = False, is_static: bool = False, struct_name: str = "") -> list[str]:
        pad = "    " * indent
        sig = self._func_sig(fn, is_method=is_method, is_static=is_static, struct_name=struct_name, include_defaults=is_method or is_static)
        prev_ret = self._cur_ret_ty
        prev_locals = self._local_names
        prev_vars = self._var_types
        promote_any = getattr(self, "_source_lang", "") == "python" and not fn.is_ctor and fn.return_ty == T_VOID
        self._cur_ret_ty = T_ANY if promote_any else (T_VOID if fn.is_ctor else fn.return_ty)
        self._local_names = {p.name for p in fn.params}
        self._var_types = {p.name: p.ty for p in fn.params}
        lines = [f"{pad}{sig} {{"]
        lines.extend(self.stmts(fn.body, indent + 1))
        if promote_any and (not fn.body or not isinstance(fn.body[-1], Return)):
            lines.append(f"{pad}    return _um_any(nullptr);")
        lines.append(f"{pad}}}")
        self._cur_ret_ty = prev_ret
        self._local_names = prev_locals
        self._var_types = prev_vars
        return lines

    def stmts(self, body: list[UIRStmt], indent: int) -> list[str]:
        pad = "    " * indent
        out: list[str] = []
        for st in body:
            if isinstance(st, Decl):
                if hasattr(self, "_local_names"):
                    self._local_names.add(st.name)
                decl_ty = T_ANY if st.ty == T_VOID else st.ty
                if hasattr(self, "_var_types"):
                    self._var_types[st.name] = decl_ty
                val = self._coerce_to_type(st.init, decl_ty) if st.init is not None else self.default_val(decl_ty)
                ct = "const " if st.is_const else ""
                out.append(f"{pad}{ct}{self.cpp_type(decl_ty, allow_void=False)} {self.id(st.name)} = {val};")
            elif isinstance(st, Assign):
                self._set = st.target
                out.append(f"{pad}{self.expr(st.target)} = {self._coerce_to_type(st.value, st.target.ty)};")
                self._set = None
            elif isinstance(st, AugAssign):
                if st.target.ty.kind == "struct" and getattr(self, "_source_lang", "") == "python":
                    raise ValueError("unsupported dynamic C++ operation or format")
                else:
                    lhs = self.expr(st.target)
                    rhs = self._coerce_to_type(st.value, st.target.ty) if (st.target.ty != T_ANY and st.value.ty == T_ANY) else self.expr(st.value)
                    if st.op == ">>>":
                        ut = "uint32_t" if st.target.ty in (T_I32, T_U32) else "uint64_t"
                        out.append(f"{pad}{lhs} = ({self.cpp_type(st.target.ty)})(({ut})({lhs}) >> ({rhs}));")
                    elif (self._source_lang == "python" and st.op in ("+", "-", "*")
                          and st.target.ty == T_I64 and st.value.ty.is_int):
                        out.append(f"{pad}_um_py_update({lhs}, {rhs}, '{st.op}');")
                    elif st.op == "//":
                        out.append(f"{pad}{lhs} = _um_fdiv({lhs}, {rhs});")
                    else:
                        out.append(f"{pad}{lhs} {st.op}= {rhs};")
            elif isinstance(st, If):
                out.extend(self._emit_brace_if(st, indent))
            elif isinstance(st, While):
                out.extend(self._emit_brace_while(st, indent))
            elif isinstance(st, DoWhile):
                out.extend(self._emit_brace_dowhile(st, indent))
            elif isinstance(st, ForRange):
                if getattr(self, "_source_lang", "") == "python":
                    pad_i = "    " * indent
                    v = self.id(st.var)
                    cmp = "<=" if st.inclusive else "<"
                    if st.step is not None and isinstance(st.step, Lit) and isinstance(st.step.value, int) and st.step.value < 0:
                        cmp = ">=" if st.inclusive else ">"
                    start_s = self._coerce_to_type(st.start, T_I64)
                    stop_s = self._coerce_to_type(st.stop, T_I64)
                    if st.step is not None and not isinstance(st.step, Lit):
                        step_s = self._coerce_to_type(st.step, T_I64)
                        stop_v, step_v = f"_um_stop_{indent}", f"_um_step_{indent}"
                        out.append(f"{pad_i}{{ int64_t {stop_v} = {stop_s}; int64_t {step_v} = {step_s};")
                        out.append(f"{pad_i}for (int64_t {v} = {start_s}; ({step_v} > 0 ? ({v} {cmp} {stop_v}) : ({v} > {stop_v})); {v} += {step_v}) {{")
                        out.extend(self.stmts(st.body, indent + 1))
                        out.append(f"{pad_i}}} }}")
                    else:
                        step_s = self._coerce_to_type(st.step, T_I64) if st.step is not None else "1"
                        out.append(f"{pad_i}for (int64_t {v} = {start_s}; {v} {cmp} {stop_s}; {v} += {step_s}) {{")
                        out.extend(self.stmts(st.body, indent + 1))
                        out.append(f"{pad_i}}}")
                else:
                    out.extend(self._emit_brace_for_range(st, indent, self.cpp_type(st.var_ty), dynamic_step=True))
            elif isinstance(st, ForEach):
                if st.iterable.ty.kind == "tuple" or isinstance(st.iterable, TupleLit):
                    if isinstance(st.iterable, TupleLit):
                        it = f"std::vector<_um_any>{{{', '.join(self.expr(x) for x in st.iterable.items)}}}"
                    else:
                        it = self.expr(st.iterable) if getattr(self, "_source_lang", "") == "python" else "_um_any(nullptr)"
                elif st.iterable.ty.kind == "struct" or (isinstance(st.iterable, Var) and st.iterable.name in ("self", "this")):
                    it = f"_um_any({self.expr(st.iterable)})"
                else:
                    it = self.expr(st.iterable)
                v = self.id(st.var)
                loop_ref = "auto" if getattr(self, "_source_lang", "") == "python" else "const auto&"
                if st.iterable.ty == T_STR:
                    iv = self.id(st.index_var) if st.index_var else f"_um_i_{indent}"
                    out.append(f"{pad}for (int64_t {iv} = 0; {iv} < (int64_t)({it}).size(); ++{iv}) {{")
                    out.append(f"{pad}    std::string {v}(1, ({it})[{iv}]);")
                    out.extend(self.stmts(st.body, indent + 1))
                    out.append(f"{pad}}}")
                elif st.index_var:
                    iv = self.id(st.index_var)
                    out.append(f"{pad}{{ int64_t {iv} = 0; for ({loop_ref} {v} : {it}) {{")
                    out.extend(self.stmts(st.body, indent + 1))
                    out.append(f"{pad}    ++{iv}; }} }}")
                else:
                    out.append(f"{pad}for ({loop_ref} {v} : {it}) {{")
                    out.extend(self.stmts(st.body, indent + 1))
                    out.append(f"{pad}}}")
            elif isinstance(st, Switch):
                out.extend(self._emit_brace_switch(st, indent, "auto"))
            elif isinstance(st, TryCatch):
                out.append(f"{pad}try {{")
                out.extend(self.stmts(st.try_body, indent + 1))
                cv = self.id(st.catch_var) if st.catch_var else "_um_ex"
                kind = _EXCEPTION_TYPES.get(st.catch_type or "", "std::exception") if self._source_lang == "python" else "std::exception"
                out.append(f"{pad}}} catch (const {kind}& _um_e) {{")
                if st.catch_var:
                    out.append(f"{pad}    std::string {cv} = _um_e.what();")
                if st.kind_var:
                    out.append(f"{pad}    const auto* _um_named = dynamic_cast<const _um_error*>(&_um_e);")
                    out.append(f"{pad}    std::string {self.id(st.kind_var)} = _um_named ? _um_named->kind : std::string();")
                out.extend(self.stmts(st.catch_body, indent + 1))
                out.append(f"{pad}}}")
                if st.finally_body:
                    out.extend(self.stmts(st.finally_body, indent))
            elif isinstance(st, Throw) and st.exc_type == "rethrow":
                out.append(f"{pad}throw;")
            elif isinstance(st, Throw) and st.exc_type.startswith("um:"):
                out.append(f'{pad}throw _um_error("{st.exc_type[3:]}", {self._coerce_to_type(st.message, T_STR)});')
            elif isinstance(st, Throw):
                kind = _EXCEPTION_TYPES.get(st.exc_type, "std::runtime_error") if self._source_lang == "python" else "std::runtime_error"
                out.append(f"{pad}throw {kind}({self._coerce_to_type(st.message, T_STR)});")
            elif isinstance(st, Return):
                if st.value is None:
                    out.append(f"{pad}return _um_any(nullptr);" if self._cur_ret_ty == T_ANY else f"{pad}return{' 0' if getattr(self, '_in_main', False) else ''};")
                elif self._cur_ret_ty == T_VOID:
                    out.append(f"{pad}(void)({self.expr(st.value)}); return;")
                else:
                    out.append(f"{pad}return {self._coerce_to_type(st.value, self._cur_ret_ty)};")
            elif (simple := self._emit_brace_simple(st, pad)) is not None:
                out.append(simple)
            elif isinstance(st, Print):
                stream = "std::cerr" if st.stderr else "std::cout"
                parts = []
                for i, a in enumerate(st.args):
                    if i > 0:
                        parts.append(escape_c_str(st.sep))
                    if a.ty == T_BOOL:
                        parts.append(f"({self.expr(a)} ? \"true\" : \"false\")")
                    elif a.ty == T_U8:
                        parts.append(f"(int)({self.expr(a)})")
                    else:
                        parts.append(self.expr(a))
                if st.newline:
                    parts.append('"\\n"')
                if parts:
                    out.append(f"{pad}{stream} << {' << '.join(parts)};")
                else:
                    out.append(f"{pad}{stream} << \"\\n\";")
        return out

    def expr(self, e: UIRExpr) -> str:
        if isinstance(e, Lit):
            if e.value is None: return "_um_any(nullptr)"
            if e.ty == T_BOOL: return "true" if e.value else "false"
            if e.ty == T_STR: return f"std::string({escape_c_str(str(e.value))})"
            if e.ty == T_CHAR:
                return str(ord(e.value)) if isinstance(e.value, str) else str(e.value)
            if e.ty == T_BYTES:
                bs = list(e.value) if isinstance(e.value, (bytes, bytearray)) else list(str(e.value).encode("utf-8"))
                return "std::vector<uint8_t>{" + ", ".join(str(b) for b in bs) + "}"
            if e.ty == T_U64: return f"{e.value}ULL"
            if e.ty == T_U32: return f"{e.value}u"
            if e.ty == T_I64:
                if e.value == -(1 << 63): return "INT64_MIN"
                if e.value > (1 << 63) - 1:
                    if e.value <= (1 << 64) - 1:
                        return f"{e.value}ULL"
                    return repr(float(e.value))
                if e.value < -(1 << 63):
                    return repr(float(e.value))
                return f"{e.value}LL"
            if e.ty == T_F64:
                import math
                fv = float(e.value)
                if math.isnan(fv): return "std::numeric_limits<double>::quiet_NaN()"
                if math.isinf(fv): return "(-std::numeric_limits<double>::infinity())" if fv < 0 else "std::numeric_limits<double>::infinity()"
                return repr(fv)
            return str(e.value)
        if isinstance(e, Var):
            if e.name in ("self", "this"):
                return "(*this)"
            if getattr(self, "_source_lang", "") == "python" and (e.name in getattr(self, "struct_names", ()) or e.name in getattr(self, "enum_names", ())):
                return "_um_any(nullptr)"
            return self._ext_id(e.name)
        if isinstance(e, Unary):
            return f"({e.op}{self.expr(e.operand)})"
        if isinstance(e, Binary):
            l = self.expr(e.left)
            r = self.expr(e.right)
            op = e.op
            if (self._source_lang == "python" and op in ("+", "-", "*") and e.ty == T_I64
                    and e.left.ty.is_int and e.right.ty.is_int):
                return f"_um_py_checked({l}, {r}, '{op}')"
            if op == "/" and self._source_lang == "python" and e.ty == T_F64:
                return f"_um_py_divide({l}, {r})"
            if op == "//": return f"_um_fdiv({l}, {r})"
            if op == "%" and e.left.ty == T_STR and not self._is_cpp_any(e.left):
                raise ValueError("unsupported dynamic C++ operation or format")
            if op == "**": return f"std::pow({self._coerce_to_type(e.left, T_F64, l)}, {self._coerce_to_type(e.right, T_F64, r)})"
            if op == ">>>":
                ut = "uint32_t" if e.left.ty in (T_I32, T_U32) else "uint64_t"
                return f"((({ut})({l})) >> ({r}))"
            if op == "in":
                if e.right.ty == T_STR: return f"({r}.find({self._coerce_to_type(e.left, T_STR, l)}) != std::string::npos)"
                if e.right.ty.kind == "dict" and e.right.ty.params:
                    kl = self._coerce_to_type(e.left, e.right.ty.params[0], l)
                    return f"({r}.count({kl}) > 0)"
                if e.right.ty.kind == "dict": return f"({r}.count({l}) > 0)"
                if isinstance(e.right, TupleLit):
                    vec = f"std::vector<_um_any>{{{', '.join(self.expr(x) for x in e.right.items)}}}"
                    return f"(_um_vec_find({vec}, {l}) >= 0)"
                return f"(_um_vec_find({r}, {l}) >= 0)"
            if op == "not_in":
                if e.right.ty == T_STR: return f"({r}.find({self._coerce_to_type(e.left, T_STR, l)}) == std::string::npos)"
                if e.right.ty.kind == "dict" and e.right.ty.params:
                    kl = self._coerce_to_type(e.left, e.right.ty.params[0], l)
                    return f"({r}.count({kl}) == 0)"
                if e.right.ty.kind == "dict": return f"({r}.count({l}) == 0)"
                if isinstance(e.right, TupleLit):
                    vec = f"std::vector<_um_any>{{{', '.join(self.expr(x) for x in e.right.items)}}}"
                    return f"(_um_vec_find({vec}, {l}) < 0)"
                return f"(_um_vec_find({r}, {l}) < 0)"
            if op in ("&&", "||") and getattr(self, "_source_lang", "") == "python":
                def _b_op(node: UIRExpr, txt: str) -> str:
                    if node.ty in (T_BOOL, T_ANY) or node.ty.is_numeric:
                        return txt
                    return f"_um_bool({txt})"
                return f"({_b_op(e.left, l)} {op} {_b_op(e.right, r)})"
            if op == "+" and (e.left.ty == T_STR or e.right.ty == T_STR):
                ls = l if (e.left.ty == T_STR and not self._is_cpp_any(e.left)) else f"_um_to_str({l})"
                rs = r if (e.right.ty == T_STR and not self._is_cpp_any(e.right)) else f"_um_to_str({r})"
                return f"({ls} + {rs})"
            if op == "+" and (e.left.ty.kind == "list" or e.left.ty == T_BYTES):
                if e.left.ty.kind == "list" and isinstance(e.right, TupleLit):
                    r_vec = f"std::vector<_um_any>{{{', '.join(self.expr(x) for x in e.right.items)}}}"
                    return f"_um_vec_concat(_um_any({l}), _um_any({r_vec}))"
                return f"_um_vec_concat({l}, {r})"
            if op == "*" and (e.left.ty.kind == "list" or e.left.ty == T_BYTES):
                return f"_um_vec_repeat({l}, {self._coerce_to_type(e.right, T_I64, r)})"
            if op == "*" and e.left.ty == T_STR:
                return f"_um_str_repeat({l}, {r})"
            return f"({l} {op} {r})"
        if isinstance(e, Ternary):
            c_s = self.expr(e.cond)
            if e.ty == T_ANY or e.then_expr.ty != e.else_expr.ty:
                if not (e.then_expr.ty.is_numeric and e.else_expr.ty.is_numeric) and e.ty == T_ANY:
                    return f"(({c_s}) ? _um_any({self.expr(e.then_expr)}) : _um_any({self.expr(e.else_expr)}))"
            return f"(({c_s}) ? ({self.expr(e.then_expr)}) : ({self.expr(e.else_expr)}))"
        if isinstance(e, Cast):
            val = self.expr(e.expr)
            if e.target_ty == T_STR:
                return f"_um_to_str({val})"
            if e.expr.ty == T_STR and not self._is_cpp_any(e.expr):
                if e.target_ty.is_int:
                    return f"std::stoll({val})"
                if e.target_ty == T_F64:
                    return f"std::stod({val})"
            if e.target_ty == T_CHAR and self._is_cpp_any(e.expr):
                return f"_um_as<int64_t>({val})"
            if self._is_cpp_any(e.expr):
                return f"_um_as<{self.cpp_type(e.target_ty, allow_void=False)}>({val})"
            return f"static_cast<{self.cpp_type(e.target_ty, allow_void=False)}>({val})"
        if isinstance(e, Call):
            if e.callee in ("self", "this"):
                arg_s = ", ".join(self.expr(a) for a in e.args)
                if getattr(self, "_cur_struct_methods", None) is not None and "__call__" in self._cur_struct_methods:
                    return f"this->__call__({arg_s})"
                raise ValueError("unsupported dynamic C++ operation or format")
            ptypes = getattr(self, "_func_param_types", {}).get(e.callee)
            raw_args = list(e.args)
            if ptypes is not None and self._source_lang == "python":
                if len(raw_args) > len(ptypes):
                    raise ValueError(f"too many arguments to {e.callee}")
                for i, arg in enumerate(raw_args):
                    if (e.callee, i) in self._mutates and (not isinstance(arg, Var) or arg.ty != ptypes[i]):
                        raise ValueError(f"mutable parameter of {e.callee} requires a matching variable")
            ptypes_seq = ptypes or ()
            c_args = [
                self._coerce_to_type(a, ptypes_seq[i]) if i < len(ptypes_seq) else self.expr(a)
                for i, a in enumerate(raw_args)
            ]
            callee_id = self._fn_id(e.callee) if e.callee in getattr(self, "_func_param_types", {}) else self._ext_id(e.callee)
            return f"{callee_id}({', '.join(c_args)})"
        if isinstance(e, StaticCall):
            if e.owner in getattr(self, "struct_names", ()):
                if e.method in getattr(self, "_struct_methods", {}).get(e.owner, ()):
                    return f"{self.id(e.owner)}::{self.id(e.method)}({', '.join(self.expr(a) for a in e.args)})"
                raise ValueError("unsupported dynamic C++ operation or format")
            raise ValueError("unsupported dynamic C++ operation or format")
        if isinstance(e, MethodCall):
            if e.method == "pop" and e.receiver.ty.kind in ("list", "bytes"):
                pargs = [self.expr(e.receiver)] + [self._coerce_to_type(a, T_I64) for a in e.args[:1]]
                if self._source_lang == "python" and len(e.args) > 1:
                    raise ValueError("list.pop takes at most one index")
                return f"_um_vec_pop({', '.join(pargs)})"
            if e.method == "pop" and e.receiver.ty.kind == "dict" and e.args:
                kty = e.receiver.ty.params[0] if e.receiver.ty.params else T_ANY
                k_s = self._coerce_to_type(e.args[0], kty)
                if len(e.args) >= 2:
                    return f"_um_dict_pop({self.expr(e.receiver)}, {k_s}, {self.expr(e.args[1])})"
                return f"_um_dict_pop({self.expr(e.receiver)}, {k_s})"
            if isinstance(e.receiver, Var) and e.receiver.name in ("self", "this"):
                if getattr(self, "_cur_struct_methods", None) is not None and e.method not in self._cur_struct_methods:
                    raise ValueError("unsupported dynamic C++ operation or format")
                cur_s = getattr(self, "_cur_struct_name", "")
                mtypes = getattr(self, "_struct_method_param_types", {}).get((cur_s, e.method))
                raw_args = list(e.args)
                if mtypes is not None and getattr(self, "_source_lang", "") == "python" and len(raw_args) > len(mtypes):
                    raise ValueError(f"too many arguments to {e.method}")
                c_args = [
                    self._coerce_to_type(a, mtypes[i]) if (mtypes is not None and i < len(mtypes)) else self.expr(a)
                    for i, a in enumerate(raw_args)
                ]
                return f"this->{self.id(e.method)}({', '.join(c_args)})"
            if e.receiver.ty == T_ANY:
                raise ValueError("unsupported dynamic C++ operation or format")
            if e.receiver.ty.kind == "struct" and e.method not in getattr(self, "_struct_methods", {}).get(e.receiver.ty.name, ()):
                raise ValueError("unsupported dynamic C++ operation or format")
            if getattr(self, "_source_lang", "") == "python" and e.receiver.ty.kind not in ("struct", "enum"):
                raise ValueError("unsupported dynamic C++ operation or format")
            mtypes = getattr(self, "_struct_method_param_types", {}).get((e.receiver.ty.name, e.method)) if e.receiver.ty.kind == "struct" else None
            raw_args = list(e.args)
            if mtypes is not None and getattr(self, "_source_lang", "") == "python" and len(raw_args) > len(mtypes):
                raise ValueError(f"too many arguments to {e.method}")
            c_args = [
                self._coerce_to_type(a, mtypes[i]) if (mtypes is not None and i < len(mtypes)) else self.expr(a)
                for i, a in enumerate(raw_args)
            ]
            return f"({self.expr(e.receiver)}).{self.id(e.method)}({', '.join(c_args)})"
        if isinstance(e, FieldAccess):
            if isinstance(e.receiver, Var) and e.receiver.name in ("self", "this"):
                if getattr(self, "_cur_struct_fields", None) is not None and e.field_name not in self._cur_struct_fields:
                    raise ValueError("unsupported dynamic C++ operation or format")
                return f"this->{self.id(e.field_name)}"
            if isinstance(e.receiver, Var) and e.receiver.name in getattr(self, "struct_names", ()):
                if e.field_name in getattr(self, "_struct_members", {}).get(e.receiver.name, ()):
                    return f"{self.id(e.receiver.name)}::{self.id(e.field_name)}"
                raise ValueError("unsupported dynamic C++ operation or format")
            if isinstance(e.receiver, Var) and e.receiver.name in getattr(self, "enum_names", ()):
                return f"{self.id(e.receiver.name)}::{self.id(e.field_name)}"
            if e.receiver.ty == T_ANY:
                raise ValueError("unsupported dynamic C++ operation or format")
            if e.receiver.ty.kind == "struct" and e.field_name not in getattr(self, "_struct_members", {}).get(e.receiver.ty.name, ()):
                raise ValueError("unsupported dynamic C++ operation or format")
            if getattr(self, "_source_lang", "") == "python" and e.receiver.ty.kind not in ("struct", "enum"):
                raise ValueError("unsupported dynamic C++ operation or format")
            return f"({self.expr(e.receiver)}).{self.id(e.field_name)}"
        if isinstance(e, Index):
            if self._source_lang == "python" and e.receiver.ty.kind in ("str", "list", "bytes"):
                helper = "_um_py_char" if e.receiver.ty == T_STR else "_um_py_at"
                return f"{helper}({self.expr(e.receiver)}, {self._coerce_to_type(e.index, T_I64)})"
            if isinstance(e.receiver, Var) and (e.receiver.name in getattr(self, "struct_names", ()) or e.receiver.name in getattr(self, "enum_names", ())):
                raise ValueError("unsupported dynamic C++ operation or format")
            if e.receiver.ty.kind == "struct":
                raise ValueError("unsupported dynamic C++ operation or format")
            if e.receiver.ty.kind == "tuple":
                if getattr(self, "_source_lang", "") == "python":
                    return f"({self.expr(e.receiver)})[{self._coerce_to_type(e.index, T_I64)}]"
                if isinstance(e.index, Lit) and isinstance(e.index.value, int) and e.index.value >= 0:
                    return f"std::get<{e.index.value}>({self.expr(e.receiver)})"
                return f"_um_tuple_get({self.expr(e.receiver)}, {self._coerce_to_type(e.index, T_I64)})"
            if e.receiver.ty == T_STR:
                return f"std::string(1, ({self.expr(e.receiver)}).at((size_t)({self._coerce_to_type(e.index, T_I64)})))"
            if e.receiver.ty.kind == "dict" and e.receiver.ty.params:
                kty = e.receiver.ty.params[0]
                if self._source_lang != "cpp" and e is not self._set:   # a missing key stops the program, as in the source
                    return f"({self.expr(e.receiver)}).at({self._coerce_to_type(e.index, kty)})"
                return f"({self.expr(e.receiver)})[{self._coerce_to_type(e.index, kty)}]"
            if e.receiver.ty.kind == "list" or e.receiver.ty == T_BYTES:   # an index outside stops the program, as in the source
                return f"({self.expr(e.receiver)}).at((size_t)({self._coerce_to_type(e.index, T_I64)}))"
            return f"({self.expr(e.receiver)})[{self.expr(e.index)}]"
        if isinstance(e, Slice):
            if self._source_lang == "python" and e.receiver.ty.kind in ("str", "list", "bytes"):
                bounds = [self._coerce_to_type(x, T_I64) if x is not None else "std::nullopt"
                          for x in (e.start, e.stop)]
                step = self._coerce_to_type(e.step, T_I64) if e.step is not None else "1"
                return f"_um_py_slice({self.expr(e.receiver)}, {bounds[0]}, {bounds[1]}, {step})"
            if e.step is not None:
                raise ValueError("unsupported slice step for C++ receiver")
            recv = self.expr(e.receiver)
            lo = self._coerce_to_type(e.start, T_I64) if e.start is not None else "0LL"
            hi = self._coerce_to_type(e.stop, T_I64) if e.stop is not None else f"(int64_t)({recv}).size()"
            if e.receiver.ty == T_STR:
                return f"_um_str_slice({recv}, {lo}, {hi})"
            if e.receiver.ty.kind == "struct":
                raise ValueError("unsupported dynamic C++ operation or format")
            return f"_um_vec_slice({recv}, {lo}, {hi})"
        if isinstance(e, ListLit):
            return f"std::vector<{self.cpp_type(e.elem_ty)}>{{{', '.join(self._coerce_to_type(x, e.elem_ty) for x in e.items)}}}"
        if isinstance(e, DictLit):
            pairs = ", ".join(f"{{{self._coerce_to_type(k, e.key_ty)}, {self._coerce_to_type(v, e.val_ty)}}}" for k, v in e.pairs)
            return f"std::map<{self.cpp_type(e.key_ty)}, {self.cpp_type(e.val_ty)}>{{{pairs}}}"
        if isinstance(e, TupleLit):
            if not e.items:
                return "_um_any(std::vector<_um_any>{})" if getattr(self, "_source_lang", "") == "python" else "_um_any(nullptr)"
            if getattr(self, "_source_lang", "") == "python":
                return f"_um_any(std::vector<_um_any>{{{', '.join(f'_um_any({self.expr(x)})' for x in e.items)}}})"
            return f"std::make_tuple({', '.join(self.expr(x) for x in e.items)})"
        if isinstance(e, NewStruct):
            ctypes = getattr(self, "_struct_ctor_types", {}).get(e.struct_name)
            raw_args = list(e.args)
            if ctypes is not None and getattr(self, "_source_lang", "") == "python":
                if len(raw_args) > len(ctypes):
                    raise ValueError(f"too many arguments to constructor {e.struct_name}")
                c_args = [self._coerce_to_type(a, ctypes[i]) for i, a in enumerate(raw_args)]
            else:
                c_args = [self.expr(a) for a in raw_args]
            return f"{self.id(e.struct_name)}({', '.join(c_args)})"
        if isinstance(e, Intrinsic):
            return self.emit_intrinsic(e)
        raise ValueError(f"unsupported cpp expression: {type(e).__name__}")

    _INTRINSIC_TEMPLATES = {
        **C_WRAP_USHR_TEMPLATES,
        "abs": "_um_abs({0})", "min": "_um_min({0}, {1})", "max": "_um_max({0}, {1})", "clamp": "_um_clamp({0}, {1}, {2})",
        "str_len": "_um_text_length({0}, 0)", "str_utf16_len": "_um_text_length({0}, 1)", "str_byte_len": "(int64_t)({0}).size()",
        "str_char_at": "std::string(1, ({0}).at((size_t)({1})))", "str_byte_at": "(uint8_t)({0}).at((size_t)({1}))",
        "str_concat": "({0} + {1})", "str_contains": "(({0}).find({1}) != std::string::npos)",
        "str_from_int": "_um_to_str({0})", "str_from_uint": "_um_to_str({0})",
        "str_from_float": "_um_to_str({0})", "str_from_bool": "_um_to_str({0})",
        "f64_fixed": "_um_fixed({0}, {1}, {2})",
        "str_from_py_float": '_um_py_float({0})',
        "str_from_char": "std::string(1, (char)({0}))", "chr": "std::string(1, (char)({0}))",
        "str_to_int": "_um_text_int({0}, 10)", "str_to_int_base": "_um_text_int({0}, (int)({1}))",
        "str_to_float": "_um_text_float({0})", "str_hex_lower": "_um_str_hex((uint64_t)({0}), false)",
        "str_hex_upper": "_um_str_hex((uint64_t)({0}), true)", "str_to_chars": "_um_str_to_chars({0})",
        "c_str_byte": "((size_t)({1}) < ({0}).size() ? (int64_t)(unsigned char)({0})[(size_t)({1})] : 0LL)",
        "ord": "(int64_t)(unsigned char)({0})[0]",
        "bytes_new": "std::vector<uint8_t>((size_t)({0}), 0)", "bytes_len": "(int64_t)({0}).size()",
        "bytes_get": "({0}).at((size_t)({1}))", "bytes_set": "(({0}).at((size_t)({1})) = (uint8_t)({2}))",
        "bytes_push": "({0}).push_back((uint8_t)({1}))",
        "bytes_append": "({0}).insert(({0}).end(), ({1}).begin(), ({1}).end())",
        "bytes_slice": "_um_vec_slice({0}, {1}, {2})", "bytes_eq": "(({0}) == ({1}))",
        "bytes_copy": "std::vector<uint8_t>({0})", "bytes_concat": "_um_vec_concat({0}, {1})",
        "list_len": "(int64_t)({0}).size()", "list_get": "({0}).at((size_t)({1}))",
        "list_set": "(({0}).at((size_t)({1})) = ({2}))", "list_push": "({0}).push_back({1})",
        "list_pop": "([&](){{ if (({0}).empty()) throw std::out_of_range(\"empty list\"); auto _v = ({0}).back(); ({0}).pop_back(); return _v; }}())",
        "list_slice": "_um_vec_slice({0}, {1}, {2})", "list_concat": "_um_vec_concat({0}, {1})",
        "list_copy": "({0})", "list_sort": "std::sort(({0}).begin(), ({0}).end())",
        "list_reverse": "std::reverse(({0}).begin(), ({0}).end())",
        "list_contains": "(_um_vec_find({0}, {1}) >= 0)", "list_find": "_um_vec_find({0}, {1})",
        "list_fill": "std::vector<decltype({1})>((size_t)({0}), {1})", "list_clear": "({0}).clear()",
        "list_extend": "_um_list_extend({0}, {1})",
        "dict_len": "(int64_t)({0}).size()", "dict_get": "({0}).at({1})",
        "dict_get_or": "(({0}).count({1}) ? ({0}).at({1}) : ({2}))", "dict_set": "(({0})[{1}] = ({2}))",
        "dict_has": "(({0}).count({1}) > 0)", "dict_del": "({0}).erase({1})",
        "assert": "((void)({0}))", "cli_argc": "(int64_t)_um_argc",
        "cli_arg": "_um_cli_arg({0})", "cli_exit": "std::exit((int)({0}))",
    }
    _INTRINSIC_PREFIX_GROUPS = (
        (frozenset({
            "rotl32", "rotr32", "rotl64", "rotr64", "clz32", "ctz32", "clz64", "ctz64",
            "popcount32", "popcount64", "bswap32", "bswap64", "fdiv", "fmod_py", "gcd", "lcm", "isqrt",
            "str_slice", "str_repeat", "str_find", "str_rfind", "str_starts", "str_ends",
            "str_replace", "str_join", "str_strip", "str_lstrip", "str_rstrip", "str_lower", "str_upper",
            "str_count", "str_reverse", "str_is_digit", "str_is_alpha", "str_is_alnum", "str_is_space",
            "str_is_upper", "str_is_lower", "bisect_left", "bisect_right", "dict_keys", "dict_values", "dict_items", "bytes_fill",
            "str_partition", "str_format", "str_filter_not_in", "str_dedup", "str_to_bytes", "bytes_to_str", "bytes_to_hex",
            "file_read", "file_write", "file_exists", "file_size", "stdin_read",
        }), "_um_"),
        (C_STD_MATH_INTRINSICS | frozenset({"isnan", "isinf", "isfinite"}), "std::"),
    )

    def emit_intrinsic(self, e: Intrinsic) -> str:
        n = e.name
        if n == "int_from_bytes":
            if e.args[0].ty != T_BYTES:
                raise ValueError("int.from_bytes requires a known byte buffer")
            return f"_um_from_bytes({self.expr(e.args[0])}, {self.expr(e.args[1])})"
        if self._source_lang == "python" and n in ("fdiv", "fmod_py") and e.ty == T_F64:
            remainder = "true" if n == "fmod_py" else "false"
            return f"_um_py_divmod({self.expr(e.args[0])}, {self.expr(e.args[1])}, {remainder})"
        if self._source_lang == "python" and n in ("ord", "round"):
            value = self.expr(e.args[0])
            if n == "round" and e.args[0].ty.is_int:
                return value
            return f"_um_py_{n}({value})"
        if n == "cli_exit" and e.args and e.args[0].ty == T_STR:
            return f'(std::cerr << {self.expr(e.args[0])} << "\\n", std::exit(1))'
        if n == "list_push" and len(e.args) == 2 and e.args[0].ty.kind == "list" and e.args[0].ty.params:
            item = self._coerce_to_type(e.args[1], e.args[0].ty.params[0])
            return f"({self.expr(e.args[0])}).push_back({item})"
        if n in self._INTRINSIC_PREFIX_GROUPS[1][0]:
            a = [self._coerce_to_type(x, T_F64) if self._is_cpp_any(x) else self.expr(x) for x in e.args]
            return f"std::{n}({', '.join(a)})"
        if n.startswith("str_") and e.args and e.args[0].ty.kind == "struct":
            raise ValueError("unsupported dynamic C++ operation or format")
        if n == "str_format":
            raise ValueError("unsupported dynamic C++ operation or format")
        if n == "bytes_new" and e.args:
            return f"std::vector<uint8_t>((size_t)({self._coerce_to_type(e.args[0], T_I64)}), 0)"
        if n in ("chr", "str_from_char") and e.args and self._is_cpp_any(e.args[0]):
            return f"std::string(1, (char)({self._coerce_to_type(e.args[0], T_I64)}))"
        if n.startswith(("dict_get", "dict_has", "dict_del", "dict_set")) and len(e.args) >= 2 and e.args[0].ty.kind == "dict" and e.args[0].ty.params:
            kt = e.args[0].ty.params[0]
            vt = e.args[0].ty.params[1] if len(e.args[0].ty.params) >= 2 else T_ANY
            d_s = self.expr(e.args[0])
            k_s = self._coerce_to_type(e.args[1], kt)
            if n == "dict_get":
                return f"({d_s}).at({k_s})"
            if n == "dict_get_or" and len(e.args) >= 3:
                return f"(({d_s}).count({k_s}) ? ({d_s}).at({k_s}) : ({self._coerce_to_type(e.args[2], vt)}))"
            if n == "dict_has":
                return f"(({d_s}).count({k_s}) > 0)"
            if n == "dict_del":
                return f"({d_s}).erase({k_s})"
            if n == "dict_set" and len(e.args) >= 3:
                return f"(({d_s})[{k_s}] = ({self._coerce_to_type(e.args[2], vt)}))"
        if n == "str_find" or n == "str_rfind":
            s0 = f"_um_as<std::string>({self.expr(e.args[0])})" if self._is_cpp_any(e.args[0]) else (f"_um_bytes_to_str({self.expr(e.args[0])})" if e.args[0].ty == T_BYTES else self.expr(e.args[0]))
            s1 = f"_um_as<std::string>({self.expr(e.args[1])})" if self._is_cpp_any(e.args[1]) else (f"_um_bytes_to_str({self.expr(e.args[1])})" if e.args[1].ty == T_BYTES else self.expr(e.args[1]))
            rest = [self._coerce_to_type(x, T_I64) for x in e.args[2:4]]
            if getattr(self, "_source_lang", "") != "cpp" and not rest:   # the others do not count bytes
                return f"_um_text_{n[4:]}({s0}, {s1})"
            return f"_um_{n}({', '.join([s0, s1, *rest])})"
        if n.startswith(("list_", "dict_")) and e.args and (e.args[0].ty.kind == "struct" or e.args[0].ty == T_ANY) and n != "list_extend":
            recv_any = f"_um_any({self.expr(e.args[0])})" if e.args[0].ty.kind == "struct" else self.expr(e.args[0])
            if n in ("list_len", "dict_len"):
                return f"{recv_any}.size()"
            raise ValueError("unsupported dynamic C++ operation or format")
        if n == "str_join" and len(e.args) == 2:
            s0 = f"_um_as<std::string>({self.expr(e.args[0])})" if self._is_cpp_any(e.args[0]) else self.expr(e.args[0])
            return f"_um_str_join({s0}, {self.expr(e.args[1])})"
        if n in _CPP_STR_INTRINSICS:
            def _str_arg(idx: int, x: UIRExpr) -> str:
                if n in _CPP_STR_INT_ARG_INTRINSICS and idx > 0:
                    return f"_um_as<int64_t>({self.expr(x)})" if self._is_cpp_any(x) else self.expr(x)
                if self._is_cpp_any(x):
                    return f"_um_as<std::string>({self.expr(x)})"
                if x.ty == T_BYTES:
                    return f"_um_bytes_to_str({self.expr(x)})"
                return self.expr(x)

            a = [_str_arg(idx, x) for idx, x in enumerate(e.args)]
        elif n == "str_split":
            a = [f"_um_as<std::string>({self.expr(x)})" if x.ty == T_ANY else self.expr(x) for x in e.args]
        else:
            a = [self.expr(x) for x in e.args]
        if n == "list_fill" and len(e.args) == 2 and e.ty.kind == "list" and e.ty.params:
            et = self.cpp_type(e.ty.params[0], allow_void=False)
            return f"std::vector<{et}>((size_t)({self._coerce_to_type(e.args[0], T_I64)}), {self._coerce_to_type(e.args[1], e.ty.params[0])})"
        res = self._dispatch_intrinsic(n, a)
        if res is not None:
            return res
        char_res = emit_c_style_char_intrinsic(n, a[0]) if a else None
        if char_res is not None:
            return char_res
        if n == "str_split": return f"_um_str_split({a[0]}, {a[1]})" if len(a) > 1 else f"_um_str_split_ws({a[0]})"
        if n == "list_zeros":
            et = self.cpp_type(e.ty.params[0]) if (e.ty.kind == "list" and e.ty.params) else "int64_t"
            return f"std::vector<{et}>((size_t)({a[0]}), 0)"
        raise ValueError(f"Unsupported C++ intrinsic: {n}")
