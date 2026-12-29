"""What Python checks while it runs, and what its text, byte and number functions do with their less common arguments.

Each rule gives a target what Python does. Where a target cannot, the program is refused, or stops while it runs."""
from __future__ import annotations

from typing import Any

from universal_migrator.uir import nodes as N
from universal_migrator.uir.source_checks import ROUND

_MOST = 2**63 - 1
_FAIL = "source uses constructs this engine does not model: "
_WHERE = '''    count: int = len(text)
    first: int = start + count if start < 0 else start
    last: int = stop + count if stop < 0 else stop
    if first < 0:
        first = 0
    if last > count:
        last = count
'''
_TEXTS = {
    "_um_text_find": f'''
def _um_text_find(text: str, part: str, start: int, stop: int) -> int:
{_WHERE}    if first > last:
        return -1
    at: int = text[first:last].find(part)
    return at if at < 0 else at + first
''',
    "_um_text_rfind": f'''
def _um_text_rfind(text: str, part: str, start: int, stop: int) -> int:
{_WHERE}    if first > last:
        return -1
    at: int = text[first:last].rfind(part)
    return at if at < 0 else at + first
''',
    "_um_text_starts": f'''
def _um_text_starts(text: str, part: str, start: int, stop: int) -> bool:
{_WHERE}    if first > last:
        return False
    return text[first:last].startswith(part)
''',
    "_um_text_ends": f'''
def _um_text_ends(text: str, part: str, start: int, stop: int) -> bool:
{_WHERE}    if first > last:
        return False
    return text[first:last].endswith(part)
''',
    "_um_text_found": '''
def _um_text_found(at: int) -> int:
    if at < 0:
        raise ValueError("substring not found")
    return at
''',
    "_um_text_split": '''
def _um_text_split(text: str, mark: str, most: int) -> list[str]:
    if len(mark) == 0:
        raise ValueError("empty separator")
    parts: list[str] = []
    rest: str = text
    while most < 0 or len(parts) < most:
        at: int = rest.find(mark)
        if at < 0:
            break
        parts.append(rest[0:at])
        rest = rest[at + len(mark):len(rest)]
    parts.append(rest)
    return parts
''',
    "_um_text_swap": '''
def _um_text_swap(text: str, old: str, new: str, most: int) -> str:
    made: str = ""
    done: int = 0
    if len(old) == 0:
        i: int = 0
        while i <= len(text):
            if most < 0 or done < most:
                made += new
                done += 1
            if i < len(text):
                made += text[i:i + 1]
            i += 1
        return made
    rest: str = text
    while most < 0 or done < most:
        at: int = rest.find(old)
        if at < 0:
            break
        made += rest[0:at]
        made += new
        rest = rest[at + len(old):len(rest)]
        done += 1
    made += rest
    return made
''',
    "_um_chr": '''
def _um_chr(code: int, least: int, most: int) -> str:
    if code < least or code > most:
        raise ValueError("chr() arg not in range")
    return chr(code)
''',
    "_um_one": '''
def _um_one(text: str) -> str:
    if len(text) != 1:
        raise TypeError("ord() expected a character")
    return text
''',
    "_um_byte": '''
def _um_byte(value: int) -> int:
    if value < 0 or value > 255:
        raise ValueError("bytes must be in range(0, 256)")
    return value
''',
    "_um_bytes_of": '''
def _um_bytes_of(items: list[int]) -> bytearray:
    made: bytearray = bytearray()
    for item in items:
        if item < 0 or item > 255:
            raise ValueError("bytes must be in range(0, 256)")
        made.append(item)
    return made
''',
    "_um_utf8": '''
def _um_utf8(data: bytes, least: int) -> bytes:
    size: int = len(data)
    i: int = 0
    while i < size:
        lead: int = data[i]
        more: int = 0
        low: int = 128
        high: int = 191
        if lead < 128:
            if lead < least:
                raise ValueError("text with a zero character")
        elif lead >= 194 and lead <= 223:
            more = 1
        elif lead >= 224 and lead <= 239:
            more = 2
            if lead == 224:
                low = 160
            if lead == 237:
                high = 159
        elif lead >= 240 and lead <= 244:
            more = 3
            if lead == 240:
                low = 144
            if lead == 244:
                high = 143
        else:
            raise ValueError("invalid start byte")
        if i + more >= size:
            raise ValueError("unexpected end of data")
        k: int = 1
        while k <= more:
            part: int = data[i + k]
            if part < low or part > high:
                raise ValueError("invalid continuation byte")
            low = 128
            high = 191
            k += 1
        i += more + 1
    return data
''',
    "_um_int_abs": '''
def _um_int_abs(value: int) -> int:
    if value < -9223372036854775807:
        raise OverflowError("integer overflow")
    return -value if value < 0 else value
''',
    "_um_int_of": '''
def _um_int_of(value: float) -> int:
    if value != value or value >= 9223372036854775808.0 or value < -9223372036854775808.0:
        raise OverflowError("integer overflow")
    return int(value)
''',
    "_um_float_div": '''
def _um_float_div(a: float, b: float) -> float:
    if b == 0.0:
        raise ZeroDivisionError("division by zero")
    return a / b
''',
    "_um_unpack": '''
def _um_unpack(count: int, wanted: int, more: bool) -> None:
    if count < wanted or (count > wanted and not more):
        raise ValueError("wrong number of values to unpack")
''',
}
_MATH_ONE = '''
def _um_math_{0}(x: float) -> float:
    made: float = math.{0}(x)
    if (made != made and x == x) or (made - made != 0.0 and x - x == 0.0):
        raise ValueError("math domain error")
    return made
'''
_MATH_TWO = '''
def _um_math_{0}(x: float, y: float) -> float:
    made: float = math.{0}(x, y)
    if (made != made and x == x and y == y) or (made - made != 0.0 and x - x == 0.0 and y - y == 0.0):
        raise ValueError("math domain error")
    return made
'''
# isdigit, isalpha and the like know all of Unicode; a target stops where the answer would need that table.
_LETTERS = {
    "digit": "code >= 48 and code <= 57",
    "alpha": "(code >= 65 and code <= 90) or (code >= 97 and code <= 122)",
    "alnum": "(code >= 48 and code <= 57) or (code >= 65 and code <= 90) or (code >= 97 and code <= 122)",
    "space": "code == 32 or (code >= 9 and code <= 13) or (code >= 28 and code <= 31)",
}
_ALL_LETTERS = '''
def _um_text_is_{0}(text: str) -> bool:
    for letter in text:
        code: int = ord(letter)
        if code > 127:
            raise ValueError("is{0} of a letter beyond ASCII")
        if not ({1}):
            return False
    return len(text) > 0
'''
_CASES = '''
def _um_text_is_{0}(text: str) -> bool:
    found: bool = False
    for letter in text:
        code: int = ord(letter)
        if code > 127:
            raise ValueError("is{0} of a letter beyond ASCII")
        if code >= {2} and code <= {2} + 25:
            return False
        if code >= {1} and code <= {1} + 25:
            found = True
    return found
'''
_IS = {**{f"str_is_{k}": _ALL_LETTERS.format(k, v) for k, v in _LETTERS.items()},
       "str_is_upper": _CASES.format("upper", 65, 97), "str_is_lower": _CASES.format("lower", 97, 65)}
_CHECKED = {**dict.fromkeys(("sqrt", "exp", "log", "log2", "log10", "sin", "cos", "tan", "asin", "acos", "sinh", "cosh"), _MATH_ONE),
            **dict.fromkeys(("pow", "fmod"), _MATH_TWO)}
_PARTS = {"str_find": "_um_text_find", "str_rfind": "_um_text_rfind", "str_starts": "_um_text_starts", "str_ends": "_um_text_ends"}
_KINDS = {"str": {"str"}, "bytes": {"bytes", "bytearray"}, "list": {"list"}, "dict": {"dict"}, "tuple": {"tuple"}, "bool": {"bool", "int"}, "f64": {"float"}}
_GROW = frozenset({"list_push", "list_pop", "list_extend", "list_clear", "dict_del", "bytes_push", "bytes_append"})


def _whole(e: Any) -> int | None:
    """A whole number that is written out, with its sign."""
    if isinstance(e, N.Lit) and type(e.value) is int:
        return e.value
    if isinstance(e, N.Unary) and e.op == "-" and isinstance(e.operand, N.Lit) and type(e.operand.value) is int:
        return -e.operand.value
    return None


def _isinstance(e: N.Intrinsic, mod: N.UIRModule) -> N.UIRExpr:
    of, names = e.args[0].ty, set(e.args[1].value.split(","))
    if of.kind == "struct":
        related = {s.name for s in mod.structs if s.base} | {s.base for s in mod.structs if s.base}
        if of.name in names:
            return N.Lit(N.T_BOOL, True)
        if of.name in related:
            raise ValueError(f"{_FAIL}isinstance of a {of.name}, which has other classes below or above it")
        return N.Lit(N.T_BOOL, False)
    if of.kind in ("any", "opt"):
        return N.Lit(N.T_BOOL, True) if of.kind == "any" else e
    return N.Lit(N.T_BOOL, bool(names & (_KINDS.get(of.kind) or ({"int"} if of.is_int else set()))))


def settle_python_rules(mod: N.UIRModule, target: str) -> None:
    """Runs once the types are known, on what the program itself says and not on the helpers."""
    if mod.source_lang != "python":
        return
    from universal_migrator.uir.closed import _rewrite, walk
    from universal_migrator.uir.frontends.python_fe import parse_python_to_uir
    from universal_migrator.uir.typecheck import infer_types
    from universal_migrator.uir.whole_numbers import span

    functions = {f.name: f for f in mod.functions}
    # Python ignores annotations; a target with typed integers would cut the fraction off.
    floats = ("f64", "f32")
    for node in walk(mod):
        if isinstance(node, N.Decl) and node.init is not None and node.ty.is_int and node.init.ty.kind in floats:
            raise ValueError(f"{_FAIL}a float assigned to {node.name}, which is declared as an int")
        # An int under a float annotation becomes a float: left as it is, ECMAScript would mix BigInt and number.
        if target != "python" and isinstance(node, N.Decl) and node.init is not None and node.ty.kind in floats and node.init.ty.is_int:
            node.init = N.Cast(node.init, node.ty)
        if isinstance(node, N.Call) and node.callee in functions:
            for at, (param, arg) in enumerate(zip(functions[node.callee].params, node.args)):
                if target != "python" and param.ty.kind in floats and arg.ty.is_int:
                    node.args[at] = N.Cast(arg, param.ty)
                if param.ty.is_int and arg.ty.kind in floats:
                    raise ValueError(f"{_FAIL}a float passed to {node.callee}, whose parameter {param.name} is an int")

    made: dict[str, str] = {}
    same = target == "python"
    fixed = target in ("c", "cpp", "java", "csharp", "rust")   # whole numbers have 64 bits there

    def call(name: str, args: list, ty: N.UIRType, text: str | None = None) -> N.Call:
        made[name] = text or _TEXTS[name]
        return N.Call(name, args, ty)

    def number(value: int) -> N.Lit:
        return N.Lit(N.T_I64, value)

    def byte(e):
        least, most = span(e, {})
        if (0 <= least and most <= 255) or not e.ty.is_int:
            return e
        if (known := _whole(e)) is not None:
            raise ValueError(f"{_FAIL}the byte {known}, which Python refuses")
        return N.Cast(call("_um_byte", [e], N.T_I64), N.T_U8)

    def size(e):
        name = {"str": "str_len", "bytes": "bytes_len", "list": "list_len", "dict": "dict_len"}.get(e.ty.kind)
        return N.Intrinsic(name, [e], N.T_I64) if name else None

    joined: set[int] = set()   # least and greatest values that only take part in a sum or a comparison

    def text(e, n: str, args: list):
        if n in _PARTS and len(args) > 2:
            ends = [*args[2:], *([number(_MOST)] if len(args) == 3 else [])]
            if any(not a.ty.is_int for a in ends):
                raise ValueError(f"{_FAIL}a position in text that is not a whole number")
            return call(_PARTS[n], [*args[:2], *ends], N.T_BOOL if n in ("str_starts", "str_ends") else N.T_I64)
        if n in _IS and len(args) == 1:
            return call(f"_um_text_is_{n[7:]}", args, N.T_BOOL, _IS[n])
        if n == "str_split" and len(args) == 3:
            return call("_um_text_split", args, N.t_list(N.T_STR))
        if n == "str_replace":
            plain = isinstance(args[1], N.Lit) and args[1].value
            return e if len(args) == 3 and plain else call("_um_text_swap", [*args[:3], args[3] if len(args) > 3 else number(-1)], N.T_STR)
        return e

    def change(e):
        if isinstance(e, N.Intrinsic) and e.name == "py_isinstance":
            return _isinstance(e, mod)
        if same:
            return e
        if isinstance(e, N.ListLit) and e.elem_ty == N.T_U8:
            e.items = [byte(x.expr) if isinstance(x, N.Cast) and x.expr.ty == N.T_I64 else byte(x) for x in e.items]
            return e
        if target in ("c", "java", "csharp", "rust") and isinstance(e, N.Binary) and e.op in ("in", "not_in") and isinstance(e.right, N.TupleLit):
            items = e.right.items
            if e.left.ty != N.T_STR or not items or any(not isinstance(i, N.Lit) or i.ty != N.T_STR for i in items):
                return e
            name = f"_um_text_among_{len(items)}"
            names = [f"item{i}" for i in range(len(items))]
            found = call(name, [e.left, *items], N.T_BOOL, f"\ndef {name}(text: str, {', '.join(f'{x}: str' for x in names)}) -> bool:\n"
                         f"    return {' or '.join(f'text == {x}' for x in names)}\n")
            return found if e.op == "in" else N.Unary("!", found, N.T_BOOL)
        if isinstance(e, N.Cast):
            of = e.expr
            if e.ty == N.T_BOOL and (count := size(of)) is not None:
                return N.Binary("!=", count, number(0), N.T_BOOL)
            if e.ty == N.T_I64 and of.ty == N.T_F64 and fixed and not (isinstance(of, N.Lit) and abs(of.value) < 2**63):
                return call("_um_int_of", [of], N.T_I64)
            return e
        if isinstance(e, N.Binary) and e.op == "/" and target != "cpp" and e.ty == N.T_F64 and not (isinstance(e.right, N.Lit) and e.right.value):
            return call("_um_float_div", [a if a.ty == N.T_F64 else N.Cast(a, N.T_F64) for a in (e.left, e.right)], N.T_F64)
        if not isinstance(e, N.Intrinsic):
            return e
        n, args = e.name, e.args
        if args and args[0].ty == N.T_STR and n.startswith("str_"):
            return text(e, n, args)
        if n == "chr" and args[0].ty.is_int:
            code = _whole(args[0])
            if code is not None and 0 <= code < 0x110000 and not 0xD800 <= code < 0xE000:
                return N.Lit(N.T_STR, chr(code))
            least, most = (1 if target == "c" else 0), {"c": 127, "cpp": 127, "csharp": 0xFFFF}.get(target, 0x10FFFF)
            return e if least <= (ends := span(args[0], {}))[0] and ends[1] <= most else call("_um_chr", [args[0], number(least), number(most)], N.T_STR)
        if n == "ord" and args[0].ty == N.T_STR and target in ("c", "java", "csharp", "rust"):
            of = args[0]
            one = (isinstance(of, N.Lit) and len(of.value) == 1) or isinstance(of, N.Index) or (isinstance(of, N.Intrinsic) and of.name == "str_char_at")
            return e if one else N.Intrinsic("ord", [call("_um_one", [of], N.T_STR)], N.T_I64)
        if n == "bytes_to_str" and args[0].ty == N.T_BYTES:
            return N.Intrinsic(n, [call("_um_utf8", [args[0], number(1 if target == "c" else 0)], N.T_BYTES)], N.T_STR)
        if n in ("bytes_copy", "bytes_new"):
            kind = args[0].ty.kind
            if kind == "list" and args[0].ty.params and args[0].ty.params[0] == N.T_I64:
                return call("_um_bytes_of", args, N.T_BYTES)
            if kind in ("list", "str", "dict", "f64"):
                raise ValueError(f"{_FAIL}bytes made from a {args[0].ty}")
            return N.Intrinsic("bytes_new" if args[0].ty.is_int else "bytes_copy", args, N.T_BYTES) if kind in ("i64", "bytes") else e
        if n in ("bytes_push", "list_push") and args[0].ty == N.T_BYTES and args[1].ty == N.T_I64:
            return N.Intrinsic(n, [args[0], byte(args[1])], e.ty)
        if n == "round" and fixed and target != "cpp" and len(args) == 1:
            return args[0] if args[0].ty.is_int else call("_um_int_of", [call("_um_round_even", args, N.T_F64, ROUND["even"])], N.T_I64) if args[0].ty == N.T_F64 else e
        if n == "abs" and e.ty == N.T_I64 and fixed and span(args[0], {})[0] == -(2**63):
            return call("_um_int_abs", args, N.T_I64)
        if n in ("min", "max") and len(args) == 2 and {a.ty for a in args} == {N.T_I64, N.T_F64}:
            if id(e) not in joined:
                raise ValueError(f"{_FAIL}{n} of a whole number and a float, which is either of the two")
            return N.Intrinsic(n, [a if a.ty == N.T_F64 else N.Cast(a, N.T_F64) for a in args], N.T_F64)
        if n in _CHECKED and e.ty == N.T_F64 and args and all(a.ty.is_numeric for a in args):
            if n == "sqrt" and isinstance(args[0], N.Lit) and args[0].value >= 0:
                return e
            return call(f"_um_math_{n}", [a if a.ty == N.T_F64 else N.Cast(a, N.T_F64) for a in args], N.T_F64, _CHECKED[n].format(n))
        return e

    def loop(st: N.ForEach) -> None:
        of = st.iterable
        if not isinstance(of, N.Var) or of.ty.kind not in ("list", "dict", "bytes"):
            return
        for n in walk(st.body):
            on = n.args[0] if isinstance(n, N.Intrinsic) and n.name in _GROW else n.receiver if isinstance(n, N.MethodCall) and n.method in ("pop", "insert", "remove", "clear", "del item") else \
                n.args[0] if isinstance(n, N.Call) and n.args and n.callee.startswith(("_um_list_insert", "_um_list_take", "_um_map_take", "_um_map_drop")) else None
            if isinstance(on, N.Var) and on.name == of.name:
                raise ValueError(f"{_FAIL}a loop over {of.name}, which grows or shrinks inside it")

    def statements(body: list) -> None:
        out = []
        for st in body:
            for value in vars(st).values():
                if isinstance(value, list) and value and isinstance(value[0], N.UIRStmt):
                    statements(value)
            for case in getattr(st, "cases", ()):
                statements(case.body)
            if isinstance(st, N.ExprStmt) and isinstance(st.expr, N.Intrinsic) and st.expr.name == "py_unpack":
                of, wanted, more = st.expr.args
                if same or of.ty.kind in ("any", "tuple"):
                    if of.ty.kind == "tuple" and of.ty.params and (len(of.ty.params) < wanted.value or (len(of.ty.params) > wanted.value and not more.value)):
                        raise ValueError(f"{_FAIL}{len(of.ty.params)} values unpacked into {wanted.value} names")
                    continue
                if (count := size(of)) is None:
                    raise ValueError(f"{_FAIL}unpacking a {of.ty}")
                st = N.ExprStmt(call("_um_unpack", [count, wanted, more], N.T_VOID))
            if isinstance(st, N.ForEach) and not same:
                loop(st)
            if isinstance(st, N.AugAssign) and st.op.rstrip("=") == "/" and target != "cpp" and not same and isinstance(st.target, N.Var):
                st = N.Assign(st.target, N.Binary("/", N.Var(st.target.name, st.target.ty), st.value, N.T_F64))
            if isinstance(st, N.Assign) and isinstance(st.target, N.Index) and st.target.receiver.ty == N.T_BYTES and st.value.ty == N.T_I64 and not same:
                st.value = byte(st.value)
            out.append(st)
        body[:] = out

    bodies = [f.body for f in mod.functions if not f.name.startswith("_um_")] + [m.body for s in mod.structs for m in (*s.methods, *s.static_methods)] + [mod.main_body]
    for body in bodies:
        for n in walk(body):
            if isinstance(n, N.Binary) and n.op in ("+", "-", "*", "/", "<", "<=", ">", ">=", "==", "!="):
                other = {id(n.left): n.right, id(n.right): n.left}
                joined.update(k for k, o in other.items() if o.ty == N.T_F64 or n.op not in ("+", "-", "*"))
            elif isinstance(n, N.Cast) and n.ty in (N.T_I64, N.T_F64):
                joined.add(id(n.expr))
        statements(body)
        _rewrite(body, change)
    for part in (mod.constants, [f.params for f in mod.functions], [s.fields for s in mod.structs]):
        _rewrite(part, change)
    if made:
        parsed = infer_types(parse_python_to_uir("import math\n" + "".join(made.values())))
        for n in walk(parsed.functions):
            if isinstance(n, N.Intrinsic) and n.name in ("bytes_push", "list_push") and n.args[0].ty == N.T_BYTES:   # its range is checked just before
                n.args[1] = N.Cast(n.args[1], N.T_U8)
        known = {f.name for f in mod.functions}
        mod.functions[:0] = [f for f in parsed.functions if f.name not in known]


__all__ = ["settle_python_rules"]
