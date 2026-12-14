"""Full AST-backed Python 3 -> UIR frontend for real-world Python codebases."""
from __future__ import annotations

import ast

from universal_migrator.uir.nodes import (
    Assign, AugAssign, Binary, Break, Call, Cast, Continue, Decl, DictLit,
    ExprStmt, FieldAccess, ForEach, ForRange, If, Index, Intrinsic, ListLit,
    Lit, MethodCall, NewStruct, Print, Return, Slice, StaticCall, T_ANY,
    T_BOOL, T_BYTES, T_F64, T_I64, T_STR, T_U8, T_VOID, Ternary, Throw, TryCatch, TupleLit, UIRConst, UIRExpr, UIRField,
    UIRFunc, UIRModule, UIRParam, UIRStmt, UIRStruct, UIRType, Unary, Var,
    While, t_dict, t_list, t_opt, t_struct, t_tuple,
)

_BINOP_MAP: dict[type[ast.operator], str] = {
    ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/",
    ast.FloorDiv: "//", ast.Mod: "%", ast.Pow: "**",
    ast.BitAnd: "&", ast.BitOr: "|", ast.BitXor: "^",
    ast.LShift: "<<", ast.RShift: ">>",
}

_CMP_MAP: dict[type[ast.cmpop], str] = {
    ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=",
    ast.Gt: ">", ast.GtE: ">=", ast.In: "in", ast.NotIn: "not_in",
    ast.Is: "==", ast.IsNot: "!=",
}

_UNARY_OP_MAP: dict[type[ast.unaryop], str] = {
    ast.USub: "-", ast.UAdd: "+", ast.Not: "!", ast.Invert: "~",
}

_ANN_PRIM_MAP: dict[str, UIRType] = {
    "int": T_I64, "float": T_F64, "bool": T_BOOL, "str": T_STR,
    "bytes": T_BYTES, "bytearray": T_BYTES, "None": T_VOID,
    "list": t_list(T_I64), "dict": t_dict(T_STR, T_I64), "Any": T_ANY,
}

_MATH_FUNCS = frozenset({
    "sqrt", "pow", "exp", "log", "log2", "log10", "sin", "cos", "tan",
    "asin", "acos", "atan", "atan2", "sinh", "cosh", "tanh",
    "floor", "ceil", "fabs", "fmod", "isnan", "isinf", "gcd", "lcm", "isqrt",
})

_STR_METHOD_MAP: dict[str, str] = {
    "lower": "str_lower", "upper": "str_upper", "strip": "str_strip",
    "lstrip": "str_lstrip", "rstrip": "str_rstrip", "split": "str_split",
    "join": "str_join", "replace": "str_replace", "find": "str_find",
    "index": "str_find",
    "rfind": "str_rfind", "startswith": "str_starts", "endswith": "str_ends",
    "isdigit": "str_is_digit", "isalpha": "str_is_alpha",
    "isalnum": "str_is_alnum", "isspace": "str_is_space",
    "isupper": "str_is_upper", "islower": "str_is_lower",
}

_STR_ANY_METHODS = frozenset({
    "join", "lower", "upper", "strip", "startswith", "endswith", "replace", "split",
})

_TYPING_SUBSCRIPT_BASES = frozenset({
    "Union", "Optional", "Callable", "Literal", "Annotated", "Final", "ClassVar",
    "Generic", "Sequence", "MutableSequence", "Mapping", "MutableMapping",
    "Iterable", "Iterator", "Generator", "AsyncGenerator", "Coroutine",
    "Tuple", "List", "Dict", "Set", "FrozenSet", "Type", "Pattern", "Match",
    "IO", "TextIO", "BinaryIO", "Collection", "AbstractSet", "OrderedDict",
    "DefaultDict", "Deque", "Counter", "ChainMap", "Protocol",
})
_TYPING_CALL_FUNCS = frozenset({
    "TypeVar", "ParamSpec", "TypeVarTuple", "NewType", "NamedTuple", "TypedDict",
})
_TYPING_ATOM_NAMES = frozenset({
    "Any", "Protocol", "Self", "NoReturn", "Never", "LiteralString", "TypeAlias",
    "int", "float", "str", "bytes", "bytearray", "bool", "object", "type",
    "list", "dict", "tuple", "set", "frozenset",
})


def _is_type_checking_guard(node: ast.If) -> bool:
    t = node.test
    if isinstance(t, ast.Name) and t.id == "TYPE_CHECKING":
        return True
    if isinstance(t, ast.Attribute) and t.attr == "TYPE_CHECKING":
        return True
    return False


def _is_typing_expr(node: ast.AST | None, struct_names: set[str]) -> bool:
    if node is None:
        return False
    if isinstance(node, ast.Name):
        return node.id in _TYPING_ATOM_NAMES or node.id in _TYPING_SUBSCRIPT_BASES
    if isinstance(node, ast.Attribute):
        if isinstance(node.value, ast.Name) and node.value.id in ("typing", "typing_extensions", "collections.abc"):
            return True
        return node.attr in _TYPING_SUBSCRIPT_BASES or node.attr in _TYPING_ATOM_NAMES
    if isinstance(node, ast.Subscript):
        v = node.value
        if isinstance(v, ast.Name) and v.id in _TYPING_SUBSCRIPT_BASES:
            return True
        if isinstance(v, ast.Attribute) and v.attr in _TYPING_SUBSCRIPT_BASES:
            return True
    if isinstance(node, ast.Call):
        f = node.func
        if isinstance(f, ast.Name) and f.id in _TYPING_CALL_FUNCS:
            return True
        if isinstance(f, ast.Attribute) and f.attr in _TYPING_CALL_FUNCS:
            return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        def _is_union_arm(e: ast.AST) -> bool:
            if isinstance(e, ast.Constant) and (e.value is None or isinstance(e.value, str)):
                return True
            if isinstance(e, ast.Name) and (e.id in _TYPING_ATOM_NAMES or e.id in struct_names):
                return True
            return _is_typing_expr(e, struct_names)
        return _is_union_arm(node.left) and _is_union_arm(node.right)
    return False


def _ann_to_type(node: ast.AST | None, struct_names: set[str]) -> UIRType:
    if node is None:
        return T_ANY
    if isinstance(node, ast.Constant):
        if node.value is None:
            return T_VOID
        if isinstance(node.value, str):
            try:
                return _ann_to_type(ast.parse(node.value, mode="eval").body, struct_names)
            except SyntaxError:
                return T_ANY
    if isinstance(node, ast.Name):
        ty = _ANN_PRIM_MAP.get(node.id)
        if ty is not None:
            return ty
        if node.id in struct_names:
            return t_struct(node.id)
        return T_ANY
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
        base = node.value.id
        if base in ("list", "List", "Sequence", "Iterable", "MutableSequence"):
            return t_list(_ann_to_type(node.slice, struct_names))
        if base in ("dict", "Dict", "Mapping", "MutableMapping"):
            if isinstance(node.slice, ast.Tuple) and len(node.slice.elts) == 2:
                return t_dict(_ann_to_type(node.slice.elts[0], struct_names), _ann_to_type(node.slice.elts[1], struct_names))
            return t_dict(T_STR, T_I64)
        if base in ("Optional",):
            return t_opt(_ann_to_type(node.slice, struct_names))
        if base in ("tuple", "Tuple"):
            if isinstance(node.slice, ast.Tuple):
                return t_tuple(*(_ann_to_type(e, struct_names) for e in node.slice.elts))
            return t_list(_ann_to_type(node.slice, struct_names))
        if base == "Union" and isinstance(node.slice, ast.Tuple):
            non_none = [e for e in node.slice.elts if not (isinstance(e, ast.Constant) and e.value is None)]
            if non_none:
                return _ann_to_type(non_none[0], struct_names)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        if isinstance(node.right, ast.Constant) and node.right.value is None:
            return _ann_to_type(node.left, struct_names)
        return _ann_to_type(node.left, struct_names)
    return T_ANY


class PythonFrontend:
    def __init__(self, source: str, module_name: str = "module") -> None:
        self.source = source
        self.module_name = module_name
        try:
            self.tree = ast.parse(source)
        except SyntaxError as exc:
            raise ValueError(f"{module_name}:{exc.lineno}:{exc.offset}: {exc.msg}") from exc
        self._loop_flags: list[str | None] = []
        self._reserved: set[str] = set()
        self.struct_names: set[str] = set()
        self.tmp_counter = 0
        self.declared_stack: list[set[str]] = []
        self.uses_cli = False
        self.uses_files = False
        self.uses_math = False
        self.imported_aliases: dict[str, str] = {}
        self.from_imports: dict[str, tuple[str, str]] = {}
        self.tuple_tables: dict[str, tuple[int, list[UIRType]]] = {}
        self.var_types: dict[str, UIRType] = {}
        self.func_params: dict[str, tuple[list[str], list[ast.expr | None]]] = {}

    def _collect_func_sig_meta(self, fname: str, fn_node: ast.FunctionDef | ast.AsyncFunctionDef, skip_self: bool = False) -> None:
        pos_only = list(getattr(fn_node.args, "posonlyargs", ()))
        args = pos_only + list(fn_node.args.args)
        defaults = [None] * (len(args) - len(fn_node.args.defaults)) + list(fn_node.args.defaults)
        names: list[str] = []
        defs: list[ast.expr | None] = []
        for idx, (a, d) in enumerate(zip(args, defaults)):
            if idx == 0 and skip_self and a.arg in ("self", "cls"):
                continue
            names.append(a.arg)
            defs.append(d)
        for ka, kd in zip(fn_node.args.kwonlyargs, fn_node.args.kw_defaults):
            names.append(ka.arg)
            defs.append(kd)
        self.func_params[fname] = (names, defs)

    def _tmp(self, prefix: str = "t") -> str:
        while True:
            self.tmp_counter += 1
            name = f"_um_{prefix}_{self.tmp_counter}"
            if name not in self._reserved:
                return name

    def _reject(self, node: ast.AST, reason: str = ""):
        location = f"{self.module_name}:{node.lineno}:{node.col_offset + 1}"
        raise ValueError(f"{location}: unsupported Python {type(node).__name__} {reason}".rstrip())

    def parse(self) -> UIRModule:
        mod = UIRModule(name=self.module_name, source_lang="python")
        self._reserved = {n.id for n in ast.walk(self.tree) if isinstance(n, ast.Name)}
        self._reserved.update(n.arg for n in ast.walk(self.tree) if isinstance(n, ast.arg))
        global_reads = {n.id for item in self.tree.body if isinstance(item, (ast.ClassDef, ast.FunctionDef))
                        for n in ast.walk(item) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
        has_script = any(isinstance(n, (ast.If, ast.For, ast.While, ast.AugAssign)) or (
            isinstance(n, ast.Expr) and not isinstance(n.value, ast.Constant)) for n in self.tree.body)
        # First pass: collect class names, function param metadata, and imports
        for node in self.tree.body:
            if isinstance(node, ast.ClassDef):
                self.struct_names.add(node.name)
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == "__init__":
                        self._collect_func_sig_meta(node.name, item, skip_self=True)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._collect_func_sig_meta(node.name, node, skip_self=False)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    self.imported_aliases[alias.asname or alias.name] = alias.name
            elif isinstance(node, ast.ImportFrom):
                mname = node.module or ""
                for alias in node.names:
                    self.from_imports[alias.asname or alias.name] = (mname, alias.name)

        # Main body nodes collected so module-level block assignments can be hoisted
        seen_const_names: set[str] = set()
        main_nodes: list[ast.stmt] = []
        for node in self.tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            if isinstance(node, ast.If) and _is_type_checking_guard(node):
                continue
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                # Module docstring
                continue
            if has_script and isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if all(isinstance(t, ast.Name) and t.id not in global_reads and not t.id.isupper() for t in targets):
                    main_nodes.append(node)
                    continue
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                if name.startswith("__") and name.endswith("__"):
                    main_nodes.append(node)
                    continue
                if isinstance(node.value, ast.Name) and node.value.id in self.struct_names:
                    self.struct_names.add(name)
                    continue
                if _is_typing_expr(node.value, self.struct_names):
                    continue
                # Detect tuple-of-tuples constant tables (e.g. (('M', 1000), ('CM', 900), ...))
                if (isinstance(node.value, (ast.Tuple, ast.List)) and node.value.elts
                        and all(isinstance(el, (ast.Tuple, ast.List)) and len(el.elts) == len(node.value.elts[0].elts) for el in node.value.elts)
                        and len(node.value.elts[0].elts) >= 2):
                    arity = len(node.value.elts[0].elts)
                    col_types: list[UIRType] = []
                    for col in range(arity):
                        col_items = [self._expr(row.elts[col]) for row in node.value.elts]
                        ct = col_items[0].ty if col_items else T_I64
                        col_types.append(ct)
                        mod.constants.append(UIRConst(name=f"{name}__c{col}", ty=t_list(ct), value=ListLit(ct, col_items)))
                    self.tuple_tables[name] = (arity, col_types)
                    continue
                val = self._expr(node.value)
                if name in seen_const_names:
                    main_nodes.append(node)
                else:
                    seen_const_names.add(name)
                    mod.constants.append(UIRConst(name=name, ty=val.ty, value=val))
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
                name = node.target.id
                if name.startswith("__") and name.endswith("__"):
                    main_nodes.append(node)
                    continue
                if isinstance(node.annotation, ast.Name) and node.annotation.id == "TypeAlias":
                    continue
                if _is_typing_expr(node.value, self.struct_names):
                    continue
                ty = _ann_to_type(node.annotation, self.struct_names)
                if ty == T_VOID:
                    ty = T_ANY
                val = self._expr(node.value)
                if name in seen_const_names:
                    main_nodes.append(node)
                else:
                    seen_const_names.add(name)
                    mod.constants.append(UIRConst(name=name, ty=ty if ty != T_ANY else val.ty, value=val))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                mod.functions.append(self._func(node))
            elif isinstance(node, ast.ClassDef):
                st = self._class(node)
                if st is not None:
                    mod.structs.append(st)
            elif isinstance(node, ast.If) and self._is_main_guard(node):
                main_nodes.extend(node.body)
            else:
                main_nodes.append(node)

        if main_nodes:
            mod_known = {c.name for c in mod.constants} | {f.name for f in mod.functions} | self.struct_names
            hoisted_main = self._collect_hoisted_names(main_nodes, mod_known)
            mod.main_body.extend(Decl(hn, T_ANY, None) for hn in hoisted_main)
            main_scope = set(mod_known) | set(hoisted_main)
            self.declared_stack.append(main_scope)
            mod.main_body.extend(self._stmts(main_nodes))
            self.declared_stack.pop()

        mod.uses_cli = self.uses_cli
        mod.uses_files = self.uses_files
        mod.uses_math = self.uses_math
        return mod

    @staticmethod
    def _is_main_guard(node: ast.If) -> bool:
        t = node.test
        return (
            isinstance(t, ast.Compare)
            and isinstance(t.left, ast.Name) and t.left.id == "__name__"
            and len(t.ops) == 1 and isinstance(t.ops[0], ast.Eq)
            and len(t.comparators) == 1 and isinstance(t.comparators[0], ast.Constant)
            and t.comparators[0].value == "__main__"
        )

    def _class(self, node: ast.ClassDef) -> UIRStruct | None:
        # Skip exception-only subclasses (pass-only)
        base = None
        for b in node.bases:
            if isinstance(b, ast.Name):
                if b.id in ("Exception", "ValueError", "RuntimeError", "TypeError", "KeyError", "IndexError"):
                    self.struct_names.discard(node.name)
                    return None
                if b.id in self.struct_names:
                    base = b.id
        fields: dict[str, UIRField] = {}
        constants: list[UIRConst] = []
        methods: list[UIRFunc] = []
        static_methods: list[UIRFunc] = []

        for item in node.body:
            if isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant) and isinstance(item.value.value, str):
                continue
            if isinstance(item, ast.Pass):
                continue
            if isinstance(item, ast.Assign) and len(item.targets) == 1 and isinstance(item.targets[0], ast.Name):
                aname = item.targets[0].id
                if aname == "__slots__" or _is_typing_expr(item.value, self.struct_names):
                    continue
                v = self._expr(item.value)
                constants.append(UIRConst(name=aname, ty=v.ty, value=v))
            elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                ty = _ann_to_type(item.annotation, self.struct_names)
                dv = self._expr(item.value) if item.value is not None else None
                fields[item.target.id] = UIRField(name=item.target.id, ty=ty if ty != T_ANY else (dv.ty if dv else T_ANY), default=dv)
            elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                decs = {d.id for d in item.decorator_list if isinstance(d, ast.Name)}
                is_static = "staticmethod" in decs or "classmethod" in decs
                fn = self._func(item, is_method=not is_static, is_ctor=(item.name == "__init__"))
                if item.name == "__init__":
                    # Discover self.x assignments as struct fields
                    for sub in ast.walk(item):
                        if isinstance(sub, ast.Assign):
                            for tgt in sub.targets:
                                if isinstance(tgt, ast.Attribute) and isinstance(tgt.value, ast.Name) and tgt.value.id == "self":
                                    if tgt.attr not in fields:
                                        val_e = self._expr(sub.value)
                                        fields[tgt.attr] = UIRField(name=tgt.attr, ty=val_e.ty)
                    methods.append(fn)
                elif is_static:
                    fn.is_static = True
                    static_methods.append(fn)
                else:
                    methods.append(fn)
        # Avoid duplicate struct field vs class constant names (e.g. C++ rejects static + instance member with same name)
        constants = [c for c in constants if c.name not in fields]
        method_names = {m.name for m in methods} | {m.name for m in static_methods}
        for fname in list(fields):
            if fname in method_names:
                del fields[fname]
        constants = [c for c in constants if c.name not in method_names]
        return UIRStruct(
            name=node.name,
            fields=list(fields.values()),
            methods=methods,
            static_methods=static_methods,
            constants=constants,
            base=base,
        )

    @staticmethod
    def _has_yield_in_scope(nodes: list[ast.stmt]) -> bool:
        stack: list[ast.AST] = list(nodes)
        while stack:
            cur = stack.pop()
            if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(cur, (ast.Yield, ast.YieldFrom)):
                return True
            stack.extend(ast.iter_child_nodes(cur))
        return False

    @staticmethod
    def _collect_hoisted_names(body_nodes: list[ast.stmt], initial_scope: set[str]) -> list[str]:
        top_bound = set(initial_scope)
        hoisted: list[str] = []
        seen: set[str] = set()

        def _add_hoist(name: str) -> None:
            if name not in top_bound and name not in seen and name not in ("self", "cls"):
                seen.add(name)
                hoisted.append(name)

        def _walk_target(tgt: ast.AST) -> None:
            if isinstance(tgt, ast.Name):
                _add_hoist(tgt.id)
            elif isinstance(tgt, (ast.Tuple, ast.List, ast.Starred)):
                for ch in ast.iter_child_nodes(tgt):
                    _walk_target(ch)

        def _scan_expr(expr: ast.AST | None) -> None:
            if expr is None:
                return
            stack = [expr]
            while stack:
                cur = stack.pop()
                if isinstance(cur, (ast.Lambda,)):
                    continue
                if isinstance(cur, ast.NamedExpr) and isinstance(cur.target, ast.Name):
                    _add_hoist(cur.target.id)
                stack.extend(ast.iter_child_nodes(cur))

        def _scan_nested(stmt: ast.AST) -> None:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _add_hoist(stmt.name)
                return
            if isinstance(stmt, ast.ClassDef):
                _add_hoist(stmt.name)
                return
            if isinstance(stmt, ast.Assign):
                for t in stmt.targets:
                    _walk_target(t)
                _scan_expr(stmt.value)
                return
            if isinstance(stmt, ast.AugAssign):
                _walk_target(stmt.target)
                _scan_expr(stmt.value)
                return
            if isinstance(stmt, ast.AnnAssign):
                _walk_target(stmt.target)
                _scan_expr(stmt.value)
                return
            if isinstance(stmt, (ast.For, ast.AsyncFor)):
                _walk_target(stmt.target)
                _scan_expr(stmt.iter)
                for s in (*stmt.body, *stmt.orelse):
                    _scan_nested(s)
                return
            if isinstance(stmt, (ast.With, ast.AsyncWith)):
                for item in stmt.items:
                    _scan_expr(item.context_expr)
                    if item.optional_vars is not None:
                        _walk_target(item.optional_vars)
                for s in stmt.body:
                    _scan_nested(s)
                return
            if isinstance(stmt, ast.Try):
                for s in (*stmt.body, *stmt.orelse, *stmt.finalbody):
                    _scan_nested(s)
                for h in stmt.handlers:
                    if h.name:
                        _add_hoist(h.name)
                    for s in h.body:
                        _scan_nested(s)
                return
            for ch in ast.iter_child_nodes(stmt):
                if isinstance(ch, ast.stmt):
                    _scan_nested(ch)
                elif isinstance(ch, ast.expr):
                    _scan_expr(ch)

        for st in body_nodes:
            if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                _scan_expr(st.value)
                top_bound.add(st.targets[0].id)
            elif isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name):
                _scan_expr(st.value)
                top_bound.add(st.target.id)
            elif isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _add_hoist(st.name)
            elif isinstance(st, (ast.If, ast.While, ast.For, ast.AsyncFor, ast.Try, ast.With, ast.AsyncWith)):
                _scan_nested(st)
            else:
                for ch in ast.iter_child_nodes(st):
                    if isinstance(ch, ast.expr):
                        _scan_expr(ch)
        return hoisted

    def _func(self, node: ast.FunctionDef | ast.AsyncFunctionDef, is_method: bool = False, is_ctor: bool = False) -> UIRFunc:
        if isinstance(node, ast.AsyncFunctionDef) or self._has_yield_in_scope(node.body):
            self._reject(node, "async or generator function")
        if any(not isinstance(d, ast.Name) or d.id not in ("staticmethod", "classmethod") for d in node.decorator_list):
            self._reject(node, "decorators")
        pos_only = list(getattr(node.args, "posonlyargs", ()))
        args = pos_only + list(node.args.args)
        defaults = [None] * (len(args) - len(node.args.defaults)) + list(node.args.defaults)
        params: list[UIRParam] = []
        scope: set[str] = set()
        for idx, (a, d) in enumerate(zip(args, defaults)):
            if idx == 0 and is_method and a.arg in ("self", "cls"):
                scope.add(a.arg)
                continue
            ty = _ann_to_type(a.annotation, self.struct_names)
            if ty == T_VOID:
                ty = T_ANY
            dv = self._expr(d) if d is not None else None
            if ty == T_ANY and dv is not None:
                ty = dv.ty
            params.append(UIRParam(name=a.arg, ty=ty, default=dv))
            scope.add(a.arg)
        if node.args.vararg is not None:
            va = node.args.vararg.arg
            params.append(UIRParam(name=va, ty=T_ANY, default=Lit(T_ANY, None)))
            scope.add(va)
        for ka, kd in zip(node.args.kwonlyargs, node.args.kw_defaults):
            ty = _ann_to_type(ka.annotation, self.struct_names)
            if ty == T_VOID:
                ty = T_ANY
            dv = self._expr(kd) if kd is not None else Lit(T_ANY, None)
            if ty == T_ANY and dv is not None and dv.ty != T_ANY:
                ty = dv.ty
            params.append(UIRParam(name=ka.arg, ty=ty, default=dv))
            scope.add(ka.arg)
        if node.args.kwarg is not None:
            kwa = node.args.kwarg.arg
            params.append(UIRParam(name=kwa, ty=T_ANY, default=Lit(T_ANY, None)))
            scope.add(kwa)
        saw_default = False
        for p in params:
            if p.default is not None:
                saw_default = True
            elif saw_default:
                p.default = Lit(T_ANY, None)
        body_nodes = list(node.body)
        if body_nodes and isinstance(body_nodes[0], ast.Expr) and isinstance(body_nodes[0].value, ast.Constant) and isinstance(body_nodes[0].value.value, str):
            body_nodes = body_nodes[1:]
        ret_ty = T_VOID if is_ctor else _ann_to_type(node.returns, self.struct_names)
        hoisted_names = self._collect_hoisted_names(body_nodes, scope)
        hoisted_decls = [Decl(hn, T_ANY, None) for hn in hoisted_names]
        scope.update(hoisted_names)
        self.declared_stack.append(scope)
        body = hoisted_decls + self._stmts(body_nodes)
        self.declared_stack.pop()
        return UIRFunc(name=node.name, params=params, return_ty=ret_ty, body=body, is_ctor=is_ctor)

    def _is_declared(self, name: str) -> bool:
        return any(name in s for s in self.declared_stack)

    def _mark_declared(self, name: str) -> None:
        if self.declared_stack:
            self.declared_stack[-1].add(name)

    def _stmts(self, nodes: list[ast.stmt]) -> list[UIRStmt]:
        out: list[UIRStmt] = []
        for n in nodes:
            out.extend(self._stmt(n))
        return out

    def _stmt(self, node: ast.stmt) -> list[UIRStmt]:
        if isinstance(node, ast.Pass):
            return []
        if isinstance(node, ast.Import):
            for alias in node.names:
                self.imported_aliases[alias.asname or alias.name] = alias.name
            return []
        if isinstance(node, ast.ImportFrom):
            mname = node.module or ""
            for alias in node.names:
                self.from_imports[alias.asname or alias.name] = (mname, alias.name)
            return []
        if isinstance(node, ast.Expr):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                return []
            if isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name) and node.value.func.id == "print":
                return [self._print_call(node.value)]
            return [ExprStmt(self._expr(node.value))]
        if isinstance(node, ast.Return):
            return [Return(self._expr(node.value) if node.value is not None else None)]
        if isinstance(node, ast.Break):
            if self._loop_flags and (flag := self._loop_flags[-1]):
                return [Assign(Var(flag, T_BOOL), Lit(T_BOOL, False)), Break()]
            return [Break()]
        if isinstance(node, ast.Continue):
            return [Continue()]
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            ty = _ann_to_type(node.annotation, self.struct_names)
            if ty == T_VOID:
                ty = T_ANY
            val = self._expr(node.value) if node.value is not None else None
            if not self._is_declared(node.target.id):
                self._mark_declared(node.target.id)
                return [Decl(node.target.id, ty if ty != T_ANY else (val.ty if val else T_ANY), val)]
            return [Assign(Var(node.target.id), val)] if val is not None else []
        if isinstance(node, ast.Assign):
            if len(node.targets) > 1:
                self._reject(node, "chained assignment")
            return self._assign(node)
        if isinstance(node, ast.AugAssign):
            if type(node.op) not in _BINOP_MAP:
                self._reject(node, "unknown operator")
            op = _BINOP_MAP[type(node.op)]
            tgt = self._expr(node.target)
            val = self._expr(node.value)
            return [AugAssign(tgt, op, val)]
        if isinstance(node, ast.If):
            cond = self._expr(node.test)
            then_b = self._stmts(node.body)
            else_b = self._stmts(node.orelse)
            return [If(cond, then_b, else_b)]
        if isinstance(node, (ast.While, ast.For)):
            flag = self._tmp("complete") if node.orelse else None
            self._loop_flags.append(flag)
            try:
                loop = self._for(node) if isinstance(node, ast.For) else [While(self._expr(node.test), self._stmts(node.body))]
            finally:
                self._loop_flags.pop()
            if flag:
                return [Decl(flag, T_BOOL, Lit(T_BOOL, True)), *loop, If(Var(flag, T_BOOL), self._stmts(node.orelse))]
            return loop
        if isinstance(node, ast.Try):
            if node.orelse or len(node.handlers) != 1 or node.handlers[0].type is not None:
                self._reject(node, "only a single bare except without else is supported")
            handler = node.handlers[0]
            return [TryCatch(self._stmts(node.body), handler.name, None,
                             self._stmts(handler.body), self._stmts(node.finalbody))]
        if isinstance(node, ast.Raise):
            if (not isinstance(node.exc, ast.Call) or not isinstance(node.exc.func, ast.Name)
                    or node.cause or len(node.exc.args) > 1 or node.exc.keywords):
                self._reject(node)
            msg = self._expr(node.exc.args[0]) if node.exc.args else Lit(T_STR, "")
            return [Throw(node.exc.func.id, msg)]
        if isinstance(node, ast.Assert):
            msg = self._expr(node.msg) if node.msg is not None else Lit(T_STR, "assertion failed")
            return [If(Unary("!", self._expr(node.test)), [Throw("AssertionError", msg)])]
        self._reject(node)

    def _assign(self, node: ast.Assign) -> list[UIRStmt]:
        # Handle tuple unpacking: a, b = x, y  or  q, r = divmod(a, b)
        if len(node.targets) == 1 and isinstance(node.targets[0], (ast.Tuple, ast.List)):
            elts = node.targets[0].elts
            if isinstance(node.value, (ast.Tuple, ast.List)) and len(node.value.elts) == len(elts):
                out: list[UIRStmt] = []
                tmps = []
                for val_node in node.value.elts:
                    tname = self._tmp("u")
                    ve = self._expr(val_node)
                    out.append(Decl(tname, ve.ty, ve))
                    tmps.append((tname, ve.ty))
                for tgt, (tname, tty) in zip(elts, tmps):
                    out.extend(self._bind_target(tgt, Var(tname, tty)))
                return out
            if (isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
                    and node.value.func.id == "divmod" and len(node.value.args) == 2 and len(elts) == 2):
                a_e = self._expr(node.value.args[0])
                b_e = self._expr(node.value.args[1])
                ta, tb = self._tmp("da"), self._tmp("db")
                out = [Decl(ta, a_e.ty, a_e), Decl(tb, b_e.ty, b_e)]
                out.extend(self._bind_target(elts[0], Intrinsic("fdiv", [Var(ta, a_e.ty), Var(tb, b_e.ty)], T_I64)))
                out.extend(self._bind_target(elts[1], Intrinsic("fmod_py", [Var(ta, a_e.ty), Var(tb, b_e.ty)], T_I64)))
                return out
        val = self._expr(node.value)
        out = []
        for tgt in node.targets:
            out.extend(self._bind_target(tgt, val))
        return out

    def _bind_target(self, tgt: ast.AST, val: UIRExpr) -> list[UIRStmt]:
        if isinstance(tgt, ast.Name):
            if not self._is_declared(tgt.id):
                self._mark_declared(tgt.id)
                return [Decl(tgt.id, val.ty, val)]
            return [Assign(Var(tgt.id), val)]
        if isinstance(tgt, (ast.Tuple, ast.List)):
            tmp_var = self._tmp("unp")
            out: list[UIRStmt] = [Decl(tmp_var, val.ty, val)]
            for idx, elt in enumerate(tgt.elts):
                if isinstance(elt, ast.Starred):
                    out.extend(self._bind_target(elt.value, Slice(Var(tmp_var, val.ty), Lit(T_I64, idx), None, None)))
                else:
                    elem_ty = val.ty.params[idx] if (val.ty.kind == "tuple" and idx < len(val.ty.params)) else T_ANY
                    out.extend(self._bind_target(elt, Index(Var(tmp_var, val.ty), Lit(T_I64, idx), elem_ty)))
            return out
        return [Assign(self._expr(tgt), val)]

    def _for(self, node: ast.For) -> list[UIRStmt]:
        # for i in range(...)
        if isinstance(node.target, ast.Name) and isinstance(node.iter, ast.Call) and isinstance(node.iter.func, ast.Name) and node.iter.func.id == "range":
            if not 1 <= len(node.iter.args) <= 3 or node.iter.keywords:
                self._reject(node, "invalid range arguments")
            rargs = [self._expr(a) for a in node.iter.args]
            if len(rargs) == 1:
                start, stop, step = Lit(T_I64, 0), rargs[0], None
            elif len(rargs) == 2:
                start, stop, step = rargs[0], rargs[1], None
            else:
                start, stop, step = rargs[0], rargs[1], rargs[2]
            self.declared_stack.append({node.target.id})
            body = self._stmts(node.body)
            self.declared_stack.pop()
            prefix: list[UIRStmt] = []
            def once(value):
                if isinstance(value, Lit):
                    return value
                temp = self._tmp("range")
                prefix.append(Decl(temp, T_I64, value))
                return Var(temp, T_I64)
            start, stop = once(start), once(stop)
            if step is not None:
                if isinstance(step, Unary) and step.op == "-" and isinstance(step.operand, Lit):
                    step = Lit(T_I64, -step.operand.value)
                if not isinstance(step, Lit) or not isinstance(step.value, int) or not step.value:
                    self._reject(node, "range step must be a nonzero integer literal")
            var = self._tmp("i")
            body.insert(0, Assign(Var(node.target.id), Var(var, T_I64)))
            return [*prefix, ForRange(var, T_I64, start, stop, step, body)]
        # for a, b in CONSTANT_TUPLE_TABLE:
        if (isinstance(node.target, (ast.Tuple, ast.List))
                and all(isinstance(e, ast.Name) for e in node.target.elts)
                and isinstance(node.iter, ast.Name) and node.iter.id in self.tuple_tables):
            tname = node.iter.id
            arity, col_types = self.tuple_tables[tname]
            if len(node.target.elts) == arity:
                idx_var = self._tmp("ti")
                col0_var = Var(f"{tname}__c0", t_list(col_types[0]))
                decls: list[UIRStmt] = []
                scope_names = {idx_var}
                for col, tgt_e in enumerate(node.target.elts):
                    vname = tgt_e.id
                    ct = col_types[col]
                    cvar = Var(f"{tname}__c{col}", t_list(ct))
                    decls.append(Assign(Var(vname, ct), Index(cvar, Var(idx_var, T_I64), ct)))
                    scope_names.add(vname)
                self.declared_stack.append(scope_names)
                body = decls + self._stmts(node.body)
                self.declared_stack.pop()
                return [ForRange(idx_var, T_I64, Lit(T_I64, 0), Intrinsic("list_len", [col0_var], T_I64), None, body)]
        # for i, x in enumerate(seq)
        if (isinstance(node.target, ast.Tuple) and len(node.target.elts) == 2
                and all(isinstance(e, ast.Name) for e in node.target.elts)
                and isinstance(node.iter, ast.Call) and isinstance(node.iter.func, ast.Name)
                and node.iter.func.id == "enumerate" and node.iter.args):
            idx_name = node.target.elts[0].id
            var_name = node.target.elts[1].id
            it_expr = self._expr(node.iter.args[0])
            self.declared_stack.append({idx_name, var_name})
            body = self._stmts(node.body)
            self.declared_stack.pop()
            if len(node.iter.args) != 1 or node.iter.keywords:
                self._reject(node, "enumerate start")
            var, idx = self._tmp("item"), self._tmp("index")
            body[:0] = [Assign(Var(idx_name), Var(idx, T_I64)), Assign(Var(var_name), Var(var))]
            return [ForEach(var, T_ANY, it_expr, body, index_var=idx)]
        # for x in seq
        if isinstance(node.target, ast.Name):
            it_expr = self._expr(node.iter)
            self.declared_stack.append({node.target.id})
            body = self._stmts(node.body)
            self.declared_stack.pop()
            var = self._tmp("item")
            body.insert(0, Assign(Var(node.target.id), Var(var)))
            return [ForEach(var, T_ANY, it_expr, body)]
        # Generic tuple/list unpacking: for a, b in seq
        if isinstance(node.target, (ast.Tuple, ast.List)):
            it_expr = self._expr(node.iter)
            tmp_var = self._tmp("it")
            self.declared_stack.append({tmp_var})
            unpack: list[UIRStmt] = []
            for idx, elt in enumerate(node.target.elts):
                unpack.extend(self._bind_target(elt, Index(Var(tmp_var, T_ANY), Lit(T_I64, idx), T_ANY)))
            body = unpack + self._stmts(node.body)
            self.declared_stack.pop()
            return [ForEach(tmp_var, T_ANY, it_expr, body)]
        self._reject(node, "loop target")

    def _print_call(self, call: ast.Call) -> Print:
        args = [self._expr(a) for a in call.args]
        newline = True
        stderr = False
        sep = " "
        for kw in call.keywords:
            if kw.arg == "end" and isinstance(kw.value, ast.Constant) and kw.value.value in ("", "\n"):
                newline = kw.value.value == "\n"
            elif kw.arg == "sep" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                sep = kw.value.value
            elif kw.arg == "file" and isinstance(kw.value, ast.Attribute) and kw.value.attr == "stderr":
                stderr = True
            else:
                self._reject(call, f"print option {kw.arg}")
        return Print(args=args, newline=newline, stderr=stderr, sep=sep)

    def _argv(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Name):
            return self.from_imports.get(node.id) == ("sys", "argv")
        return (isinstance(node, ast.Attribute) and node.attr == "argv" and isinstance(node.value, ast.Name)
                and self.imported_aliases.get(node.value.id, node.value.id) == "sys")

    def _expr(self, node: ast.AST) -> UIRExpr:
        if isinstance(node, ast.Constant):
            v = node.value
            if v is None: return Lit(T_ANY, None)
            if isinstance(v, bool): return Lit(T_BOOL, v)
            if isinstance(v, int): return Lit(T_I64, v)
            if isinstance(v, float): return Lit(T_F64, v)
            if isinstance(v, str): return Lit(T_STR, v)
            if isinstance(v, bytes): return Lit(T_BYTES, v)
            return Lit(T_ANY, v)
        if isinstance(node, ast.Name):
            return Var(node.id)
        if isinstance(node, ast.UnaryOp):
            op = _UNARY_OP_MAP.get(type(node.op), "-")
            return Unary(op, self._expr(node.operand))
        if isinstance(node, ast.BinOp):
            if type(node.op) not in _BINOP_MAP:
                self._reject(node, "unknown operator")
            op = _BINOP_MAP[type(node.op)]
            l = self._expr(node.left)
            r = self._expr(node.right)
            if op == "%" and l.ty == T_STR:
                self._reject(node, "percent string formatting")
            if op == "//":
                return Intrinsic("fdiv", [l, r], T_I64)
            return Binary(op, l, r)
        if isinstance(node, ast.BoolOp):
            op = "and" if isinstance(node.op, ast.And) else "or"
            cur = self._expr(node.values[-1])
            for prev in reversed(node.values[:-1]):
                cur = Binary(op, self._expr(prev), cur)
            return cur
        if isinstance(node, ast.Compare):
            if any(not isinstance(c, (ast.Name, ast.Constant)) for c in node.comparators[:-1]):
                self._reject(node, "nontrivial middle operand in chained comparison")
            left = self._expr(node.left)
            parts: list[UIRExpr] = []
            for op_node, comp_node in zip(node.ops, node.comparators):
                right = self._expr(comp_node)
                op = _CMP_MAP.get(type(op_node), "==")
                parts.append(Binary(op, left, right, T_BOOL))
                left = right
            cur = parts[0]
            for p in parts[1:]:
                cur = Binary("&&", cur, p, T_BOOL)
            return cur
        if isinstance(node, ast.IfExp):
            return Ternary(self._expr(node.test), self._expr(node.body), self._expr(node.orelse))
        if isinstance(node, ast.JoinedStr):
            parts: list[UIRExpr] = []
            for v in node.values:
                if isinstance(v, ast.Constant) and isinstance(v.value, str):
                    parts.append(Lit(T_STR, v.value))
                elif isinstance(v, ast.FormattedValue):
                    if v.format_spec or v.conversion not in (-1, ord("s")):
                        self._reject(v, "formatted value conversion or format specifier")
                    inner = self._expr(v.value)
                    parts.append(inner if inner.ty == T_STR else Cast(inner, T_STR))
            if not parts:
                return Lit(T_STR, "")
            cur = parts[0]
            for p in parts[1:]:
                cur = Intrinsic("str_concat", [cur, p], T_STR)
            return cur
        if isinstance(node, ast.List):
            items = [self._expr(x) for x in node.elts]
            et = items[0].ty if items else T_ANY
            if any(it.ty != et for it in items) or any(isinstance(it, Lit) and isinstance(it.value, int) and (it.value > (1 << 63) - 1 or it.value < -(1 << 63)) for it in items):
                et = T_ANY
            return ListLit(et, items)
        if isinstance(node, ast.Tuple):
            items = [self._expr(x) for x in node.elts]
            return TupleLit(items)
        if isinstance(node, ast.Dict):
            if None in node.keys:
                self._reject(node, "dictionary unpacking")
            pairs = [(self._expr(k), self._expr(v)) for k, v in zip(node.keys, node.values) if k is not None]
            kt = pairs[0][0].ty if pairs else T_STR
            vt = pairs[0][1].ty if pairs else T_ANY
            return DictLit(kt, vt, pairs)
        if isinstance(node, ast.Subscript):
            if self._argv(node.value):
                if isinstance(node.slice, ast.Slice):
                    self._reject(node, "sys.argv slice")
                self.uses_cli = True
                return Intrinsic("cli_arg", [self._expr(node.slice)], T_STR)
            recv = self._expr(node.value)
            if isinstance(node.slice, ast.Slice):
                s = self._expr(node.slice.lower) if node.slice.lower is not None else None
                p = self._expr(node.slice.upper) if node.slice.upper is not None else None
                st = self._expr(node.slice.step) if node.slice.step is not None else None
                return Slice(recv, s, p, st)
            return Index(recv, self._expr(node.slice))
        if isinstance(node, ast.Attribute):
            # sys.argv -> cli_arg handling etc.
            if isinstance(node.value, ast.Name) and node.value.id == "math":
                if node.attr == "pi": return Lit(T_F64, 3.141592653589793)
                if node.attr == "e": return Lit(T_F64, 2.718281828459045)
            return FieldAccess(self._expr(node.value), node.attr)
        if isinstance(node, ast.Call):
            return self._call(node)
        self._reject(node)

    def _call(self, node: ast.Call) -> UIRExpr:
        if isinstance(node.func, ast.Name) and node.func.id == "len" and len(node.args) == 1 and self._argv(node.args[0]):
            self.uses_cli = True
            return Intrinsic("cli_argc", [], T_I64)
        is_join_gen = (isinstance(node.func, ast.Attribute) and node.func.attr == "join"
                       and len(node.args) == 1 and isinstance(node.args[0], ast.GeneratorExp))
        args = [] if is_join_gen else [self._expr(a) for a in node.args]
        if isinstance(node.func, ast.Name):
            name = node.func.id
            if name in self.from_imports:
                fmod, fname = self.from_imports[name]
                if fmod == "math" and fname in _MATH_FUNCS:
                    self.uses_math = True
                    if fname == "log" and len(args) == 2:
                        return Binary("/", Intrinsic("log", [Cast(args[0], T_F64)], T_F64), Intrinsic("log", [Cast(args[1], T_F64)], T_F64), T_F64)
                    return Intrinsic(fname, args)
            if name == "len" and len(args) == 1:
                if args[0].ty == T_STR: return Intrinsic("str_len", args, T_I64)
                if args[0].ty == T_BYTES: return Intrinsic("bytes_len", args, T_I64)
                if args[0].ty.kind == "dict": return Intrinsic("dict_len", args, T_I64)
                if args[0].ty == T_ANY: return Intrinsic("auto_len", args, T_I64)
                return Intrinsic("list_len", args, T_I64)
            if name in ("list", "tuple", "set", "frozenset"):
                if name == "list" and len(args) == 1 and args[0].ty == T_STR:
                    return Intrinsic("str_to_chars", args, t_list(T_STR))
                if not args:
                    return ListLit(T_ANY, [])
                return args[0] if len(args) == 1 else TupleLit(args)
            if name == "dict":
                return DictLit(T_ANY, T_ANY, [])
            if name == "object" and not args:
                return Lit(T_ANY, None)
            if name == "abs" and len(args) == 1: return Intrinsic("abs", args, args[0].ty)
            if name == "min" and len(args) == 2: return Intrinsic("min", args, args[0].ty)
            if name == "max" and len(args) == 2: return Intrinsic("max", args, args[0].ty)
            if name == "ord" and len(args) == 1: return Intrinsic("ord", args, T_I64)
            if name == "chr" and len(args) == 1: return Intrinsic("chr", args, T_STR)
            if name == "int":
                if len(args) == 2: return Intrinsic("str_to_int_base", args, T_I64)
                if len(args) == 1:
                    if args[0].ty == T_STR: return Intrinsic("str_to_int", args, T_I64)
                    return Cast(args[0], T_I64)
            if name == "float" and len(args) == 1:
                if isinstance(args[0], Lit) and args[0].ty == T_STR:
                    sval = str(args[0].value).strip().lower()
                    if sval in ("inf", "+inf", "infinity"): return Lit(T_F64, float("inf"))
                    if sval in ("-inf", "-infinity"): return Lit(T_F64, float("-inf"))
                    if sval == "nan": return Lit(T_F64, float("nan"))
                if args[0].ty == T_STR: return Intrinsic("str_to_float", args, T_F64)
                return Cast(args[0], T_F64)
            if name == "str" and len(args) == 1: return Cast(args[0], T_STR)
            if name == "bool" and len(args) == 1: return Cast(args[0], T_BOOL)
            if name == "round" and len(args) in (1, 2): return Intrinsic("round", [args[0]], T_F64)
            if name == "pow" and len(args) == 2: return Intrinsic("pow", args, T_F64)
            if name == "super":
                return Lit(T_ANY, None)
            if name == "cast" and len(args) == 2:
                ty = _ann_to_type(node.args[0], self.struct_names)
                return args[1] if ty == T_ANY else Cast(args[1], ty)
            if name == "bytearray":
                if not args: return Intrinsic("bytes_new", [Lit(T_I64, 0)], T_BYTES)
                if args[0].ty == T_STR: return Intrinsic("str_to_bytes", [args[0]], T_BYTES)
                if isinstance(args[0], ListLit): return ListLit(T_U8, [Cast(it, T_U8) if it.ty != T_U8 else it for it in args[0].items])
                if args[0].ty.kind == "list": return Intrinsic("bytes_new", [Lit(T_I64, 0)], T_BYTES)
                return Intrinsic("bytes_new", [args[0]], T_BYTES)
            if name == "isinstance" and len(args) == 2:
                # Statically evaluate against known/annotated UIR types
                val_ty = args[0].ty
                type_node = node.args[1]
                expected_names: set[str] = set()
                if isinstance(type_node, ast.Name):
                    expected_names.add(type_node.id)
                elif isinstance(type_node, ast.Tuple):
                    for elt in type_node.elts:
                        if isinstance(elt, ast.Name):
                            expected_names.add(elt.id)
                if val_ty != T_ANY and expected_names:
                    type_matches = (
                        (val_ty == T_BOOL and "bool" in expected_names)
                        or (val_ty.is_int and "int" in expected_names)
                        or (val_ty == T_F64 and ("float" in expected_names or "int" in expected_names))
                        or (val_ty == T_STR and "str" in expected_names)
                        or (val_ty == T_BYTES and bool(expected_names & {"bytes", "bytearray"}))
                        or (val_ty.kind == "list" and "list" in expected_names)
                        or (val_ty.kind == "dict" and "dict" in expected_names)
                        or (val_ty.kind == "tuple" and "tuple" in expected_names)
                        or (val_ty.kind == "struct" and val_ty.name in expected_names)
                    )
                    return Lit(T_BOOL, type_matches)
                return Lit(T_BOOL, True)
            if name == "bytes":
                if not args: return Intrinsic("bytes_new", [Lit(T_I64, 0)], T_BYTES)
                if args[0].ty == T_STR: return Intrinsic("str_to_bytes", [args[0]], T_BYTES)
                if isinstance(args[0], ListLit): return ListLit(T_U8, [Cast(it, T_U8) if it.ty != T_U8 else it for it in args[0].items])
                if args[0].ty.kind == "list": return Intrinsic("bytes_new", [Lit(T_I64, 0)], T_BYTES)
                return Intrinsic("bytes_copy", [args[0]], T_BYTES)
            if name in self.struct_names:
                return NewStruct(name, self._resolve_kw_args(name, args, node.keywords))
            return Call(name, self._resolve_kw_args(name, args, node.keywords))

        if isinstance(node.func, ast.Attribute):
            meth = node.func.attr
            if meth == "__init__":
                return Lit(T_ANY, None)
            # Module calls: math.sqrt, sys.exit, os.path.getsize
            if isinstance(node.func.value, ast.Name):
                mod_name = self.imported_aliases.get(node.func.value.id, node.func.value.id)
                if mod_name == "math" and meth in _MATH_FUNCS:
                    self.uses_math = True
                    if meth == "log" and len(args) == 2:
                        return Binary("/", Intrinsic("log", [Cast(args[0], T_F64)], T_F64), Intrinsic("log", [Cast(args[1], T_F64)], T_F64), T_F64)
                    return Intrinsic(meth, args)
                if mod_name == "sys" and meth == "exit":
                    self.uses_cli = True
                    return Intrinsic("cli_exit", args or [Lit(T_I64, 0)], T_VOID)
                if node.func.value.id in self.struct_names:
                    return StaticCall(node.func.value.id, meth, args + [self._expr(kw.value) for kw in node.keywords if kw.arg is not None])

            recv = self._expr(node.func.value)
            # Handle "".join(c for c in s if c not in chars) and "".join(c for c, _ in groupby(s))
            if meth == "join" and len(node.args) == 1 and isinstance(node.args[0], ast.GeneratorExp):
                gen = node.args[0]
                if len(gen.generators) == 1:
                    g = gen.generators[0]
                    # Pattern 1: c for c in seq if c not in bad
                    if (isinstance(gen.elt, ast.Name) and isinstance(g.target, ast.Name)
                            and gen.elt.id == g.target.id and len(g.ifs) == 1
                            and isinstance(g.ifs[0], ast.Compare) and len(g.ifs[0].ops) == 1
                            and isinstance(g.ifs[0].ops[0], ast.NotIn)):
                        seq_e = self._expr(g.iter)
                        bad_e = self._expr(g.ifs[0].comparators[0])
                        return Intrinsic("str_filter_not_in", [seq_e, bad_e], T_STR)
                    # Pattern 2: char for char, _ in groupby(seq)
                    if (isinstance(gen.elt, ast.Name) and isinstance(g.target, ast.Tuple)
                            and len(g.target.elts) == 2 and isinstance(g.target.elts[0], ast.Name)
                            and g.target.elts[0].id == gen.elt.id
                            and isinstance(g.iter, ast.Call) and isinstance(g.iter.func, ast.Name)
                            and g.iter.func.id == "groupby" and len(g.iter.args) == 1):
                        seq_e = self._expr(g.iter.args[0])
                        return Intrinsic("str_dedup", [seq_e], T_STR)
                self._reject(node, "generator in join")
            # String methods (check arity for methods that collide with user objects like Version.replace(**parts))
            intrinsic_name = _STR_METHOD_MAP.get(meth)
            str_arity_ok = (
                (meth != "replace" or (len(args) in (2, 3) and not node.keywords))
                and (meth != "join" or len(args) == 1)
                and (meth != "split" or len(args) <= 2)
                and (meth != "index" or recv.ty == T_STR)
                and (meth not in ("find", "rfind", "index") or len(args) in (1, 2, 3))
            )
            if intrinsic_name is not None and str_arity_ok and (recv.ty in (T_STR, T_ANY) or meth in _STR_ANY_METHODS):
                return Intrinsic(intrinsic_name, [recv, *args])
            if meth == "encode":
                return Intrinsic("str_to_bytes", [recv], T_BYTES)
            if meth == "decode":
                return Intrinsic("bytes_to_str", [recv], T_STR)
            if meth == "hex" and recv.ty == T_BYTES:
                return Intrinsic("bytes_to_hex", [recv], T_STR)
            # List / bytes methods
            if meth == "append":
                if recv.ty == T_BYTES:
                    return Intrinsic("bytes_push", [recv, *args], T_VOID)
                return Intrinsic("list_push", [recv, *args], T_VOID)
            if meth == "extend":
                if recv.ty == T_BYTES:
                    return Intrinsic("bytes_append", [recv, *args], T_VOID)
                return Intrinsic("list_extend", [recv, *args], T_VOID)
            if meth == "pop":
                if recv.ty == T_ANY or recv.ty.kind == "dict" or (args and args[0].ty == T_STR):
                    return MethodCall(recv, "pop", args)
                return Intrinsic("list_pop", [recv, *args])
            if meth == "reverse":
                return Intrinsic("list_reverse", [recv], T_VOID)
            if meth == "sort":
                return Intrinsic("list_sort", [recv], T_VOID)
            if meth == "clear":
                return Intrinsic("list_clear", [recv], T_VOID)
            if meth == "copy":
                return Intrinsic("bytes_copy" if recv.ty == T_BYTES else "list_copy", [recv])
            if meth == "keys" and not args:
                kt = recv.ty.params[0] if recv.ty.kind == "dict" and recv.ty.params else None
                return Intrinsic("dict_keys", [recv], t_list(kt) if kt is not None else T_ANY)
            if meth == "values" and not args:
                vt = recv.ty.params[1] if recv.ty.kind == "dict" and len(recv.ty.params) >= 2 else None
                return Intrinsic("dict_values", [recv], t_list(vt) if vt is not None else T_ANY)
            if meth == "items" and not args:
                if recv.ty.kind == "dict" and len(recv.ty.params) >= 2:
                    return Intrinsic("dict_items", [recv], t_list(t_tuple(recv.ty.params[0], recv.ty.params[1])))
                return Intrinsic("dict_items", [recv], T_ANY)
            if meth == "format" and (recv.ty in (T_STR, T_ANY) or (isinstance(recv, Lit) and recv.ty == T_STR)):
                return Intrinsic("str_format", [recv, *args, *(self._expr(kw.value) for kw in node.keywords if kw.arg is not None)], T_STR)
            if meth == "partition" and len(args) == 1 and recv.ty in (T_STR, T_ANY):
                return Intrinsic("str_partition", [recv, args[0]], t_tuple(T_STR, T_STR, T_STR))
            if meth == "get" and len(args) in (1, 2):
                if len(args) == 2:
                    return Intrinsic("dict_get_or", [recv, args[0], args[1]])
                return Intrinsic("dict_get", [recv, args[0]])
            return MethodCall(recv, meth, args + [self._expr(kw.value) for kw in node.keywords if kw.arg is not None])
        self._reject(node, "indirect call")

    def _resolve_kw_args(self, fname: str, pos_args: list[UIRExpr], keywords: list[ast.keyword]) -> list[UIRExpr]:
        if not keywords:
            return pos_args
        kw_map = {kw.arg: self._expr(kw.value) for kw in keywords if kw.arg is not None}
        if fname in self.func_params:
            pnames, pdefs = self.func_params[fname]
            slots: list[UIRExpr] = list(pos_args)
            max_idx = len(slots) - 1
            kw_indices: dict[int, UIRExpr] = {}
            extra: list[UIRExpr] = []
            for kname, kval in kw_map.items():
                if kname in pnames:
                    idx = pnames.index(kname)
                    kw_indices[idx] = kval
                    if idx > max_idx:
                        max_idx = idx
                else:
                    extra.append(kval)
            while len(slots) <= max_idx:
                idx = len(slots)
                if idx in kw_indices:
                    slots.append(kw_indices[idx])
                elif idx < len(pdefs) and pdefs[idx] is not None:
                    slots.append(self._expr(pdefs[idx]))
                else:
                    slots.append(Lit(T_ANY, None))
            for idx, kval in kw_indices.items():
                if idx < len(slots):
                    slots[idx] = kval
            return slots + extra
        return pos_args + [self._expr(kw.value) for kw in keywords if kw.arg is not None]


def parse_python_to_uir(source: str, module_name: str = "module") -> UIRModule:
    return PythonFrontend(source, module_name).parse()
