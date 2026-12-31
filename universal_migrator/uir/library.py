"""What the methods of text, lists and maps mean in each source language.

A frontend leaves ``receiver.method(args)`` as it reads it. Once inference knows what the receiver is, this table says which
operation the call is. Knowing the type first matters: ``size``, ``contains`` or ``add`` of a program's own class is not a
list operation, and ``substr(2, 3)`` in C++ is not ``substring(2, 3)`` in Java. A call that is not listed stays a method
call, and ``validate_closed`` rejects it by name.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Callable

from universal_migrator.uir import nodes as N
from universal_migrator.uir.nodes import (
    T_ANY,
    T_BOOL,
    T_I64,
    T_STR,
    T_VOID,
    Binary,
    Intrinsic,
    Lit,
    MethodCall,
    UIRExpr,
    Var,
)

ECMA = ("javascript", "typescript")
LANGUAGES = frozenset({"java", "csharp", "cpp", "rust", *ECMA})
_ZERO = {"i64": 0, "i32": 0, "u8": 0, "u16": 0, "u32": 0, "u64": 0, "f64": 0.0, "bool": False, "str": ""}
Builder = Callable[[UIRExpr, list], "UIRExpr | None"]


def item_type(ty: N.UIRType) -> N.UIRType:
    return ty.params[0] if ty.kind == "list" and ty.params else ty.params[1] if ty.kind == "dict" and len(ty.params) == 2 else T_ANY


def _to(name: str, ty: N.UIRType | None = None) -> Builder:
    """The operation ``name`` on the receiver and the arguments; without a type it gives an element."""
    return lambda recv, args: Intrinsic(name, [recv, *args], item_type(recv.ty) if ty is None else ty)


def _is_empty(length: str) -> Builder:
    return lambda recv, args: Binary("==", Intrinsic(length, [recv], T_I64), Lit(T_I64, 0), T_BOOL)


def _text(arg: UIRExpr) -> UIRExpr | None:
    """An argument that may be a character, as text."""
    if arg.ty == T_STR:
        return arg
    if getattr(arg, "is_char", False) and isinstance(arg, Lit):
        return Lit(T_STR, chr(arg.value))
    return None


def _with_text(name: str, ty: N.UIRType) -> Builder:
    def build(recv, args):
        texts = [_text(a) for a in args]
        return None if None in texts else Intrinsic(name, [recv, *texts], ty)
    return build


def _replace(recv, args):
    old, new = _text(args[0]), _text(args[1])
    # Text that is empty is replaced between all letters in some languages and not in others.
    return Intrinsic("str_replace", [recv, old, new], T_STR) if isinstance(old, Lit) and old.value and new is not None else None


def _js_replace_all(recv, args):
    return _replace(recv, args) if isinstance(args[1], Lit) and "$" not in str(args[1].value) else None


def _debug_list(recv, args):
    kind = item_type(recv.ty)
    made = joined(recv, Lit(T_STR, ", ")) if kind.is_int and kind.bits != N.T_LETTER.bits else None
    return made and Binary("+", Binary("+", Lit(T_STR, "["), made, T_STR), Lit(T_STR, "]"), T_STR)


def _java_split(recv, args):
    """The mark is a regular expression: here one that stands for itself."""
    mark = args[0].value if isinstance(args[0], Lit) and args[0].ty == T_STR else None
    if mark and len(mark) == 2 and mark[0] == "\\" and not mark[1].isalnum():
        mark = mark[1]
    elif not mark or set(mark) & set("\\.$|()[]{}^?*+"):
        return None
    return N.Call("_um_java_split", [recv, Lit(T_STR, mark)], N.t_list(T_STR))


def _letters(args) -> str | None:
    """The characters that are the arguments of ``Trim('.', ',')``, as one text."""
    got = [a.value if isinstance(a, Lit) and isinstance(a.value, str) else chr(a.value) if isinstance(a, Lit) and type(a.value) is int else "" for a in args]
    return "".join(got) if all(len(g) == 1 for g in got) else None


def _cs_split(recv, args):
    mark = _letters(args) or (args[0].value if isinstance(args[0], Lit) and args[0].ty == T_STR else None)
    return Intrinsic("str_split", [recv, Lit(T_STR, mark)], N.t_list(T_STR)) if mark else None


def _cs_trim(recv, args):
    letters = _letters(args)
    return N.Call("_um_trim_letters", [recv, Lit(T_STR, letters)], T_STR) if letters else None


def _value_or_zero(recv, args):
    zero = {"i32": 0, "i64": 0, "f64": 0.0, "bool": False}.get(item_type(recv.ty).kind)
    return None if zero is None else Intrinsic("dict_get_or", [recv, args[0], Lit(item_type(recv.ty), zero)], item_type(recv.ty))


def _js_split(recv, args):
    return Intrinsic("str_split", [recv, args[0]], N.t_list(T_STR)) if isinstance(args[0], Lit) and args[0].value else None


def _repeat(recv, args):
    known = isinstance(args[0], Lit) and args[0].value >= 0   # a negative count is an error in some languages and "" in others
    return Binary("*", recv, args[0], T_STR) if known else None


def _rust_repeat(recv, args):
    return Binary("*", recv, args[0], T_STR)


def _slice(recv, args):
    return N.Slice(recv, args[0] if args else Lit(T_I64, 0), args[1] if len(args) > 1 else None, None, recv.ty)


def _js_substring(recv, args):
    bounds = [a.value for a in args if isinstance(a, Lit)]
    return _slice(recv, args) if len(bounds) == len(args) and bounds == sorted(bounds) and bounds[0] >= 0 else None


def _js_char(recv, args):
    return N.Slice(recv, args[0], Binary("+", args[0], Lit(T_I64, 1), T_I64), None, T_STR) if isinstance(args[0], (Var, Lit)) else None


# What these languages check and the others let pass: the ends of a part of a text, and that a text is a whole number.
_CHECKED = {
    "_um_java_split": '''
def _um_java_split(text: str, between: str) -> list[str]:
    parts: list[str] = text.split(between)
    stop: int = len(parts)
    if stop == 1:
        return parts
    while stop > 0 and len(parts[stop - 1]) == 0:
        stop -= 1
    out: list[str] = []
    for i in range(stop):
        out.append(parts[i])
    return out
''',
    "_um_rounds": '''
def _um_rounds(start: int, stop: int, step: int) -> int:
    if step == 0:
        raise ValueError("range() arg 3 must not be zero")
    if step > 0:
        return 0 if start >= stop else (stop - start - 1) // step + 1
    return 0 if start <= stop else (start - stop - 1) // (0 - step) + 1
''',
    "_um_text_words": '''
def _um_text_words(text: str) -> list[str]:
    out: list[str] = []
    start: int = 0
    at: int = 0
    while at <= len(text):
        code: int = 32
        if at < len(text):
            code = ord(text[at])
        if code == 32 or (code >= 9 and code <= 13) or code == 133 or code == 160 or code == 5760 or (code >= 8192 and code <= 8202) or code == 8232 or code == 8233 or code == 8239 or code == 8287 or code == 12288:
            if at > start:
                out.append(text[start:at])
            start = at + 1
        at += 1
    return out
''',
    "_um_hex": '''
def _um_hex(value: int, width: int, fill: str, capital: bool) -> str:
    if value < 0:
        raise ValueError("a number below zero written in hexadecimal")
    digits: str = "0123456789abcdef"
    if capital:
        digits = "0123456789ABCDEF"
    left: int = value
    out: str = ""
    while left > 0 or len(out) == 0:
        at: int = left % 16
        out = digits[at] + out
        left = left // 16
    while len(out) < width:
        out = fill + out
    return out
''',
    "_um_ascii_lowercase": '''
def _um_ascii_lowercase(code: int) -> bool:
    return code >= 97 and code <= 122
''',
    "_um_ascii_uppercase": '''
def _um_ascii_uppercase(code: int) -> bool:
    return code >= 65 and code <= 90
''',
    "_um_ascii_whitespace": '''
def _um_ascii_whitespace(code: int) -> bool:
    return code == 32 or code == 9 or code == 10 or code == 12 or code == 13
''',
    "_um_ascii_punctuation": '''
def _um_ascii_punctuation(code: int) -> bool:
    return (code >= 33 and code <= 47) or (code >= 58 and code <= 64) or (code >= 91 and code <= 96) or (code >= 123 and code <= 126)
''',
    "_um_rust_range": '''
def _um_rust_range(start: int, stop: int, size: int) -> int:
    if start < 0 or stop < start or stop > size:
        raise ValueError("a range outside of what it is taken from")
    return start
''',
    "_um_rust_text": '''
def _um_rust_text(data: bytes) -> str:
    at: int = 0
    size: int = len(data)
    while at < size:
        first: int = data[at]
        more: int = 0
        least: int = 128
        most: int = 191
        if first >= 194 and first <= 223:
            more = 1
        elif first >= 224 and first <= 239:
            more = 2
            if first == 224:
                least = 160
            if first == 237:
                most = 159
        elif first >= 240 and first <= 244:
            more = 3
            if first == 240:
                least = 144
            if first == 244:
                most = 143
        elif first >= 128:
            raise ValueError("bytes that are not UTF-8")
        if at + more >= size:
            raise ValueError("bytes that are not UTF-8")
        k: int = 1
        while k <= more:
            other: int = data[at + k]
            if other < least or other > most:
                raise ValueError("bytes that are not UTF-8")
            least = 128
            most = 191
            k += 1
        at += more + 1
    return data.decode("utf-8")
''',
    "_um_rust_text_part": '''
def _um_rust_text_part(text: str, start: int, stop: int, whole: bool) -> str:
    data: bytes = text.encode("utf-8")
    size: int = len(data)
    last: int = stop
    if whole:
        last = size
    if start < 0 or last < start or last > size:
        raise ValueError("a range outside of the text")
    if start < size:
        if data[start] >= 128 and data[start] < 192:
            raise ValueError("a range that splits a character")
    if last < size:
        if data[last] >= 128 and data[last] < 192:
            raise ValueError("a range that splits a character")
    return data[start:last].decode("utf-8")
''',
    "_um_hex_bits": '''
def _um_hex_bits(value: int, width: int, fill: str, capital: bool) -> str:
    digits: str = "0123456789abcdef"
    if capital:
        digits = "0123456789ABCDEF"
    left: int = value
    out: str = ""
    while left != 0 or len(out) == 0:
        at: int = left & 15
        out = digits[at] + out
        left = (left >> 4) & 1152921504606846975
    while len(out) < width:
        out = fill + out
    return out
''',
    "_um_plain_words": '''
def _um_plain_words(text: str) -> list[str]:
    out: list[str] = []
    start: int = 0
    at: int = 0
    while at <= len(text):
        if at == len(text) or ord(text[at]) == 32 or (ord(text[at]) >= 9 and ord(text[at]) <= 13):
            if at > start:
                out.append(text[start:at])
            start = at + 1
        at += 1
    return out
''',
    "_um_plain_letter": '''
def _um_plain_letter(code: int) -> bool:
    if code > 127:
        raise ValueError("a question about a letter that is not in ASCII")
    return (code >= 65 and code <= 90) or (code >= 97 and code <= 122)
''',
    "_um_trim_letters": '''
def _um_trim_letters(text: str, letters: str) -> str:
    start: int = 0
    stop: int = len(text)
    while start < stop and text[start] in letters:
        start += 1
    while stop > start and text[stop - 1] in letters:
        stop -= 1
    return text[start:stop]
''',
    "_um_js_trunc": '''
def _um_js_trunc(a: int, b: int) -> int:
    if b == 0:
        raise ValueError("a division by zero, which gives no whole number")
    if a == 0 and b < 0 or a < 0 and b > 0 and 0 - a < b or a > 0 and b < 0 and a < 0 - b:
        raise ValueError("a division that gives minus zero")
    size: int = (abs(a) - abs(a) % abs(b)) // abs(b)
    return 0 - size if (a < 0) != (b < 0) else size
''',
    "_um_js_floor": '''
def _um_js_floor(a: int, b: int) -> int:
    if b == 0:
        raise ValueError("a division by zero, which gives no whole number")
    if a == 0 and b < 0:
        raise ValueError("a division that gives minus zero")
    left: int = abs(a) % abs(b)
    size: int = (abs(a) - left) // abs(b)
    if (a < 0) != (b < 0):
        return 0 - size if left == 0 else 0 - size - 1
    return size
''',
    "_um_js_number": '''
def _um_js_number(text: str) -> int:
    start: int = 0
    stop: int = len(text)
    while start < stop and (ord(text[start]) == 32 or (ord(text[start]) >= 9 and ord(text[start]) <= 13)):
        start += 1
    while stop > start and (ord(text[stop - 1]) == 32 or (ord(text[stop - 1]) >= 9 and ord(text[stop - 1]) <= 13)):
        stop -= 1
    if start == stop:
        return 0
    below: bool = ord(text[start]) == 45
    if ord(text[start]) == 45 or ord(text[start]) == 43:
        start += 1
    if start == stop:
        raise ValueError("Number of a text that is not a whole number")
    value: int = 0
    digit: int = 0
    while start < stop:
        digit = ord(text[start]) - 48
        if digit < 0 or digit > 9 or value > 900719925474098:
            raise ValueError("Number of a text that is not a whole number")
        value = value * 10 + digit
        start += 1
    return -value if below else value
''',
    "_um_text_part": '''
def _um_text_part(text: str, start: int, stop: int) -> str:
    if start < 0 or start > stop or stop > len(text):
        raise IndexError("part of a text out of range")
    return text[start:stop]
''',
    "_um_int_of_text": '''
def _um_int_of_text(text: str, base: int, low: int, high: int, blanks: bool) -> int:
    start: int = 0
    stop: int = len(text)
    while blanks and start < stop and (ord(text[start]) == 32 or (ord(text[start]) >= 9 and ord(text[start]) <= 13)):
        start += 1
    while blanks and stop > start and (ord(text[stop - 1]) == 32 or (ord(text[stop - 1]) >= 9 and ord(text[stop - 1]) <= 13)):
        stop -= 1
    below: bool = start < stop and ord(text[start]) == 45
    if start < stop and (ord(text[start]) == 45 or ord(text[start]) == 43):
        start += 1
    if start >= stop or base < 2 or base > 36:
        raise ValueError("not a whole number")
    least: int = low if below else -high
    value: int = 0
    while start < stop:
        digit: int = ord(text[start])
        if digit >= 48 and digit <= 57:
            digit -= 48
        elif digit >= 97 and digit <= 122:
            digit -= 87
        elif digit >= 65 and digit <= 90:
            digit -= 55
        else:
            digit = 99
        if digit >= base or value < -(9223372036854775807 // base) or value * base < least + digit:
            raise ValueError("not a whole number")
        value = value * base - digit
        start += 1
    return value if below else -value
''',
}


def _substring(recv, args):
    if len(args) == 1 and isinstance(args[0], Lit) and args[0].value == 0:
        return recv
    if len(args) == 1 and not isinstance(recv, (Var, Lit)):
        return None
    return N.Call("_um_text_part", [recv, args[0], args[1] if len(args) > 1 else Intrinsic("str_len", [recv], T_I64)], T_STR)


def _by_length(recv, args):
    """``substr(at, count)`` stops at the end of the text."""
    if len(args) == 1:
        return _substring(recv, args)
    if not all(isinstance(a, (Var, Lit)) for a in args):
        return None
    if not isinstance(recv, (Var, Lit)):
        return None
    return N.Call("_um_text_part", [recv, args[0], Intrinsic("min", [Intrinsic("str_len", [recv], T_I64), Binary("+", *args, T_I64)], T_I64)], T_STR)


def _cs_substring(recv, args):
    if len(args) == 1:
        return _substring(recv, args)
    return N.Call("_um_text_part", [recv, args[0], Binary("+", *args, T_I64)], T_STR) if isinstance(args[0], (Var, Lit)) else None


def _parsed(node, lang: str):
    if not (isinstance(node, Intrinsic) and node.name in ("str_to_int", "str_to_int_base")) or lang not in ("java", "csharp"):
        return node
    bits = 31 if node.ty == N.T_I32 else 63
    limits = [Lit(T_I64, -2**bits), Lit(T_I64, 2**bits - 1), Lit(N.T_BOOL, lang == "csharp")]
    made = N.Call("_um_int_of_text", [node.args[0], node.args[1] if len(node.args) > 1 else Lit(T_I64, 10), *limits], T_I64)
    return N.Cast(made, N.T_I32) if bits == 31 else made


_JOINED = """
def _um_joined_KIND(items: list[int], between: str) -> str:
    out: str = ""
    first: bool = True
    for item in items:
        if not first:
            out += between
        out += str(item)
        first = False
    return out
"""
_SORTED = """
def _um_sorted_KIND(items: list[int]) -> list[int]:
    out: list[int] = []
    for item in items:
        out.append(item)
    out.sort()
    return out
"""
_GRID = """
def _um_row_KIND(columns: int, value: int) -> list[int]:
    row: list[int] = []
    for c in range(columns):
        row.append(value)
    return row
def _um_grid_KIND(rows: int, columns: int, value: int) -> list[list[int]]:
    if rows < 0 or columns < 0:
        raise ValueError("an array of a negative size")
    out: list[list[int]] = []
    for r in range(rows):
        out.append(_um_row_KIND(columns, value))
    return out
"""
_COLUMNS = """
def _um_columns_KIND(items: list[list[int]]) -> int:
    if len(items) == 0:
        raise ValueError("the second length of an array without rows")
    return len(items[0])
"""
_OF_LISTS = {"_um_joined_": _JOINED, "_um_sorted_": _SORTED, "_um_grid_": _GRID, "_um_columns_": _COLUMNS}
GRID_KINDS = {"i32": 0, "i64": 0, "f64": 0.0, "bool": False}


def grid(rows: UIRExpr, columns: UIRExpr, kind: N.UIRType, value: UIRExpr | None = None) -> UIRExpr | None:
    """Rows that are each a list of their own, as ``new int[rows][columns]`` makes them."""
    if kind.kind not in GRID_KINDS or kind.bits:
        return None
    rows, columns = (e if e.ty in (T_I64, T_ANY) or isinstance(e, Lit) else N.Cast(e, T_I64) for e in (rows, columns))
    return N.Call(f"_um_grid_{kind.kind}", [rows, columns, value or Lit(kind, GRID_KINDS[kind.kind])], N.t_list(N.t_list(kind)))


def _get_length(recv, args):
    which = args[0].value if isinstance(args[0], Lit) else None
    if which == 0:
        return Intrinsic("list_len", [recv], T_I64)
    kind = item_type(item_type(recv.ty)) if which == 1 and item_type(recv.ty).kind == "list" else T_ANY
    return N.Call(f"_um_columns_{kind.kind}", [recv], T_I64) if kind.kind in GRID_KINDS and not kind.bits else None


def _check_grids(mod: N.UIRModule, walk) -> None:
    """``int[,]`` becomes a list of rows, but its Length counts every item and a loop over it meets every item."""
    def rows(e) -> bool:
        return e.ty.kind == "list" and item_type(e.ty).kind == "list"

    for node in walk([mod.constants, mod.structs, mod.functions, mod.main_body]):
        if ((isinstance(node, N.ForEach) and rows(node.iterable)) or (isinstance(node, N.FieldAccess) and rows(node.receiver))
                or (isinstance(node, MethodCall) and rows(node.receiver) and node.method != "GetLength")
                or (isinstance(node, (MethodCall, N.StaticCall)) and any(rows(a) for a in node.args) and not _own(mod, node))):
            raise ValueError("source uses constructs this engine does not model: an array with two dimensions used as one list")


def _own(mod: N.UIRModule, call) -> bool:
    name = call.method
    return any(m.name == name for s in mod.structs for m in (*s.methods, *s.static_methods)) or any(f.name == name for f in mod.functions)


def _add_list_helpers(mod: N.UIRModule) -> None:
    """The helpers above, for each kind of element they are called with."""
    from universal_migrator.uir.closed import walk
    from universal_migrator.uir.frontends.python_fe import parse_python_to_uir
    from universal_migrator.uir.typecheck import infer_types

    called = {n.callee for n in walk([mod.constants, mod.structs, mod.functions, mod.main_body]) if isinstance(n, N.Call)}
    for name in sorted(called - {f.name for f in mod.functions}):
        start = next((p for p in _OF_LISTS if name.startswith(p)), None)
        if start is None:
            continue
        kind = N.UIRType(name[len(start):])
        made = parse_python_to_uir(_OF_LISTS[start].replace("KIND", kind.kind).replace("list[int]", "list[str]" if kind == T_STR else "list[int]"))

        def of(ty, kind=kind):
            return N.t_list(of(ty.params[0], kind)) if ty.kind == "list" and ty.params else kind

        for f in (made := infer_types(made)).functions:
            for n in walk(f):
                if isinstance(n, N.UIRFunc) and n.return_ty.kind == "list":
                    n.return_ty = of(n.return_ty)
                if isinstance(n, N.ForEach):
                    n.var_ty = kind
                for at in ("ty", "elem_ty"):
                    ty = getattr(n, at, None)
                    if isinstance(ty, N.UIRType) and ty.kind == "list":
                        setattr(n, at, of(ty))
                    elif isinstance(ty, N.UIRType) and (at == "elem_ty" or (isinstance(n, (Var, N.Decl, N.UIRParam)) and n.name in ("item", "value"))):
                        setattr(n, at, kind)
            mod.functions.insert(0, f)


def joined(items: UIRExpr, between: UIRExpr) -> UIRExpr | None:
    kind = item_type(items.ty)
    if kind == T_STR:
        return Intrinsic("str_join", [between, items], T_STR)
    return N.Call(f"_um_joined_{kind.kind}", [items, between], T_STR) if kind.is_int and not kind.bits and between.ty == T_STR else None


def settle_shown(mod: N.UIRModule, target: str) -> None:
    """A whole list turned into text. Java, Python and Rust write ``[1, 2]`` for one of whole numbers."""
    from universal_migrator.uir.closed import _rewrite, walk

    lang = mod.source_lang

    def text(e):
        kind = item_type(e.ty) if e.ty.kind == "list" else None
        if kind is None or not (kind.is_int or (kind == T_STR and lang == "java")) or getattr(e, "is_bytes", False):
            return None
        if lang in ECMA:
            return joined(e, Lit(T_STR, ","))
        made = joined(e, Lit(T_STR, ", ")) if lang in ("python", "java", "rust") else None
        return made and Intrinsic("str_concat", [Intrinsic("str_concat", [Lit(T_STR, "["), made], T_STR), Lit(T_STR, "]")], T_STR)

    says = {"rust": "to_string", "java": "toString", "csharp": "ToString"}.get(lang, "")
    above = {s.name: [b for b in (s.base, *s.bases) if b] for s in mod.structs}
    own = {s.name for s in mod.structs if any(m.name == says and len([p for p in m.params if p.name not in ("self", "this")]) == 0 for m in s.methods)}
    displayed = {name for name in above if name in own or any(b in own for b in above[name])}

    def display(e):   # what ``impl Display`` or ``toString`` says
        return N.MethodCall(e, says, [], T_STR) if e.ty.kind == "struct" and e.ty.name in displayed else None

    def change(e):
        if isinstance(e, Binary) and e.op == "+" and T_STR in (e.left.ty, e.right.ty):   # "at " + point
            e.left, e.right = display(e.left) or e.left, display(e.right) or e.right
        return text(e.expr) or display(e.expr) or e if isinstance(e, N.Cast) and e.ty == T_STR else e

    if displayed and lang == target:
        displayed = set()
    if lang != target:
        arrays = {n.name for n in walk([mod.functions, mod.main_body, mod.structs]) if getattr(n, "is_array", False)}
        for part in (mod.constants, mod.structs, mod.functions, mod.main_body):
            if lang != "java" or not arrays:
                _rewrite(part, change)
            for n in walk(part):
                if isinstance(n, N.Print) and ((lang in ("python", "java") and not arrays) or displayed):
                    n.args = [text(a) or display(a) or a for a in n.args]
    _add_list_helpers(mod)


def _add_checks(mod: N.UIRModule, parts, rewrite, walk) -> None:
    from universal_migrator.uir.frontends.python_fe import parse_python_to_uir
    from universal_migrator.uir.typecheck import infer_types

    used = {n.callee for part in parts for n in walk(part) if isinstance(n, N.Call)} & _CHECKED.keys()
    length = "str_byte_len" if mod.source_lang == "cpp" else "str_utf16_len"

    def spell(node):
        if isinstance(node, Intrinsic) and node.name == "str_len":
            node.name = length
        elif isinstance(node, N.Slice) and node.receiver.ty == N.T_BYTES:
            return Intrinsic("bytes_slice", [node.receiver, node.start, node.stop], N.T_BYTES)
        elif isinstance(node, N.Slice):
            return Intrinsic("str_slice", [node.receiver, node.start, node.stop], T_STR)
        return node

    for name in sorted(used - {f.name for f in mod.functions}):
        made = infer_types(parse_python_to_uir(_CHECKED[name])).functions
        rewrite(made, spell)
        mod.functions[:0] = made


def _same_kind(name: str, ty: N.UIRType) -> Builder:
    """A search for a value of another type finds nothing in Java, and is no program elsewhere."""
    return lambda recv, args: Intrinsic(name, [recv, *args], ty) if item_type(recv.ty) == args[0].ty or (isinstance(args[0], Lit) and args[0].ty.is_int and item_type(recv.ty).is_int and args[0].ty != N.T_I32) else None


def _join(recv, args):
    return joined(recv, args[0])


def _last(recv, args):
    return N.Index(recv, Binary("-", Intrinsic("list_len", [recv], T_I64), Lit(T_I64, 1), T_I64), item_type(recv.ty))


def _itself(recv, args):
    return recv


def _copy(recv, args):
    return Intrinsic("list_copy", [recv], recv.ty) if recv.ty.kind == "list" else None


def _as_one_of(value, ty):
    """A whole number that is written down, as what the container holds and not as an i64: ``-1``, ``2``"""
    sign = isinstance(value, N.Unary) and value.op == "-"
    number = value.operand if sign else value
    if ty is None or not ty.is_int or not isinstance(number, Lit) or not isinstance(number.value, int) or isinstance(number.value, bool):
        return value
    return Lit(ty, -number.value if sign else number.value)


def settle_keys(mod: N.UIRModule) -> None:
    """A key of a map of Rust that is written as a number has the type of the keys. An Integer is never equal to a Long in Java."""
    from universal_migrator.uir.closed import walk

    if mod.source_lang != "rust":
        return
    for n in walk([mod.constants, mod.structs, mod.functions, mod.main_body]):
        if isinstance(n, N.Index) and n.receiver.ty.kind == "dict" and len(n.receiver.ty.params) == 2:
            n.index = _as_one_of(n.index, n.receiver.ty.params[0])
        elif isinstance(n, Intrinsic) and n.name.startswith("dict_") and len(n.args) > 1 and n.args[0].ty.kind == "dict" and len(n.args[0].ty.params) == 2:
            n.args[1] = _as_one_of(n.args[1], n.args[0].ty.params[0])
        elif isinstance(n, MethodCall) and n.args and n.receiver.ty.kind == "dict" and len(n.receiver.ty.params) == 2:
            n.args[0] = _as_one_of(n.args[0], n.receiver.ty.params[0])


def _get_or(recv, args):
    ty = item_type(recv.ty)
    args = [args[0], _as_one_of(args[1], ty)]
    return Intrinsic("dict_get_or", [recv, *args], ty)


def _at_or(length: str, ty: N.UIRType | None) -> Builder:
    """The item at a position, or another value past the end."""
    def fixed(e) -> bool:
        return isinstance(e, (Var, Lit)) or (isinstance(e, N.FieldAccess) and fixed(e.receiver))

    def build(recv, args):
        if not fixed(recv) or not fixed(args[0]) or not isinstance(args[1], Lit):
            return None
        item = ty or item_type(recv.ty)
        return N.Ternary(Binary("<", args[0], Intrinsic(length, [recv], T_I64), T_BOOL), N.Index(recv, args[0], item), Lit(item, args[1].value), item)
    return build


def _has_count(recv, args):
    return N.Ternary(Intrinsic("dict_has", [recv, *args], T_BOOL), Lit(T_I64, 1), Lit(T_I64, 0), T_I64)


def _equals(recv, args):
    return Binary("==", recv, args[0], T_BOOL) if args[0].ty == recv.ty else None


_LEN = {"str": _to("str_len", T_I64), "list": _to("list_len", T_I64), "dict": _to("dict_len", T_I64)}
_EMPTY = {"str": _is_empty("str_len"), "list": _is_empty("list_len"), "dict": _is_empty("dict_len")}


def _both(names: tuple, table: dict) -> dict:
    return {(kind, *name): build for name in names for kind, build in table.items()}


# (kind of receiver, method, number of arguments): what it does
_JAVA: dict[tuple[str, str, int], Builder] = {
    ("str", "length", 0): _LEN["str"], ("list", "size", 0): _LEN["list"], ("dict", "size", 0): _LEN["dict"],
    **_both((("isEmpty", 0),), _EMPTY),
    ("str", "indexOf", 1): _with_text("str_find", T_I64), ("str", "lastIndexOf", 1): _with_text("str_rfind", T_I64),
    ("str", "contains", 1): _to("str_contains", T_BOOL), ("str", "startsWith", 1): _to("str_starts", T_BOOL), ("str", "endsWith", 1): _to("str_ends", T_BOOL),
    ("str", "replace", 2): _replace, ("str", "repeat", 1): _repeat,
    ("str", "toLowerCase", 0): _to("str_lower", T_STR), ("str", "toUpperCase", 0): _to("str_upper", T_STR),
    ("str", "trim", 0): _to("str_strip", T_STR), ("str", "strip", 0): _to("str_strip", T_STR),
    ("str", "substring", 1): _substring, ("str", "substring", 2): _substring,
    ("str", "charAt", 1): lambda r, a: Intrinsic("ord", [Intrinsic("str_char_at", [r, a[0]], T_STR)], T_I64),
    ("str", "split", 1): _java_split, ("str", "equals", 1): _equals, ("str", "concat", 1): lambda r, a: Binary("+", r, a[0], T_STR),
    ("str", "toString", 0): _itself, ("list", "get", 1): _to("list_get"), ("list", "contains", 1): _same_kind("list_contains", T_BOOL), ("list", "indexOf", 1): _same_kind("list_find", T_I64),
    ("dict", "get", 1): _to("dict_get"), ("dict", "getOrDefault", 2): _get_or, ("dict", "containsKey", 1): _to("dict_has", T_BOOL),
}
_CSHARP = {
    ("str", "Split", 1): _cs_split, **{("str", "Trim", n): _cs_trim for n in range(1, 9)}, ("dict", "value_or_zero", 1): _value_or_zero,
    ("list", "GetLength", 1): _get_length,
    ("str", "IndexOf", 1): _with_text("str_find", T_I64), ("str", "LastIndexOf", 1): _with_text("str_rfind", T_I64),
    ("str", "Contains", 1): _with_text("str_contains", T_BOOL), ("str", "StartsWith", 1): _with_text("str_starts", T_BOOL), ("str", "EndsWith", 1): _with_text("str_ends", T_BOOL),
    ("str", "ToString", 0): _itself, ("str", "Replace", 2): _replace, ("str", "Substring", 1): _cs_substring, ("str", "Substring", 2): _cs_substring, ("str", "Equals", 1): _equals,
    **{("str", name, 0): _to(op, T_STR) for name, op in (("ToLower", "str_lower"), ("ToLowerInvariant", "str_lower"), ("ToUpper", "str_upper"),
                                                        ("ToUpperInvariant", "str_upper"), ("Trim", "str_strip"), ("TrimStart", "str_lstrip"), ("TrimEnd", "str_rstrip"))},
    ("list", "Contains", 1): _to("list_contains", T_BOOL), ("list", "IndexOf", 1): _to("list_find", T_I64),
    ("dict", "ContainsKey", 1): _to("dict_has", T_BOOL),
}
_CPP = {
    **{(kind, name, 0): build for kind, build in _LEN.items() for name in ("size", "length")}, **_both((("empty", 0),), _EMPTY),
    ("str", "substr", 1): _by_length, ("str", "substr", 2): _by_length, ("str", "find", 1): _with_text("str_find", T_I64), ("str", "rfind", 1): _with_text("str_rfind", T_I64),
    ("str", "c_str", 0): _itself, 
    ("list", "back", 0): _last, ("list", "front", 0): lambda r, a: N.Index(r, Lit(T_I64, 0), item_type(r.ty)), ("list", "at", 1): _to("list_get"),
    ("dict", "count", 1): _has_count, ("dict", "contains", 1): _to("dict_has", T_BOOL), ("dict", "at", 1): _to("dict_get"),
}


def _rust_part(op: str, size: str):
    """``items[a..b]``: a copy, which only a part that is read may be. The name is read more than once, so it must be plain."""
    def build(r, a):
        from universal_migrator.uir.closed import walk

        plain = r
        while isinstance(plain, N.FieldAccess):
            plain = plain.receiver
        if not isinstance(plain, N.Var) or any(isinstance(n, (N.Call, N.MethodCall)) for n in walk(a[1:])):
            return None
        length = Intrinsic(size, [deepcopy(r)], T_I64)
        stop = a[1] if len(a) == 2 else length
        return Intrinsic(op, [r, N.Call("_um_rust_range", [a[0], deepcopy(stop), deepcopy(length)], T_I64), deepcopy(stop)], r.ty)
    return build


def _rust_text_part(r, a):
    return N.Call("_um_rust_text_part", [r, a[0], a[1] if len(a) == 2 else Lit(T_I64, 0), Lit(T_BOOL, len(a) == 1)], T_STR)


_RUST = {
    **{(kind, f"is_ascii_{what}", 0): (lambda r, a, what=what: N.Call(f"_um_ascii_{what}", [N.Cast(r, T_I64)], T_BOOL))   # a char is its code
       for kind in ("u8", "i64") for what in ("lowercase", "uppercase", "whitespace", "punctuation")},
    **{("str", "in part", n): _rust_text_part for n in (1, 2)}, **{("bytes", "in part", n): _rust_part("bytes_slice", "bytes_len") for n in (1, 2)},
    **{("list", "in part", n): _rust_part("list_slice", "list_len") for n in (1, 2)},
    ("str", "len", 0): _to("str_byte_len", T_I64), ("list", "len", 0): _LEN["list"], ("dict", "len", 0): _LEN["dict"], **_both((("is_empty", 0),), _EMPTY),
    ("str", "contains", 1): _with_text("str_contains", T_BOOL), ("str", "starts_with", 1): _with_text("str_starts", T_BOOL), ("str", "ends_with", 1): _with_text("str_ends", T_BOOL),
    ("str", "to_lowercase", 0): _to("str_lower", T_STR), ("str", "to_uppercase", 0): _to("str_upper", T_STR), ("str", "trim", 0): _to("str_strip", T_STR),
    ("str", "split_whitespace", 0): lambda r, a: N.Call("_um_text_words", [r], N.t_list(T_STR)),
    ("str", "split", 1): _js_split,
    **{(kind, "in debug", 0): lambda r, a: N.Cast(r, T_STR) if r.ty.bits != N.T_LETTER.bits else None for kind in ("i32", "i64", "u32", "u64", "bool")}, ("list", "in debug", 0): _debug_list,
    **{(kind, "in hex", 3): lambda r, a: N.Call("_um_hex", [N.Cast(r, T_I64), *a], T_STR) for kind in ("u8", "u16", "u32", "i32", "i64")},
    ("u64", "in hex", 3): lambda r, a: N.Call("_um_hex_bits", [N.Cast(r, T_I64), *a], T_STR),
    ("bytes", "len", 0): _to("bytes_len", T_I64), ("bytes", "is_empty", 0): _is_empty("bytes_len"),
    ("str", "replace", 2): _replace, ("str", "repeat", 1): _rust_repeat,
    **{(kind, "clone", 0): _itself for kind in ("i32", "i64", "u8", "u16", "u32", "u64", "bool", "f64")},
    **{("str", name, 0): _itself for name in ("as_str", "to_owned", "to_string", "clone", "into", "as_ref")},
    ("list", "contains", 1): _to("list_contains", T_BOOL), ("list", "join", 1): _join, ("list", "clone", 0): _copy, ("list", "to_vec", 0): _copy, ("list", "iter", 0): _itself,
    ("dict", "contains_key", 1): _to("dict_has", T_BOOL), ("dict", "has item", 1): _to("dict_has", T_BOOL), ("list", "last there", 0): _last,
    ("list", "has item", 0): lambda r, a: Binary(">", Intrinsic("list_len", [r], T_I64), Lit(T_I64, 0), T_BOOL),
    ("list", "has item", 1): lambda r, a: Binary("<", a[0] if a[0].ty == T_I64 else N.Cast(a[0], T_I64), Intrinsic("list_len", [r], T_I64), T_BOOL),
    ("dict", "get_or", 2): _get_or, ("dict", "value_or_zero", 1): _value_or_zero,
    ("bytes", "get_or", 2): _at_or("bytes_len", N.T_U8), ("list", "get_or", 2): _at_or("list_len", None),
}
_ECMA = {
    ("str", "includes", 1): _to("str_contains", T_BOOL), ("str", "startsWith", 1): _to("str_starts", T_BOOL), ("str", "endsWith", 1): _to("str_ends", T_BOOL),
    ("str", "indexOf", 1): _to("str_find", T_I64), ("str", "lastIndexOf", 1): _to("str_rfind", T_I64),
    ("str", "toUpperCase", 0): _to("str_upper", T_STR), ("str", "toLowerCase", 0): _to("str_lower", T_STR), ("str", "trim", 0): _to("str_strip", T_STR),
    ("str", "slice", 1): _slice, ("str", "slice", 2): _slice, ("str", "substring", 1): _js_substring, ("str", "substring", 2): _js_substring, ("str", "charAt", 1): _js_char,
    ("str", "repeat", 1): _repeat, ("str", "replaceAll", 2): _js_replace_all, ("str", "split", 1): _js_split,
    ("list", "includes", 1): _to("list_contains", T_BOOL), ("list", "indexOf", 1): _to("list_find", T_I64), ("list", "join", 1): _join,
    ("list", "slice", 0): _copy, ("list", "slice", 1): _slice, ("list", "slice", 2): _slice,
    ("dict", "has", 1): _to("dict_has", T_BOOL), ("dict", "get_or", 2): _get_or, **{("dict", name, 1): _to("dict_get") for name in ("get", "get_there")},
    ("list", "sort_text", 0): lambda r, a: N.Call("_um_sorted_str", [r], r.ty) if item_type(r.ty) == T_STR else None,
    ("list", "copy_of", 0): _copy, ("dict", "keys_of", 0): lambda r, a: Intrinsic("dict_keys", [r], N.t_list(r.ty.params[0])) if len(r.ty.params) == 2 else None,
    ("dict", "values_of", 0): lambda r, a: Intrinsic("dict_values", [r], N.t_list(r.ty.params[1])) if len(r.ty.params) == 2 else None,
}
for _table in (_JAVA, _CSHARP):   # new ArrayList<>(xs) copies a list, and new ArrayList<>(10) makes an empty one
    _table["list", "new list", 1] = lambda recv, args: Intrinsic("list_copy", [recv], recv.ty)
    for _kind in ("i32", "i64"):
        _table[_kind, "new list", 1] = lambda recv, args: args[0] if isinstance(recv, Lit) and recv.value >= 0 else None
METHODS = {"java": _JAVA, "csharp": _CSHARP, "cpp": _CPP, "rust": _RUST, "javascript": _ECMA, "typescript": _ECMA}
MEMBERS = {
    "csharp": {("str", "Length"): _LEN["str"], ("list", "Length"): _LEN["list"], ("list", "Count"): _LEN["list"], ("dict", "Count"): _LEN["dict"]},
    "java": {("list", "length"): _LEN["list"]},
    **dict.fromkeys(ECMA, {("str", "length"): _LEN["str"], ("list", "length"): _LEN["list"], ("dict", "size"): _LEN["dict"]}),
}


def _set_item(recv, args):
    return N.Assign(N.Index(recv, args[0], item_type(recv.ty)), args[1])


def _do(name: str) -> Callable:
    return lambda recv, args: N.ExprStmt(Intrinsic(name, [recv, *args], T_VOID))


def _append_text(recv, args):
    text = _text(args[0])
    return None if text is None else N.AugAssign(recv, "+", text)


def _sort(recv, args):
    return N.ExprStmt(Intrinsic("list_sort", [recv], T_VOID)) if item_type(recv.ty).kind in _ZERO and item_type(recv.ty) != N.T_F64 else None


def _sort_numbers(recv, args):
    return _sort(recv, args) if item_type(recv.ty).is_int else None   # C# compares text by the rules of a language


_PUSH = _do("list_push")
# The same for calls whose result is not used.
STATEMENTS: dict[str, dict[tuple[str, str, int], Callable]] = {
    "java": {("list", "add", 1): _PUSH, ("list", "set", 2): _set_item, ("list", "clear", 0): _do("list_clear"), ("list", "addAll", 1): _do("list_extend"), ("dict", "put", 2): _set_item},
    "csharp": {("list", "Add", 1): _PUSH, ("list", "Clear", 0): _do("list_clear"), ("list", "Reverse", 0): _do("list_reverse"), ("list", "Sort", 0): _sort_numbers, ("list", "AddRange", 1): _do("list_extend")},
    "cpp": {("list", "push_back", 1): _PUSH, ("list", "emplace_back", 1): _PUSH, ("list", "pop_back", 0): _do("list_pop"), ("list", "clear", 0): _do("list_clear"), ("str", "append", 1): _append_text,
            ("str", "push_back", 1): lambda r, a: _append_text(r, [Intrinsic("chr", [a[0]], T_STR) if a[0].ty.is_int and not isinstance(a[0], Lit) else a[0]])},
    "rust": {("list", "push", 1): _PUSH, ("list", "clear", 0): _do("list_clear"), ("list", "sort", 0): _sort, ("list", "reverse", 0): _do("list_reverse"), ("dict", "insert", 2): _set_item, ("dict", "remove", 1): _do("dict_del"),
             ("str", "push_str", 1): _append_text, ("str", "push", 1): lambda r, a: _append_text(r, [Intrinsic("chr", [a[0]], T_STR) if a[0].ty.is_int and not isinstance(a[0], Lit) else a[0]])},
    **dict.fromkeys(ECMA, {("list", "push", 1): _PUSH, ("list", "reverse", 0): _do("list_reverse"), ("dict", "set", 2): _set_item, ("list", "sort_numbers", 0): _sort_numbers}),
}
# Numbers a class names.
_LIMITS = {
    **{("java", owner, name): (ty, value) for owner, ty, bits in (("Integer", N.T_I32, 31), ("Long", T_I64, 63)) for name, value in (("MAX_VALUE", 2**bits - 1), ("MIN_VALUE", -(2**bits)))},
    **{("csharp", owner, name): (ty, value) for owner, ty, bits in (("int", N.T_I32, 31), ("Int32", N.T_I32, 31), ("long", T_I64, 63), ("Int64", T_I64, 63)) for name, value in (("MaxValue", 2**bits - 1), ("MinValue", -(2**bits)))},
}
_BUILD = {("java", "append"), ("csharp", "Append")}
_BUILT = {("java", "toString"), ("java", "length"), ("java", "charAt"), ("java", "isEmpty"), ("csharp", "ToString"), ("csharp", "Length")}
# Functions of a class: (class, function, arguments).
_FUNCTIONS = {("java", "Collections", "sort", 1): _sort, ("java", "Collections", "reverse", 1): _do("list_reverse")}


def meaning(node: UIRExpr, lang: str) -> UIRExpr | None:
    """The operation a call or member of a library type stands for, or ``None``."""
    if isinstance(node, N.FieldAccess):
        if isinstance(node.receiver, Var) and (limit := _LIMITS.get((lang, node.receiver.name, node.field_name))):
            return Lit(*limit)
        build = MEMBERS.get(lang, {}).get((node.receiver.ty.kind, node.field_name))
        return build(node.receiver, []) if build else None
    if not isinstance(node, MethodCall):
        return None
    recv, args = node.receiver, node.args
    if lang == "java" and isinstance(recv, Var) and (recv.name, node.method) in (("List", "of"), ("Arrays", "asList")) and args and all(a.ty == args[0].ty for a in args):
        made = N.ListLit(args[0].ty, args)
        made.is_fixed = True   # adding to it is an error in Java
        return made if args[0].ty.kind != "list" else None
    if lang == "java" and isinstance(recv, Var) and recv.name == "String" and node.method == "join" and len(args) == 2:
        return _join(args[1], args[:1])
    if lang == "rust" and node.method in ("unwrap_or", "unwrap_or_default", "unwrap", "copied", "cloned") and isinstance(recv, MethodCall):
        of = recv
        if of.method in ("copied", "cloned"):
            of = of.receiver
        if isinstance(of, MethodCall) and of.method == "get" and len(of.args) == 1 and of.receiver.ty.kind == "dict":
            if node.method == "unwrap_or" and len(args) == 1:
                return _get_or(of.receiver, [of.args[0], args[0]])
            if node.method == "unwrap":
                return Intrinsic("dict_get", [of.receiver, of.args[0]], item_type(of.receiver.ty))
        return None
    build = METHODS.get(lang, {}).get((recv.ty.kind, node.method, len(args)))
    return build(recv, args) if build else None


def _ordering(node: Any, lang: str) -> UIRExpr | None:
    """``a.compareTo(b) < 0`` is ``a < b``."""
    if not (isinstance(node, Binary) and node.op in ("<", "<=", ">", ">=", "==", "!=") and isinstance(node.right, Lit) and node.right.value == 0 and isinstance(node.left, (MethodCall, N.StaticCall))):
        return None
    call = node.left
    if lang == "java" and isinstance(call, MethodCall) and call.method == "compareTo" and call.receiver.ty == T_STR and len(call.args) == 1:
        return Binary(node.op, call.receiver, call.args[0], T_BOOL)
    owner = call.owner if isinstance(call, N.StaticCall) else getattr(call.receiver, "name", "")
    if lang == "csharp" and owner in ("string", "String") and call.method == "CompareOrdinal" and len(call.args) == 2:
        return Binary(node.op, *call.args, T_BOOL)
    return None


def _is_npos(e: Any) -> bool:
    while isinstance(e, N.FieldAccess) and e.field_name != "npos":
        e = e.receiver
    return isinstance(e, N.FieldAccess)


def _compared(node: Any) -> Any:
    """``strcmp(a, b) < 0`` is ``a < b``."""
    if isinstance(node, Binary) and node.op in ("<", "<=", ">", ">=", "==", "!=") and isinstance(node.right, Lit) and node.right.value == 0 and isinstance(node.left, N.Call) and node.left.callee == "strcmp" and len(node.left.args) == 2:
        return Binary(node.op, *node.left.args, N.T_BOOL)
    return node


def _presence(node: Any) -> UIRExpr | None:
    """``m.count(k) > 0`` asks whether the key is there, ``s.find(x) != std::string::npos`` whether the text is."""
    if isinstance(node, Binary) and node.op in ("==", "!=") and _is_npos(node.right) and isinstance(node.left, Intrinsic) and node.left.name in ("str_find", "str_rfind"):
        return Binary(node.op, node.left, Lit(T_I64, -1), T_BOOL)
    if (isinstance(node, Binary) and isinstance(node.right, Lit) and isinstance(node.left, N.Ternary) and isinstance(node.left.cond, Intrinsic) and node.left.cond.name == "dict_has"
            and isinstance(node.left.then_expr, Lit) and node.left.then_expr.value == 1):
        asked = (node.op, node.right.value)
        if asked in ((">", 0), ("!=", 0), ("==", 1), (">=", 1)):
            return node.left.cond
        if asked in (("==", 0), ("<", 1), ("!=", 1)):
            return N.Unary("!", node.left.cond, T_BOOL)
    return None


_READS = frozenset({"list_len", "list_get", "list_contains", "list_find", "list_copy", "str_join"})


def _fixed_lists(parts, walk) -> None:
    """``List.of(...)`` cannot be changed. Only programs that visibly just read such a list are translated."""
    fixed = {id(n) for part in parts for n in walk(part) if getattr(n, "is_fixed", False)}
    if not fixed:
        return
    names = {n.name for part in parts for n in walk(part) if isinstance(n, (N.Decl, N.UIRConst)) and id(n.init if isinstance(n, N.Decl) else n.value) in fixed}
    read: set[int] = {id(n.init if isinstance(n, N.Decl) else n.value) for part in parts for n in walk(part) if isinstance(n, (N.Decl, N.UIRConst))}
    for part in parts:
        for n in walk(part):
            if isinstance(n, Intrinsic) and n.name in _READS:
                read.update(map(id, n.args))
            elif isinstance(n, N.Index):
                read.add(id(n.receiver))
            elif isinstance(n, N.ForEach):
                read.add(id(n.iterable))
            elif isinstance(n, N.Assign) and isinstance(n.target, N.Index):
                read.discard(id(n.target.receiver))
                fixed.add(id(n.target.receiver)) if getattr(n.target.receiver, "name", "") in names else None
    if any((id(n) in fixed or (isinstance(n, Var) and n.name in names)) and id(n) not in read for part in parts for n in walk(part)):
        raise ValueError("source uses constructs this engine does not model: a list of List.of or Arrays.asList that may be changed")


def _builders(mod: N.UIRModule, walk) -> None:
    """A StringBuilder is a text that grows, as long as only its own function has it."""
    lang = mod.source_lang

    def base(e):
        links = []
        while isinstance(e, MethodCall) and (lang, e.method) in _BUILD and len(e.args) == 1:
            links.append(e.args[0])
            e = e.receiver
        return (e, links[::-1]) if links and isinstance(e, Var) and e.ty == T_STR else (None, [])

    for whole in [f.body for f in mod.functions] + [m.body for s in mod.structs for m in [*s.methods, *s.static_methods]] + [mod.main_body]:
        grown: set[str] = set()
        for body in [whole] + [v for n in walk(whole) for v in vars(n).values() if isinstance(v, list)]:
            for at in range(len(body) - 1, -1, -1):
                target, added = base(body[at].expr) if isinstance(body[at], N.ExprStmt) else (None, [])
                if target is not None:
                    grown.add(target.name)
                    body[at:at + 1] = [N.AugAssign(Var(target.name, T_STR), "+", a if a.ty == T_STR else N.Cast(a, T_STR)) for a in added]
        if not grown:
            continue
        own = {n.name for n in walk(whole) if isinstance(n, N.Decl) and isinstance(n.init, N.Cast) and n.init.target_ty == T_STR}
        fine = {id(n.target) for n in walk(whole) if isinstance(n, N.AugAssign)}
        for n in walk(whole):
            if isinstance(n, MethodCall) and (lang, n.method) in _BUILT:
                fine.add(id(n.receiver))
            elif isinstance(n, N.FieldAccess) and (lang, n.field_name) in _BUILT:
                fine.add(id(n.receiver))
            elif isinstance(n, N.Print):
                fine.update(map(id, n.args))
        if not grown <= own or any(isinstance(n, Var) and n.name in grown and id(n) not in fine for n in walk(whole)):
            raise ValueError("source uses constructs this engine does not model: a StringBuilder that something else also holds")


def _over_letters(mod: N.UIRModule, walk) -> None:
    """A loop over the characters of a text, each of which is a number here, as ``char`` is in these languages."""
    lang, count = mod.source_lang, 0
    call = {"java": "toCharArray", "rust": "chars"}.get(lang)
    if lang in ECMA:
        return
    for part in (mod.structs, mod.functions, [mod.main_body]):
        bodies = [v for node in walk(part) for v in vars(node).values() if isinstance(v, list)] + ([mod.main_body] if part == [mod.main_body] else [])
        for body in bodies:
            for at in range(len(body) - 1, -1, -1):
                loop = body[at]
                if not isinstance(loop, N.ForEach):
                    continue
                text = loop.iterable
                if call and isinstance(text, MethodCall) and text.method == call and not text.args:
                    text = text.receiver
                elif call:
                    continue
                if text.ty != T_STR:
                    continue
                if getattr(loop, "is_reference", False) and any(
                        (isinstance(n, (N.Assign, N.AugAssign)) and isinstance(n.target, Var) and n.target.name == loop.var) or
                        (isinstance(n, Intrinsic) and n.name.startswith(("pre_", "post_")) and any(isinstance(a, Var) and a.name == loop.var for a in n.args)) or
                        (isinstance(n, N.Call) and any(f.name == n.callee and i < len(f.params) and f.params[i].is_ref for f in mod.functions
                                                      for i, a in enumerate(n.args) if isinstance(a, Var) and a.name == loop.var)) for n in walk(loop.body)):
                    raise ValueError("source uses constructs this engine does not model: a loop that changes the letters of a text")
                count += 1
                inside = {id(n) for n in walk(loop.body)}
                if not any(isinstance(n, N.Decl) and n.name == loop.var for n in walk(loop.body)) and any(
                        (isinstance(n, N.Decl) and n.name == loop.var) or (isinstance(n, N.ForRange) and n.var == loop.var) for p in (mod.structs, mod.functions, mod.main_body) for n in walk(p) if id(n) not in inside):
                    old, loop.var = loop.var, f"um_letter{count}_{loop.var}"   # the name means a number somewhere else
                    for n in walk(loop.body):
                        if isinstance(n, Var) and n.name == old:
                            n.name = loop.var
                held, i = Var(f"um_text{count}", T_STR), Var(loop.index_var or f"um_at{count}", T_I64)
                kind = loop.var_ty if loop.var_ty.is_int else T_I64
                letter = N.Decl(loop.var, kind, Intrinsic("ord", [Intrinsic("str_char_at", [held, i], T_STR)], T_I64))
                mod.char_names.setdefault(loop.var, True)
                length = "str_len" if lang == "rust" else "str_byte_len" if lang == "cpp" else "str_utf16_len"
                loop.body.insert(0, letter)
                body[at:at + 1] = [N.Decl(held.name, T_STR, text), N.ForRange(i.name, T_I64, Lit(T_I64, 0), Intrinsic(length, [held], T_I64), None, loop.body)]


    copies = [n for n in walk([mod.structs, mod.functions, mod.main_body]) if isinstance(n, N.Decl)]
    more = True
    while more:   # let d = c
        more = False
        for d in copies:
            if isinstance(d.init, Var) and mod.char_names.get(d.init.name) and d.ty.is_int and d.name not in mod.char_names:
                mod.char_names[d.name] = all(o is d or (isinstance(o.init, Var) and bool(mod.char_names.get(o.init.name))) for o in copies if o.name == d.name)
                more = True


_SIGNED, _UNSIGNED = {"i32", "i64"}, {"u8", "u16", "u32", "u64"}


def _fill(mod: N.UIRModule, parts, rewrite, walk) -> None:
    """A width in a format of C or Rust. C counts the bytes of a text and Rust its characters."""
    if mod.source_lang not in ("c", "cpp", "rust"):
        return
    from universal_migrator.uir.frontends.python_fe import parse_python_to_uir
    from universal_migrator.uir.python_library import _SPEC, _TEXT, fixed
    from universal_migrator.uir.typecheck import infer_types

    used = set()

    def as_told(value, kind, bits):
        """``%u`` reads a signed number as an unsigned one and ``%d`` the other way round."""
        if (isinstance(value, Lit) and isinstance(value.value, int) and 0 <= value.value < 1 << 31) or (isinstance(value, Intrinsic) and value.ty == T_I64):
            return value   # what counts something is never negative
        if kind == "unsigned" and value.ty.kind in _SIGNED:
            return N.Cast(value, N.T_U32 if bits or value.ty.kind == "i32" else N.T_U64)
        if kind == "signed" and value.ty.kind in ("u32", "u64"):
            return N.Cast(value, N.T_I32 if bits or value.ty.kind == "u32" else T_I64)
        return value

    def change(node):
        if isinstance(node, MethodCall) and node.method == "in debug" and node.receiver.ty.name.startswith("Option_") and mod.source_lang == "rust":
            node.method, node.ty = "um_debug", T_STR
        if not isinstance(node, MethodCall) or node.method != "format to":
            return node
        if len(node.args) == 3 and isinstance(node.args[0], Lit) and node.args[0].value in ("*>", "*<"):
            value = node.receiver
            width_arg = node.args[2]
            if value.ty != T_STR or not width_arg.ty.is_int:
                raise ValueError(f"unsupported dynamic format {node.args[0].value} for {value.ty} and {width_arg.ty}")
            used.add("_um_c_pad_str")
            w_expr = width_arg if width_arg.ty == T_I64 else N.Cast(width_arg, T_I64)
            return N.Call("_um_c_pad_str", [value, w_expr, Lit(N.T_BOOL, node.args[0].value == "*<")], T_STR)
        value, spec = node.receiver, _SPEC.match(node.args[0].value)
        if value.ty.kind == "i64" and value.ty.bits == N.T_LETTER.bits:   # {:>3} of a character
            value = Intrinsic("chr", [value], T_STR)
        if (made := fixed(value, node.args[0].value, mod.source_lang == "rust")) is not None:
            value, spec = made
            if not spec["width"]:
                return value
            used.add("_um_text_fill")
            before = {"<": 0, ">": 2, "^": 1}[spec["side"] or ">"]
            return N.Call("_um_text_fill", [value, Lit(T_I64, int(spec["width"])), Lit(T_STR, spec["fill"] or " "), Lit(T_I64, before)], T_STR)
        if len(node.args) > 1:
            kind, _, bits = node.args[1].value.partition(" ")
            value = as_told(value, kind, bits)
            if not node.args[0].value:
                return value
            wanted = {"str"} if kind == "text" else _SIGNED | _UNSIGNED
        else:
            wanted = {"str"} | _SIGNED | _UNSIGNED
        if spec is None or value.ty.kind not in wanted:
            raise ValueError(f"unsupported format with a width of {node.args[0].value} for a value of type {value.ty}")
        width = Lit(T_I64, int(spec["width"]))
        if spec["zero"]:
            used.add("_um_int_fill")
            return N.Call("_um_int_fill", [N.Cast(value, T_I64) if value.ty != T_I64 else value, width], T_STR)
        used.add("_um_text_fill")
        text = value if value.ty == T_STR else N.Cast(value, T_STR)
        before = {"<": 0, ">": 2, "^": 1}[spec["side"] or ("<" if value.ty == T_STR else ">")]
        return N.Call("_um_text_fill", [text, width, Lit(T_STR, spec["fill"] or " "), Lit(T_I64, before)], T_STR)

    def count(node):
        if isinstance(node, Intrinsic) and node.name == "str_len":
            node.name = "str_byte_len"
        return node

    for part in parts:
        rewrite(part, change)
    for name in sorted(used - {f.name for f in mod.functions}):
        made = infer_types(parse_python_to_uir(_TEXT[name])).functions
        if mod.source_lang != "rust":
            rewrite(made, count)
        mod.functions[:0] = made


def settle_library(mod: N.UIRModule) -> None:
    """Replace every call the table knows. Runs once the types are known."""
    lang = mod.source_lang
    from universal_migrator.uir.closed import _rewrite, walk

    parts = (mod.constants, mod.structs, mod.functions, mod.main_body)
    if any(isinstance(n, N.Call) and n.callee in ("_um_rounds", "_um_hex") for part in parts for n in walk(part)):
        _add_checks(mod, parts, _rewrite, walk)
    if lang == "python":
        from universal_migrator.uir.python_library import settle_python

        def number(node):   # int(s) is a conversion of a number until the type of s is known
            if isinstance(node, N.Cast) and node.expr.ty == T_STR and node.ty in (T_I64, N.T_F64):
                return Intrinsic("str_to_int" if node.ty == T_I64 else "str_to_float", [node.expr], node.ty)
            return node

        for part in parts:
            _rewrite(part, number)
        settle_python(mod)
    if lang == "c":
        for part in parts:
            if any(isinstance(n, Binary) and n.op in ("==", "!=", "<", "<=", ">", ">=") and n.left.ty == T_STR == n.right.ty for n in walk(part)):
                raise ValueError("source uses constructs this engine does not model: a comparison of two pointers to text, which is not one of the text")
            _rewrite(part, _compared)
    if lang not in LANGUAGES:
        _fill(mod, parts, _rewrite, walk)
        return
    _over_letters(mod, walk)
    if mod.grids:
        _check_grids(mod, walk)
    if lang in ("rust", "cpp"):
        def rows(e):
            if isinstance(e, Intrinsic) and e.name == "list_fill" and e.args[0].ty.kind == "u64" and not isinstance(e.args[0], Lit):
                e.args[0] = N.Cast(e.args[0], T_I64)
            if isinstance(e, Intrinsic) and e.name == "grid_fill":
                if (made := grid(e.args[0], e.args[1], item_type(item_type(e.ty)), e.args[2])) is None:
                    raise ValueError("source uses constructs this engine does not model: vec! of lists of these values")
                return made
            return e

        for part in parts:
            _rewrite(part, rows)
    if lang == "csharp":
        def written(e):   # string.Join writes each item as text
            if isinstance(e, Intrinsic) and e.name == "str_join" and item_type(e.args[1].ty) != T_STR:
                if (made := joined(e.args[1], e.args[0])) is None:
                    raise ValueError("source uses constructs this engine does not model: string.Join of these items")
                return made
            return e

        for part in parts:
            _rewrite(part, written)
    if lang in ("java", "csharp"):
        _builders(mod, walk)

    def statements(body: list) -> None:
        for i, st in enumerate(body):
            call = st.expr if isinstance(st, N.ExprStmt) else None
            if not isinstance(call, MethodCall):
                continue
            build = STATEMENTS[lang].get((call.receiver.ty.kind, call.method, len(call.args)))
            recv, args = call.receiver, call.args
            if isinstance(recv, Var) and args and (shared := _FUNCTIONS.get((lang, recv.name, call.method, len(args)))):
                build, recv, args = shared, args[0], args[1:]
            if build and (made := build(recv, args)) is not None:
                body[i] = made

    for part in parts:
        for node in list(walk(part)):
            for value in vars(node).values():
                if isinstance(value, list) and value and isinstance(value[0], N.UIRStmt):
                    statements(value)
    statements(mod.main_body)
    written = {id(n.target) for part in parts for n in walk(part) if isinstance(n, N.Assign)}
    known: set[int] = set()

    def change(node):
        if (made := _parsed(node, lang)) is not node:
            return made
        if isinstance(node, Intrinsic) and node.name == "truthy":
            what = node.args[0]
            if what.ty == T_BOOL:
                return what
            if what.ty == T_STR:
                return Binary("!=", what, Lit(T_STR, ""), T_BOOL)
            if what.ty.is_int:
                return Binary("!=", what, Lit(what.ty, 0), T_BOOL)
            raise ValueError(f"source uses constructs this engine does not model: a condition of the type {what.ty}")
        if (made := _ordering(node, lang)) is not None or (made := _presence(node)) is not None:
            return made
        if (made := meaning(node, lang)) is not None:
            if hasattr(node, "is_char"):
                made.is_char = node.is_char
            return made
        if lang == "cpp" and isinstance(node, N.Index) and node.receiver.ty.kind == "dict" and id(node) not in written:
            looked_up.append(node)
        if isinstance(node, N.Ternary) and isinstance(node.cond, Intrinsic) and node.cond.name == "dict_has" and isinstance(node.then_expr, N.Index) and [node.then_expr.receiver, node.then_expr.index] == node.cond.args:
            known.add(id(node.then_expr))
        return node

    looked_up: list[N.Index] = []
    for part in parts:
        for node in walk(part):   # new ArrayList<>(10) holds what its variable says
            if isinstance(node, N.Decl) and isinstance(node.init, MethodCall) and node.init.method == "new list" and node.ty.kind == "list" and node.init.args[0].elem_ty == T_ANY:
                node.init.args[0].elem_ty, node.init.args[0].ty = node.ty.params[0], node.ty
        counted = {id(n.stop) for n in walk(part) if isinstance(n, N.ForRange)}   # those say what they count already
        _rewrite(part, change)
        for node in walk(part):
            if isinstance(node, Intrinsic) and node.name == "str_len" and id(node) not in counted:   # what the language itself counts
                node.name = "str_byte_len" if lang in ("cpp", "rust") else "str_utf16_len"
    _add_checks(mod, parts, _rewrite, walk)
    _fill(mod, parts, _rewrite, walk)
    if lang == "java":
        _fixed_lists(parts, walk)
    looked_up = [n for n in looked_up if id(n) not in known]
    if looked_up:
        _default_items(mod, parts, looked_up, _rewrite, walk)


def _default_items(mod, parts, looked_up, rewrite, walk) -> None:
    """In C++ reading ``m[k]`` adds a missing key with a zero. That can be told apart only by asking which keys there are."""
    asks = any((isinstance(n, Intrinsic) and n.name in ("dict_len", "dict_has", "dict_keys", "dict_get")) or (isinstance(n, N.ForEach) and n.iterable.ty.kind == "dict") for part in parts for n in walk(part))
    ids = {id(n) for n in looked_up}

    def value(node):
        zero = _ZERO.get(node.ty.kind)
        if zero is None:
            raise ValueError("source uses constructs this engine does not model: reading an element that a map may lack")
        return Intrinsic("dict_get_or", [node.receiver, node.index, Lit(node.ty, zero)], node.ty)

    for part in parts:
        for node in walk(part):
            for body in [v for v in vars(node).values() if isinstance(v, list)] + ([part] if part is mod.main_body else []):
                for i, st in enumerate(body):
                    if isinstance(st, N.AugAssign) and id(st.target) in ids:   # this one adds the key anyway
                        body[i] = N.Assign(st.target, Binary(st.op, value(st.target), st.value, st.target.ty))
                        ids.discard(id(st.target))
    if ids and asks:
        raise ValueError("source uses constructs this engine does not model: reading an element of a map, which adds the key in C++, in a program that asks which keys there are")
    if ids:
        for part in parts:
            rewrite(part, lambda node: value(node) if id(node) in ids else node)


__all__ = ["LANGUAGES", "METHODS", "MEMBERS", "STATEMENTS", "item_type", "meaning", "settle_library"]
