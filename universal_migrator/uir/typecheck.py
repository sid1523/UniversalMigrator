"""Type inference and normalization pass over UIR modules."""
from __future__ import annotations

from collections import defaultdict
from functools import reduce

from universal_migrator.graph import cyclic_components
from universal_migrator.uir.closure import local_names, rewrite_children, walk_ir
from universal_migrator.uir.library import meaning
from universal_migrator.uir.math_ops import SHARED_MATH
from universal_migrator.uir.nodes import (
    T_ANY,
    T_BOOL,
    T_BYTES,
    T_F64,
    T_I32,
    T_I64,
    T_STR,
    T_U8,
    T_U16,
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
    Switch,
    Ternary,
    Throw,
    TryCatch,
    TupleLit,
    UIRExpr,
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
    t_struct,
    t_tuple,
)
from universal_migrator.uir.source_rules import is_count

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
    **dict.fromkeys(SHARED_MATH, T_F64),
    "cbrt": T_F64, "expm1": T_F64, "log1p": T_F64, "log2": T_F64,
    "round": T_F64, "trunc": T_F64, "fabs": T_F64,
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
    "str_from_bool": T_STR, "str_from_py_float": T_STR, "str_from_js_number": T_STR, "f64_fixed": T_STR, "str_from_char": T_STR,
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
    "error_set": T_VOID, "error_is": T_BOOL, "error_kind": T_STR, "error_text": T_STR, "error_clear": T_VOID, "error_stop": T_VOID,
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


def _partial(ty: UIRType) -> bool:
    return ty == T_ANY or any(map(_partial, ty.params))


def _of_sequence(expr, lang: str):
    from universal_migrator.uir.sequences import looked_up

    return looked_up(expr, lang)


class TypeInferencer:
    def __init__(self, mod: UIRModule) -> None:
        self.mod = mod
        self.consts: dict[str, UIRType] = {}
        self.enums: dict[str, set[str]] = {}
        self.structs: dict[str, UIRStruct] = {}
        self.funcs: dict[str, UIRFunc] = {}
        self.methods = {}
        self.statics = {}
        self.members = {}
        # JavaScript need not write its types. What nothing settles stays open there, and is refused later, not taken for a number.
        self.open = mod.source_lang in ("python", "javascript", "typescript")
        self.untyped = mod.source_lang in ("javascript", "typescript")

    def run(self) -> UIRModule:
        for e in self.mod.enums:
            self.enums[e.name] = {v for v, _ in e.variants}
        for s in self.mod.structs:
            self.structs[s.name] = s
            for method in s.static_methods:
                self.statics.setdefault((s.name, method.name), method)
            for method in s.methods:
                self.methods.setdefault((s.name, method.name), method)
            for field in (*s.fields, *s.constants):
                self.members.setdefault((s.name, field.name), field)
        for f in self.mod.functions:
            self.funcs[f.name] = f
        self.consts.update((c.name, c.ty) for c in self.mod.constants)

        if self.mod.source_lang in ("c", "cpp"):
            self._promote_mutated_c_char_buffers()
        self._qualify_struct_members()
        self._normalize_const_lits()
        jobs = [(fn, None, False) for fn in self.mod.functions]
        for owner in self.mod.structs:
            jobs.extend((fn, owner, False) for fn in owner.methods)
            jobs.extend((fn, owner, True) for fn in owner.static_methods)
        self._solve_signatures(jobs)

        # Dynamic Python values stay dynamic. Other targets need concrete defaults.
        for fn, owner, static in jobs:
            if not self.open:
                for param in fn.params:
                    if param.ty == T_ANY:
                        param.ty = T_I64
            for param in fn.params:
                if param.default is not None:
                    param.default = self._normalize_expr(param.default)
            self._infer_func(fn, owner, static)
            self._normalize_stmts(fn.body, fn.return_ty)
        for const in self.mod.constants:
            const.value = self._normalize_expr(const.value)
        for owner in self.mod.structs:
            for const in owner.constants:
                const.value = self._normalize_expr(const.value)
        main_env = {}
        self._infer_stmts(self.mod.main_body, main_env, None)
        self._normalize_stmts(self.mod.main_body, T_VOID)
        return self.mod

    def _learn(self, body: list[UIRStmt], params: list) -> bool:
        """Settle types JavaScript leaves out from how the values are used: what goes into a list or map or field, and which
        operations only numbers or only text have. Says whether anything was learned."""
        nodes = list(walk_ir(body))
        slots = {c.name: c for c in self.mod.constants}
        slots.update((n.name, n) for n in [*params, *nodes] if isinstance(n, (UIRParam, Decl)))
        learned = False

        def slot(e):
            if isinstance(e, Var):
                return slots.get(e.name)
            return self.members.get((e.receiver.ty.name, e.field_name)) if isinstance(e, FieldAccess) else None

        def settle(e, ty: UIRType) -> None:
            nonlocal learned
            at = slot(e)
            if at is None or _partial(ty):
                return
            known = at.ty.kind == ty.kind and _partial(at.ty)   # a list or map of things not known yet
            if at.ty == T_ANY or known:
                at.ty = ty
                learned = True

        for node in nodes:
            if isinstance(node, MethodCall) and (called := self.methods.get((node.receiver.ty.name, node.method))):
                for param, arg in zip(called.params, node.args):
                    if param.ty == T_ANY and not _partial(arg.ty):   # validate_closed compares the other calls
                        param.ty = arg.ty
                        learned = True
            elif isinstance(node, MethodCall):
                if node.method == "push" and len(node.args) == 1:
                    settle(node.receiver, t_list(node.args[0].ty))
                elif node.method in ("set", "get_or") and len(node.args) == 2 and node.receiver.ty.kind == "dict":
                    settle(node.receiver, t_dict(node.args[0].ty, node.args[1].ty))
            elif isinstance(node, Assign):
                settle(node.target, node.value.ty)
            elif isinstance(node, Binary) and node.op in ("-", "*", "/", "%"):
                for side in (node.left, node.right):
                    settle(side, T_I64)
            elif isinstance(node, Intrinsic) and node.args and node.name in ("str_upper", "str_lower", "str_strip", "str_starts", "str_ends", "str_split"):
                settle(node.args[0], T_STR)
        return learned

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
                locals_ = local_names(fn.body, fn.params)

                def rewrite(node, s=s, st_consts=st_consts, st_methods=st_methods, locals_=locals_):
                    if isinstance(node, Var) and node.name in st_consts and node.name not in locals_:
                        return FieldAccess(Var(s.name, t_struct(s.name)), node.name, st_consts[node.name])
                    if isinstance(node, Call) and node.callee in st_methods and node.callee not in locals_:
                        node = StaticCall(s.name, node.callee, node.args, node.ty)
                    return rewrite_children(node, rewrite)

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

    def _solve_signatures(self, jobs: list[tuple[UIRFunc, UIRStruct | None, bool]]) -> None:
        """Propagate argument evidence forward and return types back to callers.

        Nonnegative indices identify functions, -1 is main and each initializer
        has its own negative index. Revisit only readers of changed bindings.
        """
        callers = defaultdict(set)
        targets = {fn.name: i for i, (fn, owner, _) in enumerate(jobs) if owner is None}
        inputs = defaultdict(list)
        outgoing = defaultdict(set)
        edges = defaultdict(set)
        initializers = [(const, self.consts) for const in self.mod.constants]
        for owner in self.mod.structs:
            env = {c.name: c.ty for c in owner.constants}
            initializers.extend((c, env) for c in owner.constants)
        first = -1 - len(initializers)
        method_ids = {(owner.name, fn.name): i for i, (fn, owner, _) in enumerate(jobs) if owner}
        for i in range(first, len(jobs)):
            if i < -1:
                root = initializers[i - first][0].value
            else:
                root = self.mod.main_body if i == -1 else jobs[i][0]
            for node in walk_ir(root):
                if isinstance(node, Call):
                    j = targets.get(node.callee)
                elif isinstance(node, StaticCall):
                    j = method_ids.get((node.owner, node.method))
                elif isinstance(node, NewStruct) and self.untyped:
                    j = method_ids.get((node.struct_name, node.struct_name))
                elif isinstance(node, MethodCall):
                    receiver = node.receiver
                    owner = receiver.ty.name
                    if i >= 0 and jobs[i][1] and isinstance(receiver, Var) and receiver.name in ("self", "this"):
                        owner = jobs[i][1].name
                    j = method_ids.get((owner, node.method))
                    if j is None:
                        callers[node.method].add(i)
                else:
                    if isinstance(node, Var):
                        callers[node.name].add(i)
                    elif isinstance(node, FieldAccess):
                        callers[node.field_name].add(i)
                    continue
                if j is None:
                    continue
                callers[j].add(i)
                edges[i].add(j)
                for k, (param, arg) in enumerate(zip(jobs[j][0].params, node.args)):
                    if param.ty == T_ANY:
                        inputs[j, k].append((i, arg))
                        outgoing[i].add((j, k))

        groups = {}
        for component in cyclic_components(range(len(jobs)), edges):
            members = frozenset(component)
            groups.update(dict.fromkeys(members, members))
        provisional = set()
        pending = set(range(first, len(jobs)))
        # Each signature slot can be refined once. A parameter widened by an
        # assignment stays dynamic, preventing oscillation on recursive calls.
        settled = set()
        while pending:
            current, pending = pending, set()
            changed_inputs = set()
            for i in sorted(current):
                changed_inputs.update(outgoing.get(i, ()))
                if i < -1:
                    const, env = initializers[i - first]
                    ty = self._infer_expr(const.value, env)
                    if const.ty == T_ANY and ty != T_ANY:
                        env[const.name] = const.ty = ty
                        pending.update(callers.get(const.name, ()))
                    continue
                if i == -1:
                    self._infer_stmts(self.mod.main_body, {}, None)
                    if self.untyped and self._learn(self.mod.main_body, []):
                        pending.update(range(first, len(jobs)))
                    continue
                fn, owner, static = jobs[i]
                old = fn.return_ty
                returns = self._infer_func(fn, owner, static)
                if self.untyped and _partial(fn.return_ty):
                    fn.return_ty = T_ANY   # what its list holds is not known yet
                if self.untyped and self._learn(fn.body, fn.params):
                    pending.update(range(first, len(jobs)))
                if i in groups and fn.return_ty == T_ANY:
                    # Use a concrete base case to break a recursive return cycle.
                    known = {t for t in returns if not (self.untyped and _partial(t))} - {T_ANY, T_VOID}
                    if len(known) == 1 and T_ANY in returns and T_VOID not in returns:
                        fn.return_ty = known.pop()
                        provisional.add(i)
                        pending.add(i)
                if fn.return_ty != old:
                    pending.update(callers.get(i, ()))
                    if owner:
                        pending.update(callers.get(fn.name, ()))
            for j, k in sorted(changed_inputs - settled):
                param = jobs[j][0].params[k]
                types = {arg.ty for caller, arg in inputs[j, k]
                         if arg.ty != T_ANY or caller not in groups.get(j, ())}
                if T_ANY in types or (self.untyped and any(map(_partial, types))):
                    continue
                if not types:
                    continue
                settled.add((j, k))
                if param.ty == T_ANY and len(types) == 1:
                    param.ty = types.pop()
                    pending.add(j)

        # Re-check hypotheses against the resolved recursive edges. Guessing
        # a stable type here could silently select a different target overload.
        for i in sorted(provisional):
            fn, owner, static = jobs[i]
            if any(t != fn.return_ty for t in self._infer_func(fn, owner, static)):
                raise ValueError(f"cannot infer recursive return type for {fn.name}, add an annotation")
        for (j, k), arguments in inputs.items():
            param = jobs[j][0].params[k]
            if j in groups and param.ty != T_ANY and any(
                caller in groups[j] and arg.ty != param.ty for caller, arg in arguments
            ):
                raise ValueError(f"inconsistent recursive argument for {jobs[j][0].name}.{param.name}")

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
            elif e.op in ("+", "-", "*") and (e.left.ty == T_BOOL or e.right.ty == T_BOOL) and T_STR not in (e.left.ty, e.right.ty):
                if e.left.ty == T_BOOL:
                    e.left = Ternary(e.left, Lit(T_I64, 1), Lit(T_I64, 0), T_I64)
                if e.right.ty == T_BOOL:
                    e.right = Ternary(e.right, Lit(T_I64, 1), Lit(T_I64, 0), T_I64)
                e.ty = T_I64
            if self.mod.source_lang == "python" and e.op == "%" and e.left.ty.is_numeric and e.right.ty.is_numeric:
                return Intrinsic("fmod_py", [e.left, e.right], e.ty if e.ty != T_ANY else T_I64)
            return e
        if isinstance(e, Ternary):
            e.cond = self._condition(e.cond)
            e.then_expr = self._normalize_expr(e.then_expr)
            e.else_expr = self._normalize_expr(e.else_expr)
            return e
        if isinstance(e, Call):
            e.args = [self._normalize_expr(a) for a in e.args]
            if (fn := self.funcs.get(e.callee)) and self.mod.source_lang in ("cpp", "java", "csharp", "rust", "python", "typescript", "javascript"):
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
            if self.mod.source_lang == "csharp" and e.field_name == "Length":
                ty = e.receiver.ty
                if ty.kind == "list" and self.mod.grids and ty.params and ty.params[0].kind == "list":
                    raise ValueError("source uses constructs this engine does not model: an array with two dimensions used as one list")
                if ty.kind == "list":
                    return Intrinsic("list_len", [e.receiver], T_I64)
                if ty in (T_BYTES, T_STR):
                    return Intrinsic("bytes_len" if ty == T_BYTES else "str_utf16_len", [e.receiver], T_I64)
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
            if self.mod.source_lang == "csharp" and e.receiver.ty == T_STR:   # text[i] is a character, as charAt is in Java
                return Intrinsic("ord", [Intrinsic("str_char_at", [e.receiver, e.index], T_STR)], T_I64)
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
                if isinstance(st.init, ListLit) and not st.init.items and st.ty.kind == "list" and st.ty.params:
                    st.init.elem_ty, st.init.ty = st.ty.params[0], st.ty   # an empty list says nothing about its items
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
                        if self.mod.source_lang == "python" and ret_ty.is_int and not st.value.ty.is_int:
                            raise ValueError("source uses constructs this engine does not model: a float returned by a function that is declared to return an int")
                        st.value = Cast(st.value, ret_ty)
            elif isinstance(st, ExprStmt):
                st.expr = self._normalize_expr(st.expr)
            elif isinstance(st, Print):
                st.args = [self._normalize_expr(a) for a in st.args]

    def _widen_vars_in_stmts(self, stmts: list[UIRStmt], widened: set[str]) -> None:
        for st in _iter_stmts(stmts):
            if isinstance(st, Decl) and st.name in widened:
                st.ty = T_ANY

    def _infer_func(self, fn: UIRFunc, owner: UIRStruct | None = None, is_static: bool = False) -> list[UIRType]:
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
            if self.open and any(t == T_ANY for t in ret_types):
                return ret_types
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
        return ret_types

    @staticmethod
    def _merge_branch_env(parent: dict[str, UIRType], *branches: dict[str, UIRType]) -> None:
        """Join branch evidence symmetrically so source order cannot select a type."""
        for key in set().union(*branches):
            types = {branch[key] for branch in branches if key in branch}
            if len(types) == 1:
                parent[key] = types.pop()
            elif all(t.is_numeric for t in types):
                parent[key] = reduce(promote_numeric, types)
            else:
                parent[key] = T_ANY

    def _adopt(self, value: UIRExpr | None, ty: UIRType, again: bool = False) -> None:
        """An empty list or map holds what the place it goes to says. Python has its own rules for this, except where a known name gets a new one."""
        if self.mod.source_lang == "python" and not (again and T_ANY not in ty.params):
            return
        if isinstance(value, ListLit) and not value.items and ty.kind == "list" and ty.params and value.elem_ty == T_ANY:
            value.elem_ty = ty.params[0]
        elif isinstance(value, DictLit) and not value.pairs and ty.kind == "dict" and len(ty.params) == 2:
            value.key_ty, value.val_ty = ty.params

    def _infer_stmts(self, stmts: list[UIRStmt], env: dict[str, UIRType], ret_types: list[UIRType] | None) -> None:
        for st in stmts:
            if isinstance(st, Decl):
                if isinstance(st.init, ListLit) and st.ty.kind == "dict" and all(
                        isinstance(x, ListLit) and len(x.items) == 2 for x in st.init.items):   # C++ writes {} for both, and {{"a", 1}} for a map
                    st.init = DictLit(*st.ty.params, [tuple(x.items) for x in st.init.items])
                self._adopt(st.init, st.ty)
                init_ty = self._infer_expr(st.init, env) if st.init is not None else T_ANY
                if st.ty == T_ANY and init_ty == T_I64 and self.mod.source_lang in ("java", "csharp") and is_count(st.init):
                    st.init, init_ty = Cast(st.init, T_I32), T_I32   # var n = text.Length
                if st.ty == T_ANY and init_ty != T_ANY:
                    st.ty = init_ty
                if st.ty == T_ANY and not self.open:
                    st.ty = T_I64
                env[st.name] = st.ty
            elif isinstance(st, Assign):
                if isinstance(st.value, (ListLit, DictLit)) and not isinstance(st.target, Var):
                    self._adopt(st.value, self._infer_expr(st.target, env))
                elif isinstance(st.target, Var):
                    self._adopt(st.value, env.get(st.target.name, T_ANY), again=True)
                vt = self._infer_expr(st.value, env)
                if isinstance(st.target, Var):
                    if st.target.name not in env:
                        env[st.target.name] = vt
                    elif self.mod.source_lang == "python":
                        prev = env[st.target.name]
                        if prev == T_ANY:
                            env[st.target.name] = vt
                        elif prev.is_numeric and vt.is_numeric:
                            env[st.target.name] = promote_numeric(prev, vt)
                        elif vt != T_ANY and prev != vt:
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
                    self._merge_branch_env(env, env, b_env)
            elif isinstance(st, DoWhile):
                b_env = dict(env)
                self._infer_stmts(st.body, b_env, ret_types)
                self._infer_expr(st.cond, b_env)
            elif isinstance(st, ForRange):
                st_ty = self._infer_expr(st.start, env)
                sp_ty = self._infer_expr(st.stop, env)
                if st.step is not None:
                    self._infer_expr(st.step, env)
                if st.var_ty == T_ANY and self.mod.source_lang == "rust":   # both ends are of one type; a number without one takes that of the other
                    loose = isinstance(st.start, Lit) and st_ty == T_I64
                    st.var_ty = sp_ty if loose else st_ty
                    if isinstance(st.start, Binary):   # (0..n).rev() starts at n - 1
                        st.var_ty = T_ANY if st.start.left.ty == T_ANY else st.start.left.ty if not isinstance(st.start.left, Lit) else st_ty
                    if not st.var_ty.is_int:
                        st.var_ty = T_ANY if self.open else T_I64
                elif st.var_ty == T_ANY:
                    st.var_ty = promote_numeric(st_ty, sp_ty) if (st_ty.is_int or sp_ty.is_int) else T_I64
                inner = dict(env)
                inner[st.var] = st.var_ty
                self._infer_stmts(st.body, inner, ret_types)
                if self.mod.source_lang == "python":
                    self._merge_branch_env(env, env, inner)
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
                    elif not self.open:
                        st.var_ty = T_I64
                inner = dict(env)
                inner[st.var] = st.var_ty
                if st.index_var:
                    inner[st.index_var] = T_I64
                self._infer_stmts(st.body, inner, ret_types)
                if self.mod.source_lang == "python":
                    self._merge_branch_env(env, env, inner)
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
                if st.kind_var:
                    cenv[st.kind_var] = T_STR
                self._infer_stmts(st.catch_body, cenv, ret_types)
                if self.mod.source_lang == "python":
                    self._merge_branch_env(env, t_env, cenv)
                    self._infer_stmts(st.finally_body, env, ret_types)
                else:
                    self._infer_stmts(st.finally_body, dict(env), ret_types)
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
                if isinstance(st, Decl):
                    final_ty = env.get(st.name, T_ANY)
                    if st.ty == T_ANY and st.init is None:
                        st.ty = final_ty
                    elif st.ty.is_numeric and final_ty.is_numeric:
                        st.ty = promote_numeric(st.ty, final_ty)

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
            if expr.op == "!" and self.mod.source_lang == "rust" and ot.is_int:
                expr.op = "~"   # Rust writes both with one sign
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
            elif tt.is_numeric and et.is_numeric:
                expr.ty = promote_numeric(tt, et)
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
        if isinstance(expr, (StaticCall, MethodCall)):
            if isinstance(expr, StaticCall):
                key = (expr.owner, expr.method)
                method = self.statics.get(key) or self.methods.get(key)
            else:
                rt = self._infer_expr(expr.receiver, env)
                key = (rt.name, expr.method)
                method = (self.methods.get(key) or self.statics.get(key)) if rt.kind == "struct" else None
            for arg in expr.args:
                self._infer_expr(arg, env)
            if method:
                expr.ty = method.return_ty
            elif isinstance(expr, MethodCall) and expr.method == "clone" and not expr.args and self.mod.source_lang == "rust" and expr.receiver.ty.kind in ("struct", "dict", "list"):
                expr.ty = expr.receiver.ty
            elif isinstance(expr, MethodCall) and (known := meaning(expr, self.mod.source_lang) or _of_sequence(expr, self.mod.source_lang)) is not None:
                expr.ty = known.ty
            return expr.ty
        if isinstance(expr, FieldAccess):
            rt = self._infer_expr(expr.receiver, env)
            if rt.kind == "struct" and (member := self.members.get((rt.name, expr.field_name))):
                expr.ty = member.ty
            elif isinstance(expr.receiver, Var) and expr.receiver.name in self.enums:
                expr.ty = T_I64
            elif (known := meaning(expr, self.mod.source_lang)) is not None:
                expr.ty = known.ty
            return expr.ty
        if isinstance(expr, Index):
            rt = self._infer_expr(expr.receiver, env)
            self._infer_expr(expr.index, env)
            if rt.kind == "list" and rt.params:
                expr.ty = rt.params[0]
            elif rt == T_STR:
                expr.ty = T_I64 if self.mod.source_lang in ("c", "cpp", "csharp") else T_STR
            elif rt == T_BYTES:
                expr.ty = T_U8
            elif rt.kind == "dict" and len(rt.params) == 2:
                expr.ty = rt.params[1]
            elif rt.kind == "tuple" and isinstance(expr.index, Lit) and isinstance(expr.index.value, int):
                idx = expr.index.value
                if 0 <= idx < len(rt.params):
                    expr.ty = rt.params[idx]
            elif rt.kind == "struct" and getattr(expr, "tuple_part", False) and rt.name in self.structs and (rt.name.startswith("Tuple_") or getattr(self.structs[rt.name], "in_order", False)):
                expr.ty = self.structs[rt.name].fields[expr.index.value].ty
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
            if elem_ty == T_ANY and not self.open:
                elem_ty = T_I64
            expr.elem_ty = elem_ty
            expr.ty = UIRType("list", (elem_ty,), bits=expr.ty.bits if self.mod.source_lang == "rust" and expr.ty.kind == "list" else 0)   # a BinaryHeap stays one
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
            if kt == T_ANY and not self.open:
                kt = T_STR
            if vt == T_ANY and not self.open:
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
            if expr.name in ("post_inc", "post_dec"):
                expr.ty = arg_tys[0]
            if expr.name in ("fdiv", "fmod_py") and T_F64 in arg_tys:
                expr.ty = T_F64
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


def _plain_formats(mod: UIRModule) -> None:
    """``%d`` of a signed number and ``%s`` of a text print the value as it is, so nothing is left to settle there."""
    from universal_migrator.uir.closed import walk

    same = {"signed": ("i32", "i64"), "unsigned": ("u8", "u16", "u32", "u64"), "text": ("str",)}

    def plain(e):
        return (isinstance(e, MethodCall) and e.method == "format to" and len(e.args) == 2 and not e.args[0].value
                and e.receiver.ty.kind in same[e.args[1].value.split()[0]] and (e.args[1].value != "signed 32" or e.receiver.ty.kind == "i32"))

    for part in (mod.structs, mod.functions, mod.main_body):
        for node in walk(part):
            if isinstance(node, Print):
                node.args = [e.receiver if plain(e) else e for e in node.args]


def infer_types(mod: UIRModule) -> UIRModule:
    made = TypeInferencer(mod).run()
    if mod.source_lang in ("c", "cpp"):
        _plain_formats(made)
    return made
