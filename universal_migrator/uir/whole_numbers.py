"""Whole numbers that outgrow their type: Python's never do and Rust stops the program, so no target may wrap them silently.

A sum, difference or product whose operands are known to be small stays as it is. Any other becomes a call to a helper that checks.
The helpers are written once here and compiled like the program's own functions."""
from __future__ import annotations

import copy

import universal_migrator.uir.nodes as N
from universal_migrator.uir.closed import _rewrite, walk
from universal_migrator.uir.source_rules import _LENGTHS, _each_statement, _plain

RANGES = {"bool": (0, 1), "u8": (0, 2**8 - 1), "u16": (0, 2**16 - 1), "i32": (-2**31, 2**31 - 1), "u32": (0, 2**32 - 1), "i64": (-2**63, 2**63 - 1), "u64": (0, 2**64 - 1)}
_NAMES = {"+": "add", "-": "sub", "*": "mul", "<<": "shl"}
_SIGNED = {
    "+": """
def _um_int_add(a: int, b: int) -> int:
    if (b > 0 and a > 9223372036854775807 - b) or (b < 0 and a < -9223372036854775807 - 1 - b):
        raise OverflowError("integer overflow")
    return a + b
""",
    "-": """
def _um_int_sub(a: int, b: int) -> int:
    if (b < 0 and a > 9223372036854775807 + b) or (b > 0 and a < -9223372036854775807 - 1 + b):
        raise OverflowError("integer overflow")
    return a - b
""",
    "*": """
def _um_int_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    least: int = -9223372036854775807 - 1
    if a == least or b == least:
        if a == 1 or b == 1:
            return least
        raise OverflowError("integer overflow")
    x: int = a if a > 0 else -a
    y: int = b if b > 0 else -b
    most: int = 9223372036854775807
    if x > most // y and not ((a > 0) != (b > 0) and x - 1 == most // y and most % y == y - 1):
        raise OverflowError("integer overflow")
    return a * b
""",
    "<<": """
def _um_int_shl(a: int, by: int) -> int:
    if by < 0:
        raise ValueError("negative shift count")
    if a == 0:
        return 0
    if by > 62 or a > (9223372036854775807 >> by) or a < -(9223372036854775807 >> by) - 1:
        raise OverflowError("integer overflow")
    return a << by
"""}
_UNSIGNED = {
    "+": """
fn _um_uint_add(a: u64, b: u64) -> u64 {
    if b > 18446744073709551615u64 - a { panic!("integer overflow"); }
    return a.wrapping_add(b);
}
""",
    "-": """
fn _um_uint_sub(a: u64, b: u64) -> u64 {
    if b > a { panic!("integer overflow"); }
    return a.wrapping_sub(b);
}
""",
    "*": """
fn _um_uint_mul(a: u64, b: u64) -> u64 {
    if a != 0u64 && b > 18446744073709551615u64 / a { panic!("integer overflow"); }
    return a.wrapping_mul(b);
}
"""}
_FIT = """
def _um_fit(value: int, least: int, most: int) -> int:
    if value < least or value > most:
        raise OverflowError("integer overflow")
    return value
"""
_SUM = """
def _um_int_sum(items: list[int]) -> int:
    total: int = 0
    for item in items:
        total = _um_int_add(total, item)
    return total
"""
_FROM_FLOAT = """
def _um_int_from_float_{0}(value: float) -> int:
    if value != value:
        return 0
    if value <= {1}.0:
        return {3}
    if value >= {4}.0:
        return {2}
    return int(value)
"""


def span(e, ranges: dict[str, tuple[int, int]]) -> tuple[int, int]:
    """The least and the greatest value an expression can have."""
    least, most = RANGES.get(e.ty.kind, RANGES["i64"])
    if isinstance(e, N.Lit):
        return (int(e.value), int(e.value)) if isinstance(e.value, int) else (least, most)
    if isinstance(e, N.Var):
        return ranges.get(e.name, (least, most))
    if isinstance(e, N.Intrinsic) and e.name in _LENGTHS:
        return 0, 2**40
    if isinstance(e, N.Cast) and e.expr.ty.kind in RANGES:
        a, b = span(e.expr, ranges)
        return (a, b) if least <= a and b <= most else (least, most)
    if isinstance(e, N.Ternary):
        (a, b), (c, d) = span(e.then_expr, ranges), span(e.else_expr, ranges)
        return min(a, c), max(b, d)
    if isinstance(e, N.Unary) and e.op == "-":
        a, b = span(e.operand, ranges)
        return -b, -a
    if isinstance(e, N.Binary) and e.left.ty.kind in RANGES and e.right.ty.kind in RANGES:
        (a, b), (c, d) = span(e.left, ranges), span(e.right, ranges)
        if e.op == "+":
            return a + c, b + d
        if e.op == "-":
            return a - d, b - c
        if e.op == "*":
            ends = [a * c, a * d, b * c, b * d]
            return min(ends), max(ends)
        if e.op == "%" and c > 0:
            return (0 if a >= 0 or e.op == "//" else 1 - d), d - 1
        if e.op in ("/", "//") and c > 0 and a >= 0:
            return 0, b
        if e.op == "&" and (c >= 0 or a >= 0):
            return 0, min(x for x, y in ((d, c), (b, a)) if y >= 0)
        if e.op == ">>" and a >= 0:
            return 0, b
        if e.op == "<<" and a >= 0 and 0 <= c <= d < 128:
            return a << c, b << d
        if e.op in ("==", "!=", "<", "<=", ">", ">=", "&&", "||", "and", "or"):
            return 0, 1
        if e.op in _NAMES:
            return -2**200, 2**200
    return least, most


def _loop_ranges(params: list, body: list) -> dict[str, tuple[int, int]]:
    """Counters of plain loops, which stay between their start and their end, if nothing else changes them."""
    found: dict[str, tuple[int, int] | None] = {p.name: None for p in params}
    for n in walk(body):
        if isinstance(n, N.ForRange):
            down = n.step is not None and not (isinstance(n.step, N.Lit) and type(n.step.value) is int and n.step.value > 0)
            start, stop = span(n.start, {}), span(n.stop, {})
            here = (stop[0], start[1]) if down and isinstance(n.step, (N.Lit, N.Unary)) else (start[0], stop[1] - (not n.inclusive)) if not down else None
            found[n.var] = None if n.var in found else here
        elif isinstance(n, (N.Decl, N.ForEach)):
            name = n.name if isinstance(n, N.Decl) else n.var
            found[name] = None
        elif isinstance(n, (N.Assign, N.AugAssign)) and isinstance(n.target, N.Var):
            found[n.target.name] = None
    return {k: v for k, v in found.items() if v}


# --- Rust: what type a number without one has ------------------------------------------------------

def loose_numbers(mod: N.UIRModule) -> dict[int, object]:
    """The declarations that leave their type to be found, and the casts that were written. Inference adds the types and casts of its own."""
    if mod.source_lang != "rust":
        return {}
    return {id(n): n for part in (mod.functions, mod.structs, mod.main_body) for n in walk(part)
            if isinstance(n, N.Cast) or (isinstance(n, N.Decl) and any(ty == N.T_ANY or (ty == N.T_I64 and not ty.bits) for ty in (n.ty, *n.ty.params)))}


_TYPES = {"u8": N.T_U8, "u16": N.T_U16, "i32": N.T_I32, "u32": N.T_U32}


class _Kinds:
    """Rust's integer types within one function. A literal takes the type of what it meets, and i32 if it meets nothing."""

    def __init__(self, mod: N.UIRModule, func, body: list, loose: dict[int, object]) -> None:
        self.loose = loose
        self.parent: dict[str, str] = {}
        self.known: dict[str, str] = {}
        self.functions = {f.name: f for f in mod.functions}
        self.structs = {s.name: s for s in mod.structs}
        self.free: set[str] = set()
        self.lists: set[str] = set()
        for n in walk(body):
            if isinstance(n, N.Decl) and id(n) in loose:
                (self.lists if n.ty.kind == "list" else self.free).add(n.name)
            elif isinstance(n, (N.ForRange, N.ForEach)):
                self.free.add(n.var)
        self.settling = False
        for n in walk(body):
            self.meet(n, func)
        self.settling = True   # every name has its type now; the numbers beside them take it
        for n in walk(body):
            self.meet(n, func)

    def give(self, e, kind: str) -> None:
        """``1 << 40`` for a ``u64`` is computed as one."""
        if self.of(e) is not None or kind not in RANGES or kind == "bool":
            return
        if isinstance(e, N.Binary):
            self.give(e.left, kind)
            if e.op not in ("<<", ">>"):
                self.give(e.right, kind)
        elif isinstance(e, N.Unary):
            self.give(e.operand, kind)
        elif isinstance(e, N.Ternary):
            self.give(e.then_expr, kind)
            self.give(e.else_expr, kind)
        elif isinstance(e, N.Intrinsic):
            for a in e.args:
                self.give(a, kind)
        e.sure = kind

    def pair(self, a, b):
        """Two expressions of one type. ``a`` may be the name of the type."""
        x, y = (e if isinstance(e, str) else self.of(e) for e in (a, b))
        found = self.join(x, y)
        if self.settling and found is not None:
            kind = found[1:] if found[0] == "=" else self.known.get(self.root(found), "=i32")[1:]
            for e in (a, b):
                if not isinstance(e, str):
                    self.give(e, kind)
        return found

    def root(self, name: str) -> str:
        while (up := self.parent.get(name, name)) != name:
            name = up
        return name

    def join(self, a, b):
        """Both have one type. Each is None for a bare literal, ``=kind`` or the name of a variable."""
        if a is None or b is None:
            return a or b
        if a[0] == "=" or b[0] == "=":
            if a[0] == "=" == b[0]:
                return a
            name, kind = (b, a) if a[0] == "=" else (a, b)
            self.known.setdefault(self.root(name), kind)
            return kind
        a, b = self.root(a), self.root(b)
        if a != b:
            self.parent[b] = a
            if b in self.known:
                self.known.setdefault(a, self.known[b])
        return a

    def of(self, e):
        if hasattr(e, "sure"):
            return f"={e.sure}"
        if isinstance(e, N.Lit):
            return None if e.ty == N.T_I64 and not e.ty.bits else f"={e.ty.kind}"
        if isinstance(e, N.Cast) and id(e) not in self.loose and e.ty.is_int and e.expr.ty.is_int:
            return self.join(f"={e.ty.kind}", self.of(e.expr))
        if isinstance(e, N.Var) and e.name in self.free:
            return e.name
        if isinstance(e, N.Index) and isinstance(e.receiver, N.Var) and e.receiver.name in self.lists:
            return f"{e.receiver.name}[]"
        if isinstance(e, N.Binary) and e.left.ty.is_int:
            if e.op in ("+", "-", "*", "/", "%", "&", "|", "^"):
                return self.join(self.of(e.left), self.of(e.right))
            if e.op in ("<<", ">>"):
                return self.of(e.left)
        if isinstance(e, N.Unary) and e.op in ("-", "~"):
            return self.of(e.operand)
        if isinstance(e, N.Ternary):
            return self.join(self.of(e.then_expr), self.of(e.else_expr))
        if isinstance(e, N.Intrinsic) and e.name in ("min", "max", "abs") and e.args:
            kind = self.of(e.args[0])
            for a in e.args[1:]:
                kind = self.join(kind, self.of(a))
            return kind
        return f"={e.ty.kind}"

    def meet(self, n, func) -> None:
        if isinstance(n, N.Decl) and n.init is not None:
            if n.ty.kind == "list":
                for item in n.init.items if isinstance(n.init, N.ListLit) else ():
                    self.pair(f"{n.name}[]" if n.name in self.lists else f"={n.ty.params[0].kind}", item)
            else:
                self.pair(n.name if n.name in self.free else f"={n.ty.kind}", n.init)
        elif isinstance(n, (N.Assign, N.AugAssign)) and not (isinstance(n, N.AugAssign) and n.op.rstrip("=") in ("<<", ">>")):
            self.pair(n.target, n.value)
        elif isinstance(n, N.Binary):
            if n.op in ("==", "!=", "<", "<=", ">", ">=") and n.left.ty.is_int:
                self.pair(n.left, n.right)
            elif n.op in ("+", "-", "*", "/", "%", "&", "|", "^") and n.left.ty.is_int:
                self.pair(n.left, n.right)
            else:
                self.of(n)
        elif isinstance(n, N.Cast) and id(n) not in self.loose and n.ty.is_int and n.expr.ty.is_int:
            self.pair(f"={n.ty.kind}", n.expr)
        elif isinstance(n, N.ForRange):
            self.pair(self.pair(n.var, n.start) or n.var, n.stop)
        elif isinstance(n, N.ForEach):
            of = n.iterable
            self.join(n.var, f"{of.name}[]" if isinstance(of, N.Var) and of.name in self.lists else f"={of.ty.params[0].kind}" if of.ty.kind == "list" and of.ty.params else "=i64")
        elif isinstance(n, N.Return) and n.value is not None and func:
            self.pair(f"={func.return_ty.kind}", n.value)
        elif isinstance(n, N.Intrinsic) and n.name == "list_push" and isinstance(n.args[0], N.Var) and n.args[0].name in self.lists:
            self.pair(f"{n.args[0].name}[]", n.args[1])
        elif isinstance(n, (N.Call, N.NewStruct)):
            wanted = [p.ty for p in self.functions[n.callee].params] if isinstance(n, N.Call) and n.callee in self.functions else [f.ty for f in self.structs[n.struct_name].fields] if isinstance(n, N.NewStruct) and n.struct_name in self.structs else []
            for a, ty in zip(n.args, wanted):
                if isinstance(a, N.Var) and a.name in self.lists and ty.params:
                    self.join(f"{a.name}[]", f"={ty.params[0].kind}")
                elif ty.is_int:
                    self.pair(f"={ty.kind}", a)

    def kind(self, e) -> str:
        found = self.of(e)
        if found is None:
            return "i32"
        return found[1:] if found[0] == "=" else self.known.get(self.root(found), "=i32")[1:]


# --- the pass --------------------------------------------------------------------------------------

def check_whole_numbers(mod: N.UIRModule, target: str, loose: dict[int, object]) -> None:
    """Whole numbers of Python and Rust programs stop the program where they no longer fit."""
    source = mod.source_lang
    helpers: dict[str, str] = {}
    unsigned: dict[str, str] = {}

    def call(name: str, text: str, args: list, into: dict = helpers, ty: N.UIRType = N.T_I64):
        into[name] = text
        return N.Call(name, args, ty)

    def signed(op: str, args: list):
        return call(f"_um_int_{_NAMES[op]}", _SIGNED[op], args)

    def wide(e, ty: N.UIRType = N.T_I64):
        return e if e.ty == ty else N.Lit(ty, e.value) if isinstance(e, N.Lit) and type(e.value) is int else N.Cast(e, ty)

    if source in ("java", "rust") and target != source:
        def saturate(e):
            if isinstance(e, N.Cast) and e.expr.ty == N.T_F64 and not isinstance(e.expr, N.Cast):
                if e.ty.kind == "u64" and target == "java":
                    return N.Intrinsic("f64_to_u64", [e.expr], N.T_U64)
                if e.ty.kind in ("u8", "u16", "i32", "u32", "i64"):
                    least, most = RANGES[e.ty.kind]
                    text = _FROM_FLOAT.format(e.ty.kind, least, most, "-9223372036854775807 - 1" if e.ty.kind == "i64" else least, 2**63 if e.ty.kind == "i64" else most)
                    return wide(call(f"_um_int_from_float_{e.ty.kind}", text, [e.expr]), e.ty)
            return e

        for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
            _rewrite(part, saturate)

    if source == "python":   # the sign of what is left over, also where the type was only found late
        numbers = ("i64", "i32", "bool", "f64")

        def left_over(e):
            if isinstance(e, N.Binary) and e.op == "%" and e.left.ty.kind in numbers and e.right.ty.kind in numbers:
                return N.Intrinsic("fmod_py", [e.left, e.right], N.T_F64 if N.T_F64 in (e.left.ty, e.right.ty) else N.T_I64)
            if isinstance(e, N.Binary) and e.op == "%" and target != "python" and N.T_ANY in (e.left.ty, e.right.ty) and N.T_STR not in (e.left.ty, e.right.ty):
                raise ValueError("source uses constructs this engine does not model: % of a value whose type is not known")
            return e

        def step(st):
            if isinstance(st, N.AugAssign) and st.op.rstrip("=") == "%" and st.target.ty.kind in numbers and st.value.ty.kind in numbers:
                if any(isinstance(n, (N.Call, N.MethodCall, N.StaticCall, N.Intrinsic)) for n in walk(st.target)):
                    raise ValueError("source uses constructs this engine does not model: %= on a target that is worked out by a call")
                return N.Assign(st.target, N.Binary("%", copy.deepcopy(st.target), st.value, st.target.ty))
            return st

        for func in [*mod.functions, *(m for s in mod.structs for m in (*s.methods, *s.static_methods))]:
            func.body = _each_statement(func.body, step)
        mod.main_body = _each_statement(mod.main_body, step)
        for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
            _rewrite(part, left_over)

    if source == "rust" or (source == "python" and target in ("c", "cpp", "java", "csharp", "rust")):
        own = {"cpp": ("+", "*", "-"), "rust": ("+", "*", "-")}.get(target, ()) if source == "python" else ()   # what the emitter checks itself
        for func in [*mod.functions, *(m for s in mod.structs for m in (*s.methods, *s.static_methods)), None]:
            body = func.body if func else mod.main_body
            kinds = _Kinds(mod, func, body, loose) if source == "rust" else None
            kind = kinds.kind if kinds else lambda e: "i64"

            def spread(st):
                op = st.op.rstrip("=") if isinstance(st, N.AugAssign) else ""
                if op not in _NAMES or op in own or not st.target.ty.is_int or not st.value.ty.is_int:
                    return st
                if not _plain(st.target):
                    raise ValueError(f"source uses constructs this engine does not model: {op}= on a target that is not a plain name")
                return N.Assign(st.target, N.Binary(op, copy.deepcopy(st.target), st.value, st.target.ty))

            body = _each_statement(body, spread)
            ranges = _loop_ranges(func.params if func else [], body)

            def change(e, kind=kind, ranges=ranges):
                if isinstance(e, N.Intrinsic) and e.name in ("list_sum", "sum") and source == "python" and e.ty == N.T_I64 and len(e.args) == 1:
                    helpers["_um_int_add"] = _SIGNED["+"]
                    return call("_um_int_sum", _SUM, e.args)
                if isinstance(e, N.Unary) and e.op == "-" and e.operand.ty.is_int and not isinstance(e.operand, N.Lit):
                    e = N.Binary("-", N.Lit(e.operand.ty, 0), e.operand, e.ty)
                    negated = True
                else:
                    negated = False
                if source == "rust" and isinstance(e, N.Unary) and e.op == "~" and (k := kind(e)) in ("u8", "u16", "u32"):
                    return wide(N.Binary("^", wide(e.operand), N.Lit(N.T_I64, RANGES[k][1]), N.T_I64), _TYPES[k])
                if not isinstance(e, N.Binary) or e.op not in _NAMES or not e.left.ty.is_int or not e.right.ty.is_int:
                    return e
                if e.op in own and not negated:
                    return e
                k = kind(e)
                if k not in RANGES or k == "bool":
                    return e
                least, most = span(e, ranges)
                if RANGES[k][0] <= least and most <= RANGES[k][1]:
                    return N.Unary("-", e.right, e.ty) if negated else e
                if source == "rust" and e.op == "<<":   # bits that leave the type are lost
                    return e if k in ("i64", "u64") else N.Cast(N.Binary("<<", wide(e.left), e.right, N.T_I64), {"u8": N.T_U8, "u16": N.T_U16, "i32": N.T_I32, "u32": N.T_U32}[k])
                if k == "u64":
                    return call(f"_um_uint_{_NAMES[e.op]}", _UNSIGNED[e.op], [wide(e.left, N.T_U64), wide(e.right, N.T_U64)], unsigned, N.T_U64)
                if k == "i64":
                    return wide(signed(e.op, [wide(e.left), wide(e.right)]), e.ty)
                sure = N.Binary(e.op, wide(e.left), wide(e.right), N.T_I64)
                return wide(call("_um_fit", _FIT, [sure, *(N.Lit(N.T_I64, x) for x in RANGES[k])]), e.ty)

            _rewrite(body, change)
            if kinds:   # Rust: ``(a.min(x), y)`` for i32 ``a`` where the types of ``x`` and ``y`` were left open: those are held as i64
                for n in walk(body):
                    if isinstance(n, N.NewStruct) and n.struct_name in kinds.structs:
                        wanted = [f.ty for f in kinds.structs[n.struct_name].fields]
                    elif isinstance(n, N.Intrinsic) and n.name in ("min", "max"):
                        wanted = [n.ty] * len(n.args)
                    else:
                        continue
                    for i, (a, ty) in enumerate(zip(n.args, wanted, strict=False)):
                        if N.T_I64.kind != getattr(a, "ty", ty).kind or ty.kind not in ("u8", "u16", "i32", "u32"):
                            continue
                        if isinstance(a, N.Lit) and RANGES[ty.kind][0] <= a.value <= RANGES[ty.kind][1]:
                            n.args[i] = N.Lit(ty, a.value)
                        else:
                            n.args[i] = wide(call("_um_fit", _FIT, [a, *(N.Lit(N.T_I64, x) for x in RANGES[ty.kind])]), ty)
            if func:
                func.body = body
            else:
                mod.main_body = body

    if source == "java":   # the least number divided by -1 is itself again
        def divide(e):
            if target == "c" and isinstance(e, N.Intrinsic) and e.name == "abs" and e.ty == N.T_I32:   # C's works on 64 bits
                return N.Cast(N.Cast(e, N.T_I64), N.T_I32)
            if isinstance(e, N.Binary) and e.op == "/" and e.left.ty == N.T_I32 == e.right.ty and not (isinstance(e.right, N.Lit) and e.right.value != -1):
                return N.Cast(N.Binary("/", N.Cast(e.left, N.T_I64), e.right, N.T_I64), N.T_I32)
            return e

        for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
            _rewrite(part, divide)

    from universal_migrator.uir.classes import _stop
    from universal_migrator.uir.frontends import parse_to_uir
    from universal_migrator.uir.typecheck import infer_types

    for texts, lang in ((helpers, "python"), (unsigned, "rust")):
        if texts:
            made = parse_to_uir("".join(texts.values()), lang)
            infer_types(made)
            if source == "python":   # Python has no such error, so no handler of the program may take it
                for n in walk(made.functions):
                    for key in ("body", "then_body", "else_body"):
                        if isinstance(part := getattr(n, key, None), list):
                            setattr(n, key, [x for st in part for x in ([*_stop("integer overflow"), N.Return(N.Lit(N.T_I64, 0))] if isinstance(st, N.Throw) else [st])])
            mod.functions[:0] = [f for f in made.functions if f.name not in {g.name for g in mod.functions}]
