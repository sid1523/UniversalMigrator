"""What the methods of text, lists and maps mean in each source language.

A frontend leaves ``receiver.method(args)`` as it reads it. Once inference knows what the receiver is, this table says which
operation the call is. Knowing the type first matters: ``size``, ``contains`` or ``add`` of a program's own class is not a
list operation, and ``substr(2, 3)`` in C++ is not ``substring(2, 3)`` in Java. A call that is not listed stays a method
call, and ``validate_closed`` rejects it by name.
"""
from __future__ import annotations

from typing import Any, Callable

from universal_migrator.uir import nodes as N
from universal_migrator.uir.nodes import T_ANY, T_BOOL, T_I64, T_STR, T_VOID, Binary, Intrinsic, Lit, MethodCall, UIRExpr, Var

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


def _add_checks(mod: N.UIRModule, parts, rewrite, walk) -> None:
    from universal_migrator.uir.frontends.python_fe import parse_python_to_uir
    from universal_migrator.uir.typecheck import infer_types

    used = {n.callee for part in parts for n in walk(part) if isinstance(n, N.Call)} & _CHECKED.keys()
    length = "str_byte_len" if mod.source_lang == "cpp" else "str_utf16_len"

    def spell(node):
        if isinstance(node, Intrinsic) and node.name == "str_len":
            node.name = length
        elif isinstance(node, N.Slice):
            return Intrinsic("str_slice", [node.receiver, node.start, node.stop], T_STR)
        return node

    for name in sorted(used - {f.name for f in mod.functions}):
        made = infer_types(parse_python_to_uir(_CHECKED[name])).functions
        rewrite(made, spell)
        mod.functions[:0] = made


def _same_kind(name: str, ty: N.UIRType) -> Builder:
    """A search for a value of another type finds nothing in Java, and is no program elsewhere."""
    return lambda recv, args: Intrinsic(name, [recv, *args], ty) if item_type(recv.ty) == args[0].ty or isinstance(args[0], Lit) and args[0].ty.is_int and item_type(recv.ty).is_int and args[0].ty != N.T_I32 else None


def _join(recv, args):
    return Intrinsic("str_join", [args[0], recv], T_STR) if item_type(recv.ty) == T_STR else None


def _last(recv, args):
    return N.Index(recv, Binary("-", Intrinsic("list_len", [recv], T_I64), Lit(T_I64, 1), T_I64), item_type(recv.ty))


def _itself(recv, args):
    return recv


def _copy(recv, args):
    return Intrinsic("list_copy", [recv], recv.ty) if recv.ty.kind == "list" else None


def _get_or(recv, args):
    return Intrinsic("dict_get_or", [recv, *args], item_type(recv.ty))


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
    ("str", "equals", 1): _equals, ("str", "concat", 1): lambda r, a: Binary("+", r, a[0], T_STR),
    ("str", "toString", 0): _itself, ("list", "get", 1): _to("list_get"), ("list", "contains", 1): _same_kind("list_contains", T_BOOL), ("list", "indexOf", 1): _same_kind("list_find", T_I64),
    ("dict", "get", 1): _to("dict_get"), ("dict", "getOrDefault", 2): _get_or, ("dict", "containsKey", 1): _to("dict_has", T_BOOL),
}
_CSHARP = {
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
_RUST = {
    ("str", "len", 0): _to("str_byte_len", T_I64), ("list", "len", 0): _LEN["list"], ("dict", "len", 0): _LEN["dict"], **_both((("is_empty", 0),), _EMPTY),
    ("str", "contains", 1): _with_text("str_contains", T_BOOL), ("str", "starts_with", 1): _with_text("str_starts", T_BOOL), ("str", "ends_with", 1): _with_text("str_ends", T_BOOL),
    ("str", "to_lowercase", 0): _to("str_lower", T_STR), ("str", "to_uppercase", 0): _to("str_upper", T_STR), ("str", "trim", 0): _to("str_strip", T_STR),
    ("str", "replace", 2): _replace, ("str", "repeat", 1): _rust_repeat,
    **{("str", name, 0): _itself for name in ("as_str", "to_owned", "to_string", "clone", "into", "as_ref")},
    ("list", "contains", 1): _to("list_contains", T_BOOL), ("list", "join", 1): _join, ("list", "clone", 0): _copy, ("list", "to_vec", 0): _copy, ("list", "iter", 0): _itself,
    ("dict", "contains_key", 1): _to("dict_has", T_BOOL),
}
_ECMA = {
    ("str", "includes", 1): _to("str_contains", T_BOOL), ("str", "startsWith", 1): _to("str_starts", T_BOOL), ("str", "endsWith", 1): _to("str_ends", T_BOOL),
    ("str", "indexOf", 1): _to("str_find", T_I64), ("str", "lastIndexOf", 1): _to("str_rfind", T_I64),
    ("str", "toUpperCase", 0): _to("str_upper", T_STR), ("str", "toLowerCase", 0): _to("str_lower", T_STR), ("str", "trim", 0): _to("str_strip", T_STR),
    ("str", "slice", 1): _slice, ("str", "slice", 2): _slice, ("str", "substring", 1): _js_substring, ("str", "substring", 2): _js_substring, ("str", "charAt", 1): _js_char,
    ("str", "repeat", 1): _repeat, ("str", "replaceAll", 2): _js_replace_all, ("str", "split", 1): _js_split,
    ("list", "includes", 1): _to("list_contains", T_BOOL), ("list", "indexOf", 1): _to("list_find", T_I64), ("list", "join", 1): _join,
    ("list", "slice", 0): _copy, ("list", "slice", 1): _slice, ("list", "slice", 2): _slice,
    ("dict", "has", 1): _to("dict_has", T_BOOL), ("dict", "get_or", 2): _get_or,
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
            ("str", "push_back", 1): _append_text},
    "rust": {("list", "push", 1): _PUSH, ("list", "clear", 0): _do("list_clear"), ("list", "sort", 0): _sort, ("list", "reverse", 0): _do("list_reverse"), ("dict", "insert", 2): _set_item,
             ("str", "push_str", 1): _append_text, ("str", "push", 1): _append_text},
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
    if any((id(n) in fixed or isinstance(n, Var) and n.name in names) and id(n) not in read for part in parts for n in walk(part)):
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
                count += 1
                held, i = Var(f"um_text{count}", T_STR), Var(loop.index_var or f"um_at{count}", T_I64)
                kind = loop.var_ty if loop.var_ty.is_int else T_I64
                letter = N.Decl(loop.var, kind, Intrinsic("ord", [Intrinsic("str_char_at", [held, i], T_STR)], T_I64))
                mod.char_names.setdefault(loop.var, True)
                length = "str_len" if lang == "rust" else "str_byte_len" if lang == "cpp" else "str_utf16_len"
                loop.body.insert(0, letter)
                body[at:at + 1] = [N.Decl(held.name, T_STR, text), N.ForRange(i.name, T_I64, Lit(T_I64, 0), Intrinsic(length, [held], T_I64), None, loop.body)]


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
        if isinstance(value, Lit) and isinstance(value.value, int) and 0 <= value.value < 1 << 31 or isinstance(value, Intrinsic) and value.ty == T_I64:
            return value   # what counts something is never negative
        if kind == "unsigned" and value.ty.kind in _SIGNED:
            return N.Cast(value, N.T_U32 if bits or value.ty.kind == "i32" else N.T_U64)
        if kind == "signed" and value.ty.kind in ("u32", "u64"):
            return N.Cast(value, N.T_I32 if bits or value.ty.kind == "u32" else T_I64)
        return value

    def change(node):
        if not isinstance(node, MethodCall) or node.method != "format to":
            return node
        value, spec = node.receiver, _SPEC.match(node.args[0].value)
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
    asks = any(isinstance(n, Intrinsic) and n.name in ("dict_len", "dict_has", "dict_keys", "dict_get") or isinstance(n, N.ForEach) and n.iterable.ty.kind == "dict" for part in parts for n in walk(part))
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
