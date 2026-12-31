"""What Java, C#, Rust, JavaScript and C round, divide and compare in a way of their own, as small functions for the other targets."""
from __future__ import annotations

import re
from typing import Any

from universal_migrator.uir import nodes as N

_FAIL = "source uses constructs this engine does not model: "
_BITS = re.compile(r"(clz|ctz|popcount|rotl|rotr|bswap)(?:32|64)$")
_ECMA = ("javascript", "typescript")
_ROUND = '''
def _um_round_{0}(x: float) -> float:
    if x - x != 0.0 or x >= 4503599627370496.0 or x <= -4503599627370496.0:
        return x
    low: float = float(math.floor(x))
    part: float = x - low
    if part > 0.5 or (part == 0.5 and {1}):
        low += 1.0
    return x * 0.0 if low == 0.0 else low
'''
ROUND = {name: _ROUND.format(name, tie) for name, tie in (("even", "float(math.floor(low / 2.0)) * 2.0 != low"), ("up", "True"), ("away", "x > 0.0"))}
_TEXTS = {
    "_um_ascii_code": '''
def _um_ascii_code(code: int) -> int:
    if code > 127:
        raise ValueError("a letter other than ASCII")
    return code
''',
    "_um_abs_fit": '''
def _um_abs_fit(value: int, most: int) -> int:
    if value < -most:
        raise OverflowError("integer overflow")
    return -value if value < 0 else value
''',
    "_um_divisor": '''
def _um_divisor(by: int) -> int:
    if by == 0:
        raise ZeroDivisionError("division by zero")
    return by
''',
    "_um_divisor_of": '''
def _um_divisor_of(value: int, by: int, least: int) -> int:
    if by == 0:
        raise ZeroDivisionError("division by zero")
    if by == -1 and value == least:
        raise OverflowError("integer overflow")
    return by
''',
    **{f"_um_round_{name}": text for name, text in ROUND.items()},
}


def settle_source_checks(mod: N.UIRModule, target: str) -> None:
    """Runs once the types are known."""
    source = mod.source_lang
    if source == target or source == "python":
        return
    from universal_migrator.uir.closed import _rewrite
    from universal_migrator.uir.frontends.python_fe import parse_python_to_uir
    from universal_migrator.uir.source_rules import _each_statement, _plain
    from universal_migrator.uir.typecheck import infer_types
    from universal_migrator.uir.whole_numbers import RANGES, span

    made: set[str] = set()

    def call(name: str, args: list, ty: N.UIRType) -> N.Call:
        made.add(name)
        return N.Call(name, args, ty)

    def wide(e, ty: N.UIRType = N.T_I64):
        return e if e.ty == ty else N.Cast(e, ty)

    def divisor(value, by, op: str):
        """The divisor, if the source stops at some of its values and the target would not."""
        if source not in ("java", "csharp", "rust") or value.ty.kind not in RANGES or by.ty.kind not in RANGES:
            return by
        least, most = span(by, {})
        zero, less = least <= 0 <= most, least <= -1 <= most
        first = RANGES[value.ty.kind][0]
        if source != "java" and less and first < 0 and op == "/" and span(value, {})[0] == first and _plain(value):
            return N.Cast(call("_um_divisor_of", [wide(value), wide(by), N.Lit(N.T_I64, first)], N.T_I64), by.ty)
        return N.Cast(call("_um_divisor", [wide(by)], N.T_I64), by.ty) if zero and target in ("c", "cpp") else by

    def bits(e: N.Intrinsic, family: str, width: int) -> Any:
        of = e.args[0]
        if width >= 32 or family == "popcount":
            return N.Intrinsic(f"{family}{max(width, 32)}", e.args, e.ty)
        if family == "clz":
            return N.Binary("-", N.Intrinsic("clz32", e.args, N.T_I64), N.Lit(N.T_I64, 32 - width), N.T_I64)
        if family == "ctz":
            return N.Intrinsic("ctz32", [N.Binary("|", wide(of), N.Lit(N.T_I64, 1 << width), N.T_I64)], N.T_I64)
        mask = (1 << width) - 1
        if family in ("rotl", "rotr") and len(e.args) == 2:
            sh = N.Binary("&", wide(e.args[1]), N.Lit(N.T_I64, width - 1), N.T_I64)
            inv = N.Binary("-", N.Lit(N.T_I64, width), sh, N.T_I64)
            v = N.Binary("&", wide(of), N.Lit(N.T_I64, mask), N.T_I64)
            left, right = (sh, inv) if family == "rotl" else (inv, sh)
            rotated = N.Binary("&", N.Binary("|", N.Binary("<<", v, left, N.T_I64), N.Binary(">>", v, right, N.T_I64), N.T_I64), N.Lit(N.T_I64, mask), N.T_I64)
            return N.Cast(N.Ternary(N.Binary("==", sh, N.Lit(N.T_I64, 0), N.T_BOOL), v, rotated, N.T_I64), of.ty)
        if family == "bswap" and width == 16:
            v = N.Binary("&", wide(of), N.Lit(N.T_I64, mask), N.T_I64)
            return N.Cast(N.Binary("|", N.Binary("<<", N.Binary("&", v, N.Lit(N.T_I64, 0xFF), N.T_I64), N.Lit(N.T_I64, 8), N.T_I64), N.Binary(">>", v, N.Lit(N.T_I64, 8), N.T_I64), N.T_I64), of.ty)
        if family == "bswap" and width == 8:
            return of
        raise ValueError(f"{_FAIL}bits of a {of.ty} moved around")

    def change(e: Any) -> Any:
        if isinstance(e, N.Binary) and e.op in ("/", "%"):
            e.right = divisor(e.left, e.right, e.op)
            return e
        if source in _ECMA and isinstance(e, N.Unary) and e.op == "-" and isinstance(e.operand, N.Lit) and e.operand.value == 0 and type(e.operand.value) is int:
            raise ValueError(f"{_FAIL}the number -0, which other languages have as a float only")
        if not isinstance(e, N.Intrinsic) or not e.args:
            return e
        of = e.args[0]
        if source == "rust" and (family := _BITS.match(e.name)) and of.ty.kind in RANGES:   # the width is that of the number
            return bits(e, family[1], {"u8": 8, "u16": 16, "i32": 32, "u32": 32}.get(of.ty.kind, 64))
        if e.name in ("round", "round_up"):
            if len(e.args) != 1:
                raise ValueError(f"{_FAIL}rounding to a number of digits")
            how = "up" if e.name == "round_up" or source in _ECMA else "even" if source == "csharp" else "away"
            if (how == "away" and target in ("c", "cpp", "rust")) or (how == "up" and source in _ECMA and target in _ECMA):
                return e
            return call(f"_um_round_{how}", [wide(of, N.T_F64)], N.T_F64)
        if source in ("java", "csharp") and e.name.startswith("char_") and of.ty.is_int and span(of, {})[1] > 127:
            return N.Intrinsic(e.name, [call("_um_ascii_code", [wide(of)], N.T_I64)], e.ty)
        if source == "csharp" and e.name == "abs" and e.ty in (N.T_I32, N.T_I64) and span(of, {})[0] == RANGES[e.ty.kind][0]:
            return N.Cast(call("_um_abs_fit", [wide(of), N.Lit(N.T_I64, RANGES[e.ty.kind][1])], N.T_I64), e.ty)
        return e

    def step(st):
        if isinstance(st, N.AugAssign) and st.op.rstrip("=") in ("/", "%"):
            st.value = divisor(st.target, st.value, st.op.rstrip("="))
        return st

    for func in [*mod.functions, *(m for s in mod.structs for m in (*s.methods, *s.static_methods))]:
        func.body = _each_statement(func.body, step)
    mod.main_body = _each_statement(mod.main_body, step)
    for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
        _rewrite(part, change)
    if made:
        parsed = infer_types(parse_python_to_uir("import math\n" + "".join(_TEXTS[name] for name in sorted(made))))
        mod.functions[:0] = parsed.functions


__all__ = ["ROUND", "settle_source_checks"]
