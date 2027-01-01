"""``struct Stack<T>``: a generic record that is used with one type only is read as the record of that type.

A generic function is made for each of the types that it is called with: see ``generic`` in rust_library.py.
"""
from __future__ import annotations

from dataclasses import replace

from universal_migrator.uir.frontends.brace_tokens import Tok

_FAIL = "source uses constructs this engine does not model: "


def _angles(tokens: list[Tok], at: int) -> int:
    """The place after the brackets that open at this one."""
    depth = 0
    while at < len(tokens):
        t = tokens[at]
        if t.kind == "OP":
            depth += {"<": 1, "<<": 2, ">": -1, ">>": -2}.get(t.text, 0)
        at += 1
        if depth <= 0:
            return at
    return at


def _function_type(tokens: list[Tok], i: int) -> tuple[list[str], str, int] | None:
    """``Fn(A, B) -> C`` at this place: the types that it takes, what it gives, and the place after it."""
    if tokens[i].text not in ("Fn", "FnMut", "FnOnce", "fn") or tokens[i + 1].text != "(":
        return None
    takes, depth, i = [[]], 1, i + 2
    while depth:
        t = tokens[i]
        depth += {"(": 1, ")": -1, "<": 1, ">": -1, ">>": -2, "[": 1, "]": -1}.get(t.text, 0) if t.kind == "OP" else 0
        if t.text == "," and depth == 1:
            takes.append([])
        elif depth:
            takes[-1].append(t.text)
        i += 1
    gives: list[str] = []
    if tokens[i].text == "->":
        i += 1
        depth = 0
        while depth or tokens[i].text not in (",", ")", ">", "{", "+", "where", ">>"):
            depth += {"(": 1, ")": -1, "<": 1, ">": -1, ">>": -2, "[": 1, "]": -1}.get(tokens[i].text, 0)
            gives.append(tokens[i].text)
            i += 1
    return [" ".join(t) for t in takes if t], " ".join(gives), i


def takes_functions(tokens: list[Tok], start: int, end: int) -> tuple[dict[str, tuple[int, int, list[str], str]], set[str]]:
    """For ``fn f<F: Fn(i32) -> i32>(g: F, n: i32)``: g, with where its parameter stands and what it takes and gives. And F."""
    at = start + 2
    bounds: dict[str, tuple] = {}
    if tokens[at].text == "<":
        at = _angles(tokens, at)
    opens = at
    head = next(k for k in range(opens, end) if tokens[k].text == "{" or tokens[k].text == ";")
    for k in range(start, head):
        if tokens[k].kind == "IDENT" and tokens[k + 1].text == ":" and not opens < k < _closed(tokens, opens) and (told := _function_type(tokens, k + 2)):
            bounds[tokens[k].text] = told[:2]
    out = {}
    k, last = opens + 1, _closed(tokens, opens)
    while k < last:
        first, depth = k, 0
        while k < last and (depth or tokens[k].text != ","):
            depth += {"(": 1, ")": -1, "<": 1, ">": -1, ">>": -2, "[": 1, "]": -1}.get(tokens[k].text, 0) if tokens[k].kind == "OP" else 0
            k += 1
        name = first + (tokens[first].text == "mut")
        if tokens[name].kind == "IDENT" and tokens[name + 1].text == ":":
            i = name + 2
            while tokens[i].text in ("&", "mut", "impl", "dyn") or tokens[i].kind == "LIFETIME":
                i += 1
            told = _function_type(tokens, i) or bounds.get(tokens[i].text)
            if told:
                out[tokens[name].text] = (first, min(k + 1, last), told[0], told[1])
        k += 1
    return out, set(bounds)


def _closed(tokens: list[Tok], at: int) -> int:
    depth = 0
    while True:
        depth += {"(": 1, ")": -1}.get(tokens[at].text, 0) if tokens[at].kind == "OP" else 0
        if not depth:
            return at
        at += 1


def marked(tokens: list[Tok], start: int, end: int, functions: dict, text: object) -> str:
    """The text of the function without the parameters that are functions, and with marks where those are called."""
    cuts = [(a, b, "") for a, b, _, _ in functions.values()]
    for k in range(start, end):
        name = tokens[k].text
        if tokens[k].kind == "IDENT" and name in functions and tokens[k + 1].text == "(" and tokens[k - 1].text not in (".", "fn"):
            last = _closed(tokens, k + 1)
            cuts += [(k, k + 1, f"UMFN_{name}"), (last, last, f"{',' if last > k + 2 else ''} UMARGS_{name}")]
    out = ""
    for a, b, new in sorted(cuts):
        out += text(start, a) + new
        start = b
    return out + text(start, end)


def type_names(tokens: list[Tok]) -> list[str]:
    """The types that ``<'a, T: Ord, const N: usize>`` names, without those that are functions."""
    depth, first, out = 0, True, []
    for k, t in enumerate(tokens):
        if t.text in ("Fn", "FnMut", "FnOnce") and out and depth == 1 and tokens[k - 1].text == ":":
            out.pop()
        if t.kind == "OP" and t.text in "<<>>([)]":
            depth += {"<": 1, "<<": 2, ">": -1, ">>": -2, "(": 1, "[": 1, ")": -1, "]": -1}[t.text]
            first = first or (t.text == "<" and depth == 1)
        elif t.text == "," and depth == 1:
            first = True
        elif first and depth == 1:
            if t.kind == "IDENT":
                out.append(t.text)
            first = False
    return out


def one_type(tokens: list[Tok]) -> list[Tok]:
    """The tokens with the type in place of ``T`` in each generic record."""
    texts = [t.text for t in tokens]   # std::cmp::Ordering is Ordering
    paths = {i + k for i in range(len(tokens) - 2) if texts[i + 1:i + 3] == ["::", "Ordering"] and texts[i] == "cmp" for k in ((-2, -1, 0, 1) if texts[i - 1] == "::" and texts[i - 2] in ("std", "core") else (0, 1))}
    if paths:
        tokens = [t for i, t in enumerate(tokens) if i not in paths]
    records = {tokens[i + 1].text: names for i in range(len(tokens) - 2)
               if tokens[i].text in ("struct", "enum") and tokens[i].kind == "IDENT" and tokens[i + 2].text == "<" and (names := type_names(tokens[i + 2:_angles(tokens, i + 2)]))}
    for name, kinds in records.items():
        tokens = _settled(tokens, name, kinds)
    return tokens


def _settled(tokens: list[Tok], name: str, kinds: list[str]) -> list[Tok]:
    own: list[tuple[int, int, list[str]]] = []   # from, to, and the names of the types there
    i = 0
    while i < len(tokens):
        if tokens[i].text in ("struct", "enum") and tokens[i + 1].text == name:
            own.append((i, _end(tokens, i), kinds))
        elif tokens[i].text == "impl" and tokens[i + 1].text == "<" and tokens[i].kind == "IDENT":
            after = _angles(tokens, i + 1)
            head = next(k for k in range(after, len(tokens)) if tokens[k].text == "{" or tokens[k].kind == "EOF")
            if any(t.text == name for t in tokens[after:head]) and (names := type_names(tokens[i + 1:after])):
                own.append((i, _end(tokens, i), names))
        i += 1
    inside = {k: names for a, b, names in own for k in range(a, b)}
    found: dict[str, list[Tok]] = {}
    for i, t in enumerate(tokens):
        if t.kind != "IDENT" or t.text != name:
            continue
        at = i + 1 + (tokens[i + 1].text == "::" and tokens[i + 2].text == "<")
        if tokens[at].text == "<":
            told = tokens[at + 1:_angles(tokens, at) - 1]
            if not any(x.kind == "IDENT" and x.text in inside.get(i, ()) for x in told) and not all(x.text == "_" for x in told):
                found["".join(x.text for x in told if x.kind != "LIFETIME")] = told
        elif i not in inside and _unwritten(tokens, i):
            raise ValueError(f"{_FAIL}a {name} whose types are not written where it is made")
    if not found:
        raise ValueError(f"{_FAIL}{name}, which is made for any type, without the type")
    if len(found) > 1:
        raise ValueError(f"{_FAIL}{name} with more than one type")
    parts, depth = [[]], 0
    for t in next(iter(found.values())):
        depth += {"<": 1, "<<": 2, ">": -1, ">>": -2, "(": 1, "[": 1, ")": -1, "]": -1}.get(t.text, 0) if t.kind == "OP" else 0
        if t.text == "," and depth == 0:
            parts.append([])
        elif t.kind != "LIFETIME":
            parts[-1].append(t)
    parts = [p for p in parts if p]
    if len(parts) != len(kinds):
        raise ValueError(f"{_FAIL}{name} without all its types")
    out: list[Tok] = []
    for i, t in enumerate(tokens):
        names = inside.get(i, ())
        if t.kind == "IDENT" and t.text in names and tokens[i - 1].text != ".":
            if len(names) != len(kinds):
                raise ValueError(f"{_FAIL}an impl of {name} with types of its own")
            out += [replace(p, line=t.line, col=t.col) for p in parts[list(names).index(t.text)]]
        else:
            out.append(t)
    return out


def _end(tokens: list[Tok], i: int) -> int:
    """The place after the block, or after the ``;``, that the item at this one ends with."""
    depth = 0
    while tokens[i].kind != "EOF":
        t = tokens[i]
        i += 1
        if t.kind == "OP":
            depth += {"{": 1, "}": -1, "(": 1, ")": -1}.get(t.text, 0)
            if depth == 0 and t.text in ("}", ";"):
                break
    return i


def _unwritten(tokens: list[Tok], i: int) -> bool:
    """Whether this one is in a ``let`` that does not say of what type it is."""
    while tokens[i].text not in (";", "{", "}"):
        if tokens[i].text == "let":
            return not any(t.text == ":" for t in tokens[i + 1:next(k for k in range(i, len(tokens)) if tokens[k].text in ("=", ";"))])
        i -= 1
    return False
