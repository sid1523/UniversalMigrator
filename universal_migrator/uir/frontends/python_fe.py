"""Full AST-backed Python 3 -> UIR frontend for real-world Python codebases."""
from __future__ import annotations

import ast
import builtins
import math
from dataclasses import dataclass
from typing import NoReturn

from universal_migrator.uir.binding import compatible, recover
from universal_migrator.uir.classes import caught, is_error
from universal_migrator.uir.frontends.comprehensions import expand
from universal_migrator.uir.math_ops import PYTHON_MATH
from universal_migrator.uir.nodes import (
    T_ANY,
    T_BOOL,
    T_BYTES,
    T_F64,
    T_I64,
    T_STR,
    T_U8,
    T_VOID,
    Assign,
    AugAssign,
    Binary,
    Break,
    Call,
    Cast,
    Continue,
    Decl,
    DictLit,
    ExprStmt,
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
    Ternary,
    Throw,
    TryCatch,
    TupleLit,
    UIRConst,
    UIRExpr,
    UIRField,
    UIRFunc,
    UIRModule,
    UIRParam,
    UIRStmt,
    UIRStruct,
    UIRType,
    Unary,
    Var,
    While,
    t_dict,
    t_list,
    t_opt,
    t_struct,
    t_tuple,
)
from universal_migrator.uir.python_library import FIXED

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

_STR_METHOD_MAP: dict[str, str] = {
    "lower": "str_lower", "upper": "str_upper", "strip": "str_strip",
    "lstrip": "str_lstrip", "rstrip": "str_rstrip", "split": "str_split",
    "join": "str_join", "replace": "str_replace", "find": "str_find",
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


@dataclass
class _Signature:
    positional: list[str]
    positional_only: set[str]
    parameters: dict[str, tuple[ast.arg, ast.expr | None]]
    variadic: bool

    @classmethod
    def collect(cls, args: ast.arguments, skip_self: bool = False):
        pos = args.posonlyargs + args.args
        defaults = [None] * (len(pos) - len(args.defaults)) + args.defaults
        if skip_self and pos and pos[0].arg in ("self", "cls"):
            pos, defaults = pos[1:], defaults[1:]
        params = {a.arg: (a, d) for a, d in zip(pos + args.kwonlyargs, defaults + args.kw_defaults)}
        return cls([a.arg for a in pos], {a.arg for a in args.posonlyargs}, params,
                   bool(args.vararg or args.kwarg))


class PythonFrontend:
    def __init__(self, source: str, module_name: str = "module") -> None:
        self.source = source
        self.module_name = module_name
        try:
            self.tree = expand(ast.parse(source))
        except SyntaxError as exc:
            raise ValueError(f"{module_name}:{exc.lineno}:{exc.offset}: {exc.msg}") from exc
        self._loop_flags: list[str | None] = []
        self._reserved: set[str] = set()
        self.struct_names: set[str] = set()
        self.own_get = False   # whether a class has a method ``get``, which a map has too
        self.tmp_counter = 0
        self.declared_stack: list[set[str]] = []
        self.uses_cli = False
        self.uses_files = False
        self.uses_math = False
        self.imported_aliases: dict[str, str] = {}
        self.from_imports: dict[str, tuple[str, str]] = {}
        self.tuple_tables: dict[str, tuple[int, list[UIRType]]] = {}
        self.func_params: dict[str, _Signature] = {}
        self._dataclass_ctors: set[str] = set()
        self._user_methods: set[str] = set()
        self.records: list[dict] = []
        self.call_scopes: dict[ast.Call, tuple[dict[str, str], set[str], str]] = {}
        self.linked = False
        self.properties: set[str] = set()
        self.recover_names = True
        self._function_locals = set()
        self._param_types = {}

    def _tmp(self, prefix: str = "t") -> str:
        while True:
            self.tmp_counter += 1
            name = f"_um_{prefix}_{self.tmp_counter}"
            if name not in self._reserved:
                return name

    def _reject(self, node: ast.AST, reason: str = "") -> NoReturn:
        location = f"{self.module_name}:{node.lineno}:{node.col_offset + 1}"
        raise ValueError(f"{location}: unsupported Python {type(node).__name__} {reason}".rstrip())

    def _needs_one_record(self) -> bool:
        """Whether some class asks for more than the targets do by themselves, see ``classes``."""
        classes = [n for n in self.tree.body if isinstance(n, ast.ClassDef)]
        names = {c.name for c in classes}
        for cls in classes:
            bases = [b.id for b in cls.bases if isinstance(b, ast.Name) and b.id in names]
            if len(bases) > 1:
                return True
            if any(isinstance(n, ast.Attribute) and n.attr != "__init__" and isinstance(n.value, ast.Call)
                   and isinstance(n.value.func, ast.Name) and n.value.func.id == "super" for n in ast.walk(cls)):
                return True
            if bases:
                try:
                    self._check_base_constructor(cls, bases[0])
                except ValueError:
                    return True
        return False

    def _check_base_constructor(self, node: ast.ClassDef, base: str) -> None:
        """The targets run the constructor of the base class first and without arguments, so nothing else can be kept."""
        classes = {n.name: n for n in self.tree.body if isinstance(n, ast.ClassDef)}

        def constructor(cls):
            return next((i for i in cls.body if isinstance(i, ast.FunctionDef) and i.name == "__init__"), None)

        seen, above = {node.name}, None
        while base in classes and base not in seen and above is None:
            seen.add(base)
            above = constructor(classes[base])
            base = next((b.id for b in classes[base].bases if isinstance(b, ast.Name)), "")
        own = constructor(node)
        calls = [n for n in ast.walk(own) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                 and n.func.attr == "__init__"] if own else []
        if any(c.args or c.keywords for c in calls):
            self._reject(calls[0], "arguments for the constructor of a base class")
        if above is None:
            return
        if len(above.args.posonlyargs + above.args.args) != 1 or above.args.vararg or above.args.kwonlyargs or above.args.kwarg:
            self._reject(node, "a base class whose constructor takes parameters")
        if own is None:
            return
        body = own.body[1:] if ast.get_docstring(own) is not None else own.body
        if len(calls) != 1 or not body or not isinstance(body[0], ast.Expr) or body[0].value is not calls[0]:
            self._reject(own, "a constructor that does not start with super().__init__()")

    def _collect_properties(self) -> None:
        """Reading a property calls its method. That is decided by the name alone, so the name may mean nothing else here."""
        def is_property(item):
            return (isinstance(item, ast.FunctionDef) and len(item.decorator_list) == 1
                    and isinstance(item.decorator_list[0], ast.Name) and item.decorator_list[0].id == "property")

        nodes = list(ast.walk(self.tree))
        members = [item for n in nodes if isinstance(n, ast.ClassDef) for item in n.body]
        found = {item.name: item for item in members if is_property(item)}
        if not found:
            return
        first = next(iter(found.values()))
        if "property" in self._bound or any(isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == "property" for n in nodes):
            self._reject(first, "decorators")
        if self.linked:
            self._reject(first, "property in a project of several files")
        for item in members:
            names = ([item.name] if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and not is_property(item)
                     else [t.id for t in item.targets if isinstance(t, ast.Name)] if isinstance(item, ast.Assign)
                     else [item.target.id] if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name) else [])
            if any(name in found for name in names):
                self._reject(item, "a name that is a property in one place and something else in another")
            if is_property(item) and (len(item.args.posonlyargs + item.args.args) != 1 or item.args.vararg
                                      or item.args.kwonlyargs or item.args.kwarg):
                self._reject(item, "property with parameters")
        for n in nodes:
            if isinstance(n, ast.Attribute) and n.attr in found and not isinstance(n.ctx, ast.Load):
                self._reject(n, "assignment to a name that is a property")
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in found:
                self._reject(n, "call of a name that is a property")
        self.properties = set(found)

    def parse(self) -> UIRModule:
        mod = UIRModule(name=self.module_name, source_lang="python")
        self._bound = set()
        for n in ast.walk(self.tree):
            if isinstance(n, ast.Name):
                self._reserved.add(n.id)
                if isinstance(n.ctx, ast.Store):
                    self._bound.add(n.id)
            elif isinstance(n, ast.arg):
                self._reserved.add(n.arg)
            elif isinstance(n, ast.alias):
                self._bound.add(n.asname or n.name.split(".")[0])
                if n.name == "*":
                    self.recover_names = False
        global_reads = {n.id for item in self.tree.body if isinstance(item, (ast.ClassDef, ast.FunctionDef))
                        for n in ast.walk(item) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
        has_script = any(isinstance(n, (ast.If, ast.For, ast.While, ast.AugAssign)) or (
            isinstance(n, ast.Expr) and not isinstance(n.value, ast.Constant)) for n in self.tree.body)
        self._collect_properties()
        self.flat = not self.linked and self._needs_one_record()
        # First pass: collect class names, function param metadata, and imports
        for node in self.tree.body:
            if isinstance(node, ast.ClassDef):
                self.struct_names.add(node.name)
                self.own_get |= any(isinstance(m, ast.FunctionDef) and m.name == "get" for m in node.body)
                has_init = False
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        if item.name == "__init__":
                            self.func_params[node.name] = _Signature.collect(item.args, skip_self=True)
                            has_init = True
                        elif not item.name.startswith("__"):
                            self._user_methods.add(item.name)
                if not has_init and any(
                    (isinstance(d, ast.Name) and d.id == "dataclass")
                    or (isinstance(d, ast.Attribute) and d.attr == "dataclass")
                    or (isinstance(d, ast.Call) and ((isinstance(d.func, ast.Name) and d.func.id == "dataclass") or (isinstance(d.func, ast.Attribute) and d.func.attr == "dataclass")))
                    for d in node.decorator_list
                ):
                    dc_params: dict[str, tuple[ast.arg, ast.expr | None]] = {}
                    for item in node.body:
                        if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                            dc_params[item.target.id] = (ast.arg(arg=item.target.id, annotation=item.annotation), item.value)
                    if dc_params:
                        self.func_params[node.name] = _Signature(list(dc_params), set(), dc_params, False)
                        self._dataclass_ctors.add(node.name)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.func_params[node.name] = _Signature.collect(node.args)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    self.imported_aliases[alias.asname or alias.name] = alias.name
            elif isinstance(node, ast.ImportFrom):
                mname = node.module or ""
                for alias in node.names:
                    self.from_imports[alias.asname or alias.name] = (mname, alias.name)

        self._bound.update(self.func_params)
        self._bound.update(self.struct_names)
        self._user_bindings = self._bound.copy()
        self._bound.update(vars(builtins))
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

        mod.resolutions.extend(self.records)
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
        base, bases = None, []
        for b in node.bases:
            if isinstance(b, ast.Name):
                if self.linked and b.id in ("Exception", "ValueError", "RuntimeError", "TypeError", "KeyError", "IndexError"):
                    self.struct_names.discard(node.name)
                    return None
                bases.append(b.id)
                if b.id in self.struct_names:
                    base = b.id
            elif isinstance(b, ast.Attribute) and b.attr == "ABC":
                bases.append("ABC")
        if base is not None and not self.flat:
            self._check_base_constructor(node, base)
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
                                        given = next((p.ty for p in fn.params if isinstance(sub.value, ast.Name) and p.name == sub.value.id), val_e.ty)
                                        fields[tgt.attr] = UIRField(name=tgt.attr, ty=val_e.ty if val_e.ty != T_ANY else given)
                        elif isinstance(sub, ast.AnnAssign) and isinstance(sub.target, ast.Attribute) and isinstance(sub.target.value, ast.Name) and sub.target.value.id == "self":
                            fields.setdefault(sub.target.attr, UIRField(name=sub.target.attr, ty=_ann_to_type(sub.annotation, self.struct_names)))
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
        is_dc = any(
            (isinstance(d, ast.Name) and d.id == "dataclass")
            or (isinstance(d, ast.Attribute) and d.attr == "dataclass")
            or (isinstance(d, ast.Call) and ((isinstance(d.func, ast.Name) and d.func.id == "dataclass") or (isinstance(d.func, ast.Attribute) and d.func.attr == "dataclass")))
            for d in node.decorator_list
        )
        dc_eq_off = any(
            isinstance(d, ast.Call)
            and any(kw.arg == "eq" and isinstance(kw.value, ast.Constant) and kw.value.value is False for kw in d.keywords)
            for d in node.decorator_list
        )
        if is_dc and not dc_eq_off and base is None and fields and "__eq__" not in method_names:
            st_ty = t_struct(node.name)
            flist = list(fields.values())
            cond: UIRExpr = Binary("==", FieldAccess(Var("self", st_ty), flist[0].name, flist[0].ty), FieldAccess(Var("other", st_ty), flist[0].name, flist[0].ty), T_BOOL)
            for fl in flist[1:]:
                rhs = Binary("==", FieldAccess(Var("self", st_ty), fl.name, fl.ty), FieldAccess(Var("other", st_ty), fl.name, fl.ty), T_BOOL)
                cond = Binary("&&", cond, rhs, T_BOOL)
            methods.append(UIRFunc(
                name="__eq__",
                params=[UIRParam("self", st_ty), UIRParam("other", st_ty)],
                return_ty=T_BOOL,
                body=[Return(cond)],
            ))
        dc_order_on = any(
            isinstance(d, ast.Call)
            and any(kw.arg == "order" and isinstance(kw.value, ast.Constant) and kw.value.value is True for kw in d.keywords)
            for d in node.decorator_list
        )
        if is_dc and dc_order_on and base is None and fields:
            st_ty = t_struct(node.name)
            flist = list(fields.values())
            for dunder, strict_op, last_op in (
                ("__lt__", "<", "<"),
                ("__le__", "<", "<="),
                ("__gt__", ">", ">"),
                ("__ge__", ">", ">="),
            ):
                if dunder in method_names:
                    continue
                last_f = flist[-1]
                cmp_expr: UIRExpr = Binary(last_op, FieldAccess(Var("self", st_ty), last_f.name, last_f.ty), FieldAccess(Var("other", st_ty), last_f.name, last_f.ty), T_BOOL)
                for fl in reversed(flist[:-1]):
                    sf = FieldAccess(Var("self", st_ty), fl.name, fl.ty)
                    of = FieldAccess(Var("other", st_ty), fl.name, fl.ty)
                    cmp_expr = Binary("||", Binary(strict_op, sf, of, T_BOOL), Binary("&&", Binary("==", sf, of, T_BOOL), cmp_expr, T_BOOL), T_BOOL)
                methods.append(UIRFunc(
                    name=dunder,
                    params=[UIRParam("self", st_ty), UIRParam("other", st_ty)],
                    return_ty=T_BOOL,
                    body=[Return(cmp_expr)],
                ))
        return UIRStruct(
            name=node.name,
            fields=list(fields.values()),
            methods=methods,
            static_methods=static_methods,
            constants=constants,
            base=None if self.flat else base,
            bases=[b for b in bases if b not in ("ABC", "object", "Protocol")],
            flat=self.flat,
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
        if any(not isinstance(d, ast.Name) or (d.id not in ("staticmethod", "classmethod") and not (
                d.id == "property" and is_method and node.name in self.properties)) for d in node.decorator_list):
            self._reject(node, "decorators")
        sig = _Signature.collect(node.args, is_method)
        params = []
        scope = {a.arg for a in ast.walk(node.args) if isinstance(a, ast.arg)}
        seen_default = False
        for name, (arg, default) in sig.parameters.items():
            ty = _ann_to_type(arg.annotation, self.struct_names)
            dv = self._expr(default) if default is not None else None
            if ty in (T_ANY, T_VOID):
                ty = dv.ty if dv else T_ANY
            # Keyword-only arguments are flattened into positional slots.
            if seen_default and dv is None:
                dv = Lit(T_ANY, None)
            seen_default |= dv is not None
            params.append(UIRParam(name, ty, dv))
        for rest in (node.args.vararg, node.args.kwarg):
            if rest:
                params.append(UIRParam(rest.arg, T_ANY, Lit(T_ANY, None)))
        body_nodes = list(node.body)
        if body_nodes and isinstance(body_nodes[0], ast.Expr) and isinstance(body_nodes[0].value, ast.Constant) and isinstance(body_nodes[0].value.value, str):
            body_nodes = body_nodes[1:]
        ret_ty = T_VOID if is_ctor else _ann_to_type(node.returns, self.struct_names)
        hoisted_names = self._collect_hoisted_names(body_nodes, scope)
        hoisted_decls = [Decl(hn, T_ANY, None) for hn in hoisted_names]
        scope.update(hoisted_names)
        self.declared_stack.append(scope)
        self._function_locals = scope
        self._param_types = {p.name: p.ty for p in params}
        outer_aliases, outer_imports = self.imported_aliases, self.from_imports
        self.imported_aliases, self.from_imports = outer_aliases.copy(), outer_imports.copy()
        try:
            body = hoisted_decls + self._stmts(body_nodes)
        finally:
            self.imported_aliases, self.from_imports = outer_aliases, outer_imports
            self.declared_stack.pop()
            self._function_locals = set()
            self._param_types = {}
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

    @staticmethod
    def _sort_order(node: ast.expr) -> bool | None:
        """Whether ``xs.sort(reverse=True)`` sorts downwards. ``None`` for anything else."""
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "sort" and isinstance(node.func.value, ast.Name)
                and not node.args and len(node.keywords) == 1 and node.keywords[0].arg == "reverse" and isinstance(node.keywords[0].value, ast.Constant)
                and isinstance(node.keywords[0].value.value, bool)):
            return node.keywords[0].value.value
        return None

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
            if isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name) and node.value.func.id == "print" and "print" not in self.func_params:
                return [self._print_call(node.value)]
            order = self._sort_order(node.value)
            if order is not None:
                recv = self._expr(node.value.func.value)
                sort = [ExprStmt(Intrinsic("list_sort", [recv], T_VOID))]
                return [*sort, ExprStmt(Intrinsic("list_reverse", [self._expr(node.value.func.value)], T_VOID))] if order else sort
            return [ExprStmt(self._expr(node.value))]
        if isinstance(node, ast.Delete) and all(isinstance(t, ast.Subscript) and not isinstance(t.slice, ast.Slice) for t in node.targets):
            return [ExprStmt(MethodCall(self._expr(t.value), "del item", [self._expr(t.slice)], T_VOID)) for t in node.targets]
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
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Attribute):
            return [Assign(self._expr(node.target), self._expr(node.value))] if node.value is not None else []
        if isinstance(node, ast.Assign):
            if len(node.targets) > 1 and not all(isinstance(t, ast.Name) for t in node.targets):
                self._reject(node, "chained assignment requires simple names")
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
            if node.orelse:
                self._reject(node, "except with else")
            known = {n.name for n in self.tree.body if isinstance(n, ast.ClassDef)}
            clauses, plain = [], len(node.handlers) == 1
            for handler in node.handlers:
                kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
                plain = plain and not handler.name and (kinds == [None] or (isinstance(kinds[0], ast.Name) and len(kinds) == 1
                                                        and kinds[0].id in ("IndexError", "ValueError", "ZeroDivisionError")))
                clauses.append((["Exception" if k is None else k.id if isinstance(k, ast.Name) else "?" for k in kinds], handler.name, handler))
            if not node.handlers:
                self._reject(node, "try without except")
            if not plain and not self.linked and all(
                    k in known or (is_error("python", k) and k not in self._user_bindings and not self._is_declared(k)) for c in clauses for k in c[0]):
                body, made = self._stmts(node.body), []
                for kinds, name, handler in clauses:
                    made.append((kinds, name, self._stmts(handler.body)))
                self._tries = getattr(self, "_tries", 0) + 1
                return [caught(body, made, self._stmts(node.finalbody), self._tries)]
            if len(node.handlers) != 1:
                self._reject(node, "handlers for these errors")
            handler = node.handlers[0]
            exc = None
            if handler.type is not None:
                if (not isinstance(handler.type, ast.Name) or handler.name
                        or handler.type.id not in {"IndexError", "ValueError", "ZeroDivisionError"}
                        or self._is_declared(handler.type.id) or handler.type.id in self._user_bindings):
                    self._reject(handler, "unsupported typed exception handler")
                exc = handler.type.id
            return [TryCatch(self._stmts(node.body), handler.name, exc,
                             self._stmts(handler.body), self._stmts(node.finalbody))]
        if isinstance(node, ast.Raise):
            if node.exc is None and not node.cause:
                return [Throw("rethrow", Lit(T_STR, ""))]
            if isinstance(node.exc, ast.Name) and not node.cause and not self._is_declared(node.exc.id) and (
                    node.exc.id in self.struct_names or is_error("python", node.exc.id)):
                return [Throw(node.exc.id, Lit(T_STR, ""))]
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
            stars = [i for i, elt in enumerate(elts) if isinstance(elt, ast.Starred)]
            if len(stars) > 1:
                self._reject(node, "multiple starred targets")
            if isinstance(node.value, (ast.Tuple, ast.List)):
                extra = len(node.value.elts) - len(elts)
                if (not stars and extra != 0) or extra < -1:
                    self._reject(node, "unpacking length mismatch")
                out: list[UIRStmt] = []
                tmps: list[UIRExpr] = []
                for val_node in node.value.elts:
                    tname = self._tmp("u")
                    ve = self._expr(val_node)
                    out.append(Decl(tname, ve.ty, ve))
                    tmps.append(Var(tname, ve.ty))
                if stars:
                    # Materialize the capture after evaluating every RHS, before binding any target.
                    start = stars[0]
                    stop = start + extra + 1
                    items = tmps[start:stop]
                    ty = items[0].ty if items and all(x.ty == items[0].ty for x in items) else T_ANY
                    tmps[start:stop] = [ListLit(ty, items)]
                for tgt, value in zip(elts, tmps):
                    out.extend(self._bind_target(tgt.value if isinstance(tgt, ast.Starred) else tgt, value))
                return out
            if stars and stars[0] != len(elts) - 1:
                self._reject(node, "nonfinal starred target requires a literal sequence")
            if (isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
                    and not stars and node.value.func.id == "divmod" and len(node.value.args) == 2 and len(elts) == 2):
                a_e = self._expr(node.value.args[0])
                b_e = self._expr(node.value.args[1])
                ta, tb = self._tmp("da"), self._tmp("db")
                out = [Decl(ta, a_e.ty, a_e), Decl(tb, b_e.ty, b_e)]
                both = T_F64 if T_F64 in (a_e.ty, b_e.ty) else T_I64 if a_e.ty.is_int and b_e.ty.is_int else T_ANY
                out.extend(self._bind_target(elts[0], Intrinsic("fdiv", [Var(ta, a_e.ty), Var(tb, b_e.ty)], both)))
                out.extend(self._bind_target(elts[1], Intrinsic("fmod_py", [Var(ta, a_e.ty), Var(tb, b_e.ty)], both)))
                return out
        val = self._expr(node.value)
        out = []
        if len(node.targets) > 1:
            # Evaluate once before any target can mutate the source binding.
            temp = self._tmp("chain")
            out.append(Decl(temp, val.ty, val))
            val = Var(temp, val.ty)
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
            starred = any(isinstance(elt, ast.Starred) for elt in tgt.elts)
            out: list[UIRStmt] = [Decl(tmp_var, val.ty, val), ExprStmt(Intrinsic(
                "py_unpack", [Var(tmp_var, val.ty), Lit(T_I64, len(tgt.elts) - starred), Lit(T_BOOL, starred)], T_VOID))]
            for idx, elt in enumerate(tgt.elts):
                if isinstance(elt, ast.Starred):
                    if idx != len(tgt.elts) - 1:
                        self._reject(elt, "nonfinal starred target requires a literal sequence")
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
                if not isinstance(step, Lit):   # the number of rounds is worked out first
                    step, var = once(step), self._tmp("i")
                    rounds = Call("_um_rounds", [start, stop, step], T_I64)
                    body.insert(0, Assign(Var(node.target.id, T_I64), Binary("+", start, Binary("*", Var(var, T_I64), step, T_I64), T_I64)))
                    return [*prefix, ForRange(var, T_I64, Lit(T_I64, 0), rounds, None, body)]
                if not isinstance(step.value, int) or not step.value:
                    self._reject(node, "range step must be a nonzero integer literal")
            var = self._tmp("i")
            body.insert(0, Assign(Var(node.target.id, T_I64), Var(var, T_I64)))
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
        if (isinstance(node.target, (ast.Tuple, ast.List)) and len(node.target.elts) == 2
                and all(isinstance(e, ast.Name) for e in node.target.elts)
                and isinstance(node.iter, ast.Call) and isinstance(node.iter.func, ast.Name)
                and node.iter.func.id == "enumerate" and node.iter.args):
            idx_name = node.target.elts[0].id
            var_name = node.target.elts[1].id
            it_expr = self._expr(node.iter.args[0])
            self.declared_stack.append({idx_name, var_name})
            body = self._stmts(node.body)
            self.declared_stack.pop()
            offsets = node.iter.args[1:] + [kw.value for kw in node.iter.keywords]
            if len(offsets) > 1 or any(kw.arg != "start" for kw in node.iter.keywords):
                self._reject(node, "invalid enumerate arguments")
            var, idx = self._tmp("item"), self._tmp("index")
            index: UIRExpr = Var(idx, T_I64)
            if offsets:
                try:
                    offset = ast.literal_eval(offsets[0])
                except (ValueError, TypeError):
                    offset = None
                if type(offset) is not int or not -(1 << 63) <= offset < (1 << 63):
                    self._reject(node, "enumerate start requires a signed 64-bit integer literal")
                index = Binary("+", index, Lit(T_I64, offset), T_I64)
            # Advance before the user body so continue cannot skip the increment.
            body[:0] = [Assign(Var(idx_name), index), Assign(Var(var_name), Var(var)),
                        AugAssign(Var(idx, T_I64), "+", Lit(T_I64, 1))]
            return [Decl(idx, T_I64, Lit(T_I64, 0)), ForEach(var, T_ANY, it_expr, body)]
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
            name = node.id
            if (self.recover_names and self.declared_stack and isinstance(node.ctx, ast.Load)
                    and name not in self._bound and not self._is_declared(name)):
                name = recover(name, self.declared_stack[-1], self.records, kind="local",
                               location=f"{self.module_name}:{node.lineno}",
                               accepts=lambda key: key not in self.func_params and key not in self.struct_names)
            return Var(name)
        if isinstance(node, ast.UnaryOp):
            op = _UNARY_OP_MAP.get(type(node.op), "-")
            of = self._expr(node.operand)
            if op != "!" and isinstance(of, Lit) and of.ty in (T_I64, T_F64):   # -7 is as much a number as 7
                return Unary(op, of, of.ty)
            return Unary(op, of)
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
            if op == "**" and l.ty != T_F64 and isinstance(node.right, ast.UnaryOp) and isinstance(node.right.op, ast.USub) and isinstance(node.right.operand, ast.Constant) and node.right.operand.value:
                if not (isinstance(l, Lit) and l.value):   # a power below zero is a float
                    self._reject(node, "power below zero of a number that may be a whole one")
                return Intrinsic("pow", [Lit(T_F64, float(l.value)), Lit(T_F64, -float(node.right.operand.value))], T_F64)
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
                    spec = v.format_spec
                    if v.conversion not in (-1, ord("s")) or (spec is not None and not all(isinstance(p, ast.Constant) for p in spec.values)):
                        self._reject(v, "formatted value conversion or format specifier")
                    inner = self._expr(v.value)
                    if spec is not None:
                        text = "".join(str(p.value) for p in spec.values)
                        if not FIXED.match(text) and text.endswith(("f", "e", "g", "%", ",")):
                            self._reject(v, "formatted value conversion or format specifier")
                        parts.append(MethodCall(inner, "format to", [Lit(T_STR, text)], T_STR))
                        continue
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
            pairs = []
            for k, v in zip(node.keys, node.values):
                key, value = self._expr(k), self._expr(v)
                again = next((i for i, (old, _) in enumerate(pairs) if isinstance(key, Lit) and isinstance(old, Lit) and old.value == key.value), None)
                if again is None:
                    pairs.append((key, value))
                elif isinstance(pairs[again][1], (Lit, Var)):   # the first key keeps its place, the last value counts
                    pairs[again] = (pairs[again][0], value)
                else:
                    self._reject(node, "a key given twice in one dict")
            kt = pairs[0][0].ty if pairs else T_ANY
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
            if (isinstance(node.value, ast.Name) and self.imported_aliases.get(node.value.id) == "math"
                    and not self._is_declared(node.value.id)):
                if node.attr == "pi": return Lit(T_F64, 3.141592653589793)
                if node.attr == "e": return Lit(T_F64, 2.718281828459045)
            if node.attr in self.properties:
                return MethodCall(self._expr(node.value), node.attr, [])
            return FieldAccess(self._expr(node.value), node.attr)
        if isinstance(node, ast.Call):
            return self._call(node)
        self._reject(node)

    def _math_call(self, node: ast.Call, name: str, args: list[UIRExpr]) -> UIRExpr:
        self.uses_math = True
        if node.keywords:
            self._reject(node, "math keyword arguments")
        if name not in vars(math):
            name = recover(name, PYTHON_MATH, self.records, kind="math function",
                           location=f"{self.module_name}:{node.lineno}",
                           accepts=lambda key: PYTHON_MATH[key] == len(args)
                           and all(a.ty == T_ANY or a.ty.is_numeric for a in args))
        if name not in PYTHON_MATH:
            return Intrinsic("math." + name, args, T_F64)
        if name == "log" and len(args) == 2:
            x, base = (Intrinsic("log", [Cast(a, T_F64)], T_F64) for a in args)
            return Binary("/", x, base, T_F64)
        arity = PYTHON_MATH[name]
        if len(args) != arity:
            self._reject(node, f"math.{name} requires {arity} arguments in UIR")
        if name in ("floor", "ceil"):   # whole numbers in Python
            return args[0] if args[0].ty == T_I64 else Cast(Intrinsic(name, args, T_F64), T_I64)
        return Intrinsic(name, args)

    def _utf8(self, node: ast.Call, given: list[ast.expr], named: list[ast.keyword]) -> None:
        """An encoding is UTF-8, and what does not fit it an error."""
        named_values = {k.arg: k.value for k in named}
        for name, value in [*zip(("encoding", "errors"), given), *named_values.items()]:
            word = value.value if isinstance(value, ast.Constant) else None
            if not ((name == "encoding" and str(word).lower().replace("_", "-") in ("utf-8", "utf8")) or (name == "errors" and word == "strict")):
                self._reject(node, f"{name} other than UTF-8 and strict")

    def _call(self, node: ast.Call) -> UIRExpr:
        if isinstance(node.func, ast.Name) and node.func.id == "len" and len(node.args) == 1 and self._argv(node.args[0]):
            self.uses_cli = True
            return Intrinsic("cli_argc", [], T_I64)
        is_join_gen = (isinstance(node.func, ast.Attribute) and node.func.attr == "join"
                       and len(node.args) == 1 and isinstance(node.args[0], ast.GeneratorExp))
        args = [] if is_join_gen else [self._expr(a) for a in node.args]
        if isinstance(node.func, ast.Attribute) and node in self.call_scopes:
            key = self._recover_call(node, node.func.attr, args)
            if key == node.func.attr:
                self._reject(node, f"unresolved module member {ast.unparse(node.func)}")
            bound = self._bind_args(node, key, args)
            return NewStruct(key, bound) if key in self.struct_names else Call(key, bound)
        if isinstance(node.func, ast.Name):
            name = node.func.id
            if self.recover_names and name not in self._bound and not self._is_declared(name):
                name = self._recover_call(node, name, args)
            if name in self._function_locals and name in self.func_params:
                self._reject(node, f"shadowed function {name}")
            if name in self.func_params:
                bound = self._bind_args(node, name, args)
                return NewStruct(name, bound) if name in self.struct_names else Call(name, bound)
            if name in self.from_imports and not self._is_declared(name):
                fmod, fname = self.from_imports[name]
                if fmod == "math":
                    return self._math_call(node, fname, args)
            if name == "len" and len(args) == 1:
                if args[0].ty == T_STR: return Intrinsic("str_len", args, T_I64)
                if args[0].ty == T_BYTES: return Intrinsic("bytes_len", args, T_I64)
                if args[0].ty.kind == "dict": return Intrinsic("dict_len", args, T_I64)
                if args[0].ty == T_ANY: return Intrinsic("auto_len", args, T_I64)
                return Intrinsic("list_len", args, T_I64)
            if name in ("list", "tuple", "set", "frozenset"):
                if name == "list" and len(args) == 1 and args[0].ty == T_STR:
                    return Intrinsic("str_to_chars", args, t_list(T_STR))
                if not args and name == "list":
                    return ListLit(T_ANY, [])
                if len(args) == 1 and name == "tuple" and args[0].ty.kind == "tuple":
                    return args[0]
                return Call(name, args)   # settled once the type is known
            if name == "dict":
                if args or node.keywords:
                    self._reject(node, "dict made from something else")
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
                    if isinstance(args[0], Lit) and args[0].ty == T_STR and "_" in args[0].value:
                        return Lit(T_I64, int(args[0].value))
                    if args[0].ty == T_STR: return Intrinsic("str_to_int", args, T_I64)
                    return Cast(args[0], T_I64)
            if name == "float" and len(args) == 1:
                if isinstance(args[0], Lit) and args[0].ty == T_STR:
                    sval = str(args[0].value).strip().lower()
                    if sval in ("inf", "+inf", "infinity"): return Lit(T_F64, float("inf"))
                    if sval in ("-inf", "-infinity"): return Lit(T_F64, float("-inf"))
                    if sval == "nan": return Lit(T_F64, float("nan"))
                    if "_" in sval: return Lit(T_F64, float(sval))
                if args[0].ty == T_STR: return Intrinsic("str_to_float", args, T_F64)
                return Cast(args[0], T_F64)
            if name == "str" and len(args) == 1: return Cast(args[0], T_STR)
            if (name == "bytes" and args) or (name == "bytearray" and args):
                self._utf8(node, node.args[1:], node.keywords)
            if name == "bool" and len(args) == 1: return Cast(args[0], T_BOOL)
            if name == "round" and len(args) in (1, 2):
                return Intrinsic("round", args, T_I64 if len(args) == 1 else T_F64)
            if name == "pow" and len(args) == 2:   # like **, and unlike math.pow, exact for integers
                return Binary("**", args[0], args[1], T_F64 if T_F64 in (args[0].ty, args[1].ty) else T_ANY)
            if name == "super":
                return Lit(T_ANY, None)
            if name == "cast" and len(args) == 2:
                ty = _ann_to_type(node.args[0], self.struct_names)
                return args[1] if ty == T_ANY else Cast(args[1], ty)
            if name == "bytearray":
                if not args: return Intrinsic("bytes_new", [Lit(T_I64, 0)], T_BYTES)
                if args[0].ty == T_STR: return Intrinsic("str_to_bytes", [args[0]], T_BYTES)
                if isinstance(args[0], ListLit): return ListLit(T_U8, [Cast(it, T_U8) if it.ty != T_U8 else it for it in args[0].items])
                return Intrinsic("bytes_new", [args[0]], T_BYTES)
            if name == "isinstance" and len(args) == 2:
                kinds = node.args[1].elts if isinstance(node.args[1], ast.Tuple) else [node.args[1]]
                if not all(isinstance(k, ast.Name) for k in kinds):
                    self._reject(node, "isinstance of a kind that is not a plain name")
                return Intrinsic("py_isinstance", [args[0], Lit(T_STR, ",".join(k.id for k in kinds))], T_BOOL)   # settled once the type is known
            if name == "bytes":
                if not args: return Intrinsic("bytes_new", [Lit(T_I64, 0)], T_BYTES)
                if args[0].ty == T_STR: return Intrinsic("str_to_bytes", [args[0]], T_BYTES)
                if isinstance(args[0], ListLit): return ListLit(T_U8, [Cast(it, T_U8) if it.ty != T_U8 else it for it in args[0].items])
                return Intrinsic("bytes_copy", [args[0]], T_BYTES)
            if node.keywords:
                self._reject(node, f"cannot bind keywords without a signature for {name}")
            return NewStruct(name, args) if name in self.struct_names else Call(name, args)

        if isinstance(node.func, ast.Attribute):
            meth = node.func.attr
            above = node.func.value
            if isinstance(above, ast.Call) and isinstance(above.func, ast.Name) and above.func.id == "super" and not self._is_declared("super") and not self.linked:
                if above.args or node.keywords:
                    self._reject(node, "super with arguments")
                return Call("super", args) if meth == "__init__" else MethodCall(Var("super"), meth, args)
            if meth == "__init__":
                if self.flat:
                    self._reject(node, "a constructor called by the name of its class")
                return Lit(T_ANY, None)
            # Module calls: math.sqrt, sys.exit, os.path.getsize
            recv_node = node.func.value
            if meth == "from_bytes" and isinstance(recv_node, ast.Name) and recv_node.id == "int":
                if self._is_declared("int") or "int" in self._user_bindings or len(args) not in (1, 2):
                    self._reject(node, "unsupported int.from_bytes binding")
                order = node.args[1] if len(args) == 2 else ast.Constant(value="big")
                if node.keywords:
                    if len(args) != 1 or len(node.keywords) != 1 or node.keywords[0].arg != "byteorder":
                        self._reject(node, "only unsigned int.from_bytes is supported")
                    order = node.keywords[0].value
                if not isinstance(order, ast.Constant) or order.value not in ("big", "little"):
                    self._reject(node, "int.from_bytes requires a literal byte order")
                return Intrinsic("int_from_bytes", [args[0], Lit(T_BOOL, order.value == "little")], T_I64)
            if (meth == "getsize" and isinstance(recv_node, ast.Attribute) and recv_node.attr == "path"
                    and isinstance(recv_node.value, ast.Name)
                    and self.imported_aliases.get(recv_node.value.id) == "os"):
                if self._is_declared(recv_node.value.id) or len(args) != 1 or node.keywords:
                    self._reject(node, "ambiguous os.path.getsize call")
                return Intrinsic("file_size", args, T_I64)
            if isinstance(node.func.value, ast.Name):
                mod_name = self.imported_aliases.get(node.func.value.id, node.func.value.id)
                if mod_name == "math" and node.func.value.id in self.imported_aliases:
                    if self._is_declared(node.func.value.id):
                        self._reject(node, "shadowed math import")
                    return self._math_call(node, meth, args)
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
            if meth == "split" and node.keywords and len(args) + len(node.keywords) <= 2 and {k.arg for k in node.keywords} <= {"sep", "maxsplit"}:
                named = {k.arg: self._expr(k.value) for k in node.keywords}
                args = [args[0] if args else named.get("sep", Lit(T_ANY, None)), *([named["maxsplit"]] if "maxsplit" in named else args[1:])]
            elif node.keywords and meth in _STR_METHOD_MAP and meth != "replace" and recv.ty in (T_STR, T_ANY):
                self._reject(node, f"keywords of {meth}")
            if meth == "split" and args and isinstance(args[0], Lit) and args[0].value is None:
                if len(args) > 1:
                    self._reject(node, "split at blanks with a limit")
                args = []
            # String methods (check arity for methods that collide with user objects like Version.replace(**parts))
            intrinsic_name = _STR_METHOD_MAP.get(meth)
            str_arity_ok = (
                (meth != "replace" or (len(args) in (2, 3) and not node.keywords))
                and (meth != "join" or len(args) == 1)
                and (meth != "split" or len(args) <= 2)
                and (meth != "index" or recv.ty == T_STR)
                and (meth not in ("find", "rfind", "index") or len(args) in (1, 2, 3))
            )
            is_str_clash = meth in self._user_methods and recv.ty == T_ANY
            if intrinsic_name is not None and str_arity_ok and not is_str_clash and (recv.ty in (T_STR, T_ANY) or (meth in _STR_ANY_METHODS and recv.ty.kind != "struct")):
                return Intrinsic(intrinsic_name, [recv, *args])
            if meth in ("encode", "decode"):
                self._utf8(node, node.args, node.keywords)
            if meth == "encode":
                return Intrinsic("str_to_bytes", [recv], T_BYTES)
            if meth == "decode":
                return Intrinsic("bytes_to_str", [recv], T_STR)
            if meth == "hex" and recv.ty == T_BYTES:
                if args or node.keywords:
                    self._reject(node, "bytes.hex with a separator")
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
                if args or node.keywords:
                    self._reject(node, "sort with a key or an order")
                return Intrinsic("list_sort", [recv], T_VOID)
            if meth == "clear":
                return Intrinsic("list_clear", [recv], T_VOID)
            if meth == "copy":
                if recv.ty.kind == "dict":
                    return MethodCall(recv, "copy", args)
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
            if meth == "get" and len(args) in (1, 2) and not self.own_get:
                if len(args) == 2:
                    return Intrinsic("dict_get_or", [recv, args[0], args[1]])
                return Intrinsic("dict_get", [recv, args[0]])
            return MethodCall(recv, meth, args + [self._expr(kw.value) for kw in node.keywords if kw.arg is not None])
        self._reject(node, "indirect call")

    def _recover_call(self, node: ast.Call, name: str, args: list[UIRExpr]) -> str:
        if self.linked and node not in self.call_scopes:
            return name
        scope, hidden, origin = self.call_scopes.get(node, (None, set(), self.module_name))
        keywords = {kw.arg for kw in node.keywords}

        def accepts(key):
            sig = self.func_params.get(scope[key] if scope is not None else key)
            if (key in hidden or not sig or sig.variadic or len(args) > len(sig.positional)
                    or (not self.linked and key in self._function_locals)):
                return False
            supplied = dict(zip(sig.positional, args))
            if (keywords.intersection(supplied) or keywords.intersection(sig.positional_only)
                    or not keywords.issubset(sig.parameters)):
                return False
            for param, (arg, default) in sig.parameters.items():
                if param in supplied:
                    value = supplied[param]
                    actual = self._param_types.get(value.name, value.ty) if isinstance(value, Var) else value.ty
                    if not compatible(_ann_to_type(arg.annotation, self.struct_names), actual):
                        return False
                elif param not in keywords and default is None:
                    return False
            return True

        match = recover(name, scope if scope is not None else self.func_params, self.records,
                        kind="function", location=f"{origin}:{node.lineno}", accepts=accepts)
        return scope[match] if scope is not None and match != name else match

    def _bind_args(self, node: ast.Call, name: str, args: list[UIRExpr]) -> list[UIRExpr]:
        sig = self.func_params[name]
        if len(args) > len(sig.positional):
            self._reject(node, f"argument count for {name}, expected at most {len(sig.positional)}")
        if not node.keywords and len(args) == len(sig.parameters):
            return args
        supplied = dict(zip(sig.positional, args))
        for kw in node.keywords:
            if kw.arg is None:
                self._reject(node, "keyword unpacking")
            key = kw.arg
            value = self._expr(kw.value)
            if key not in sig.parameters and not sig.variadic:
                key = recover(key, sig.parameters, self.records, kind="keyword",
                              location=f"{self.module_name}:{node.lineno} ({name})",
                              accepts=lambda k, value=value: k not in supplied and k not in sig.positional_only
                              and compatible(_ann_to_type(sig.parameters[k][0].annotation, self.struct_names), value.ty))
            if key not in sig.parameters or key in sig.positional_only:
                self._reject(node, f"unexpected keyword {key!r} for {name}")
            if key in supplied:
                self._reject(node, f"duplicate argument {key!r} for {name}")
            supplied[key] = value

        # Positional emission must not reverse the evaluation of keyword calls.
        ordered = [k for k in sig.parameters if k in supplied]
        if list(supplied) != ordered and any(not isinstance(k.value, (ast.Constant, ast.Name)) for k in node.keywords):
            self._reject(node, f"keyword evaluation order for {name}")
        result = []
        for key, (_, default) in sig.parameters.items():
            if key in supplied:
                result.append(supplied.pop(key))
            elif default is None:
                self._reject(node, f"argument count for {name}, missing {key!r}")
            elif supplied or name in self._dataclass_ctors:
                if name in self._dataclass_ctors and isinstance(default, ast.Call):
                    self._reject(node, f"unsupported dataclass field default for {key!r} in {name}")
                if supplied and not isinstance(default, ast.Constant):
                    self._reject(node, f"cannot reorder nonliteral default {key!r} in {name}")
                result.append(self._expr(default))
        return result


def parse_python_to_uir(source: str, module_name: str = "module", *, recover_names: bool = True) -> UIRModule:
    frontend = PythonFrontend(source, module_name)
    frontend.recover_names = recover_names
    return frontend.parse()
