"""What Python's own list, map and text methods do, as small typed functions for the targets that have no such method."""
from __future__ import annotations

import re
from typing import Any

from universal_migrator.uir import nodes as N

_NAMES = {"i64": "int", "f64": "float", "str": "str", "bool": "bool"}

_LIST = {
    "insert": '''
def _um_list_insert_{0}(items: list[{1}], at: int, value: {1}) -> None:
    count: int = len(items)
    place: int = at + count if at < 0 else at
    if place < 0:
        place = 0
    if place > count:
        place = count
    items.append(value)
    i: int = count
    while i > place:
        items[i] = items[i - 1]
        i -= 1
    items[place] = value
''',
    "take": '''
def _um_list_take_{0}(items: list[{1}], at: int) -> {1}:
    count: int = len(items)
    place: int = at + count if at < 0 else at
    if place < 0 or place >= count:
        raise IndexError("pop index out of range")
    value: {1} = items[place]
    while place < count - 1:
        items[place] = items[place + 1]
        place += 1
    items.pop()
    return value
''',
    "index": '''
def _um_list_index_{0}(items: list[{1}], value: {1}) -> int:
    i: int = 0
    while i < len(items):
        if items[i] == value:
            return i
        i += 1
    raise ValueError("value is not in list")
''',
    "count": '''
def _um_list_count_{0}(items: list[{1}], value: {1}) -> int:
    found: int = 0
    i: int = 0
    while i < len(items):
        if items[i] == value:
            found += 1
        i += 1
    return found
''',
    "same": '''
def _um_list_same_{0}(left: list[{1}], right: list[{1}]) -> bool:
    if len(left) != len(right):
        return False
    i: int = 0
    while i < len(left):
        if left[i] != right[i]:
            return False
        i += 1
    return True
''',
    "sum_f64": '''
def _um_list_sum_f64_{0}(items: list[{1}]) -> {1}:
    if len(items) == 0:
        raise ValueError("the sum of no numbers is a whole number")
    total: float = 0.0 + items[0]
    lost: float = 0.0
    i: int = 1
    while i < len(items):
        x: float = items[i]
        t: float = total + x
        if abs(total) >= abs(x):
            lost += (total - t) + x
        else:
            lost += (x - t) + total
        total = t
        i += 1
    if lost - lost == 0.0:
        return total + lost
    return total
''',
    "sum": '''
def _um_list_sum_{0}(items: list[{1}]) -> {1}:
    total: {1} = 0
    i: int = 0
    while i < len(items):
        total += items[i]
        i += 1
    return total
''',
    "max": '''
def _um_list_max_{0}(items: list[{1}]) -> {1}:
    if len(items) == 0:
        raise ValueError("max() of an empty list")
    best: {1} = items[0]
    i: int = 1
    while i < len(items):
        if items[i] > best:
            best = items[i]
        i += 1
    return best
''',
    "min": '''
def _um_list_min_{0}(items: list[{1}]) -> {1}:
    if len(items) == 0:
        raise ValueError("min() of an empty list")
    best: {1} = items[0]
    i: int = 1
    while i < len(items):
        if items[i] < best:
            best = items[i]
        i += 1
    return best
''',
    "sorted": '''
def _um_list_sorted_{0}(items: list[{1}]) -> list[{1}]:
    out: list[{1}] = []
    i: int = 0
    while i < len(items):
        out.append(items[i])
        i += 1
    out.sort()
    return out
''',
}
_MAP = {
    "drop": '''
def _um_map_drop_{0}_{2}(items: dict[{1}, {3}], key: {1}) -> None:
    if key not in items:
        raise KeyError("no such key")
    del items[key]
''',
    "take": '''
def _um_map_take_{0}_{2}(items: dict[{1}, {3}], key: {1}) -> {3}:
    value: {3} = items[key]
    del items[key]
    return value
''',
    "take_or": '''
def _um_map_take_or_{0}_{2}(items: dict[{1}, {3}], key: {1}, other: {3}) -> {3}:
    if key not in items:
        return other
    value: {3} = items[key]
    del items[key]
    return value
''',
    "setdefault": '''
def _um_map_setdefault_{0}_{2}(items: dict[{1}, {3}], key: {1}, other: {3}) -> {3}:
    if key not in items:
        items[key] = other
    return items[key]
''',
    "update": '''
def _um_map_update_{0}_{2}(items: dict[{1}, {3}], other: dict[{1}, {3}]) -> None:
    for key in other:
        items[key] = other[key]
''',
    "copy": '''
def _um_map_copy_{0}_{2}(items: dict[{1}, {3}]) -> dict[{1}, {3}]:
    made: dict[{1}, {3}] = {{}}
    for key in items:
        made[key] = items[key]
    return made
''',
}
_TEXT = {
    "_um_text_index": '''
def _um_text_index(text: str, part: str) -> int:
    at: int = text.find(part)
    if at < 0:
        raise ValueError("substring not found")
    return at
''',
    "_um_text_count": '''
def _um_text_count(text: str, part: str) -> int:
    size: int = len(part)
    if size == 0:
        return len(text) + 1
    found: int = 0
    at: int = 0
    while at + size <= len(text):
        if text[at:at + size] == part:
            found += 1
            at += size
        else:
            at += 1
    return found
''',
    "_um_text_trim": '''
def _um_text_trim(text: str, letters: str, left: bool, right: bool) -> str:
    start: int = 0
    stop: int = len(text)
    while left and start < stop and text[start] in letters:
        start += 1
    while right and stop > start and text[stop - 1] in letters:
        stop -= 1
    return text[start:stop]
''',
    "_um_texts_shown": '''
def _um_text_shown(text: str) -> str:
    quote: str = "'"
    if "'" in text and '"' not in text:
        quote = '"'
    out: str = quote
    i: int = 0
    while i < len(text):
        c: str = text[i]
        n: int = ord(c)
        if c == quote or n == 92:
            out = out + chr(92) + c
        elif n == 10:
            out = out + chr(92) + "n"
        elif n == 13:
            out = out + chr(92) + "r"
        elif n == 9:
            out = out + chr(92) + "t"
        elif n >= 32 and n < 127 or n > 160 and n < 592 and n != 173:
            out = out + c
        else:
            raise ValueError("a letter that is not shown as itself in a list")
        i += 1
    return out + quote

def _um_texts_shown(items: list[str]) -> str:
    out: str = "["
    i: int = 0
    while i < len(items):
        if i > 0:
            out = out + ", "
        out = out + _um_text_shown(items[i])
        i += 1
    return out + "]"
''',
    "_um_text_fill": '''
def _um_text_fill(text: str, width: int, fill: str, before: int) -> str:
    out: str = text
    missing: int = width - len(text)
    left: int = missing * before // 2
    i: int = 0
    while i < missing:
        if i < left:
            out = fill + out
        else:
            out = out + fill
        i += 1
    return out
''',
    "_um_int_fmt": '''
def _um_int_fmt(value: int, sign: str, comma: bool) -> str:
    neg: bool = value < 0
    raw: str = str(value)[1:] if neg else str(value)
    if comma:
        grouped: str = ""
        size: int = len(raw)
        i: int = 0
        while i < size:
            if i > 0 and (size - i) % 3 == 0:
                grouped = grouped + ","
            grouped = grouped + raw[i:i + 1]
            i += 1
        raw = grouped
    if neg:
        return "-" + raw
    return sign + raw
''',
    "_um_int_fill": '''
def _um_int_fill(value: int, width: int) -> str:
    out: str = str(value)
    sign: str = ""
    if value < 0:
        sign = "-"
        out = out[1:]
    while len(sign) + len(out) < width:
        out = "0" + out
    return sign + out
''',
    "_um_int_base": '''
def _um_int_base(value: int, base: int, upper: bool, width: int, zero: bool) -> str:
    digits: str = "0123456789ABCDEF" if upper else "0123456789abcdef"
    sign: str = ""
    n: int = value
    if n < 0:
        sign = "-"
        n = -n
    out: str = "0" if n == 0 else ""
    while n > 0:
        d: int = n % base
        out = digits[d:d + 1] + out
        n = n // base
    if zero:
        while len(sign) + len(out) < width:
            out = "0" + out
    return sign + out
''',
    "_um_c_pad_str": '''
def _um_c_pad_str(text: str, width: int, left: bool) -> str:
    w: int = width
    l: bool = left
    if w < 0:
        w = -w
        l = True
    missing: int = w - len(text)
    out: str = text
    i: int = 0
    while i < missing:
        if l:
            out = out + " "
        else:
            out = " " + out
        i += 1
    return out
''',
}
_SPEC = re.compile(r"(?:(?P<fill>.)?(?P<side>[<>^]))?(?P<sign>[+ -])?(?P<zero>0)?(?P<width>\d+)?(?P<comma>,)?(?P<kind>[dxXbos])?\Z")
FIXED = re.compile(r"(?:(?P<fill>.)?(?P<side>[<>^]))?(?P<width>[1-9]\d*)?\.(?P<digits>\d{1,2})f\Z")


def fixed(value: Any, spec: str, rust: bool = False) -> tuple[Any, Any] | None:
    """The text of a number with that many decimals, and the match with the width it is to have."""
    found = FIXED.match(spec)
    if found is None or value.ty != N.T_F64:
        return None
    return N.Intrinsic("f64_fixed", [value, N.Lit(N.T_I64, int(found["digits"])), N.Lit(N.T_BOOL, rust)], N.T_STR), found


def _vague(ty: N.UIRType) -> bool:
    return any(p == N.T_ANY or _vague(p) for p in ty.params)


class _Python:
    def __init__(self, mod: N.UIRModule) -> None:
        self.mod = mod
        self.made: dict[str, str] = {}
        self.built: dict[str, N.UIRFunc] = {}   # those for objects, which no text can name
        self.known = {f.name for f in mod.functions} | {s.name for s in mod.structs}
        self.changed = False

    def _call(self, name: str, text: str, args: list, ty: N.UIRType) -> N.Call:
        self.made[name] = text
        self.changed = True
        return N.Call(name, args, ty)

    def _list(self, what: str, of: Any, args: list, ty: N.UIRType | None = None):
        kind = of.ty.params[0].kind if of.ty.kind == "list" and of.ty.params else ""
        name = _NAMES.get(kind)
        if name is None or any(a.ty != of.ty.params[0] for a in args[-1:] if what in ("insert", "index", "count")):
            return None
        return self._call(f"_um_list_{what}_{kind}", _LIST[what].format(kind, name), [of, *args], ty or of.ty.params[0])

    def _map(self, what: str, of: Any, args: list, ty: N.UIRType | None = None):
        kinds = [p.kind for p in of.ty.params]
        if len(kinds) != 2 or not all(k in _NAMES for k in kinds):
            return None
        if what == "copy":
            if args:
                return None
        elif what == "update":
            if len(args) != 1 or args[0].ty != of.ty:
                return None
        elif args[0].ty != of.ty.params[0] or (len(args) > 1 and args[1].ty != of.ty.params[1]):
            return None
        return self._call(f"_um_map_{what}_{kinds[0]}_{kinds[1]}", _MAP[what].format(kinds[0], _NAMES[kinds[0]], kinds[1], _NAMES[kinds[1]]), [of, *args], ty or of.ty.params[1])

    def _objects(self, what: str, of: Any, args: list):
        """The same for a list of objects or lists, from an end or a place that is written out."""
        if of.ty.kind != "list" or not of.ty.params or of.ty.params[0].kind not in ("struct", "list") or not (isinstance(args[0], N.Lit) and args[0].value >= 0):
            return None
        from universal_migrator.uir.sequences import _fresh, _Sequences

        work = _Sequences("python")
        made = _fresh(getattr(work, what)(of, *args))
        self.built |= work.made
        self.changed = True
        return made

    def _drop(self, of: Any, key: Any):
        if len(of.ty.params) != 2 or key.ty != of.ty.params[0]:
            return None
        name = "_um_map_drop_" + "".join(c if c.isalnum() else "_" for c in str(of.ty))

        def var(called: str, ty: N.UIRType) -> N.Var:
            return N.Var(called, ty)

        self.built[name] = N.UIRFunc(name, [N.UIRParam("items", of.ty), N.UIRParam("key", key.ty)], N.T_VOID, [
            N.If(N.Unary("!", N.Intrinsic("dict_has", [var("items", of.ty), var("key", key.ty)], N.T_BOOL), N.T_BOOL), [N.Throw("KeyError", N.Lit(N.T_STR, "no such key"))], []),
            N.ExprStmt(N.Intrinsic("dict_del", [var("items", of.ty), var("key", key.ty)], N.T_VOID))])
        self.changed = True
        return N.Call(name, [of, key], N.T_VOID)

    def shown(self, parts: tuple) -> None:
        """``print(names)`` of a list of text."""
        from universal_migrator.uir.closed import _rewrite, walk

        def text(e: Any) -> Any:
            return self._text("_um_texts_shown", [e], N.T_STR) if e.ty == N.t_list(N.T_STR) else e

        for part in parts:
            _rewrite(part, lambda e: text(e.expr) if isinstance(e, N.Cast) and e.ty == N.T_STR and e.expr.ty == N.t_list(N.T_STR) else e)
            for n in walk(part):
                if isinstance(n, N.Print):
                    n.args = [text(a) for a in n.args]

    def _text(self, name: str, args: list, ty: N.UIRType):
        return self._call(name, _TEXT[name], args, ty)

    def _format(self, value: Any, spec: str):
        if (made := fixed(N.Cast(value, N.T_F64) if value.ty == N.T_I64 else value, spec)) is not None:
            self.changed = True
            text, found = made
            before = {"<": 0, ">": 2, "^": 1}[found["side"] or ">"]
            return self._text("_um_text_fill", [text, N.Lit(N.T_I64, int(found["width"])), N.Lit(N.T_STR, found["fill"] or " "), N.Lit(N.T_I64, before)],
                              N.T_STR) if found["width"] else text
        found = _SPEC.match(spec)
        if found is None or value.ty not in (N.T_I64, N.T_STR) or (value.ty == N.T_STR and (found["zero"] or found["sign"] or found["comma"] or found["kind"] in ("d", "x", "X", "b", "o"))) or (value.ty == N.T_I64 and found["kind"] == "s") or (found["zero"] and found["side"]) or ((found["sign"] or found["comma"]) and found["kind"] not in (None, "d")) or (found["zero"] and found["comma"]):
            raise ValueError(f"unsupported Python format specifier {spec!r} of a {value.ty}")
        width = N.Lit(N.T_I64, int(found["width"] or 0))
        self.changed = True
        if value.ty == N.T_I64 and found["kind"] in ("x", "X", "b", "o"):
            base = {"x": 16, "X": 16, "o": 8, "b": 2}[found["kind"]]
            upper = found["kind"] == "X"
            text = self._text("_um_int_base", [value, N.Lit(N.T_I64, base), N.Lit(N.T_BOOL, upper), width, N.Lit(N.T_BOOL, bool(found["zero"]))], N.T_STR)
            if not found["width"] or found["zero"]:
                return text
            before = {"<": 0, ">": 2, "^": 1}[found["side"] or ">"]
            return self._text("_um_text_fill", [text, width, N.Lit(N.T_STR, found["fill"] or " "), N.Lit(N.T_I64, before)], N.T_STR)
        if value.ty == N.T_I64 and (found["sign"] or found["comma"]):
            if found["zero"]:
                raise ValueError(f"unsupported Python format specifier {spec!r} of a {value.ty}")
            sign_str = "+" if found["sign"] == "+" else " " if found["sign"] == " " else ""
            text = self._text("_um_int_fmt", [value, N.Lit(N.T_STR, sign_str), N.Lit(N.T_BOOL, bool(found["comma"]))], N.T_STR)
            if not found["width"]:
                return text
            before = {"<": 0, ">": 2, "^": 1}[found["side"] or ">"]
            return self._text("_um_text_fill", [text, width, N.Lit(N.T_STR, found["fill"] or " "), N.Lit(N.T_I64, before)], N.T_STR)
        if found["zero"]:
            return self._text("_um_int_fill", [value, width], N.T_STR)
        text = value if value.ty == N.T_STR else N.Cast(value, N.T_STR)
        if not found["width"]:
            return text
        before = {"<": 0, ">": 2, "^": 1}[found["side"] or ("<" if value.ty == N.T_STR else ">")]
        return self._text("_um_text_fill", [text, width, N.Lit(N.T_STR, found["fill"] or " "), N.Lit(N.T_I64, before)], N.T_STR)

    def change(self, e: Any) -> Any:
        return self._meaning(e) or e

    def _meaning(self, e: Any) -> Any:
        if isinstance(e, N.Call) and e.callee not in self.known and e.args and e.args[0].ty.kind == "list" and len(e.args) == 1:
            of = e.args[0]
            if e.callee == "sum" and of.ty.params and of.ty.params[0] == N.T_I64:   # floats are added with a correction in Python
                return self._list("sum", of, [])
            if e.callee == "sum" and of.ty.params and of.ty.params[0] == N.T_F64:
                return self._list("sum_f64", of, [])
            if e.callee in ("max", "min"):
                return self._list(e.callee, of, [])
            if e.callee in ("sorted", "list"):
                return self._list("sorted", of, [], of.ty) if e.callee == "sorted" else self._copy(of)
        if (isinstance(e, N.Call) and e.callee == "sorted" and "sorted" not in self.known and len(e.args) == 1 and e.args[0].ty.kind == "dict" and e.args[0].ty.params
                and e.args[0].ty.params[0].kind in ("str", "i64")):
            kind = e.args[0].ty.params[0]
            self.changed = True
            return N.Call(f"_um_sorted_{kind.kind}", [N.Intrinsic("dict_keys", e.args, N.t_list(kind))], N.t_list(kind))
        if isinstance(e, N.Call) and e.callee == "list" and "list" not in self.known and len(e.args) == 1 and e.args[0].ty.kind in ("str", "dict"):
            self.changed = True
            if e.args[0].ty == N.T_STR:
                return N.Intrinsic("str_to_chars", e.args, N.t_list(N.T_STR))
            return N.Intrinsic("dict_keys", e.args, N.t_list(e.args[0].ty.params[0])) if e.args[0].ty.params else None
        if isinstance(e, N.Call) and e.callee in ("max", "min") and e.callee not in self.known and len(e.args) > 2 and len({str(a.ty) for a in e.args}) == 1 and e.args[0].ty.kind in _NAMES:
            made = e.args[0]
            for a in e.args[1:]:
                made = N.Intrinsic(e.callee, [made, a], a.ty)
            self.changed = True
            return made
        if isinstance(e, N.Intrinsic) and e.name == "list_pop" and len(e.args) == 2:
            return self._list("take", e.args[0], e.args[1:]) or self._objects("take", e.args[0], e.args[1:])
        if isinstance(e, N.Intrinsic) and e.name in ("str_strip", "str_lstrip", "str_rstrip") and len(e.args) == 2 and e.args[1].ty == N.T_STR:
            return self._text("_um_text_trim", [*e.args, N.Lit(N.T_BOOL, e.name != "str_rstrip"), N.Lit(N.T_BOOL, e.name != "str_lstrip")], N.T_STR)
        if isinstance(e, N.Binary) and e.op in ("==", "!=") and e.left.ty == e.right.ty and e.left.ty.kind == "list":
            same = self._list("same", e.left, [e.right], N.T_BOOL)
            return N.Unary("!", same, N.T_BOOL) if same is not None and e.op == "!=" else same
        if (isinstance(e, N.Binary) and e.op in ("==", "!=", "<", "<=", ">", ">=") and e.left.ty == e.right.ty and e.left.ty.kind == "struct"
                and not any(isinstance(x, N.Lit) and x.value is None for x in (e.left, e.right))):
            dunder = {"==": "__eq__", "!=": "__eq__", "<": "__lt__", "<=": "__le__", ">": "__gt__", ">=": "__ge__"}[e.op]
            st = next((s for s in self.mod.structs if s.name == e.left.ty.name), None)
            if st is not None and any(m.name == dunder for m in st.methods):
                call_e = N.MethodCall(e.left, dunder, [e.right], N.T_BOOL)
                self.changed = True
                return N.Unary("!", call_e, N.T_BOOL) if e.op == "!=" else call_e
        if isinstance(e, N.Intrinsic) and e.name == "list_copy" and len(e.args) == 1 and e.args[0].ty.kind == "dict":
            return self._map("copy", e.args[0], [], e.args[0].ty)
        if not isinstance(e, N.MethodCall):
            return None
        kind, args = e.receiver.ty.kind, e.args
        if e.method == "format to" and e.receiver.ty.kind not in ("any",):
            return self._format(e.receiver, args[0].value)
        if kind == "list":
            if e.method == "insert" and len(args) == 2:
                return self._list("insert", e.receiver, args, N.T_VOID) or self._objects("insert", e.receiver, args)
            if e.method in ("index", "count") and len(args) == 1:
                return self._list(e.method, e.receiver, args, N.T_I64)
            if e.method == "remove" and len(args) == 1 and (at := self._list("index", e.receiver, args, N.T_I64)) is not None:
                return self._list("take", e.receiver, [at]) if isinstance(e.receiver, N.Var) else None
            if e.method == "pop":
                self.changed = True
                return N.Intrinsic("list_pop", [e.receiver, *args], e.receiver.ty.params[0]) if e.receiver.ty.params else None
            if e.method == "del item":
                return self._list("take", e.receiver, args)
        if kind == "dict":
            if e.method == "del item":
                return self._map("drop", e.receiver, args, N.T_VOID) or self._drop(e.receiver, args[0])
            if e.method == "get" and len(args) in (1, 2):
                self.changed = True
                return N.Intrinsic("dict_get" if len(args) == 1 else "dict_get_or", [e.receiver, *args], e.receiver.ty.params[1] if len(e.receiver.ty.params) == 2 else N.T_ANY)
            if e.method == "pop" and len(args) in (1, 2):
                return self._map("take" if len(args) == 1 else "take_or", e.receiver, args)
            if e.method == "setdefault" and len(args) == 2:
                return self._map("setdefault", e.receiver, args)
            if e.method == "update" and len(args) == 1 and args[0].ty.kind == "dict":
                return self._map("update", e.receiver, args, N.T_VOID)
            if e.method == "copy" and not args:
                return self._map("copy", e.receiver, [], e.receiver.ty)
        if kind == "bytes" and e.method == "hex" and not args:
            return N.Intrinsic("bytes_to_hex", [e.receiver], N.T_STR)
        if kind == "str" and e.method == "index" and len(args) == 1:
            return self._text("_um_text_index", [e.receiver, *args], N.T_I64)
        if kind == "str" and e.method == "count" and len(args) == 1:
            return self._text("_um_text_count", [e.receiver, *args], N.T_I64)
        if kind == "str":
            str_map = {
                "find": ("str_find", N.T_I64), "rfind": ("str_rfind", N.T_I64),
                "startswith": ("str_starts", N.T_BOOL), "endswith": ("str_ends", N.T_BOOL),
                "lower": ("str_lower", N.T_STR), "upper": ("str_upper", N.T_STR),
                "strip": ("str_strip", N.T_STR), "lstrip": ("str_lstrip", N.T_STR),
                "rstrip": ("str_rstrip", N.T_STR), "replace": ("str_replace", N.T_STR),
                "split": ("str_split", N.t_list(N.T_STR)), "join": ("str_join", N.T_STR),
            }
            if (mapped := str_map.get(e.method)) is not None:
                self.changed = True
                return N.Intrinsic(mapped[0], [e.receiver, *args], mapped[1])
        return None

    def _copy(self, of: Any):
        self.changed = True
        return N.Intrinsic("list_copy", [of], of.ty)

    def _side_by_side(self, st: N.ForEach) -> N.UIRStmt:
        from universal_migrator.uir.closed import _rewrite, walk

        lists = st.iterable.args
        names = {a.name for a in lists if isinstance(a, N.Var) and a.ty.kind == "list" and a.ty.params}
        reads = {id(n.receiver) for n in walk(st.body) if isinstance(n, N.Index)} | {id(n.args[0]) for n in walk(st.body) if isinstance(n, N.Intrinsic) and n.name == "list_len"}
        if len(names) != len(lists) or not lists or any(isinstance(n, N.Var) and n.name in names and id(n) not in reads for n in walk(st.body)):
            return st   # refused later, by name
        i = N.Var(f"_um_at{st.var}", N.T_I64)

        def part(e):
            if isinstance(e, N.Index) and isinstance(e.receiver, N.Var) and e.receiver.name == st.var and isinstance(e.index, N.Lit):
                return N.Index(lists[e.index.value], i, lists[e.index.value].ty.params[0])
            return e

        _rewrite(st.body, part)
        if any(isinstance(n, N.Var) and n.name == st.var for n in walk(st.body)):
            raise ValueError("unsupported Python use of a whole item of zip")
        stop: Any = N.Intrinsic("list_len", [lists[0]], N.T_I64)
        for other in lists[1:]:
            stop = N.Intrinsic("min", [stop, N.Intrinsic("list_len", [other], N.T_I64)], N.T_I64)
        self.changed = True
        return N.ForRange(i.name, N.T_I64, N.Lit(N.T_I64, 0), stop, None, st.body)

    def learn(self, parts: tuple) -> None:
        """``out = []`` holds what is first put into it."""
        from universal_migrator.uir.closed import walk

        for part in [*(f.body for f in self.mod.functions), *(m.body for s in self.mod.structs for m in [*s.methods, *s.static_methods]), self.mod.main_body]:
            nodes = list(walk(part))
            for n in nodes:
                made = n.value if isinstance(n, N.Assign) else None   # row = [] where row is known to be a list of numbers
                if isinstance(made, N.ListLit) and not made.items and made.elem_ty == N.T_ANY and n.target.ty.kind == "list" and n.target.ty.params and n.target.ty.params[0].kind != "any":
                    made.elem_ty, made.ty, self.changed = n.target.ty.params[0], n.target.ty, True
                elif isinstance(made, N.DictLit) and not made.pairs and N.T_ANY in (made.key_ty, made.val_ty) and n.target.ty.kind == "dict" and len(n.target.ty.params) == 2 and N.T_ANY not in n.target.ty.params:
                    (made.key_ty, made.val_ty), made.ty, self.changed = n.target.ty.params, n.target.ty, True
            for d in nodes:
                empty = d.init if isinstance(d, N.Decl) else None
                if isinstance(empty, N.ListLit) and not empty.items and empty.elem_ty == N.T_ANY:
                    put = [n.args[1].ty for n in nodes if isinstance(n, N.Intrinsic) and n.name == "list_push" and isinstance(n.args[0], N.Var) and n.args[0].name == d.name]
                    if put and all(t == put[0] for t in put) and put[0].kind != "any" and not any(p.kind == "any" for p in put[0].params):
                        empty.elem_ty, empty.ty = put[0], N.t_list(put[0])
                        d.ty, self.changed = empty.ty, True
                elif isinstance(d, N.Decl) and d.init is None and d.ty.kind == "any":   # row = [] or seen = {} inside a loop is declared before it
                    set_to = [n for n in nodes if isinstance(n, N.Assign) and isinstance(n.target, N.Var) and n.target.name == d.name]
                    fresh = [n.value for n in set_to if isinstance(n.value, N.ListLit) and not n.value.items and n.value.elem_ty == N.T_ANY]
                    put = [n.args[1].ty for n in nodes if isinstance(n, N.Intrinsic) and n.name == "list_push" and isinstance(n.args[0], N.Var) and n.args[0].name == d.name]
                    if fresh and put and all(t == put[0] for t in put) and put[0].kind != "any" and not any(p.kind == "any" for p in put[0].params) and all(
                            n.value in fresh or n.value.ty == N.t_list(put[0]) for n in set_to):
                        d.ty, self.changed = N.t_list(put[0]), True
                        for made in fresh:
                            made.elem_ty, made.ty = put[0], d.ty
                    else:
                        fresh_d = [n.value for n in set_to if isinstance(n.value, N.DictLit) and not n.value.pairs and N.T_ANY in (n.value.key_ty, n.value.val_ty)]
                        put_d = [(n.target.index.ty, n.value.ty) for n in nodes if isinstance(n, N.Assign) and isinstance(n.target, N.Index) and isinstance(n.target.receiver, N.Var) and n.target.receiver.name == d.name]
                        if fresh_d and put_d and all(t == put_d[0] for t in put_d) and not any(p.kind == "any" for p in put_d[0]) and all(
                                n.value in fresh_d or n.value.ty == N.t_dict(*put_d[0]) for n in set_to):
                            d.ty, self.changed = N.t_dict(*put_d[0]), True
                            for made in fresh_d:
                                (made.key_ty, made.val_ty), made.ty = put_d[0], d.ty
                elif isinstance(d, N.Decl) and isinstance(d.init, N.DictLit) and not d.init.pairs and N.T_ANY in (d.init.key_ty, d.init.val_ty) and d.ty.kind == "dict" and len(d.ty.params) == 2 and N.T_ANY not in d.ty.params:
                    (d.init.key_ty, d.init.val_ty), d.init.ty, self.changed = d.ty.params, d.ty, True
                elif isinstance(empty, N.DictLit) and not empty.pairs and N.T_ANY in (empty.key_ty, empty.val_ty):
                    put = [(n.target.index.ty, n.value.ty) for n in nodes if isinstance(n, N.Assign) and isinstance(n.target, N.Index) and isinstance(n.target.receiver, N.Var) and n.target.receiver.name == d.name]
                    if put and all(t == put[0] for t in put) and not any(p.kind == "any" for p in put[0]):
                        (empty.key_ty, empty.val_ty), empty.ty = put[0], N.t_dict(*put[0])
                        d.ty, self.changed = empty.ty, True
        # Propagate concrete field types assigned on self/this inside __init__ to T_ANY struct fields.
        for s in self.mod.structs:
            field_map = {f.name: f for f in s.fields if f.ty == N.T_ANY}
            if not field_map:
                continue
            for m in s.methods:
                if not m.is_ctor:
                    continue
                for n in walk(m.body):
                    if (
                        isinstance(n, N.Assign)
                        and isinstance(n.target, N.FieldAccess)
                        and isinstance(n.target.receiver, N.Var)
                        and n.target.receiver.name in ("self", "this")
                        and n.target.field_name in field_map
                        and n.value.ty != N.T_ANY
                        and not _vague(n.value.ty)
                    ):
                        f = field_map.pop(n.target.field_name)
                        f.ty = n.value.ty
                        n.target.ty = n.value.ty
                        self.changed = True

    def loops(self, body: list) -> None:
        """A loop over the items or values of a map is one over its keys."""
        for at, st in enumerate(body):
            if isinstance(st, N.ForEach) and isinstance(st.iterable, N.Call) and st.iterable.callee == "zip" and "zip" not in self.known:
                body[at] = self._side_by_side(st)
                continue
            if not (isinstance(st, N.ForEach) and isinstance(st.iterable, N.Intrinsic) and st.iterable.name in ("dict_items", "dict_values") and isinstance(st.iterable.args[0], N.Var)):
                continue
            of = st.iterable.args[0]
            if of.ty.kind != "dict" or len(of.ty.params) != 2:
                continue
            key, value = of.ty.params
            name = f"_um_key{st.var}"
            whole = st.var
            looked_up = N.Index(of, N.Var(name, key), value)
            if st.iterable.name == "dict_values":
                st.body.insert(0, N.Decl(whole, value, looked_up))
            else:
                from universal_migrator.uir.closed import _rewrite, walk

                def part(e, whole=whole, name=name, key=key, looked_up=looked_up):
                    if isinstance(e, N.Index) and isinstance(e.receiver, N.Var) and e.receiver.name == whole and isinstance(e.index, N.Lit):
                        return N.Var(name, key) if e.index.value == 0 else looked_up
                    return e

                _rewrite(st.body, part)
                if any(isinstance(n, N.Var) and n.name == whole for n in walk(st.body)):
                    raise ValueError("unsupported Python use of a whole item of a map")
            st.var, st.var_ty, st.iterable = name, key, of
            self.changed = True


def _declare_where_made(mod: N.UIRModule, body: list) -> None:
    """``row = []`` in a loop makes a new list each time round, so it is declared there and not before the loop."""
    from universal_migrator.uir.closed import walk

    def names(part) -> bool:
        return any((isinstance(n, N.Var) and n.name == name) or (isinstance(n, (N.ForRange, N.ForEach)) and name in (n.var, getattr(n, "index_var", None))) for n in walk(part))

    def place(stmts: list, found: list) -> bool:
        """Whether every use in here comes after an assignment in the same block, or in a block inside it."""
        for at, st in enumerate(stmts):
            if not names([st]):
                continue
            if isinstance(st, N.Assign) and isinstance(st.target, N.Var) and st.target.name == name:
                if names([st.value]):
                    return False
                found.append((stmts, at))
                return True
            inner = [v for v in vars(st).values() if isinstance(v, list) and v and isinstance(v[0], N.UIRStmt)]
            if any(isinstance(v, (N.UIRExpr, list)) and not any(v is i for i in inner) and names(v if isinstance(v, list) else [v]) for v in vars(st).values()):
                return False
            if isinstance(st, (N.TryCatch, N.Switch)) or not all(place(i, found) for i in inner):
                return False
        return True

    for d in body:
        if isinstance(d, N.Decl) and d.init is None and d.ty.kind == "any":
            types = {n.target.ty for n in walk(body) if isinstance(n, N.Assign) and isinstance(n.target, N.Var) and n.target.name == d.name}
            if len(types) == 1 and next(iter(types)).kind in ("list", "dict", "struct") and N.T_ANY not in next(iter(types)).params:
                d.ty = types.pop()
    for d in [d for d in body if isinstance(d, N.Decl) and d.init is None and d.ty.kind in ("list", "dict", "struct")]:
        name, found = d.name, []
        if body is mod.main_body and any(isinstance(n, N.Var) and n.name == name for part in (mod.functions, mod.structs) for n in walk(part)):
            continue
        rest = [st for st in body if st is not d]
        if sum(isinstance(x, N.Decl) and x.name == name for x in body) == 1 and place(rest, found) and found:
            for stmts, at in found:
                if stmts is rest:
                    body[next(i for i, st in enumerate(body) if st is rest[at])] = N.Decl(name, d.ty, rest[at].value)
                else:
                    stmts[at] = N.Decl(name, d.ty, stmts[at].value)
            body[:] = [st for st in body if st is not d]


def settle_python(mod: N.UIRModule) -> None:
    """Replace what the tables know, until every type that depends on it is known too."""
    from universal_migrator.uir.closed import _rewrite, walk
    from universal_migrator.uir.frontends.python_fe import parse_python_to_uir
    from universal_migrator.uir.typecheck import infer_types

    parts = (mod.constants, mod.structs, mod.functions, mod.main_body)
    for _ in range(12):
        work = _Python(mod)
        for part in parts:
            _rewrite(part, work.change)
            for node in list(walk(part)):
                for value in vars(node).values():
                    if isinstance(value, list) and value and isinstance(value[0], N.UIRStmt):
                        work.loops(value)
        work.loops(mod.main_body)
        work.learn(parts)
        if not work.changed:
            work.shown(parts)
        added = []
        for name, text in work.made.items():
            if name in work.known:
                continue
            functions = infer_types(parse_python_to_uir(text)).functions
            for node in walk(functions):
                if isinstance(node, N.ExprStmt) and isinstance(node.expr, N.MethodCall) and node.expr.method == "del item":
                    node.expr = N.Intrinsic("dict_del", [node.expr.receiver, *node.expr.args], N.T_VOID)
            added += functions
        added += [f for name, f in work.built.items() if name not in work.known]
        mod.functions[:0] = added
        if not work.changed:
            for body in [*(f.body for f in mod.functions), *(m.body for s in mod.structs for m in [*s.methods, *s.static_methods]), mod.main_body]:
                _declare_where_made(mod, body)
            return
        for part in parts:   # what was read before the type was known is read again
            for node in walk(part):
                if (isinstance(node, (N.Var, N.Index)) and _vague(node.ty)) or (isinstance(node, N.Decl) and node.init is not None and _vague(node.ty)):
                    node.ty = N.T_ANY
        infer_types(mod)


__all__ = ["settle_python"]
