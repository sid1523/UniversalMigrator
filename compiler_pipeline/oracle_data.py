"""Random programs over text, lists, maps and objects, for the differential oracle.

``oracle.py`` generates integer programs. These use the same runner and add the types that real programs are made of.
A program is a tree of tuples with a type at every expression; one table per language spells each operation, so the
expected output always comes from running the source program itself.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, replace
from typing import Any, Callable, Iterator

SOURCES = ("python", "cpp", "java", "rust", "csharp", "javascript", "typescript")
WORDS = ("", "a", "b", "ab", "ba", "Abc", "x y", "zz", "m", "level", " pad ", "a,b", "Z")
ADVERSARIAL_WORDS = (
    "",
    "a",
    "ß",
    "é",
    "²",
    "\u00a0",
    "a\u00a0b",
    "😀",
    "a\x00b",
    "straße",
    "café",
    "x,y,z",
    " pad\u00a0",
)
ADVERSARIAL_INTS = (
    0,
    -1,
    1,
    2147483647,
    -2147483648,
    9223372036854775807,
    -9223372036854775808,
    16777216,
)

# operation: (result type, argument types, {language: spelling}); a language that is missing does not get the operation.


def _every(text: str, **other: str) -> dict[str, str]:
    table = {lang: text for lang in SOURCES}
    if "js" in other:
        other["javascript"] = other["typescript"] = other.pop("js")
    table.update(other)
    return {lang: spelling for lang, spelling in table.items() if spelling}


OPS: dict[str, tuple[str, tuple[str, ...], dict[str, str]]] = {
    "add": ("int", ("int", "int"), _every("({0} + {1})")),
    "sub": ("int", ("int", "int"), _every("({0} - {1})")),
    "mul": ("int", ("int", "int"), _every("({0} * {1})")),
    "min": ("int", ("int", "int"), _every("min({0}, {1})", java="Math.min({0}, {1})", csharp="Math.Min({0}, {1})", cpp="std::min<int64_t>({0}, {1})", rust="({0}).min({1})", js="Math.min({0}, {1})")),
    "max": ("int", ("int", "int"), _every("max({0}, {1})", java="Math.max({0}, {1})", csharp="Math.Max({0}, {1})", cpp="std::max<int64_t>({0}, {1})", rust="({0}).max({1})", js="Math.max({0}, {1})")),
    "abs": ("int", ("int",), _every("abs({0})", java="Math.abs({0})", csharp="Math.Abs({0})", cpp="std::abs({0})", rust="({0}).abs()", js="Math.abs({0})")),
    "lt": ("bool", ("int", "int"), _every("({0} < {1})")),
    "ge": ("bool", ("int", "int"), _every("({0} >= {1})")),
    "eq": ("bool", ("int", "int"), _every("({0} == {1})", javascript="({0} === {1})", typescript="(({0} as number) === ({1} as number))")),
    "and": ("bool", ("bool", "bool"), _every("({0} && {1})", python="({0} and {1})")),
    "or": ("bool", ("bool", "bool"), _every("({0} || {1})", python="({0} or {1})")),
    "not": ("bool", ("bool",), _every("(!{0})", python="(not {0})")),
    "pick_int": ("int", ("bool", "int", "int"), _every("({0} ? {1} : {2})", python="({1} if {0} else {2})", rust="(if {0} {{ {1} }} else {{ {2} }})")),
    "pick_str": ("str", ("bool", "str", "str"), _every("({0} ? {1} : {2})", python="({1} if {0} else {2})", rust="(if {0} {{ {1} }} else {{ {2} }})")),
    "len": ("int", ("str",), _every("len({0})", java="(long) {0}.length()", csharp="{0}.Length", cpp="(int64_t){0}.size()", rust="({0}.len() as i64)", js="{0}.length")),
    "cat": ("str", ("str", "str"), _every("({0} + {1})", rust="format!(\"{{}}{{}}\", {0}, {1})")),
    "text": ("str", ("int",), _every("str({0})", java="String.valueOf({0})", csharp="({0}).ToString()", cpp="std::to_string({0})", rust="({0}).to_string()", js="String({0})")),
    "upper": ("str", ("str",), _every("{0}.upper()", java="{0}.toUpperCase()", csharp="{0}.ToUpper()", cpp="", rust="{0}.to_uppercase()", js="{0}.toUpperCase()")),
    "lower": ("str", ("str",), _every("{0}.lower()", java="{0}.toLowerCase()", csharp="{0}.ToLower()", cpp="", rust="{0}.to_lowercase()", js="{0}.toLowerCase()")),
    "strip": ("str", ("str",), _every("{0}.strip()", java="{0}.trim()", csharp="{0}.Trim()", cpp="", rust="{0}.trim().to_string()", js="{0}.trim()")),
    "repeat": ("str", ("str", "small"), _every("({0} * {1})", java="{0}.repeat({1})", csharp="", cpp="", rust="{0}.repeat({1})", js="{0}.repeat({1})")),
    "replace": ("str", ("str", "word", "str"), _every("{0}.replace({1}, {2})", csharp="{0}.Replace({1}, {2})", cpp="", rust="{0}.replace(&{1}, &{2})", js="{0}.split({1}).join({2})")),
    "find": ("int", ("str", "str"), _every("{0}.find({1})", java="(long) {0}.indexOf({1})", csharp="", cpp="", rust="", js="{0}.indexOf({1})")),
    "count": ("int", ("str", "word"), _every("", python="{0}.count({1})")),
    "head": ("str", ("str", "small"), _every("", python="{0}[:{1}]", js="{0}.slice(0, {1})")),
    "tail": ("str", ("str", "small"), _every("", python="{0}[{1}:]", js="{0}.slice({1})")),
    "back": ("str", ("str",), _every("", python="{0}[::-1]")),
    "has": ("bool", ("str", "str"), _every("({1} in {0})", java="{0}.contains({1})", csharp="{0}.Contains({1})", cpp="({0}.find({1}) != std::string::npos)", rust="{0}.contains(&{1})", js="{0}.includes({1})")),
    "starts": ("bool", ("str", "str"), _every("{0}.startswith({1})", java="{0}.startsWith({1})", csharp="", cpp="", rust="{0}.starts_with(&{1})", js="{0}.startsWith({1})")),
    "same": ("bool", ("str", "str"), _every("({0} == {1})", java="{0}.equals({1})", javascript="({0} === {1})", typescript="(({0} as string) === {1})")),
    "differ": ("bool", ("str", "str"), _every("({0} != {1})", java="!{0}.equals({1})", javascript="({0} !== {1})", typescript="(({0} as string) !== {1})")),
    "before": ("bool", ("str", "str"), _every("({0} < {1})", java="({0}.compareTo({1}) < 0)", csharp="(string.CompareOrdinal({0}, {1}) < 0)")),
    "smin": ("str", ("str", "str"), _every("", python="min({0}, {1})", cpp="std::min({0}, {1})", rust="{0}.min({1})")),
    "smax": ("str", ("str", "str"), _every("", python="max({0}, {1})", rust="{0}.max({1})")),
    "size": ("int", ("ints",), _every("len({0})", java="(long) {0}.size()", csharp="{0}.Count", cpp="(int64_t){0}.size()", rust="({0}.len() as i64)", js="{0}.length")),
    "ssize": ("int", ("strs",), _every("len({0})", java="(long) {0}.size()", csharp="{0}.Count", cpp="(int64_t){0}.size()", rust="({0}.len() as i64)", js="{0}.length")),
    "first": ("int", ("ints",), _every("{0}[0]", java="{0}.get(0)")),
    "last": ("int", ("ints",), _every("{0}[-1]", java="{0}.get({0}.size() - 1)", csharp="{0}[{0}.Count - 1]", cpp="{0}[{0}.size() - 1]", rust="{0}[{0}.len() - 1]", js="{0}[{0}.length - 1]")),
    "sfirst": ("str", ("strs",), _every("{0}[0]", java="{0}.get(0)", rust="{0}[0].clone()")),
    "in": ("bool", ("ints", "int"), _every("({1} in {0})", java="{0}.contains({1})", csharp="{0}.Contains({1})", cpp="", rust="{0}.contains(&{1})", js="{0}.includes({1})")),
    "sin": ("bool", ("strs", "str"), _every("({1} in {0})", java="{0}.contains({1})", csharp="{0}.Contains({1})", cpp="", rust="{0}.contains(&{1})", js="{0}.includes({1})")),
    "sum": ("int", ("ints",), _every("", python="sum({0})")),
    "top": ("int", ("ints",), _every("", python="max({0})")),
    "join": ("str", ("strs",), _every("\"-\".join({0})", java="String.join(\"-\", {0})", csharp="string.Join(\"-\", {0})", cpp="", rust="{0}.join(\"-\")", js="{0}.join(\"-\")")),
    "keys": ("int", ("map",), _every("len({0})", java="(long) {0}.size()", csharp="{0}.Count", cpp="(int64_t){0}.size()", rust="({0}.len() as i64)", js="{0}.size")),
    "known": ("bool", ("map", "str"), _every("({1} in {0})", java="{0}.containsKey({1})", csharp="{0}.ContainsKey({1})", cpp="({0}.count({1}) > 0)", rust="{0}.contains_key(&{1})", js="{0}.has({1})")),
    "get": ("int", ("map", "str"), _every("{0}.get({1}, 0)", java="{0}.getOrDefault({1}, 0L)", csharp="({0}.ContainsKey({1}) ? {0}[{1}] : 0)", cpp="({0}.count({1}) > 0 ? {0}[{1}] : 0)", rust="*{0}.get(&{1}).unwrap_or(&0)", js="({0}.get({1}) ?? 0)")),
    "total": ("int", ("obj",), _every("{0}.total()", csharp="{0}.Total()")),
    "label": ("str", ("obj", "str"), _every("{0}.label({1})", csharp="{0}.Label({1})")),
    "field": ("int", ("obj",), _every("{0}.n", csharp="{0}.N")),
}
_TYPES = {
    "python": {"int": "int", "str": "str", "bool": "bool", "ints": "list[int]", "strs": "list[str]", "map": "dict[str, int]", "obj": "Box"},
    "java": {"int": "long", "str": "String", "bool": "boolean", "ints": "List<Long>", "strs": "List<String>", "map": "Map<String, Long>", "obj": "Box"},
    "csharp": {"int": "long", "str": "string", "bool": "bool", "ints": "List<long>", "strs": "List<string>", "map": "Dictionary<string, long>", "obj": "Box"},
    "cpp": {"int": "int64_t", "str": "std::string", "bool": "bool", "ints": "std::vector<int64_t>", "strs": "std::vector<std::string>", "map": "std::map<std::string, int64_t>", "obj": "Box"},
    "rust": {"int": "i64", "str": "String", "bool": "bool", "ints": "Vec<i64>", "strs": "Vec<String>", "map": "HashMap<String, i64>", "obj": "Box_"},
    "typescript": {"int": "number", "str": "string", "bool": "boolean", "ints": "number[]", "strs": "string[]", "map": "Map<string, number>", "obj": "Box"},
}
_TYPES["javascript"] = _TYPES["typescript"]


@dataclass(frozen=True)
class DataProgram:
    seed: int
    lang: str
    funcs: tuple[tuple, ...]     # (name, ((parameter, type), ...), result type, body, result)
    body: tuple[tuple, ...]
    box: int = 0                 # how Box.add changes its number
    adversarial: bool = False


def generate(seed: int, lang: str, *, size: int = 5, adversarial: bool = False) -> DataProgram:
    """A deterministic random program of ``lang``.

    When ``adversarial=False`` (default), generates a UB-free, exception-free program.
    When ``adversarial=True``, injects real semantic traps: non-ASCII Unicode (including
    ``ß``, ``é``, ``²``, NBSP ``\\u00a0``, emoji ``😀``, embedded NUL ``\\0``), duplicate
    map keys, boundary integers, block shadowing, and mutation during iteration.
    """
    rng = random.Random(f"{lang}:{seed}:adv" if adversarial else f"{lang}:{seed}")
    wild_numbers = adversarial and lang not in ("c", "cpp")   # overflow is undefined there, so nothing could be compared
    one_call, called = lang in ("c", "cpp"), []
    word_pool = (*WORDS, *ADVERSARIAL_WORDS) if adversarial else WORDS
    ops = {name: op for name, op in OPS.items() if lang in op[2]}
    families = rng.sample(("strs", "ints", "map", "obj"), rng.choice((1, 2, 3) if adversarial else (0, 1, 1, 2)))
    names = iter(f"v{i}" for i in range(10**6))
    funcs: list[tuple] = []

    def usable(name: str, scope: dict) -> bool:
        return all(t not in ("ints", "strs", "map", "obj") or t in scope.values() for t in ops[name][1])

    def _pick_int() -> int:
        if wild_numbers and rng.random() < 0.45:
            return rng.choice(ADVERSARIAL_INTS)
        return rng.randrange(-9, 30)

    def expr(ty: str, scope: dict, depth: int) -> tuple:
        if ty == "small":
            return ("lit", ty, rng.randrange(4))
        if ty == "word":
            return ("lit", "str", rng.choice(word_pool[1:]))
        known = [n for n, t in scope.items() if t == ty]
        if ty in ("ints", "strs", "map", "obj"):
            return ("var", ty, rng.choice(known))
        if depth <= 0 or rng.random() < 0.25:
            if known and rng.random() < 0.7:
                return ("var", ty, rng.choice(known))
            return ("lit", ty, {"int": _pick_int(), "str": rng.choice(word_pool), "bool": rng.random() < 0.5}[ty])
        choices = [n for n, op in ops.items() if op[0] == ty and usable(n, scope)]
        calls = [f for f in funcs if f[2] == ty and all(t not in ("ints", "strs", "map", "obj") or t in scope.values() for _, t in f[1])]
        if calls and rng.random() < 0.3 and not (one_call and called):   # C++ leaves the order of two calls in one expression open
            func = rng.choice(calls)
            called.append(func[0])
            return ("call", ty, func[0], tuple(expr(t, scope, depth - 1) for _, t in func[1]))
        name = rng.choice(choices)
        return ("op", ty, name, tuple(expr(t, scope, depth - 1) for t in ops[name][1]))

    def bounded(ty: str, scope: dict) -> tuple:
        value = expr(ty, scope, 2)
        if ty == "int" and not wild_numbers:
            return ("mod", "int", value)
        return value

    def statement(scope: dict, depth: int, loop: bool, readonly: frozenset = frozenset()) -> tuple:
        called.clear()
        types = set(scope.values())
        mut_ints = any(t == "ints" and n not in readonly for n, t in scope.items())
        mut_strs = any(t == "strs" and n not in readonly for n, t in scope.items())
        has_int_var = any(t == "int" and n[0] == "v" for n, t in scope.items())
        kinds = ["decl", "decl", "set", "print"] + ["if", "for", "while"] * (depth > 0)
        kinds += ["push", "putat", "sort"] * mut_ints + ["each"] * ("ints" in types)
        kinds += ["spush"] * mut_strs + ["seach"] * ("strs" in types)
        kinds += ["put", "put"] * ("map" in types) + ["map_sum"] * ("map" in types and has_int_var)
        kinds += ["add", "add"] * ("obj" in types)
        kinds += ["alias_add"] * ("obj" in types and lang not in ("cpp", "rust"))
        kinds += ["chars"] * (lang in ("python", "javascript", "typescript") and depth > 0)
        kind = rng.choice(kinds)
        if kind in ("each", "seach") and depth <= 0:
            kind = "print"
        if kind == "decl":
            ty, name = rng.choice(("int", "str", "str", "bool")), next(names)
            made = ("decl", ty, name, bounded(ty, scope))
            scope[name] = ty
            return made
        if kind == "set":
            plain = [(n, t) for n, t in scope.items() if t in ("int", "str", "bool") and n[0] == "v"]
            if plain:
                name, ty = rng.choice(plain)
                value = bounded(ty, scope)
                return ("set", ty, name, ("op", "str", "clip", (value,)) if ty == "str" and loop else value)
            kind = "print"
        if kind == "print":
            return ("print", tuple(expr(rng.choice(("int", "str", "bool")), scope, 2) for _ in range(rng.choice((1, 2)))))
        if kind == "if":
            return ("if", expr("bool", scope, 2), block(dict(scope), depth - 1, loop, readonly), block(dict(scope), depth - 1, loop, readonly) if rng.random() < 0.6 else ())
        if kind in ("for", "while"):
            name = "i" + next(names)
            return (kind, name, rng.randrange(5), block({**scope, name: "int"}, depth - 1, True, readonly))
        if kind in ("each", "seach", "chars"):
            source = {"each": "ints", "seach": "strs", "chars": "str"}[kind]
            name = "e" + next(names)
            over = expr(source, scope, 1)
            # In adversarial mode, allow list mutation during iteration (in Python/JS) to expose snapshot bugs.
            inner = scope if (adversarial and kind != "chars" and lang in ("python", "javascript", "typescript")) else {n: t for n, t in scope.items() if t != source or kind == "chars"}
            return ("each", {"each": "int", "seach": "str", "chars": "str"}[kind], name, over, block({**inner, name: "int" if kind == "each" else "str"}, depth - 1, True, readonly))
        if kind == "map_sum":
            acc = rng.choice([n for n, t in scope.items() if t == "int" and n[0] == "v"])
            mp = rng.choice([n for n, t in scope.items() if t == "map"])
            return ("map_sum", acc, mp)
        holder = {"push": "ints", "putat": "ints", "sort": "ints", "spush": "strs", "put": "map", "add": "obj", "alias_add": "obj"}[kind]
        candidates = [n for n, t in scope.items() if t == holder and (kind in ("put", "add", "alias_add") or n not in readonly)]
        name = rng.choice(candidates)
        if kind == "sort":
            return ("sort", name)
        if kind == "put":
            return ("put", name, expr("str", scope, 1), bounded("int", scope))
        if kind == "alias_add":
            return ("alias_add", name, next(names), bounded("int", scope))
        return (kind, name, bounded("str" if kind == "spush" else "int", scope))

    def block(scope: dict, depth: int, loop: bool, readonly: frozenset = frozenset()) -> tuple:
        return tuple(statement(scope, depth, loop, readonly) for _ in range(rng.randrange(1, 4)))

    for number in range(rng.choice((0, 1, 1, 2))):
        param_types = [rng.choice(("int", "str", "str", "bool")) for _ in range(rng.choice((1, 2)))]
        list_fams = [f for f in families if f in ("ints", "strs")]
        if list_fams and rng.random() < 0.45:
            param_types.append(rng.choice(list_fams))
        params = tuple((f"p{number}{i}", t) for i, t in enumerate(param_types))
        ro = frozenset(n for n, t in params if t in ("ints", "strs"))
        result = rng.choice(("int", "str", "bool"))
        scope = dict(params)
        body = tuple(s for s in block(scope, 1, False, ro) if s[0] != "print")
        scope = {**dict(params), **{s[2]: s[1] for s in body if s[0] == "decl"}}
        funcs.append((f"f{number}", params, result, body, bounded(result, scope)))
    scope: dict[str, str] = {}
    body = []
    for ty in families:
        name = {"strs": "ss", "ints": "xs", "map": "table", "obj": "thing"}[ty]
        body.append(("make", ty, name, tuple(rng.choice(word_pool) if ty == "strs" else _pick_int() for _ in range(rng.randrange(1, 4)))))
        scope[name] = ty
    if adversarial and "map" in scope.values():
        # Explicit duplicate key insertion: last value must win (catches std::map init-list & C# Dict.Add).
        dup_key = ("lit", "str", rng.choice(("dup", "ß", "é")))
        body.append(("put", "table", dup_key, ("lit", "int", 1)))
        body.append(("put", "table", dup_key, ("lit", "int", 2)))
        body.append(("print", (("op", "int", "get", (("var", "map", "table"), dup_key)),)))
    if adversarial and "strs" in scope.values():
        probe_word = rng.choice(("ß", "é", "²", "\u00a0", "a\u00a0b", "😀", "a\x00b"))
        body.append(("spush", "ss", ("lit", "str", probe_word)))
        body.append(("print", (("lit", "str", probe_word), ("op", "int", "len", (("lit", "str", probe_word),)))))
    for _ in range(size):
        body.append(statement(scope, 2, False))
    body.append(("print", tuple(("var", t, n) for n, t in scope.items() if t in ("int", "str", "bool")) or (("lit", "int", 0),)))
    for name, ty in scope.items():
        probe = {"strs": "join" if "join" in ops else "ssize", "ints": "last", "map": "keys", "obj": "total"}.get(ty)
        if probe:
            body.append(("print", (("op", ops[probe][0], probe, (("var", ty, name),)),)))
    return DataProgram(seed, lang, tuple(funcs), tuple(body), rng.randrange(3), adversarial=adversarial)


def _quote(text: str, lang: str = "python") -> str:
    escaped = (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\x00", "\\0" if lang not in ("rust", "java", "csharp") else "\\u{0}" if lang == "rust" else "\\u0000")
        .replace("\u00a0", "\\u{00a0}" if lang == "rust" else "\\u00a0")
    )
    if lang == "cpp" and "\x00" in text:
        # Preserve embedded NUL length in C++ std::string literal construction.
        parts = text.replace("\\", "\\\\").replace('"', '\\"').replace("\x00", "\\000").replace("\u00a0", "\\u00a0")
        return f'"{parts}", {len(text.encode("utf-8"))}'
    return '"' + escaped + '"'


def _constant(e: Any) -> bool:
    return not isinstance(e, tuple) or bool(e) and e[0] not in ("var", "call") and all(_constant(x) for x in e)


def _expr(e: tuple, lang: str) -> str:
    kind, ty = e[0], e[1]
    if kind == "var":
        return f"{e[2]}.clone()" if lang == "rust" and ty in ("str", "ints", "strs") else e[2]
    if kind == "lit":
        if ty == "str":
            q = _quote(e[2], lang)
            return {"rust": f"String::from({q})", "cpp": f"std::string({q})"}.get(lang, q)
        if ty == "bool":
            return str(e[2]) if lang == "python" else str(e[2]).lower()
        text = f"({e[2]})" if e[2] < 0 else str(e[2])
        if e[2] == -9223372036854775808:
            return {"java": "Long.MIN_VALUE", "rust": "i64::MIN", "cpp": "INT64_MIN", "csharp": "long.MinValue"}.get(lang, text)
        return text if ty == "small" else {"java": f"{e[2]}L", "rust": f"{e[2]}i64", "cpp": f"INT64_C({e[2]})"}.get(lang, text) if e[2] >= 0 else {"java": f"({e[2]}L)", "rust": f"({e[2]}i64)", "cpp": f"(-INT64_C({-e[2]}))"}.get(lang, text)
    if kind == "mod":
        return f"({_expr(e[2], lang)} % 1000)"
    if kind == "call":
        return f"{e[2]}({', '.join(_expr(a, lang) for a in e[3])})"
    args = [_expr(a, lang) for a in e[3]]
    if e[2] == "clip":   # text that a loop builds stays short
        return {"python": "({0} if len({0}) < 40 else \"cut\")", "java": "({0}.length() < 40 ? {0} : \"cut\")", "csharp": "({0}.Length < 40 ? {0} : \"cut\")",
                "cpp": "({0}.size() < 40 ? {0} : std::string(\"cut\"))", "rust": "(if {0}.len() < 40 {{ {0} }} else {{ String::from(\"cut\") }})"}.get(lang, "({0}.length < 40 ? {0} : \"cut\")").format(*args)
    if lang == "csharp" and e[2] in ("add", "sub", "mul") and _constant(e):   # csc rejects a constant that overflows
        args[0] = f"K({args[0]})"
    return OPS[e[2]][2][lang].format(*args)


def _made(ty: str, items: tuple, lang: str) -> str:
    values = [_expr(("lit", "str" if ty == "strs" else "int", v), lang) for v in items]
    joined = ", ".join(values)
    name = _TYPES[lang][ty]
    if ty == "obj":
        return {"python": f"Box({values[0]})", "cpp": f"Box({values[0]})", "rust": f"Box_ {{ n: {values[0]}, steps: 0 }}"}.get(lang, f"new Box({values[0]})")
    if ty == "map":
        return {"python": "{}", "java": "new HashMap<>()", "csharp": f"new {name}()", "cpp": "{}", "rust": "HashMap::new()"}.get(lang, "new Map()")
    return {"python": f"[{joined}]", "java": f"new ArrayList<>(List.of({joined}))", "csharp": f"new {name} {{ {joined} }}", "cpp": f"{{{joined}}}", "rust": f"vec![{joined}]"}.get(lang, f"[{joined}]")


def _has_list_push(body: tuple) -> bool:
    """Return True if ``body`` contains any list append/push that could lengthen an iterated list."""
    for st in body:
        if not isinstance(st, tuple) or not st:
            continue
        if st[0] in ("push", "spush"):
            return True
        if st[0] == "if":
            if _has_list_push(st[2]) or _has_list_push(st[3]):
                return True
        elif st[0] in ("for", "while") and _has_list_push(st[3]):
            return True
        elif st[0] == "each" and _has_list_push(st[4]):
            return True
    return False


def _statements(body: tuple, lang: str, depth: int) -> list[str]:
    pad, out, types = "    " * depth, [], _TYPES[lang]
    python = lang == "python"
    ecma = lang in ("javascript", "typescript")
    end = "" if python else ";"

    def declare(ty: str, name: str, value: str, bare: bool = False) -> str:
        if python:
            return f"{name}: {types[ty]} = {value}"
        if lang == "rust":
            return f"let mut {name}: {types[ty]} = {value};"
        if ecma:
            return f"let {name}{': ' + types[ty] if lang == 'typescript' else ''} = {value};"
        return f"{types[ty]} {name} = {value};"

    def nested(head: str, inner: tuple, extra: tuple = ()) -> None:
        out.append(pad + head + (":" if python else " {"))
        out.extend(_statements(inner, lang, depth + 1) or ([pad + "    pass"] if python and not extra else []))
        out.extend(pad + "    " + line for line in extra)
        if not python:
            out.append(pad + "}")

    for s in body:
        kind = s[0]
        if kind == "decl":
            out.append(pad + declare(s[1], s[2], _expr(s[3], lang)))
        elif kind == "make":
            out.append(pad + declare(s[1], s[2], _made(s[1], s[3], lang)))
        elif kind == "set":
            out.append(f"{pad}{s[2]} = {_expr(s[3], lang)}{end}")
        elif kind == "print":
            args = [_expr(a, lang) for a in s[1]]
            out.append(pad + {
                "python": f"print({', '.join(args)})", "java": f"System.out.println({' + \" \" + '.join(['\"\"', *args])});",
                "csharp": f"Console.WriteLine({' + \" \" + '.join(['\"\"', *args])});", "cpp": f"std::cout << {' << \" \" << '.join(args)} << \"\\n\";",
                "rust": f"println!(\"{' '.join(['{}'] * len(args))}\", {', '.join(args)});"}.get(lang, f"console.log({', '.join(args)});"))
        elif kind == "if":
            cond = _expr(s[1], lang)
            nested(f"if {cond}" if python or lang == "rust" else f"if ({cond})", s[2])
            if s[3]:
                if python:
                    nested("else", s[3])
                else:
                    out.pop()
                    nested("} else", s[3])
        elif kind == "for":
            nested({"python": f"for {s[1]} in range({s[2]})", "rust": f"for {s[1]} in 0..{s[2]}i64", "cpp": f"for (int64_t {s[1]} = 0; {s[1]} < {s[2]}; {s[1]}++)"}.get(
                lang, f"for ({'let' if ecma else 'long'} {s[1]} = 0; {s[1]} < {s[2]}; {s[1]}++)"), s[3])
        elif kind == "while":
            out.append(pad + declare("int", s[1], str(s[2])))
            nested(f"while {s[1]} > 0" if python or lang == "rust" else f"while ({s[1]} > 0)", s[3], (f"{s[1]} -= 1{end}",))
        elif kind == "each":
            over = _expr(s[3], lang)
            fuel_guard = python or ecma
            if fuel_guard and _has_list_push(s[4]):
                fuel_var = f"_fuel_{s[2]}"
                out.append(pad + (f"{fuel_var}: int = 16" if python else f"let {fuel_var}{': number' if lang == 'typescript' else ''} = 16;"))
                head = f"for {s[2]} in {over}" if python else f"for (const {s[2]} of {over})"
                out.append(pad + head + (":" if python else " {"))
                if python:
                    out.append(f"{pad}    if {fuel_var} <= 0:")
                    out.append(f"{pad}        break")
                    out.append(f"{pad}    {fuel_var} -= 1")
                else:
                    out.append(f"{pad}    if ({fuel_var} <= 0) break;")
                    out.append(f"{pad}    {fuel_var} -= 1;")
                out.extend(_statements(s[4], lang, depth + 1))
                if not python:
                    out.append(pad + "}")
            else:
                nested({"python": f"for {s[2]} in {over}", "java": f"for ({types[s[1]]} {s[2]} : {over})", "csharp": f"foreach ({types[s[1]]} {s[2]} in {over})",
                        "cpp": f"for ({types[s[1]]} {s[2]} : {over})", "rust": f"for {s[2]} in {over}.clone()"}.get(lang, f"for (const {s[2]} of {over})"), s[4])
        elif kind in ("push", "spush"):
            out.append(pad + s[1] + "." + {"python": "append", "java": "add", "csharp": "Add", "cpp": "push_back"}.get(lang, "push") + f"({_expr(s[2], lang)}){end}")
        elif kind == "putat":
            out.append(f"{pad}{s[1]}.set(0, {_expr(s[2], lang)});" if lang == "java" else f"{pad}{s[1]}[0] = {_expr(s[2], lang)}{end}")
        elif kind == "sort":
            out.append(pad + {"java": f"Collections.sort({s[1]});", "csharp": f"{s[1]}.Sort();", "cpp": f"std::sort({s[1]}.begin(), {s[1]}.end());"}.get(
                lang, f"{s[1]}.sort((a, b) => a - b);" if ecma else f"{s[1]}.sort(){end}"))
        elif kind == "put":
            key, value = _expr(s[2], lang), _expr(s[3], lang)
            out.append(pad + {"java": f"{s[1]}.put({key}, {value});", "rust": f"{s[1]}.insert({key}, {value});"}.get(lang, f"{s[1]}.set({key}, {value});" if ecma else f"{s[1]}[{key}] = {value}{end}"))
        elif kind == "add":
            out.append(f"{pad}{s[1]}.{'Add' if lang == 'csharp' else 'add'}({_expr(s[2], lang)}){end}")
        elif kind == "alias_add":
            obj_name, alias_name, val = s[1], s[2], _expr(s[3], lang)
            if python:
                out.append(f"{pad}{alias_name}: Box = {obj_name}")
            elif lang == "rust":
                out.append(f"{pad}let mut {alias_name}: Box_ = {obj_name};")
            elif ecma:
                out.append(f"{pad}let {alias_name}{': Box' if lang == 'typescript' else ''} = {obj_name};")
            else:
                out.append(f"{pad}Box {alias_name} = {obj_name};")
            out.append(f"{pad}{alias_name}.{'Add' if lang == 'csharp' else 'add'}({val}){end}")
        elif kind == "map_sum":
            acc, mp = s[1], s[2]
            if python:
                out.append(f"{pad}for _mv in {mp}.values():")
                out.append(f"{pad}    {acc} += _mv")
                out.append(f"{pad}{acc} = {acc} % 1000")
            elif lang == "java":
                out.append(f"{pad}for (long _mv : {mp}.values()) {{ {acc} += _mv; }}")
                out.append(f"{pad}{acc} = {acc} % 1000;")
            elif lang == "csharp":
                out.append(f"{pad}foreach (long _mv in {mp}.Values) {{ {acc} += _mv; }}")
                out.append(f"{pad}{acc} = {acc} % 1000;")
            elif lang == "cpp":
                out.append(f"{pad}for (const auto& _kv : {mp}) {{ {acc} += _kv.second; }}")
                out.append(f"{pad}{acc} = {acc} % 1000;")
            elif lang == "rust":
                out.append(f"{pad}for _mv in {mp}.values() {{ {acc} += *_mv; }}")
                out.append(f"{pad}{acc} = {acc} % 1000;")
            else:
                out.append(f"{pad}for (const _mv of {mp}.values()) {{ {acc} += _mv; }}")
                out.append(f"{pad}{acc} = {acc} % 1000;")
    return out


def _box(lang: str, change: int) -> list[str]:
    this = {"python": "self.", "rust": "self.", "javascript": "this.", "typescript": "this."}.get(lang, "")
    n = f"{this}{'N' if lang == 'csharp' else 'n'}"
    step = (f"{n} = {n} + k", f"{n} = {n} - k", f"{n} = (k + {n}) % 100")[change]
    return {
        "python": ["class Box:", "    def __init__(self, n: int) -> None:", "        self.n: int = n", "        self.steps: int = 0", "",
                   "    def add(self, k: int) -> None:", f"        {step}", "        self.steps += 1", "",
                   "    def total(self) -> int:", "        return self.n * 10 + self.steps", "",
                   "    def label(self, s: str) -> str:", "        return s + str(self.n)", ""],
        "java": ["static class Box {", "    long n; long steps;", "    Box(long n) { this.n = n; this.steps = 0; }", f"    void add(long k) {{ {step}; steps += 1; }}",
                 "    long total() { return n * 10 + steps; }", "    String label(String s) { return s + String.valueOf(n); }", "}"],
        "csharp": ["class Box {", "    public long N; public long Steps;", "    public Box(long n) { N = n; Steps = 0; }", f"    public void Add(long k) {{ {step}; Steps += 1; }}",
                   "    public long Total() { return N * 10 + Steps; }", "    public string Label(string s) { return s + N.ToString(); }", "}"],
        "cpp": ["class Box {", "public:", "    int64_t n; int64_t steps;", "    Box(int64_t start) : n(start), steps(0) {}", f"    void add(int64_t k) {{ {step}; steps += 1; }}",
                "    int64_t total() const { return n * 10 + steps; }", "    std::string label(std::string s) const { return s + std::to_string(n); }", "};"],
        "rust": ["struct Box_ { n: i64, steps: i64 }", "impl Box_ {", f"    fn add(&mut self, k: i64) {{ {step}; self.steps += 1; }}",
                 "    fn total(&self) -> i64 { self.n * 10 + self.steps }", "    fn label(&self, s: String) -> String { format!(\"{}{}\", s, self.n) }", "}"],
        "typescript": ["class Box {", "    n: number; steps: number;", "    constructor(n: number) { this.n = n; this.steps = 0; }", f"    add(k: number): void {{ {step}; this.steps += 1; }}",
                       "    total(): number { return this.n * 10 + this.steps; }", "    label(s: string): string { return s + String(this.n); }", "}"],
        "javascript": ["class Box {", "    constructor(n) { this.n = n; this.steps = 0; }", f"    add(k) {{ {step}; this.steps += 1; }}",
                       "    total() { return this.n * 10 + this.steps; }", "    /** @param {string} s */", "    label(s) { return s + String(this.n); }", "}"],
    }[lang]


def _documented(text: str, prog: DataProgram) -> str:
    """JavaScript with types in comments, but only where nothing in the program tells them."""
    types = _TYPES["javascript"]
    for name, params, _, _, _ in prog.funcs:
        if text.count(f"{name}(") == 1 and params:
            notes = "".join(f" @param {{{types[t]}}} {n}" for n, t in params)
            text = text.replace(f"function {name}(", f"/**{notes} */\nfunction {name}(")
    if "table.set(" not in text and "table.get(" not in text:
        text = text.replace("let table = new Map();", "/** @type {Map<string, number>} */\nlet table = new Map();")
    if ".add(" not in text:
        text = text.replace("    add(k) {", "    /** @param {number} k */\n    add(k) {")
    return text


def render(prog: DataProgram) -> str:
    """The program as source text of its language."""
    lang, types = prog.lang, _TYPES[prog.lang]
    inside = lang in ("java", "csharp")
    lines: list[str] = []
    if any(s[0] == "make" and s[1] == "obj" for s in prog.body):
        lines += _box(lang, prog.box)
    for name, params, result, body, value in prog.funcs:
        if lang == "python":
            head = f"def {name}({', '.join(f'{n}: {types[t]}' for n, t in params)}) -> {types[result]}:"
        elif lang == "rust":
            head = f"fn {name}({', '.join(f'mut {n}: {types[t]}' for n, t in params)}) -> {types[result]} {{"
        elif lang == "typescript":
            head = f"function {name}({', '.join(f'{n}: {types[t]}' for n, t in params)}): {types[result]} {{"
        elif lang == "javascript":
            head = f"function {name}({', '.join(n for n, _ in params)}) {{"
        else:
            head = f"{'static ' if inside else ''}{types[result]} {name}({', '.join(f'{types[t]} {n}' for n, t in params)}) {{"
        lines += [head, *_statements(body, lang, 1), f"    return {_expr(value, lang)}{'' if lang == 'python' else ';'}", *([] if lang == "python" else ["}"])]
    if lang == "python":
        return "\n".join([*lines, "def main() -> None:", *_statements(prog.body, lang, 1), "", "main()", ""])
    if lang in ("javascript", "typescript"):
        return _documented("\n".join([*lines, *_statements(prog.body, lang, 0), ""]), prog) if lang == "javascript" else "\n".join([*lines, *_statements(prog.body, lang, 0), ""])
    main = {"java": "public static void main(String[] args) {", "csharp": "static void Main() {", "cpp": "int main() {", "rust": "fn main() {"}[lang]
    lines += [main, *_statements(prog.body, lang, 1), *(["    return 0;"] if lang == "cpp" else []), "}"]
    if lang == "java":
        return "\n".join(["import java.util.*;", "public class Main {", *("    " + line for line in lines), "}", ""])
    if lang == "csharp":
        return "\n".join(["using System;", "using System.Collections.Generic;", "class Program {", "    static long K(long x) { return x; }", *("    " + line for line in lines), "}", ""])
    if lang == "cpp":
        return "\n".join([*(f"#include <{h}>" for h in ("algorithm", "cstdint", "cstdlib", "iostream", "map", "string", "vector")), "", *lines, ""])
    return "\n".join(["#![allow(unused)]", "use std::collections::HashMap;", *lines, ""])


def _variants(node: Any, statements: bool = False) -> Iterator[Any]:
    """Every program part made a little smaller: a statement or its nesting dropped, or an expression cut down."""
    if not isinstance(node, tuple):
        return
    if statements:
        for i, s in enumerate(node):
            yield node[:i] + node[i + 1:]
            for part in s:
                if isinstance(part, tuple) and part and isinstance(part[0], tuple) and s[0] in ("if", "for", "while", "each"):
                    yield node[:i] + part + node[i + 1:]
        for i, s in enumerate(node):
            for smaller in _variants(s):
                yield node[:i] + (smaller,) + node[i + 1:]
        return
    if node and node[0] in ("op", "call", "mod") and len(node) >= 3:
        for a in (node[3] if node[0] != "mod" else (node[2],)):
            if a[1] == node[1]:
                yield a
        yield ("lit", node[1], {"int": 1, "str": "a", "bool": True}[node[1]])
    for i, part in enumerate(node):
        if isinstance(part, tuple) and part:
            block = isinstance(part[0], tuple) and part[0][0] in ("decl", "make", "set", "print", "if", "for", "while", "each", "push", "spush", "putat", "sort", "put", "add", "alias_add", "map_sum")
            for smaller in _variants(part, block):
                if smaller or block:
                    yield node[:i] + (smaller,) + node[i + 1:]


def shrink(prog: DataProgram, fails: Callable[[DataProgram], bool], *, max_steps: int = 150) -> DataProgram:
    """The smallest program found that still ``fails``."""
    steps = 0
    changed = True
    while changed and steps < max_steps:
        changed = False
        candidates = [replace(prog, funcs=prog.funcs[:i] + prog.funcs[i + 1:]) for i in range(len(prog.funcs))]
        candidates += [replace(prog, body=body) for body in _variants(prog.body, True)]
        for i, (name, params, result, body, value) in enumerate(prog.funcs):
            for smaller in [(name, params, result, b, value) for b in _variants(body, True)] + [(name, params, result, body, v) for v in _variants(value)]:
                candidates.append(replace(prog, funcs=prog.funcs[:i] + (smaller,) + prog.funcs[i + 1:]))
        for candidate in candidates:
            if steps >= max_steps:
                break
            steps += 1
            if fails(candidate):
                prog, changed = candidate, True
                break
    return prog
