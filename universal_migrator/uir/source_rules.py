"""Rules of the source language that its syntax tree does not show: which declaration a name means, and at what width C computes."""
from __future__ import annotations

import copy
from dataclasses import fields, is_dataclass

import universal_migrator.uir.nodes as N
from universal_migrator.uir.closed import _rewrite, method_params, walk


def sign_extend(value, bits: int):
    from universal_migrator.uir.frontends.brace_base import sign_extend as extend

    return extend(value, bits)

_SMALL = {"u8", "u16", "bool", "char"}
_RING = {"+", "-", "*", "<<"}
_STEPS = {"post_inc", "post_dec", "pre_inc", "pre_dec"}
_COMPARE = {"<", "<=", ">", ">=", "==", "!="}
_LENGTHS = {"list_len", "str_len", "str_byte_len", "str_utf16_len", "bytes_len", "dict_len", "sizeof"}


# --- which declaration a name means ---------------------------------------------------------------

def block(body: list) -> list:
    """Statements in braces of their own. ``settle_scopes`` takes the marker away again."""
    marker = N.If(N.Lit(N.T_BOOL, True), body, [])
    marker.is_block = True
    return [marker]


def _names(node, env: dict) -> None:
    """Give the variables in an expression their new names."""
    if isinstance(node, (list, tuple)):
        for x in node:
            _names(x, env)
    elif is_dataclass(node) and not isinstance(node, N.UIRType):
        if isinstance(node, N.Var) and node.name in env:
            node.name = env[node.name]
        for f in fields(node):
            _names(getattr(node, f.name), env)


def settle_scopes(mod: N.UIRModule) -> dict[str, str]:
    """An inner variable of the same name as an outer one gets a name of its own. Gives the new names and the old."""
    renamed: dict[str, str] = {}
    rust = mod.source_lang == "rust"

    outside = {c.name for c in mod.constants}   # an inner name may hide these too

    def settle(params: list, body: list, hides: set = frozenset()) -> list:
        typed: dict[str, N.UIRType] = {}
        let: set[str] = set()   # what a let has named, of whatever type
        used = {p.name for p in params} | {n.name for n in walk(body) if isinstance(n, (N.Var, N.Decl))}

        def fresh(name: str) -> str:
            k = 2
            while f"{name}_{k}" in used:
                k += 1
            used.add(f"{name}_{k}")
            renamed[f"{name}_{k}"] = name
            return f"{name}_{k}"

        def visit(stmts: list, seen: set, env: dict) -> list:
            seen, env, own, out = set(seen), dict(env), set(), []

            def declare(name: str, ty: N.UIRType, init=None) -> str:
                ty = init.ty if ty == N.T_ANY and init is not None else ty
                clash = (name in seen and (rust or name not in own)) or (name in typed and (typed[name] != ty or ty == N.T_ANY))
                typed.setdefault(name, ty)
                let.add(name)
                seen.add(name)
                own.add(name)
                env.pop(name, None)
                if clash:
                    env[name] = fresh(name)
                return env.get(name, name)

            for st in stmts:
                if isinstance(st, N.Decl):
                    if rust:
                        _names(st.init, env)
                        st.name = declare(st.name, st.ty, st.init)
                    else:
                        st.name = declare(st.name, st.ty, st.init)
                        _names(st.init, env)
                    out.append(st)
                elif isinstance(st, N.If) and getattr(st, "is_block", False):
                    out.extend(visit(st.then_body, seen, env))
                elif isinstance(st, (N.ForRange, N.ForEach)):
                    for part in ("start", "stop", "step", "iterable"):
                        _names(getattr(st, part, None), env)
                    inner_seen, inner = set(seen), dict(env)
                    for at in ("var", "index_var"):
                        name = getattr(st, at, None)
                        if name and name != "_":
                            inner.pop(name, None)
                            ty = st.var_ty if at == "var" else N.T_I64
                            if name in inner_seen or typed.setdefault(name, ty) != ty or (rust and name in let):
                                inner[name] = fresh(name)
                                setattr(st, at, inner[name])
                            inner_seen.add(name)
                    st.body = visit(st.body, inner_seen, inner)
                    out.append(st)
                else:
                    bodies = [f.name for f in fields(st) if f.name in ("then_body", "else_body", "body", "try_body", "catch_body", "finally_body")]
                    if isinstance(st, N.Switch):
                        for case in st.cases:
                            _names(case.values, env)
                            case.body = visit(case.body, seen, env)
                    for f in fields(st):
                        if f.name not in bodies and f.name != "cases":
                            _names(getattr(st, f.name), env)
                    for name in bodies:
                        part = getattr(st, name)
                        if name == "catch_body" and st.catch_var and st.catch_var in seen:
                            inner = {**env, st.catch_var: fresh(st.catch_var)}
                            part, st.catch_var = visit(part, seen, inner), inner[st.catch_var]
                        else:
                            part = visit(part, seen, {k: v for k, v in env.items() if name != "catch_body" or k != st.catch_var})
                        setattr(st, name, part)
                    out.append(st)
            return out

        used.update(outside, hides)
        return visit(body, {p.name for p in params} | outside | hides, {})

    for func in mod.functions:
        func.body = settle(func.params, func.body)
    for struct in mod.structs:
        for func in (*struct.methods, *struct.static_methods):
            func.body = settle(func.params, func.body, {f.name for f in struct.fields} | {c.name for c in struct.constants})
    mod.main_body = settle([], mod.main_body)
    return renamed


def reject_changed_globals(mod: N.UIRModule) -> None:
    """Functions see a copy of a global variable, so none may change it."""
    shared = {c.name for c in mod.constants}

    def check(name: str, params, body: list) -> None:
        own = {p.name for p in params} | {n.name for n in walk(body) if isinstance(n, N.Decl)}
        for n in walk(body):
            target = n.target if isinstance(n, (N.Assign, N.AugAssign)) else n.args[0] if isinstance(n, N.Intrinsic) and n.name in _STEPS and n.args else None
            if isinstance(target, N.Var) and target.name in shared - own:
                raise ValueError(f"source uses constructs this engine does not model: {name} changes the global variable {target.name}")

    for func in [*mod.functions, *(m for s in mod.structs for m in (*s.methods, *s.static_methods))]:
        check(func.name, func.params, func.body)
    read = {n.name for part in (mod.functions, mod.structs) for n in walk(part) if isinstance(n, N.Var)}
    shared &= read   # a script may change what only it uses
    check("main", (), mod.main_body)


# --- two names for one text ----------------------------------------------------------------------

def reject_identity(mod: N.UIRModule, target: str) -> None:
    """Java's ``==`` asks whether two texts or boxed numbers are the same object, which depends on how they were made."""
    same = ("java", "csharp", "javascript", "typescript")
    if mod.source_lang not in same:
        return
    if target not in same:
        for n in walk((mod.constants, mod.structs, mod.functions, mod.main_body)):
            if isinstance(n, N.Binary) and n.op in ("==", "!=", "===", "!==") and n.left.ty.kind in ("list", "dict", "bytes") and n.right.ty.kind == n.left.ty.kind:
                raise ValueError(f"source uses constructs this engine does not model: {n.op} between two lists or maps, which asks whether they are the same one")
    if mod.source_lang != "java":
        return

    def boxed(e) -> bool:
        return isinstance(e, N.MethodCall) and e.method in ("get", "getOrDefault", "remove", "getKey", "getValue") and e.receiver.ty.kind in ("list", "dict")

    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        for n in walk(part):
            if isinstance(n, N.Binary) and n.op in ("==", "!=") and not (isinstance(n.left, N.Var) and "_um_kind_" in n.left.name) and (n.left.ty == N.T_STR == n.right.ty or (boxed(n.left) and boxed(n.right))):
                raise ValueError(f"source uses constructs this engine does not model: {n.op} between two objects, which asks whether they are the same one; use equals")


# --- C's usual arithmetic conversions ------------------------------------------------------------

_COUNTS = {"list_len", "str_len", "str_utf16_len", "bytes_len", "dict_len", "str_find", "str_rfind", "list_find", "ord"}
_COUNTED = {"length", "size", "indexOf", "lastIndexOf", "compareTo", "Length", "Count", "IndexOf", "LastIndexOf", "CompareTo"}


def _int_there(e) -> bool:
    return is_count(e) or (isinstance(e, N.MethodCall) and e.method == "charAt" and e.receiver.ty == N.T_STR)


def is_count(e) -> bool:
    """A length or a place in Java or C#: an ``int`` there, held here in 64 bits."""
    if isinstance(e, N.Intrinsic):
        return e.name in _COUNTS
    if isinstance(e, (N.MethodCall, N.FieldAccess)):
        return (e.method if isinstance(e, N.MethodCall) else e.field_name) in _COUNTED and e.receiver.ty.kind in ("str", "list", "dict", "bytes")
    if isinstance(e, N.Binary):
        return e.op in ("+", "-", "*", "/", "%") and any(map(_int_there, (e.left, e.right))) and all(_int_there(x) or x.ty.kind in ("i32", "u8", "u16") for x in (e.left, e.right))
    if isinstance(e, N.Ternary):
        return any(map(is_count, (e.then_expr, e.else_expr))) and all(is_count(x) or x.ty.kind in ("i32", "u8", "u16") for x in (e.then_expr, e.else_expr))
    return isinstance(e, N.Unary) and e.op == "-" and _int_there(e.operand)


def settle_counts(mod: N.UIRModule) -> None:
    """``a.length * 1000000000`` is cut to 32 bits, as it is in Java and C#. ``a.length - 1`` cannot leave them."""
    if mod.source_lang not in ("java", "csharp"):
        return

    def small(e) -> bool:
        """Between -2^31 and 2^31 for every length that there is."""
        if isinstance(e, N.Binary):
            return ((e.op == "-" and small(e.left) and small(e.right) and not isinstance(e.right, N.Binary) and not isinstance(e.left, N.Binary))
                    or (e.op in ("+", "-", "/") and small(e.left) and isinstance(e.right, N.Lit) and 0 < e.right.value <= 4096))
        return is_count(e) and not isinstance(e, (N.Ternary, N.Unary))

    def cut(e):
        if isinstance(e, N.Binary) and is_count(e) and not small(e):
            def bare(x):   # one cut around a sum is enough
                return x.expr if e.op in ("+", "-") and isinstance(x, N.Cast) and x.ty == N.T_I32 and isinstance(x.expr, N.Binary) and x.expr.op in ("+", "-") and is_count(x.expr) else x
            e.left, e.right, e.ty = bare(e.left), bare(e.right), N.T_I64
            return N.Cast(e, N.T_I32)
        return e

    def whole(e):
        """Beside a value that was cut already."""
        if isinstance(e, N.Binary) and e.ty == N.T_I64 and e.op in ("+", "-", "*", "/", "%", "&", "|", "^") and all(x.ty.kind in ("i32", "u8", "u16") for x in (e.left, e.right)):
            e.ty = N.T_I32
        return e

    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        _rewrite(part, lambda e: whole(cut(e)))


def settle_floats(mod: N.UIRModule) -> None:
    """A whole number of Java or C# beside a decimal one, or stored as one, becomes one; and a sum of bytes is an ``int``."""
    if mod.source_lang not in ("java", "csharp", "c", "cpp"):
        return
    small = ("u8", "u16") if mod.source_lang in ("java", "csharp") else ()   # ``usual_conversions`` has those of C

    def to(e, ty):
        if e is not None and isinstance(e, N.Lit) and type(e.value) is int and ty.kind in ("i64", "u64") and e.value >= 0 and e.ty.is_int:
            return N.Lit(ty, e.value)
        if e is None or ty != N.T_F64 or not e.ty.is_int:
            return e
        return N.Lit(ty, float(e.value)) if isinstance(e, N.Lit) and type(e.value) is int and abs(e.value) < 2**53 else N.Cast(e, ty)

    def change(e):
        if isinstance(e, N.Binary) and e.op not in ("&&", "||"):
            if N.T_F64 in (e.left.ty, e.right.ty):
                e.left, e.right = to(e.left, N.T_F64), to(e.right, N.T_F64)
            elif (e.left.ty.kind in small and e.op in ("<<", ">>")) or (e.left.ty.kind in small and e.right.ty.kind in small and e.op not in _COMPARE):
                e.ty = N.T_I32
        elif isinstance(e, N.Ternary) and N.T_F64 in (e.then_expr.ty, e.else_expr.ty):
            e.then_expr, e.else_expr = to(e.then_expr, N.T_F64), to(e.else_expr, N.T_F64)
        elif isinstance(e, N.Unary) and e.op in ("-", "~") and e.operand.ty.kind in small:
            e.operand, e.ty = N.Cast(e.operand, N.T_I32), N.T_I32
        elif isinstance(e, N.ListLit):
            e.items = [to(x, e.elem_ty) for x in e.items]
        elif isinstance(e, N.DictLit):
            e.pairs = [(to(k, e.key_ty), to(v, e.val_ty)) for k, v in e.pairs]
        return e

    def items(e, ty):
        """``double[] a = {1, 2}``"""
        if isinstance(e, N.ListLit) and ty == N.t_list(N.T_F64) and all(x.ty.is_int or x.ty == N.T_F64 for x in e.items):
            e.items, e.elem_ty, e.ty = [to(x, N.T_F64) for x in e.items], N.T_F64, ty
        return to(e, ty)

    takes = {f.name: [p.ty for p in f.params] for f in mod.functions}
    of = method_params(mod)
    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        _rewrite(part, change)
    for func in [*mod.functions, *(m for s in mod.structs for m in (*s.methods, *s.static_methods)), None]:
        for n in walk(func.body if func else mod.main_body):
            if isinstance(n, N.Decl):
                n.init = items(n.init, n.ty)
            elif isinstance(n, (N.Assign, N.AugAssign)):
                n.value = items(n.value, n.target.ty)
            elif isinstance(n, N.Return) and func:
                n.value = to(n.value, func.return_ty)
            elif isinstance(n, N.Call) and n.callee in takes:
                n.args = [to(a, t) for a, t in zip(n.args, takes[n.callee])] + n.args[len(takes[n.callee]):]
            elif isinstance(n, (N.MethodCall, N.StaticCall, N.NewStruct)) and (wanted := of(n)):
                n.args = [to(a, t) for a, t in zip(n.args, [p.ty for p in wanted])] + n.args[len(wanted):]


def usual_conversions(mod: N.UIRModule, target: str) -> None:
    """C computes unsigned numbers modulo 2^32 or 2^64, and turns a signed operand beside one into it."""
    if target in ("c", "cpp", "javascript", "typescript") or (target == "java" and mod.source_lang == "csharp"):
        _shift_counts(mod)
    if mod.source_lang == "csharp":
        _csharp_conversions(mod)
    if mod.source_lang not in ("c", "cpp", "java"):
        return
    takes = {f.name: [(p.ty, p.is_ref) for p in f.params] for f in mod.functions}
    returns = {f.name: f.return_ty.kind for f in mod.functions}
    of = method_params(mod)
    counters: set[str] = set()
    wide = N.T_I64 if target in ("python", "javascript", "typescript") else N.T_U64   # those keep every digit, so the cast around it cuts
    holds = {"bool": (0, 1), "u8": (0, 8), "u16": (0, 16), "i32": (1, 31), "u32": (0, 32), "i64": (1, 63), "u64": (0, 64)}

    def known(e) -> bool:
        """Certainly not below zero."""
        return (isinstance(e, N.Lit) and isinstance(e.value, (int, bool)) and e.value >= 0) or e.ty.kind in ("u8", "u16", "u32", "u64", "bool") or length(e) or (isinstance(e, N.Var) and e.name in counters)

    def length(e) -> bool:
        return (isinstance(e, N.Intrinsic) and e.name in _LENGTHS) or (isinstance(e, N.Call) and e.callee in ("strlen", "std::size")) or (isinstance(e, N.MethodCall) and e.method in ("size", "length") and not e.args)

    def kind(e) -> str:
        """The type C gives an expression."""
        if length(e):
            return "u64"
        if isinstance(e, N.Lit):
            if type(e.value) is int and e.ty.kind in ("i64", "i32", "u8", "u16"):
                return "i32" if -2**31 <= e.value < 2**31 else "i64"
            return e.ty.kind
        if isinstance(e, N.Binary):
            if e.op in _COMPARE or e.op in ("&&", "||"):
                return "i32"
            if e.op in ("<<", ">>"):
                return promoted(e.left)
            return common(promoted(e.left), promoted(e.right))
        if isinstance(e, N.Unary):
            return "i32" if e.op == "!" else promoted(e.operand)
        if isinstance(e, N.Ternary):
            return common(promoted(e.then_expr), promoted(e.else_expr))
        if isinstance(e, N.Call) and e.callee in returns:
            return returns[e.callee]
        return e.ty.kind

    def promoted(e) -> str:
        k = kind(e)
        return "i32" if k in _SMALL else k

    def common(a: str, b: str) -> str:
        order = ("i32", "u32", "i64", "u64")
        return a if a == b else max(a, b, key=order.index) if a in order and b in order else "f64" if "f64" in (a, b) else "any"

    def to(e, ty: N.UIRType):
        if isinstance(e, N.Lit) and type(e.value) is int:
            return N.Lit(ty, e.value % (2**32 if ty == N.T_U32 else 2**64))
        return e if e.ty == ty or (known(e) and kind(e) in ("i32", "u8", "u16", "u32", ty.kind)) else N.Cast(e, ty)

    def fit(e, ty: N.UIRType):
        """An initial value, argument or result becomes the type it is given to."""
        if e is not None and e.ty == N.T_F64 and ty.is_int:
            return N.Cast(e, ty)
        if e is None or ty.kind not in holds or kind(e) not in holds:
            return e
        if ty.bits:
            value = e.value if isinstance(e, N.Lit) and type(e.value) is int else None
            if value is not None:
                return N.Lit(ty, (value + 2**(ty.bits - 1)) % 2**ty.bits - 2**(ty.bits - 1))
            fits = (0 < e.ty.bits <= ty.bits and not isinstance(e, N.Cast)) or (e.ty.kind == "u8" and ty.bits == 16) or (isinstance(e, N.Intrinsic) and e.name.startswith("c_str")) or (isinstance(e, N.Binary) and e.op in _COMPARE)
            return e if fits or e.ty == N.T_CHAR else sign_extend(N.Cast(e, N.T_I32) if e.ty.kind in ("u32", "u64", "i64") else e, ty.bits)
        (signed, bits), (s, b) = holds[ty.kind], holds[kind(e)]
        if isinstance(e, N.Lit) and type(e.value) is int and ty.kind != "bool":
            value = e.value % 2**(bits + signed)
            return e if value == e.value else N.Lit(ty, value - 2**(bits + 1) if signed and value >= 2**bits else value)
        if isinstance(e, N.Lit) or (b <= bits and (s <= signed or known(e)) and (s == signed or b < bits or known(e))) or (length(e) and bits > 30) or ty.kind == "bool":
            return e
        return N.Cast(e, ty)

    def change(e):
        if isinstance(e, N.Ternary) and (width := common(promoted(e.then_expr), promoted(e.else_expr))) in ("u32", "u64"):
            e.ty = N.T_U32 if width == "u32" else N.T_U64
            e.then_expr, e.else_expr = to(e.then_expr, e.ty), to(e.else_expr, e.ty)
            return e
        if isinstance(e, N.Call) and e.callee in takes and not e.callee.startswith("_um_"):
            e.args = [fit(a, ty) if not by_name else a for a, (ty, by_name) in zip(e.args, takes[e.callee])] + e.args[len(takes[e.callee]):]
            return e
        if isinstance(e, (N.MethodCall, N.StaticCall, N.NewStruct)) and (given := of(e)):
            e.args = [a if p.is_ref else fit(a, p.ty) for a, p in zip(e.args, given)]
            return e
        if isinstance(e, N.Unary) and e.op in ("-", "~") and (e.operand.ty.kind in _SMALL or e.operand.ty.bits) and not isinstance(e.operand, N.Lit):
            return N.Unary(e.op, N.Cast(e.operand, N.T_I32), N.T_I32)   # C computes with int
        if isinstance(e, N.Unary) and e.op in ("-", "~") and promoted(e.operand) in ("u32", "u64"):
            ty = N.T_U32 if promoted(e.operand) == "u32" else N.T_U64
            e.ty = N.T_I64 if ty == N.T_U32 or e.op == "-" else wide
            if ty == N.T_U64 and e.op == "-":
                e.operand = N.Cast(e.operand, N.T_I64)
            return N.Cast(e, ty)
        if not isinstance(e, N.Binary) or (not e.left.ty.is_int and e.left.ty != N.T_BOOL) or (not e.right.ty.is_int and e.right.ty != N.T_BOOL):
            return e
        width = promoted(e.left) if e.op in ("<<", ">>") else common(promoted(e.left), promoted(e.right))
        if width == "i32" and e.op not in _COMPARE and e.op not in ("&&", "||") and (e.ty.kind in _SMALL or e.ty.bits):
            e.left, e.ty = N.Cast(e.left, N.T_I32), N.T_I32   # C computes with int
        if width not in ("u32", "u64"):
            return e
        ty = N.T_U32 if width == "u32" else N.T_U64
        if e.op in _COMPARE:
            e.left, e.right = to(e.left, ty), to(e.right, ty)
            if any(isinstance(x, N.Cast) and x.ty == N.T_U64 for x in (e.left, e.right)):   # Rust compares two of the same type
                e.left, e.right = (N.Cast(x, ty) if x.ty == N.T_I64 and not isinstance(x, N.Lit) else x for x in (e.left, e.right))
        elif e.op in ("/", "%", "&", "|", "^"):
            e.left, e.right, e.ty = to(e.left, ty), to(e.right, ty), ty
        elif e.op == ">>":
            e.left, e.ty = to(e.left, ty), ty
        elif e.op in _RING:
            e.left = to(e.left, ty)
            if e.op != "<<":
                e.right = to(e.right, ty)
            grows = not (e.op == "+" and length(e.left) and isinstance(e.right, N.Lit) and e.right.value < 2**31)
            if grows:
                e.ty = N.T_I64 if width == "u32" else wide
                return N.Cast(e, ty)
        return e

    def spread(st):
        """``a op= b`` computed at another width than ``a`` has is written out."""
        if isinstance(st, N.AugAssign) and st.target.ty.is_int and st.value.ty == N.T_F64 and _plain(st.target):
            return N.Assign(st.target, N.Cast(N.Binary(st.op.rstrip("="), N.Cast(copy.deepcopy(st.target), N.T_F64), st.value, N.T_F64), st.target.ty))
        if mod.source_lang == "java" and isinstance(st, N.AugAssign) and st.op.rstrip("=") == ">>>" and _plain(st.target):
            return N.Assign(st.target, N.Binary(">>>", copy.deepcopy(st.target), st.value, st.target.ty))
        if mod.source_lang == "java" or not isinstance(st, N.AugAssign) or not st.target.ty.is_int or not (st.value.ty.is_int or st.value.ty == N.T_BOOL):
            return st
        op = st.op.rstrip("=")
        own = promoted(st.target)
        if not st.target.ty.bits and (op in ("<<", ">>") or common(own, promoted(st.value)) == own):
            return st
        if not _plain(st.target):
            raise ValueError("source uses constructs this engine does not model: "
                             f"{op}= between numbers of different widths, on a target that is not a plain name")
        return N.Assign(st.target, N.Binary(op, copy.deepcopy(st.target), st.value, max(st.target.ty, st.value.ty, key=lambda t: holds[t.kind][1]) if op not in ("<<", ">>") else st.target.ty))

    for func in [*mod.functions, *(m for s in mod.structs for m in (*s.methods, *s.static_methods)), None]:
        body = func.body if func else mod.main_body
        counters.clear()
        counters.update(_counters(func, body, takes))
        body = _each_statement(body, spread)
        if func:
            func.body = body
        else:
            mod.main_body = body
        if mod.source_lang == "java":
            continue
        _rewrite(body, change)
        for st in walk(body):
            if isinstance(st, N.AugAssign) and st.target.ty in (N.T_U32, N.T_U64) and st.op.rstrip("=") in ("/", "%", "&", "|", "^") and st.value.ty.is_int:
                st.value = to(st.value, st.target.ty)
            elif isinstance(st, N.Decl):
                st.init = fit(st.init, st.ty)
            elif isinstance(st, N.Assign):
                st.value = fit(st.value, st.target.ty)
            elif isinstance(st, N.Return) and func:
                st.value = fit(st.value, func.return_ty)
            elif isinstance(st, N.ForRange):
                st.start, st.stop = fit(st.start, st.var_ty), fit(st.stop, st.var_ty) if not length(st.stop) else st.stop
    if mod.source_lang == "java":
        _java_shifts(mod)


def _java_shifts(mod: N.UIRModule) -> None:
    """Java's ``>>>`` gives a signed number again."""
    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        _rewrite(part, lambda e: N.Cast(N.Binary(">>>", e.left, e.right, N.T_U64), N.T_I64) if isinstance(e, N.Binary) and e.op == ">>>" and e.left.ty == N.T_I64
                 else N.Cast(N.Binary(">>>", e.left, e.right, N.T_U32), N.T_I32) if isinstance(e, N.Binary) and e.op == ">>>" else e)


def _shift_counts(mod: N.UIRModule) -> None:
    """Java and C# use only the low bits of a shift count. C and C++ leave a larger one undefined, big JavaScript numbers have no width, and Java holds a ``uint`` in a ``long``."""
    if mod.source_lang not in ("java", "csharp"):
        return
    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        for n in walk(part):
            if isinstance(n, (N.Binary, N.AugAssign)) and n.op.rstrip("=") in ("<<", ">>", ">>>"):
                at, of = ("right", n.left) if isinstance(n, N.Binary) else ("value", n.target)
                count, most = getattr(n, at), 63 if of.ty in (N.T_I64, N.T_U64) else 31
                setattr(n, at, N.Lit(count.ty, count.value & most) if isinstance(count, N.Lit) else N.Binary("&", count, N.Lit(count.ty, most), count.ty))


def reject_null_text(mod: N.UIRModule, target: str) -> None:
    """Java joins ``null`` to a text as a word; C# as nothing, and Python not at all."""
    if mod.source_lang not in ("java", "csharp") or target == mod.source_lang:
        return

    def empty(e) -> bool:
        return (isinstance(e, N.Lit) and e.value is None) or (isinstance(e, N.Ternary) and (empty(e.then_expr) or empty(e.else_expr)))

    names, calls = set(), {f.name for f in mod.functions if any(isinstance(n, N.Return) and n.value is not None and empty(n.value) for n in walk(f.body))}
    parts = [n for part in (mod.structs, mod.functions, mod.main_body) for n in walk(part)]
    for n in parts:
        if isinstance(n, N.Decl) and n.init is not None and empty(n.init):
            names.add(n.name)
        elif isinstance(n, N.Assign) and empty(n.value):
            names.add(n.target.name if isinstance(n.target, N.Var) else getattr(n.target, "field_name", ""))

    def may_be(e) -> bool:
        return (isinstance(e, N.Var) and e.name in names) or (isinstance(e, N.FieldAccess) and e.field_name in names) or (isinstance(e, N.Call) and e.callee in calls)

    for n in parts:
        if isinstance(n, N.Binary) and n.op == "+" and n.ty == N.T_STR and (may_be(n.left) or may_be(n.right)):
            raise ValueError("source uses constructs this engine does not model: a text that may be null joined to another")


def _csharp_conversions(mod: N.UIRModule) -> None:
    """C# computes ``uint`` with ``int`` in 64 bits, but with a constant that fits in 32."""

    def constant(e) -> bool:
        return isinstance(e, N.Lit) and type(e.value) is int and 0 <= e.value < 2**32

    def change(e):
        if not isinstance(e, N.Binary) or N.T_U32 not in (e.left.ty, e.right.ty) or e.op in ("<<", ">>"):
            return e
        if all(x.ty in (N.T_U32, N.T_U16, N.T_U8) or constant(x) for x in (e.left, e.right)):
            e.left, e.right = (N.Lit(N.T_U32, x.value) if constant(x) else x for x in (e.left, e.right))
            if e.op in _RING:
                e.ty = N.T_I64
                return N.Cast(e, N.T_U32)
        elif all(x.ty.kind in ("u32", "i32", "u16", "u8") for x in (e.left, e.right)):
            e.left, e.right = N.Cast(e.left, N.T_I64), N.Cast(e.right, N.T_I64)
            e.ty = e.ty if e.op in _COMPARE else N.T_I64
        return e

    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        _rewrite(part, change)


def _plain(e) -> bool:
    """Reading it twice gives the same as reading it once."""
    if isinstance(e, N.FieldAccess):
        return _plain(e.receiver)
    if isinstance(e, N.Index):
        return _plain(e.receiver) and _plain(e.index)
    if isinstance(e, N.Cast):
        return e.expr.ty.is_int and e.ty.is_int and _plain(e.expr)
    if isinstance(e, N.Call) and e.callee.startswith("_um_key_"):   # the text of a record that is a key
        return all(map(_plain, e.args))
    return isinstance(e, (N.Var, N.Lit)) or (isinstance(e, N.Binary) and _plain(e.left) and _plain(e.right))


def _each_statement(body: list, change) -> list:
    for st in body:
        for f in fields(st):
            part = getattr(st, f.name)
            if isinstance(part, list) and part and isinstance(part[0], N.UIRStmt):
                setattr(st, f.name, _each_statement(part, change))
        if isinstance(st, N.Switch):
            for case in st.cases:
                case.body = _each_statement(case.body, change)
    return [change(st) for st in body]


def _counters(func, body: list, takes: dict[str, list]) -> set[str]:
    """Variables that start at a number from 0 on and only grow by such numbers."""
    good: dict[str, bool] = {}

    def rises(name: str, v) -> bool:
        return (isinstance(v, N.Lit) and type(v.value) is int and v.value >= 0) or (isinstance(v, N.Binary) and v.op == "+" and isinstance(v.left, N.Var) and v.left.name == name and isinstance(v.right, N.Lit) and type(v.right.value) is int and v.right.value >= 0)

    for p in func.params if func else ():
        good[p.name] = False
    for n in walk(body):
        if isinstance(n, N.Decl):
            good[n.name] = good.get(n.name, True) and n.init is not None and rises(n.name, n.init)
        elif isinstance(n, N.ForRange):
            good[n.var] = good.get(n.var, True) and rises(n.var, n.start) and (n.step is None or rises("", n.step))
        elif isinstance(n, N.ForEach):
            good[n.var] = False
        elif isinstance(n, N.Assign) and isinstance(n.target, N.Var):
            good[n.target.name] = good.get(n.target.name, True) and rises(n.target.name, n.value)
        elif isinstance(n, N.AugAssign) and isinstance(n.target, N.Var):
            good[n.target.name] = good.get(n.target.name, True) and n.op.rstrip("=") == "+" and rises("", n.value)
        elif (isinstance(n, N.Intrinsic) and n.name in ("post_dec", "pre_dec", "address_of", "addr_of", "ref")) or (isinstance(n, N.Unary) and n.op == "&"):
            for v in walk(n):
                if isinstance(v, N.Var):
                    good[v.name] = False
        elif isinstance(n, N.Call):   # which may change what it is given by reference
            for a, (_, by_name) in zip(n.args, takes.get(n.callee, ())):
                if isinstance(a, N.Var) and by_name:
                    good[a.name] = False
    return {k for k, v in good.items() if v}
