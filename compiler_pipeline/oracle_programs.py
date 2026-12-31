"""Random programs for the oracle: making them, writing them in each language, shrinking them."""
from __future__ import annotations

import random
from dataclasses import dataclass, fields, replace
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

ALL_LANGS = ("python", "c", "cpp", "java", "rust", "csharp", "javascript", "typescript")
_CMP_OPS = ("==", "!=", "<", "<=", ">", ">=")
_SAFE_DIVISORS = (2, 3, 5, 7, -2, -3, -5, -7)
_SAFE_MASKS = (1, 3, 7, 15, 31, 63)
_SAFE_SHIFTS = (0, 1, 2, 3)
# Adversarial edge-case constants modeled on real cross-language bugs (validation/probes/FINDINGS.md).
ADVERSARIAL_INTS = (
    0,
    -1,
    1,
    -2147483648,            # i32::MIN
    2147483647,             # i32::MAX
    -9223372036854775808,   # i64::MIN
    9223372036854775807,    # i64::MAX
    16777216,               # 2^24 (f32 precision boundary)
)
ADVERSARIAL_SHIFTS = (0, 1, 31, 32, 63)
ADVERSARIAL_DIVISORS = (2, 3, -1, -2, 0)


@dataclass(frozen=True, slots=True)
class OExpr:
    pass


@dataclass(frozen=True, slots=True)
class OInt(OExpr):
    value: int


@dataclass(frozen=True, slots=True)
class OVar(OExpr):
    name: str


@dataclass(frozen=True, slots=True)
class OBool(OExpr):
    value: bool


@dataclass(frozen=True, slots=True)
class OUnary(OExpr):
    op: str  # "-", "!"
    operand: OExpr


@dataclass(frozen=True, slots=True)
class OBinary(OExpr):
    op: str  # "+", "-", "*", "/", "%", "&", "|", "^", "<<", ">>", "&&", "||", cmp
    left: OExpr
    right: OExpr


@dataclass(frozen=True, slots=True)
class OTernary(OExpr):
    cond: OExpr
    then_expr: OExpr
    else_expr: OExpr


@dataclass(frozen=True, slots=True)
class OCall(OExpr):
    callee: str
    args: tuple[OExpr, ...]


@dataclass(frozen=True, slots=True)
class OStmt:
    pass


@dataclass(frozen=True, slots=True)
class ODecl(OStmt):
    name: str
    value: OExpr


@dataclass(frozen=True, slots=True)
class OAssign(OStmt):
    name: str
    value: OExpr


@dataclass(frozen=True, slots=True)
class OAugAssign(OStmt):
    name: str
    op: str  # "+", "-", "*"
    value: OExpr


@dataclass(frozen=True, slots=True)
class OIf(OStmt):
    cond: OExpr
    then_body: tuple[OStmt, ...]
    else_body: tuple[OStmt, ...]


@dataclass(frozen=True, slots=True)
class OWhile(OStmt):
    counter: str
    limit: int
    body: tuple[OStmt, ...]


@dataclass(frozen=True, slots=True)
class OForRange(OStmt):
    var: str
    start: int
    stop: int
    step: int
    body: tuple[OStmt, ...]


@dataclass(frozen=True, slots=True)
class OBreak(OStmt):
    pass


@dataclass(frozen=True, slots=True)
class OContinue(OStmt):
    pass


@dataclass(frozen=True, slots=True)
class OPrint(OStmt):
    value: OExpr


@dataclass(frozen=True, slots=True)
class OracleFunc:
    name: str
    params: tuple[str, ...]
    body: tuple[OStmt, ...]
    ret: OExpr


@dataclass(frozen=True, slots=True)
class OracleProgram:
    funcs: tuple[OracleFunc, ...]
    main_stmts: tuple[OStmt, ...]
    seed: int = 0


def _est_bound(expr: OExpr, bounds: dict[str, int]) -> int:
    if isinstance(expr, OInt):
        return abs(expr.value)
    if isinstance(expr, OVar):
        return bounds.get(expr.name, 40)
    if isinstance(expr, OUnary):
        return _est_bound(expr.operand, bounds)
    if isinstance(expr, OBinary):
        lb = _est_bound(expr.left, bounds)
        rb = _est_bound(expr.right, bounds)
        if expr.op in ("+", "-"):
            return lb + rb
        if expr.op == "*":
            return lb * rb
        if expr.op in ("/", "%"):
            return max(lb, rb)
        if expr.op in ("&", "|", "^"):
            return max(lb, rb, 63)
        if expr.op == "<<":
            return lb * (1 << min(rb, 3))
        if expr.op == ">>":
            return lb
        return 1
    if isinstance(expr, OTernary):
        return max(_est_bound(expr.then_expr, bounds), _est_bound(expr.else_expr, bounds))
    if isinstance(expr, OCall):
        return 1000
    return 1


def generate_program(
    seed: int,
    lang: str = "python",
    *,
    complexity: int = 2,
    adversarial: bool = False,
) -> OracleProgram:
    """Generate a deterministic scalar/control-flow program.

    Default ``adversarial=False`` preserves UB-free, deterministic generation for
    existing tests. Passing ``adversarial=True`` injects boundary integers
    (``i32::MIN/MAX``, ``i64::MIN/MAX``), shift-by-width (``<< 31``, ``<< 32``,
    ``>> 63``), and hazardous divisors (``-1``, ``0``).
    """
    if lang not in ALL_LANGS:
        raise ValueError(f"unsupported language: {lang!r}")
    rng = random.Random(f"{seed}:adv" if adversarial else seed)
    complexity = max(1, min(4, complexity))
    name_seq = 0
    divisors = ADVERSARIAL_DIVISORS if adversarial else _SAFE_DIVISORS
    shifts = ADVERSARIAL_SHIFTS if adversarial else _SAFE_SHIFTS

    def fresh(prefix: str) -> str:
        nonlocal name_seq
        name_seq += 1
        return f"{prefix}{name_seq}"

    def gen_int(
        vars_list: list[str],
        bounds: dict[str, int],
        funcs: list[OracleFunc],
        depth: int,
        *,
        in_loop: bool = False,
    ) -> OExpr:
        if depth <= 0 or (vars_list and rng.random() < 0.25):
            if vars_list and rng.random() < 0.6:
                return OVar(rng.choice(vars_list))
            if adversarial and rng.random() < 0.45:
                return OInt(rng.choice(ADVERSARIAL_INTS))
            return OInt(rng.randint(-40, 40))

        choice = rng.random()
        if funcs and choice < 0.14:
            fn = rng.choice(funcs)
            args = tuple(gen_int(vars_list, bounds, funcs, depth - 1, in_loop=in_loop) for _ in fn.params)
            return OCall(fn.name, args)
        if choice < 0.24:
            return OUnary("-", gen_int(vars_list, bounds, funcs, depth - 1, in_loop=in_loop))
        if choice < 0.36:
            c = gen_cond(vars_list, bounds, funcs, depth - 1, in_loop=in_loop)
            t = gen_int(vars_list, bounds, funcs, depth - 1, in_loop=in_loop)
            e = gen_int(vars_list, bounds, funcs, depth - 1, in_loop=in_loop)
            return OTernary(c, t, e)
        if choice < 0.48:
            # Guarded division in safe mode; includes -1 and 0 in adversarial mode.
            lhs = gen_int(vars_list, bounds, funcs, depth - 1, in_loop=in_loop)
            d = rng.choice(divisors)
            op = rng.choice(("/", "%"))
            return OBinary(op, lhs, OInt(d))
        if choice < 0.60:
            # Small shifts in safe mode; shift-by-width (31, 32, 63) in adversarial mode.
            if adversarial and rng.random() < 0.5:
                lhs = gen_int(vars_list, bounds, funcs, depth - 1, in_loop=in_loop)
                return OBinary(rng.choice(("<<", ">>")), lhs, OInt(rng.choice(shifts)))
            lhs = OBinary("&", gen_int(vars_list, bounds, funcs, depth - 1, in_loop=in_loop), OInt(rng.choice(_SAFE_MASKS)))
            if rng.random() < 0.4:
                return OBinary(rng.choice(("<<", ">>")), lhs, OInt(rng.choice(shifts)))
            rhs = OBinary("&", gen_int(vars_list, bounds, funcs, depth - 1, in_loop=in_loop), OInt(rng.choice(_SAFE_MASKS)))
            return OBinary(rng.choice(("&", "|", "^")), lhs, rhs)

        lhs = gen_int(vars_list, bounds, funcs, depth - 1, in_loop=in_loop)
        rhs = gen_int(vars_list, bounds, funcs, depth - 1, in_loop=in_loop)
        lb = _est_bound(lhs, bounds)
        rb = _est_bound(rhs, bounds)
        # Avoid repeated multiplication inside loops in safe mode (prevents i64 overflow UB).
        if not (in_loop and not adversarial) and lb * rb < 200_000 and rng.random() < 0.35:
            return OBinary("*", lhs, rhs)
        if lb + rb < 10_000_000:
            return OBinary(rng.choice(("+", "-")), lhs, rhs)
        return OBinary("/", lhs, OInt(rng.choice(divisors)))

    def gen_cond(
        vars_list: list[str],
        bounds: dict[str, int],
        funcs: list[OracleFunc],
        depth: int,
        *,
        in_loop: bool = False,
    ) -> OExpr:
        if depth <= 0 or rng.random() < 0.55:
            lhs = gen_int(vars_list, bounds, funcs, max(0, depth - 1), in_loop=in_loop)
            rhs = gen_int(vars_list, bounds, funcs, max(0, depth - 1), in_loop=in_loop)
            return OBinary(rng.choice(_CMP_OPS), lhs, rhs)
        r = rng.random()
        if r < 0.25:
            return OUnary("!", gen_cond(vars_list, bounds, funcs, depth - 1, in_loop=in_loop))
        lhs = gen_cond(vars_list, bounds, funcs, depth - 1, in_loop=in_loop)
        rhs = gen_cond(vars_list, bounds, funcs, depth - 1, in_loop=in_loop)
        return OBinary(rng.choice(("&&", "||")), lhs, rhs)

    def gen_stmts(
        count: int,
        vars_list: list[str],
        bounds: dict[str, int],
        funcs: list[OracleFunc],
        *,
        in_loop: bool,
        allow_control: bool,
        allow_print: bool,
        depth: int,
        immutable_vars: frozenset[str] = frozenset(),
    ) -> list[OStmt]:
        out: list[OStmt] = []
        for _ in range(count):
            roll = rng.random()
            mutable_vars = [v for v in vars_list if v not in immutable_vars]
            if mutable_vars and roll < 0.28:
                target = rng.choice(mutable_vars)
                if rng.random() < 0.45 and bounds.get(target, 0) < 50_000:
                    val = OInt(rng.randint(-12, 12))
                    op = rng.choice(("+", "-"))
                    out.append(OAugAssign(target, op, val))
                    bounds[target] = bounds.get(target, 40) + 12
                else:
                    val = gen_int(vars_list, bounds, funcs, min(2, depth), in_loop=in_loop)
                    out.append(OAssign(target, val))
                    bounds[target] = min(1_000_000, _est_bound(val, bounds))
            elif allow_control and depth > 0 and roll < 0.50:
                cond = gen_cond(vars_list, bounds, funcs, 1 + complexity, in_loop=in_loop)  # deep enough for (a && b) || !(c && d)
                tb = gen_stmts(rng.randint(1, 2), list(vars_list), dict(bounds), funcs,
                               in_loop=in_loop, allow_control=depth > 1, allow_print=allow_print,
                               depth=depth - 1, immutable_vars=immutable_vars)
                eb = gen_stmts(rng.randint(0, 2), list(vars_list), dict(bounds), funcs,
                               in_loop=in_loop, allow_control=depth > 1, allow_print=allow_print,
                               depth=depth - 1, immutable_vars=immutable_vars)
                out.append(OIf(cond, tuple(tb), tuple(eb)))
            elif allow_control and not in_loop and depth > 0 and roll < 0.68:
                if rng.random() < 0.5:
                    # Strictly monotonic bounded while loop
                    ctr = fresh("w")
                    lim = rng.randint(1, 4)
                    body = gen_stmts(rng.randint(1, 2), list(vars_list), dict(bounds), funcs,
                                     in_loop=True, allow_control=False, allow_print=allow_print,
                                     depth=depth - 1, immutable_vars=immutable_vars)
                    out.append(OWhile(ctr, lim, tuple(body)))
                else:
                    # Bounded for-range (both positive and negative steps; loop var is read-only inside body).
                    lv = fresh("i")
                    if rng.random() < 0.45:
                        start = rng.randint(3, 7)
                        stop = rng.randint(-1, 2)
                        step = rng.choice((-1, -2))
                    else:
                        start = rng.randint(0, 2)
                        stop = rng.randint(3, 7)
                        step = rng.choice((1, 2))
                    inner_vars = [*vars_list, lv]
                    inner_bounds = {**bounds, lv: max(abs(start), abs(stop))}
                    body = gen_stmts(rng.randint(1, 2), inner_vars, inner_bounds, funcs,
                                     in_loop=True, allow_control=False, allow_print=allow_print,
                                     depth=depth - 1, immutable_vars=immutable_vars | {lv})
                    out.append(OForRange(lv, start, stop, step, tuple(body)))
            elif in_loop and vars_list and roll < 0.80:
                cond = gen_cond(vars_list, bounds, funcs, complexity, in_loop=in_loop)
                ctrl: OStmt = OBreak() if rng.random() < 0.5 else OContinue()
                out.append(OIf(cond, (ctrl,), ()))
            elif allow_print and vars_list and roll < 0.90:
                out.append(OPrint(OVar(rng.choice(vars_list))))
            else:
                v = fresh("v")
                val = gen_int(vars_list, bounds, funcs, min(2, depth), in_loop=in_loop)
                out.append(ODecl(v, val))
                vars_list.append(v)
                bounds[v] = min(1_000_000, _est_bound(val, bounds))
        return out

    # Helper functions (0..2, strictly acyclic: each can only call earlier ones)
    funcs: list[OracleFunc] = []
    n_funcs = rng.randint(0, min(2, complexity))
    for _ in range(n_funcs):
        fname = fresh("fn")
        n_params = rng.randint(1, 3)
        params = tuple(fresh("p") for _ in range(n_params))
        p_vars = list(params)
        p_bounds = {p: 50 for p in params}
        body = gen_stmts(rng.randint(1, 2 + complexity), p_vars, p_bounds, list(funcs),
                         in_loop=False, allow_control=True, allow_print=False, depth=min(2, complexity))
        ret = gen_int(p_vars, p_bounds, list(funcs), 1)
        funcs.append(OracleFunc(fname, params, tuple(body), ret))

    # Main statements with guaranteed observable output
    m_vars: list[str] = []
    m_bounds: dict[str, int] = {}
    init_count = rng.randint(1, 2)
    main_stmts: list[OStmt] = []
    for _ in range(init_count):
        v = fresh("v")
        val = OInt(rng.randint(-30, 30))
        main_stmts.append(ODecl(v, val))
        m_vars.append(v)
        m_bounds[v] = abs(val.value)
    main_stmts.extend(gen_stmts(rng.randint(2, 3 + complexity), m_vars, m_bounds, funcs,
                                in_loop=False, allow_control=True, allow_print=True, depth=min(2, complexity)))
    # Always print final values of top-level vars so every program has deterministic output
    for v in m_vars[:3]:
        main_stmts.append(OPrint(OVar(v)))

    return OracleProgram(tuple(funcs), tuple(main_stmts), seed=seed)


def _constant(e: Any) -> bool:
    if isinstance(e, (OVar, OCall)):
        return False
    return all(_constant(x) for x in (getattr(e, f.name) for f in fields(e)) if not isinstance(x, (str, int, bool)))


def _render_expr(e: OExpr, lang: str) -> str:
    if isinstance(e, OInt):
        if e.value == -9223372036854775808:
            return {
                "c": "INT64_MIN",
                "cpp": "INT64_MIN",
                "java": "Long.MIN_VALUE",
                "rust": "i64::MIN",
                "csharp": "long.MinValue",
            }.get(lang, str(e.value))
        if e.value == 9223372036854775807:
            return {
                "c": "INT64_MAX",
                "cpp": "INT64_MAX",
                "java": "Long.MAX_VALUE",
                "rust": "i64::MAX",
                "csharp": "long.MaxValue",
            }.get(lang, str(e.value))
        if abs(e.value) > 2147483647:
            if lang == "java":
                return f"({e.value}L)" if e.value < 0 else f"{e.value}L"
            if lang in ("c", "cpp"):
                return f"({e.value}LL)" if e.value < 0 else f"{e.value}LL"
            if lang == "rust":
                return f"({e.value}i64)" if e.value < 0 else f"{e.value}i64"
        return f"({e.value})" if e.value < 0 else str(e.value)
    if isinstance(e, OBool):
        return ("True" if e.value else "False") if lang == "python" else ("true" if e.value else "false")
    if isinstance(e, OVar):
        return e.name
    if isinstance(e, OUnary):
        inner = _render_expr(e.operand, lang)
        if e.op == "!":
            return f"(not {inner})" if lang == "python" else f"(!{inner})"
        return f"(-K({inner}))" if lang == "csharp" and _constant(e.operand) and not isinstance(e.operand, OInt) else f"(-{inner})"
    if isinstance(e, OBinary):
        ls = _render_expr(e.left, lang)
        rs = _render_expr(e.right, lang)
        if lang == "csharp" and e.op in ("/", "%") and _constant(e.right):   # csc rejects a constant that divides by zero
            rs = f"K({rs})"
        if lang == "csharp" and e.op in ("+", "-", "*") and _constant(e):   # or that overflows
            ls = f"K({ls})"
        if e.op == "&&":
            return f"({ls} and {rs})" if lang == "python" else f"({ls} && {rs})"
        if e.op == "||":
            return f"({ls} or {rs})" if lang == "python" else f"({ls} || {rs})"
        if e.op == "/":
            if lang == "python":
                return f"({ls} // {rs})"
            if lang in ("javascript", "typescript"):
                return f"Math.trunc(({ls}) / ({rs}))"
            return f"({ls} / {rs})"
        if e.op in ("==", "!=") and lang in ("javascript", "typescript"):
            if lang == "typescript":
                return f"(({ls} as number) {e.op}= ({rs} as number))"
            return f"({ls} {e.op}= {rs})"
        return f"({ls} {e.op} {rs})"
    if isinstance(e, OTernary):
        cs = _render_expr(e.cond, lang)
        ts = _render_expr(e.then_expr, lang)
        es = _render_expr(e.else_expr, lang)
        if lang == "python":
            return f"({ts} if {cs} else {es})"
        if lang == "rust":
            return f"(if {cs} {{ {ts} }} else {{ {es} }})"
        return f"({cs} ? {ts} : {es})"
    if isinstance(e, OCall):
        args_s = ", ".join(_render_expr(a, lang) for a in e.args)
        return f"{e.callee}({args_s})"
    raise TypeError(f"unknown OExpr: {type(e)!r}")


def _render_stmt(st: OStmt, lang: str, indent: int, *, in_while_ctr: str | None = None) -> list[str]:
    pad = "    " * indent
    if isinstance(st, ODecl):
        vs = _render_expr(st.value, lang)
        if lang == "python":
            return [f"{pad}{st.name} = {vs}"]
        if lang == "c":
            return [f"{pad}int64_t {st.name} = {vs};"]
        if lang == "cpp":
            return [f"{pad}int64_t {st.name} = {vs};"]
        if lang == "java":
            return [f"{pad}long {st.name} = {vs};"]
        if lang == "rust":
            return [f"{pad}let mut {st.name}: i64 = {vs};"]
        if lang == "csharp":
            return [f"{pad}long {st.name} = {vs};"]
        if lang == "javascript":
            return [f"{pad}let {st.name} = {vs};"]
        if lang == "typescript":
            return [f"{pad}let {st.name}: number = {vs};"]
    if isinstance(st, OAssign):
        vs = _render_expr(st.value, lang)
        return [f"{pad}{st.name} = {vs}" if lang == "python" else f"{pad}{st.name} = {vs};"]
    if isinstance(st, OAugAssign):
        vs = _render_expr(st.value, lang)
        return [f"{pad}{st.name} {st.op}= {vs}" if lang == "python" else f"{pad}{st.name} {st.op}= {vs};"]
    if isinstance(st, OBreak):
        return [f"{pad}break" if lang == "python" else f"{pad}break;"]
    if isinstance(st, OContinue):
        return [f"{pad}continue" if lang == "python" else f"{pad}continue;"]
    if isinstance(st, OPrint):
        vs = _render_expr(st.value, lang)
        if lang == "python":
            return [f"{pad}print({vs})"]
        if lang == "c":
            return [f'{pad}printf("%lld\\n", (long long)({vs}));']
        if lang == "cpp":
            return [f"{pad}std::cout << (long long)({vs}) << '\\n';"]
        if lang == "java":
            return [f"{pad}System.out.println({vs});"]
        if lang == "rust":
            return [f'{pad}println!("{{}}", {vs});']
        if lang == "csharp":
            return [f"{pad}Console.WriteLine({vs});"]
        return [f"{pad}console.log({vs});"]
    if isinstance(st, OIf):
        cs = _render_expr(st.cond, lang)
        lines: list[str] = []
        if lang == "python":
            lines.append(f"{pad}if {cs}:")
            tb = [ln for s in st.then_body for ln in _render_stmt(s, lang, indent + 1, in_while_ctr=in_while_ctr)]
            lines.extend(tb or [f"{pad}    pass"])
            if st.else_body:
                lines.append(f"{pad}else:")
                eb = [ln for s in st.else_body for ln in _render_stmt(s, lang, indent + 1, in_while_ctr=in_while_ctr)]
                lines.extend(eb or [f"{pad}    pass"])
            return lines
        hdr = f"{pad}if {cs} {{" if lang == "rust" else f"{pad}if ({cs}) {{"
        lines.append(hdr)
        for s in st.then_body:
            lines.extend(_render_stmt(s, lang, indent + 1, in_while_ctr=in_while_ctr))
        if st.else_body:
            lines.append(f"{pad}}} else {{")
            for s in st.else_body:
                lines.extend(_render_stmt(s, lang, indent + 1, in_while_ctr=in_while_ctr))
        lines.append(f"{pad}}}")
        return lines
    if isinstance(st, OWhile):
        lines = []
        decl_ctr = ODecl(st.counter, OInt(0))
        lines.extend(_render_stmt(decl_ctr, lang, indent))
        inc_ctr = OAugAssign(st.counter, "+", OInt(1))
        if lang == "python":
            lines.append(f"{pad}while {st.counter} < {st.limit}:")
            lines.extend(_render_stmt(inc_ctr, lang, indent + 1))
            for s in st.body:
                lines.extend(_render_stmt(s, lang, indent + 1, in_while_ctr=st.counter))
            return lines
        hdr = f"{pad}while {st.counter} < {st.limit} {{" if lang == "rust" else f"{pad}while ({st.counter} < {st.limit}) {{"
        lines.append(hdr)
        lines.extend(_render_stmt(inc_ctr, lang, indent + 1))
        for s in st.body:
            lines.extend(_render_stmt(s, lang, indent + 1, in_while_ctr=st.counter))
        lines.append(f"{pad}}}")
        return lines
    if isinstance(st, OForRange):
        if st.step == 0:
            raise ValueError("OForRange step must be non-zero")
        lines = []
        if lang == "python":
            lines.append(f"{pad}for {st.var} in range({st.start}, {st.stop}, {st.step}):")
            bb = [ln for s in st.body for ln in _render_stmt(s, lang, indent + 1)]
            lines.extend(bb or [f"{pad}    pass"])
            return lines
        if lang == "rust":
            if st.step > 0:
                lines.append(f"{pad}for {st.var} in ({st.start}..{st.stop}).step_by({st.step}) {{")
                for s in st.body:
                    lines.extend(_render_stmt(s, lang, indent + 1))
                lines.append(f"{pad}}}")
            else:
                # Step at the top of the loop so `continue` cannot skip decrementing and hang.
                init_val = st.start - st.step
                lines.append(f"{pad}let mut {st.var}: i64 = {init_val};")
                lines.append(f"{pad}while {st.var} + ({st.step}) > {st.stop} {{")
                lines.append(f"{pad}    {st.var} += {st.step};")
                for s in st.body:
                    lines.extend(_render_stmt(s, lang, indent + 1))
                lines.append(f"{pad}}}")
            return lines
        cmp_op = "<" if st.step > 0 else ">"
        if lang in ("c", "cpp"):
            vtype = "int64_t"
        elif lang in ("java", "csharp"):
            vtype = "long"
        else:
            vtype = "let"
        lines.append(f"{pad}for ({vtype} {st.var} = {st.start}; {st.var} {cmp_op} {st.stop}; {st.var} += {st.step}) {{")
        for s in st.body:
            lines.extend(_render_stmt(s, lang, indent + 1))
        lines.append(f"{pad}}}")
        return lines
    raise TypeError(f"unknown OStmt: {type(st)!r}")


def render_program(prog: OracleProgram, lang: str) -> str:
    """Render an OracleProgram into valid source code for any of the 8 frozen languages."""
    if lang not in ALL_LANGS:
        raise ValueError(f"unsupported language: {lang!r}")
    lines: list[str] = []

    if lang == "python":
        for fn in prog.funcs:
            ps = ", ".join(f"{p}: int" for p in fn.params)
            lines.append(f"def {fn.name}({ps}) -> int:")
            for s in fn.body:
                lines.extend(_render_stmt(s, lang, 1))
            lines.append(f"    return {_render_expr(fn.ret, lang)}")
            lines.append("")
        for s in prog.main_stmts:
            lines.extend(_render_stmt(s, lang, 0))
        return "\n".join(lines) + "\n"

    if lang == "c":
        lines.extend(["#include <stdint.h>", "#include <stdio.h>", ""])
        for fn in prog.funcs:
            ps = ", ".join(f"int64_t {p}" for p in fn.params)
            lines.append(f"int64_t {fn.name}({ps}) {{")
            for s in fn.body:
                lines.extend(_render_stmt(s, lang, 1))
            lines.append(f"    return {_render_expr(fn.ret, lang)};")
            lines.append("}")
            lines.append("")
        lines.append("int main(void) {")
        for s in prog.main_stmts:
            lines.extend(_render_stmt(s, lang, 1))
        lines.append("    return 0;")
        lines.append("}")
        return "\n".join(lines) + "\n"

    if lang == "cpp":
        lines.extend(["#include <cstdint>", "#include <iostream>", ""])
        for fn in prog.funcs:
            ps = ", ".join(f"int64_t {p}" for p in fn.params)
            lines.append(f"int64_t {fn.name}({ps}) {{")
            for s in fn.body:
                lines.extend(_render_stmt(s, lang, 1))
            lines.append(f"    return {_render_expr(fn.ret, lang)};")
            lines.append("}")
            lines.append("")
        lines.append("int main() {")
        for s in prog.main_stmts:
            lines.extend(_render_stmt(s, lang, 1))
        lines.append("    return 0;")
        lines.append("}")
        return "\n".join(lines) + "\n"

    if lang == "java":
        lines.append("public class Main {")
        for fn in prog.funcs:
            ps = ", ".join(f"long {p}" for p in fn.params)
            lines.append(f"    static long {fn.name}({ps}) {{")
            for s in fn.body:
                lines.extend(_render_stmt(s, lang, 2))
            lines.append(f"        return {_render_expr(fn.ret, lang)};")
            lines.append("    }")
        lines.append("    public static void main(String[] args) {")
        for s in prog.main_stmts:
            lines.extend(_render_stmt(s, lang, 2))
        lines.append("    }")
        lines.append("}")
        return "\n".join(lines) + "\n"

    if lang == "rust":
        lines.append("#![allow(unused_variables, unused_mut, dead_code, unused_parens)]")
        for fn in prog.funcs:
            ps = ", ".join(f"mut {p}: i64" for p in fn.params)
            lines.append(f"fn {fn.name}({ps}) -> i64 {{")
            for s in fn.body:
                lines.extend(_render_stmt(s, lang, 1))
            lines.append(f"    {_render_expr(fn.ret, lang)}")
            lines.append("}")
            lines.append("")
        lines.append("fn main() {")
        for s in prog.main_stmts:
            lines.extend(_render_stmt(s, lang, 1))
        lines.append("}")
        return "\n".join(lines) + "\n"

    if lang == "csharp":
        lines.extend(["using System;", "class Program {", "    static long K(long x) { return x; }"])
        for fn in prog.funcs:
            ps = ", ".join(f"long {p}" for p in fn.params)
            lines.append(f"    static long {fn.name}({ps}) {{")
            for s in fn.body:
                lines.extend(_render_stmt(s, lang, 2))
            lines.append(f"        return {_render_expr(fn.ret, lang)};")
            lines.append("    }")
        lines.append("    static void Main() {")
        for s in prog.main_stmts:
            lines.extend(_render_stmt(s, lang, 2))
        lines.append("    }")
        lines.append("}")
        return "\n".join(lines) + "\n"

    if lang == "javascript":
        for fn in prog.funcs:
            ps = ", ".join(fn.params)
            lines.append(f"function {fn.name}({ps}) {{")
            for s in fn.body:
                lines.extend(_render_stmt(s, lang, 1))
            lines.append(f"    return {_render_expr(fn.ret, lang)};")
            lines.append("}")
            lines.append("")
        for s in prog.main_stmts:
            lines.extend(_render_stmt(s, lang, 0))
        return "\n".join(lines) + "\n"

    # typescript
    for fn in prog.funcs:
        ps = ", ".join(f"{p}: number" for p in fn.params)
        lines.append(f"function {fn.name}({ps}): number {{")
        for s in fn.body:
            lines.extend(_render_stmt(s, lang, 1))
        lines.append(f"    return {_render_expr(fn.ret, lang)};")
        lines.append("}")
        lines.append("")
    for s in prog.main_stmts:
        lines.extend(_render_stmt(s, lang, 0))
    return "\n".join(lines) + "\n"


def _expr_candidates(e: OExpr) -> list[OExpr]:
    cands: list[OExpr] = []
    if isinstance(e, OInt):
        if e.value != 0:
            cands.append(OInt(0))
        if abs(e.value) > 1:
            cands.append(OInt(e.value // 2))
        if e.value < 0:
            cands.append(OInt(-e.value))
    elif isinstance(e, OUnary):
        cands.append(e.operand)
        for sub in _expr_candidates(e.operand):
            cands.append(OUnary(e.op, sub))
    elif isinstance(e, OBinary):
        cands.extend([e.left, e.right])
        if e.op in _CMP_OPS or e.op in ("&&", "||"):
            cands.append(OBool(True))
            cands.append(OBool(False))
        else:
            cands.append(OInt(0))
        for sub in _expr_candidates(e.left):
            cands.append(OBinary(e.op, sub, e.right))
        for sub in _expr_candidates(e.right):
            cands.append(OBinary(e.op, e.left, sub))
    elif isinstance(e, OTernary):
        cands.extend([e.then_expr, e.else_expr])
        for sub in _expr_candidates(e.cond):
            cands.append(OTernary(sub, e.then_expr, e.else_expr))
        for sub in _expr_candidates(e.then_expr):
            cands.append(OTernary(e.cond, sub, e.else_expr))
        for sub in _expr_candidates(e.else_expr):
            cands.append(OTernary(e.cond, e.then_expr, sub))
    elif isinstance(e, OCall):
        cands.extend(e.args)
        cands.append(OInt(0))
        for i, arg in enumerate(e.args):
            for sub in _expr_candidates(arg):
                cands.append(OCall(e.callee, (*e.args[:i], sub, *e.args[i + 1:])))
    return cands


def _stmt_shrink_variants(stmts: tuple[OStmt, ...]) -> list[tuple[OStmt, ...]]:
    variants: list[tuple[OStmt, ...]] = []
    n = len(stmts)
    # Chunk deletion (ddmin style)
    if n >= 2:
        step = n // 2
        while step >= 1:
            for i in range(0, n, step):
                cand = stmts[:i] + stmts[i + step:]
                if cand:
                    variants.append(cand)
            if step == 1:
                break
            step //= 2
    # Single-statement unwrapping & expression shrinking
    for i, st in enumerate(stmts):
        if isinstance(st, OIf):
            variants.append(stmts[:i] + st.then_body + stmts[i + 1:])
            if st.else_body:
                variants.append(stmts[:i] + st.else_body + stmts[i + 1:])
            for sub_tb in _stmt_shrink_variants(st.then_body)[:4]:
                variants.append(stmts[:i] + (OIf(st.cond, sub_tb, st.else_body),) + stmts[i + 1:])
            for sub_eb in _stmt_shrink_variants(st.else_body)[:4]:
                variants.append(stmts[:i] + (OIf(st.cond, st.then_body, sub_eb),) + stmts[i + 1:])
        elif isinstance(st, (OWhile, OForRange)):
            variants.append(stmts[:i] + st.body + stmts[i + 1:])
            for sub_b in _stmt_shrink_variants(st.body)[:4]:
                if isinstance(st, OWhile):
                    variants.append(stmts[:i] + (OWhile(st.counter, st.limit, sub_b),) + stmts[i + 1:])
                else:
                    variants.append(stmts[:i] + (OForRange(st.var, st.start, st.stop, st.step, sub_b),) + stmts[i + 1:])
        elif isinstance(st, ODecl):
            for sub in _expr_candidates(st.value):
                variants.append(stmts[:i] + (ODecl(st.name, sub),) + stmts[i + 1:])
        elif isinstance(st, OAssign):
            for sub in _expr_candidates(st.value):
                variants.append(stmts[:i] + (OAssign(st.name, sub),) + stmts[i + 1:])
        elif isinstance(st, OAugAssign):
            for sub in _expr_candidates(st.value):
                variants.append(stmts[:i] + (OAugAssign(st.name, st.op, sub),) + stmts[i + 1:])
        elif isinstance(st, OPrint):
            for sub in _expr_candidates(st.value):
                variants.append(stmts[:i] + (OPrint(sub),) + stmts[i + 1:])
    return variants


def shrink_program(
    prog: OracleProgram,
    lang: str,
    predicate: Callable[[OracleProgram], bool],
    *,
    max_steps: int = 200,
) -> tuple[OracleProgram, int]:
    """Iteratively shrink an OracleProgram while `predicate(candidate)` remains True."""
    best = prog
    steps = 0

    def try_cand(cand: OracleProgram) -> bool:
        nonlocal best, steps
        if steps >= max_steps:
            return False
        steps += 1
        try:
            # Ensure rendered source is still accepted as valid by the predicate
            if predicate(cand):
                best = cand
                return True
        except Exception:
            return False
        return False

    improved = True
    while improved and steps < max_steps:
        improved = False
        # 1. Drop helper functions
        for i in range(len(best.funcs)):
            cand = replace(best, funcs=best.funcs[:i] + best.funcs[i + 1:])
            if try_cand(cand):
                improved = True
                break
        if improved:
            continue
        # 2. Shrink main statements
        for sub_main in _stmt_shrink_variants(best.main_stmts):
            if try_cand(replace(best, main_stmts=sub_main)):
                improved = True
                break
            if steps >= max_steps:
                break
        if improved:
            continue
        # 3. Shrink helper function bodies & return expressions
        for i, fn in enumerate(best.funcs):
            for sub_body in _stmt_shrink_variants(fn.body):
                new_fn = replace(fn, body=sub_body)
                if try_cand(replace(best, funcs=(*best.funcs[:i], new_fn, *best.funcs[i + 1:]))):
                    improved = True
                    break
                if steps >= max_steps:
                    break
            if improved or steps >= max_steps:
                break
            for sub_ret in _expr_candidates(fn.ret):
                new_fn = replace(fn, ret=sub_ret)
                if try_cand(replace(best, funcs=(*best.funcs[:i], new_fn, *best.funcs[i + 1:]))):
                    improved = True
                    break
                if steps >= max_steps:
                    break
            if improved or steps >= max_steps:
                break
    return best, steps
