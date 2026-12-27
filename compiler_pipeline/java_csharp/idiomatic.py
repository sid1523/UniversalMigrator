"""Checked ABI-preserving ``proved`` idiomatic C# rewrites for ``umig java-csharp``.

Implements strictly semantics-preserving rewrites specified in
``docs/design/IDIOMATIC_CSHARP.md``:
- ``#6``  indexed array loop ``for (int i = 0; i < arr.Length; i++) { T x = arr[i]; ... }`` -> ``foreach (T x in arr)``
- ``#8``  ``if (x is T) { T s = (T)x; ... }`` -> ``if (x is T s) { ... }``
- ``#10`` constant-returning ``switch`` with explicit ``default:`` -> ``switch`` expression
- ``#11`` redundant ``Box.valueOf(literal).<prim>Value()`` elimination
- ``#13`` pure local null-ternary ``x == null ? def : x`` -> ``(x ?? (def))``
- ``#14`` redundant identical double cast ``(T)(T)expr`` -> ``(T)expr``
- ``#15`` redundant ``if (cond) return true; else return false;`` (and fall-through) -> ``return cond;``

Optional ``bounded`` rewrites (enabled only with ``include_bounded=True`` / ``--idiomatic-bounded``):
- ``#12`` ``new StringBuilder().append("a").append("b")...toString()`` (2+ literal args) -> ``string.Concat("a", "b", ...)``
- ``#20`` ``JavaString.{indexOf,startsWith,endsWith}(s, "lit")`` -> ``Ordinal`` .NET calls
- ``#21`` ``JavaString.replace(s, "nonempty", "rep")`` -> ``s.Replace("nonempty", "rep")``
- ``#22`` ``JavaString.join("sep", new string[] { "a", ... })`` -> ``string.Join(...)``
- ``#23`` ``JavaString.format(Locale.ROOT, "%0Nd", <nonneg_int>)`` -> ``(<lit>).ToString("DN", CultureInfo.InvariantCulture)``
- ``#24`` ``JavaMath.{abs,ceil,floor,sqrt}(<safe_literal>)`` -> ``System.Math.*`` (guarded against ``int.MinValue``, ``long.MinValue``, ``ceil(-0.x)``)
- ``#25`` ``JavaString.{compareTo,equalsIgnoreCase}(s, "lit")`` -> ``Ordinal`` / ASCII-guarded ``OrdinalIgnoreCase`` (informed by ``NightOwl888/J2N``, Apache-2.0)

Every rewrite skips string literals, character literals, and comments.
"""
from __future__ import annotations

import re
from pathlib import Path

_BOX_PAIRS = {
    "Integer": "int",
    "Long": "long",
    "Double": "double",
    "Float": "float",
    "Short": "short",
    "Byte": "byte",
    "Character": "char",
    "Boolean": "boolean",
}
_LITERALS = {
    "Integer": re.compile(r"[0-9]+"),
    "Long": re.compile(r"[0-9]+L"),
    "Double": re.compile(r"[0-9]+\.[0-9]+(?:[eE][+-]?[0-9]+)?[dD]?"),
    "Float": re.compile(r"[0-9]+(?:\.[0-9]+)?[fF]"),
    "Boolean": re.compile(r"true|false"),
    "Character": re.compile(r"'[^'\\]'"),
    "Short": re.compile(r"\(short\)\s*-?[0-9]+"),
    "Byte": re.compile(r"\(sbyte\)\s*-?[0-9]+"),
}
_TYPE_PAT = r"(?:global::)?[A-Za-z_][A-Za-z_0-9.]*"
_IDENT_PAT = r"[A-Za-z_][A-Za-z_0-9]*"

_IS_CAST_RE = re.compile(
    rf"\bif\s*\(\s*({_IDENT_PAT})\s+is\s+({_TYPE_PAT})\s*\)\s*\{{\s*\2\s+({_IDENT_PAT})\s*=\s*\(\s*\2\s*\)\s*\1\s*;"
)
_BOOL_RET_RE = re.compile(
    r"\bif\s*\(([^;{}]+?)\)\s*(?:\{\s*return\s+(true|false)\s*;\s*\}|return\s+(true|false)\s*;)\s*else\s*(?:\{\s*return\s+(true|false)\s*;\s*\}|return\s+(true|false)\s*;)"
)
_BOOL_RET_FALLTHROUGH_RE = re.compile(
    r"\bif\s*\(([^;{}]+?)\)\s*(?:\{\s*return\s+(true|false)\s*;\s*\}|return\s+(true|false)\s*;)\s*return\s+(true|false)\s*;"
)
_FOR_ARRAY_HEAD_RE = re.compile(
    rf"\bfor\s*\(\s*int\s+({_IDENT_PAT})\s*=\s*0\s*;\s*\1\s*<\s*({_IDENT_PAT})\.Length\s*;\s*(?:\1\+\+|\+\+\1|\1\s*\+=\s*1)\s*\)\s*\{{"
)
_SWITCH_HEAD_RE = re.compile(r"\bswitch\s*\(")
_SWITCH_ARM_RE = re.compile(
    r"^(?:case\s+([^:;{}]+?)|default)\s*:\s*return\s+([^;{}]+?)\s*;\s*$"
)
_CONST_CASE_RE = re.compile(r"^(?:-?[0-9]+[lLfFdD]?|'(?:\\.|[^'\\])'|__umig_lit_\d+__|true|false|null)$")
# The ternary must be a whole expression: ``s + x == null ? d : x`` and
# ``x == null ? d : x + y`` bind differently and are left alone.
_EXPR_START = r"((?:(?<![=!<>])=|=>|\(|,|\breturn\b)\s*)"
_NULL_TERN_EQ_RE = re.compile(
    rf"{_EXPR_START}({_IDENT_PAT})\s*==\s*null\s*\?\s*([^;?:,(){{}}]+?)\s*:\s*\2(?=\s*[;),])"
)
_NULL_TERN_NE_RE = re.compile(
    rf"{_EXPR_START}({_IDENT_PAT})\s*!=\s*null\s*\?\s*\2\s*:\s*([^;?:,(){{}}]+?)(?=\s*[;),])"
)
_VALUE_OF_START_RE = re.compile(
    r"(?:(?:global::)?java\.lang\.|global::)?(Integer|Long|Double|Float|Short|Byte|Character|Boolean)\.valueOf\("
)

_DOUBLE_CAST_RE = re.compile(
    rf"\(\s*({_TYPE_PAT})\s*\)\s*\(\s*\1\s*\)(?=\s*(?:\(|[A-Za-z_0-9'\"]))"
)
_LIT_TOKEN_RE = re.compile(r"__umig_lit[x]*_\d+__")
_STR_ORDINAL_RE = re.compile(
    rf"\b(?:(?:global::)?java\.lang\.)?JavaString\.(indexOf|startsWith|endsWith)\s*\(\s*({_IDENT_PAT})\s*,\s*({_LIT_TOKEN_RE.pattern})\s*\)"
)
_STR_REPLACE_RE = re.compile(
    rf"\b(?:(?:global::)?java\.lang\.)?JavaString\.replace\s*\(\s*({_IDENT_PAT})\s*,\s*({_LIT_TOKEN_RE.pattern})\s*,\s*({_LIT_TOKEN_RE.pattern})\s*\)"
)
_STR_JOIN_RE = re.compile(
    rf"\b(?:(?:global::)?java\.lang\.)?JavaString\.join\s*\(\s*({_LIT_TOKEN_RE.pattern})\s*,\s*new\s+string\s*\[\s*\]\s*\{{([^}}]*)\}}\s*\)"
)
_STR_PAD_FMT_RE = re.compile(
    rf"\b(?:(?:global::)?java\.lang\.)?JavaString\.format\s*\(\s*(?:(?:global::)?java\.util\.)?Locale\.ROOT\s*,\s*({_LIT_TOKEN_RE.pattern})\s*,\s*([0-9]+)\s*\)"
)
_PAD_SPEC_RE = re.compile(r'^"%0([1-9][0-9]*)d"$')
_ORDINAL_METHOD = {"indexOf": "IndexOf", "startsWith": "StartsWith", "endsWith": "EndsWith"}

_STR_COMPARE_RE = re.compile(
    rf"\b(?:(?:global::)?java\.lang\.)?JavaString\.compareTo\s*\(\s*({_IDENT_PAT})\s*,\s*({_LIT_TOKEN_RE.pattern})\s*\)"
)
_STR_EQ_IC_RE = re.compile(
    rf"\b(?:(?:global::)?java\.lang\.)?JavaString\.equalsIgnoreCase\s*\(\s*({_IDENT_PAT})\s*,\s*({_LIT_TOKEN_RE.pattern})\s*\)"
)
_SB_CONCAT_RE = re.compile(
    rf"\bnew\s+(?:(?:global::)?java\.lang\.)?StringBuilder\s*\(\s*\)\s*((?:\.\s*append\s*\(\s*{_LIT_TOKEN_RE.pattern}\s*\)){{2,}})\s*\.\s*toString\s*\(\s*\)"
)
_SB_APPEND_ARG_RE = re.compile(rf"\.\s*append\s*\(\s*({_LIT_TOKEN_RE.pattern})\s*\)")
_MATH_ABS_LIT_RE = re.compile(
    r"\b(?:(?:global::)?java\.lang\.)?JavaMath\.abs\s*\(\s*(-?[0-9]+L?)\s*\)"
)
_MATH_FLOAT_LIT_RE = re.compile(
    r"\b(?:(?:global::)?java\.lang\.)?JavaMath\.(ceil|floor|sqrt)\s*\(\s*(-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?[dD]?)\s*\)"
)
_MATH_DOTNET_MAP = {"ceil": "Ceiling", "floor": "Floor", "sqrt": "Sqrt"}

REWRITE_LEVELS = {
    "indexed_array_foreach": "proved",
    "pattern_match_is_cast": "proved",
    "constant_switch_expression": "proved",
    "redundant_boxing_unboxing": "proved",
    "null_coalescing_ternary": "proved",
    "redundant_double_cast": "proved",
    "redundant_boolean_return": "proved",
    "local_stringbuilder_concat": "bounded",
    "ordinal_string_calls": "bounded",
    "nonempty_string_replace": "bounded",
    "nonnull_string_join": "bounded",
    "nonneg_zero_pad_format": "bounded",
    "safe_math_calls": "bounded",
    "j2n_ordinal_string_compare": "bounded",
}


def _code_segments(text: str) -> list[tuple[bool, str]]:
    """Split C# source into ``(is_code, chunk)`` preserving strings, chars, and comments."""
    out: list[tuple[bool, str]] = []
    i, n = 0, len(text)
    start = 0
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            if i > start:
                out.append((True, text[start:i]))
            j = text.find("\n", i + 2)
            end = n if j < 0 else j
            out.append((False, text[i:end]))
            i = start = end
            continue
        if ch == "/" and nxt == "*":
            if i > start:
                out.append((True, text[start:i]))
            j = text.find("*/", i + 2)
            end = n if j < 0 else j + 2
            out.append((False, text[i:end]))
            i = start = end
            continue
        if ch == "@" and nxt == '"':
            if i > start:
                out.append((True, text[start:i]))
            j = i + 2
            while j < n:
                if text[j] == '"':
                    if j + 1 < n and text[j + 1] == '"':
                        j += 2
                        continue
                    j += 1
                    break
                j += 1
            out.append((False, text[i:j]))
            i = start = j
            continue
        if ch in ('"', "'"):
            if i > start:
                out.append((True, text[start:i]))
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == ch:
                    j += 1
                    break
                j += 1
            out.append((False, text[i:j]))
            i = start = j
            continue
        i += 1
    if start < n:
        out.append((True, text[start:n]))
    return out


def _balanced_parens(text: str, open_idx: int) -> int:
    """Return index right after matching ``)`` for ``text[open_idx] == '('``, or -1."""
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return i + 1
    return -1


def _has_else(text: str, open_idx: int) -> bool:
    """Whether the block at ``open_idx`` has an ``else`` (or its end is not visible).

    C# keeps a pattern variable in scope there, where the name may be declared again.
    """
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return re.match(r"\s*else\b", text[i + 1:i + 80]) is not None
    return True


def _strip_boxing(chunk: str, literals: dict[str, str] | None = None) -> tuple[str, int]:
    count = 0
    out: list[str] = []
    pos = 0
    while True:
        m = _VALUE_OF_START_RE.search(chunk, pos)
        if not m:
            out.append(chunk[pos:])
            break
        box = m.group(1)
        prim = _BOX_PAIRS[box]
        open_idx = m.end() - 1
        close_idx = _balanced_parens(chunk, open_idx)
        suffix = f".{prim}Value()"
        if close_idx > 0 and chunk.startswith(suffix, close_idx):
            inner = chunk[open_idx + 1:close_idx - 1].strip()
            resolved = literals.get(inner, inner) if literals else inner
            # Only a literal of exactly the primitive type: ``valueOf(text)`` parses, and
            # ``Long.valueOf(i)`` widens, so removing either changes the program.
            if _LITERALS.get(box) and _LITERALS[box].fullmatch(resolved):
                out.append(chunk[pos:m.start()])
                out.append(f"({inner})")
                pos = close_idx + len(suffix)
                count += 1
                continue
        out.append(chunk[pos:m.end()])
        pos = m.end()
    return "".join(out), count


def _balanced_braces(text: str, open_idx: int) -> int:
    """Return index right after matching ``}`` for ``text[open_idx] == '{'``, or -1."""
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
    return -1


def _balanced_cond(cond: str) -> bool:
    depth = 0
    for ch in cond:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def _rewrite_indexed_foreach(chunk: str) -> tuple[str, int]:
    """Rewrite safe ``for (int i = 0; i < arr.Length; i++) { T x = arr[i]; ... }`` loops."""
    count = 0
    out: list[str] = []
    pos = 0
    while True:
        m = _FOR_ARRAY_HEAD_RE.search(chunk, pos)
        if not m:
            out.append(chunk[pos:])
            break
        idx_var, arr_var = m.groups()
        open_idx = m.end() - 1
        close_idx = _balanced_braces(chunk, open_idx)
        if close_idx < 0:
            out.append(chunk[pos:m.end()])
            pos = m.end()
            continue
        body = chunk[open_idx + 1:close_idx - 1]
        elem_re = re.compile(
            rf"^\s*({_TYPE_PAT})\s+({_IDENT_PAT})\s*=\s*{re.escape(arr_var)}\s*\[\s*{re.escape(idx_var)}\s*\]\s*;"
        )
        em = elem_re.match(body)
        if em:
            elem_type, elem_var = em.groups()
            rest = body[em.end():]
            idx_used = re.search(rf"\b{re.escape(idx_var)}\b", rest) is not None
            arr_mut = re.search(rf"\b{re.escape(arr_var)}\s*(?:=(?!=)|\+|-=|\*=|/=|\[[^]]+\]\s*(?:=(?!=)|\+\+|--))", rest) is not None
            arr_inc = re.search(rf"\b{re.escape(arr_var)}\s*\[[^]]+\]\s*(?:[+\-*/%&|^]?=(?!=)|\+\+|--)", rest) is not None
            arr_reassigned = re.search(rf"\b{re.escape(arr_var)}\s*[+\-*/%&|^]?=(?!=)", rest) is not None
            elem_mut = re.search(rf"\b{re.escape(elem_var)}\s*[+\-*/%&|^]?=(?!=)|\b(?:ref|out)\s+{re.escape(elem_var)}\b|\b{re.escape(elem_var)}\s*(?:\+\+|--)|(?:\+\+|--)\s*{re.escape(elem_var)}\b", rest) is not None
            if not (idx_used or arr_inc or arr_reassigned or elem_mut or (arr_mut and f"{arr_var} =" in rest)):
                out.append(chunk[pos:m.start()])
                out.append(f"foreach ({elem_type} {elem_var} in {arr_var}) {{{rest}}}")
                pos = close_idx
                count += 1
                continue
        out.append(chunk[pos:m.end()])
        pos = m.end()
    return "".join(out), count


def _rewrite_switch_expressions(chunk: str) -> tuple[str, int]:
    """Rewrite pure constant-returning ``switch`` statements with ``default:`` into expressions."""
    count = 0
    out: list[str] = []
    pos = 0
    while True:
        m = _SWITCH_HEAD_RE.search(chunk, pos)
        if not m:
            out.append(chunk[pos:])
            break
        paren_open = m.end() - 1
        paren_close = _balanced_parens(chunk, paren_open)
        if paren_close < 0:
            out.append(chunk[pos:m.end()])
            pos = m.end()
            continue
        expr = chunk[paren_open + 1:paren_close - 1].strip()
        ws = paren_close
        while ws < len(chunk) and chunk[ws].isspace():
            ws += 1
        if ws >= len(chunk) or chunk[ws] != "{":
            out.append(chunk[pos:m.end()])
            pos = m.end()
            continue
        brace_close = _balanced_braces(chunk, ws)
        if brace_close < 0:
            out.append(chunk[pos:m.end()])
            pos = m.end()
            continue
        body = chunk[ws + 1:brace_close - 1]
        # Split into top-level arms starting with `case ` or `default`.
        raw_arms = [a.strip() for a in re.split(r"(?=\b(?:case\s+|default\s*:))", body) if a.strip()]
        arms: list[tuple[str | None, str]] = []
        seen_labels: set[str] = set()
        has_default = False
        valid = len(raw_arms) >= 2 and ";" in body
        for arm in raw_arms:
            if not valid:
                break
            am = _SWITCH_ARM_RE.match(arm)
            if not am:
                valid = False
                break
            label, ret_expr = am.group(1), am.group(2).strip()
            if not _balanced_cond(ret_expr):
                valid = False
                break
            if label is None:
                if has_default:
                    valid = False
                    break
                has_default = True
                arms.append((None, ret_expr))
            else:
                lbl = label.strip()
                if not _CONST_CASE_RE.fullmatch(lbl) or lbl in seen_labels:
                    valid = False
                    break
                seen_labels.add(lbl)
                arms.append((lbl, ret_expr))
        if valid and has_default:
            arm_text = ", ".join(f"{'_' if lbl is None else lbl} => {val}" for lbl, val in arms)
            out.append(chunk[pos:m.start()])
            out.append(f"return {expr} switch {{ {arm_text} }};")
            pos = brace_close
            count += 1
            continue
        out.append(chunk[pos:m.end()])
        pos = m.end()
    return "".join(out), count


def _is_nonempty_str_literal(token: str, literals: dict[str, str] | None) -> bool:
    if not literals or token not in literals:
        return False
    raw = literals[token]
    if raw.startswith('@"'):
        return len(raw) > 3
    if raw.startswith('"'):
        return len(raw) > 2
    return False


def _is_str_literal(token: str, literals: dict[str, str] | None) -> bool:
    if not literals or token not in literals:
        return False
    raw = literals[token]
    return raw.startswith(('"', '@"'))


def _rewrite_bounded_chunk(
    chunk: str,
    counts: dict[str, int],
    literals: dict[str, str] | None,
) -> str:
    # 20. JavaString.{indexOf,startsWith,endsWith}(s, "lit") -> Ordinal
    def repl_ord(m: re.Match[str]) -> str:
        method, recv, tok = m.groups()
        if not _is_str_literal(tok, literals):
            return m.group(0)
        counts["ordinal_string_calls"] += 1
        return f"{recv}.{_ORDINAL_METHOD[method]}({tok}, System.StringComparison.Ordinal)"

    chunk = _STR_ORDINAL_RE.sub(repl_ord, chunk)

    # 21. JavaString.replace(s, "nonempty", "rep") -> s.Replace("nonempty", "rep")
    def repl_replace(m: re.Match[str]) -> str:
        recv, old_tok, new_tok = m.groups()
        if not (_is_nonempty_str_literal(old_tok, literals) and _is_str_literal(new_tok, literals)):
            return m.group(0)
        counts["nonempty_string_replace"] += 1
        return f"{recv}.Replace({old_tok}, {new_tok})"

    chunk = _STR_REPLACE_RE.sub(repl_replace, chunk)

    # 22. JavaString.join("sep", new string[] { "a", "b" }) -> string.Join(...)
    def repl_join(m: re.Match[str]) -> str:
        sep_tok, elems_raw = m.groups()
        if not _is_str_literal(sep_tok, literals):
            return m.group(0)
        items = [x.strip() for x in elems_raw.split(",") if x.strip()]
        if not items or not all(_is_str_literal(it, literals) for it in items):
            return m.group(0)
        counts["nonnull_string_join"] += 1
        return f"string.Join({sep_tok}, new string[] {{ {', '.join(items)} }})"

    chunk = _STR_JOIN_RE.sub(repl_join, chunk)

    # 23. JavaString.format(Locale.ROOT, "%0Nd", <nonneg_int>) -> (<lit>).ToString("DN", InvariantCulture)
    def repl_fmt(m: re.Match[str]) -> str:
        fmt_tok, num = m.groups()
        if not literals or fmt_tok not in literals:
            return m.group(0)
        spec_m = _PAD_SPEC_RE.fullmatch(literals[fmt_tok])
        if not spec_m:
            return m.group(0)
        width = spec_m.group(1)
        counts["nonneg_zero_pad_format"] += 1
        return f'({num}).ToString("D{width}", System.Globalization.CultureInfo.InvariantCulture)'

    chunk = _STR_PAD_FMT_RE.sub(repl_fmt, chunk)

    # 24. JavaMath.{abs,ceil,floor,sqrt}(safe_lit) -> System.Math.* (guarded for MinValue / -0.x / negative sqrt)
    def repl_abs(m: re.Match[str]) -> str:
        num = m.group(1)
        try:
            if num.endswith("L"):
                val = int(num[:-1])
                if val <= -9223372036854775808 or val > 9223372036854775807:
                    return m.group(0)
            else:
                val = int(num)
                if val <= -2147483648 or val > 2147483647:
                    return m.group(0)
        except ValueError:
            return m.group(0)
        counts["safe_math_calls"] += 1
        return f"System.Math.Abs({num})"

    def repl_math_float(m: re.Match[str]) -> str:
        fn, num = m.groups()
        cleaned = num.rstrip("dD")
        try:
            val = float(cleaned)
        except ValueError:
            return m.group(0)
        if not (val == val and abs(val) != float("inf")):
            return m.group(0)
        if fn == "ceil" and -1.0 < val <= 0.0 and cleaned.startswith("-"):
            # .NET Framework 4.8.1 returns +0.0 instead of JDK's -0.0 for ceil(-0.x).
            return m.group(0)
        if fn == "sqrt" and val < 0.0:
            return m.group(0)
        counts["safe_math_calls"] += 1
        return f"System.Math.{_MATH_DOTNET_MAP[fn]}({num})"

    chunk = _MATH_ABS_LIT_RE.sub(repl_abs, chunk)
    chunk = _MATH_FLOAT_LIT_RE.sub(repl_math_float, chunk)

    # 25. J2N-informed ordinal string comparison and ASCII-guarded equalsIgnoreCase
    def repl_cmp(m: re.Match[str]) -> str:
        recv, tok = m.groups()
        if not _is_str_literal(tok, literals):
            return m.group(0)
        counts["j2n_ordinal_string_compare"] += 1
        return f"string.CompareOrdinal({recv}, {tok})"

    def repl_eq_ic(m: re.Match[str]) -> str:
        recv, tok = m.groups()
        if not _is_str_literal(tok, literals):
            return m.group(0)
        raw = literals[tok]
        body = raw[2:-1] if raw.startswith('@"') else raw[1:-1]
        if any(ord(ch) < 0x20 or ord(ch) > 0x7E for ch in body):
            return m.group(0)
        counts["j2n_ordinal_string_compare"] += 1
        return f"string.Equals({recv}, {tok}, System.StringComparison.OrdinalIgnoreCase)"

    chunk = _STR_COMPARE_RE.sub(repl_cmp, chunk)
    chunk = _STR_EQ_IC_RE.sub(repl_eq_ic, chunk)

    # 12. new StringBuilder().append("a").append("b")...toString() -> string.Concat("a", "b", ...)
    def repl_sb(m: re.Match[str]) -> str:
        toks = _SB_APPEND_ARG_RE.findall(m.group(1))
        if len(toks) < 2 or not all(_is_str_literal(t, literals) for t in toks):
            return m.group(0)
        counts["local_stringbuilder_concat"] += 1
        return f"string.Concat({', '.join(toks)})"

    return _SB_CONCAT_RE.sub(repl_sb, chunk)


def _rewrite_code_chunk(
    chunk: str,
    counts: dict[str, int],
    literals: dict[str, str] | None = None,
    *,
    include_bounded: bool = False,
) -> str:
    # 11. Redundant boxing/unboxing round-trip
    chunk, n = _strip_boxing(chunk, literals)
    counts["redundant_boxing_unboxing"] += n

    # 14. Redundant identical consecutive cast: (T)(T)expr -> (T)expr
    def repl_dcast(m: re.Match[str]) -> str:
        counts["redundant_double_cast"] += 1
        return f"({m.group(1)})"

    while True:
        updated = _DOUBLE_CAST_RE.sub(repl_dcast, chunk)
        if updated == chunk:
            break
        chunk = updated

    # 8. if (x is T) { T s = (T)x; -> if (x is T s) {
    def repl_is(m: re.Match[str]) -> str:
        ident, ty, var = m.groups()
        if ident == var or _has_else(chunk, chunk.index("{", m.start())):
            return m.group(0)
        counts["pattern_match_is_cast"] += 1
        return f"if ({ident} is {ty} {var}) {{"

    chunk = _IS_CAST_RE.sub(repl_is, chunk)

    # 6. for (int i = 0; i < arr.Length; i++) { T x = arr[i]; ... } -> foreach (T x in arr) { ... }
    chunk, n = _rewrite_indexed_foreach(chunk)
    counts["indexed_array_foreach"] += n

    # 10. switch (expr) { case c: return v; default: return d; } -> return expr switch { ... };
    chunk, n = _rewrite_switch_expressions(chunk)
    counts["constant_switch_expression"] += n

    # 15. if (cond) { return true; } else { return false; } -> return cond;
    def repl_bool(m: re.Match[str]) -> str:
        cond = m.group(1)
        first = m.group(2) or m.group(3)
        second = m.group(4) or m.group(5)
        if first == second or not _balanced_cond(cond):
            return m.group(0)
        counts["redundant_boolean_return"] += 1
        expr = cond.strip()
        return f"return {expr};" if first == "true" else f"return !({expr});"

    def repl_bool_fallthrough(m: re.Match[str]) -> str:
        cond = m.group(1)
        first = m.group(2) or m.group(3)
        second = m.group(4)
        if first == second or not _balanced_cond(cond):
            return m.group(0)
        counts["redundant_boolean_return"] += 1
        expr = cond.strip()
        return f"return {expr};" if first == "true" else f"return !({expr});"

    chunk = _BOOL_RET_RE.sub(repl_bool, chunk)
    chunk = _BOOL_RET_FALLTHROUGH_RE.sub(repl_bool_fallthrough, chunk)

    # 13. x == null ? def : x  and  x != null ? x : def  ->  (x ?? (def))
    def repl_eq(m: re.Match[str]) -> str:
        lead, ident, fallback = m.groups()
        counts["null_coalescing_ternary"] += 1
        return f"{lead}({ident} ?? ({fallback.strip()}))"

    def repl_ne(m: re.Match[str]) -> str:
        lead, ident, fallback = m.groups()
        counts["null_coalescing_ternary"] += 1
        return f"{lead}({ident} ?? ({fallback.strip()}))"

    chunk = _NULL_TERN_EQ_RE.sub(repl_eq, chunk)
    chunk = _NULL_TERN_NE_RE.sub(repl_ne, chunk)

    if include_bounded:
        chunk = _rewrite_bounded_chunk(chunk, counts, literals)
    return chunk


def apply_rewrites(source: str, *, include_bounded: bool = False) -> tuple[str, dict[str, int]]:
    """Apply ``proved`` (and optionally ``bounded``) ABI-preserving rewrites to one C# source string."""
    counts = {name: 0 for name in REWRITE_LEVELS}
    prefix = "__umig_lit_"
    while prefix in source:
        prefix += "x"
    literals: dict[str, str] = {}
    masked_parts: list[str] = []
    # Split on comments only at the outer boundary, and mask string/char literals
    # inside code spans so patterns like ``x == null ? "none" : x`` stay intact
    # while never modifying literal contents or comments.
    for is_code, chunk in _code_segments(source):
        if is_code:
            masked_parts.append(chunk)
        elif chunk.startswith(("//", "/*")):
            masked_parts.append(chunk)
        else:
            token = f"{prefix}{len(literals)}__"
            literals[token] = chunk
            masked_parts.append(token)

    # Re-group contiguous non-comment text so string placeholders participate in code patterns.
    out_parts: list[str] = []
    buf: list[str] = []
    for part in masked_parts:
        if part.startswith(("//", "/*")):
            if buf:
                out_parts.append(_rewrite_code_chunk("".join(buf), counts, literals, include_bounded=include_bounded))
                buf.clear()
            out_parts.append(part)
        else:
            buf.append(part)
    if buf:
        out_parts.append(_rewrite_code_chunk("".join(buf), counts, literals, include_bounded=include_bounded))
    result = "".join(out_parts)
    if literals:
        token_re = re.compile(re.escape(prefix) + r"\d+__")
        result = token_re.sub(lambda m: literals[m.group(0)], result)
    return result, counts


def rewrite_files(root: Path, relative_files: list[str], *, include_bounded: bool = False) -> dict[str, object]:
    """Rewrite generated user C# files under ``root`` and return an honest summary."""
    totals = {name: 0 for name in REWRITE_LEVELS}
    files_changed = 0
    for rel in relative_files:
        if not rel.startswith("src/"):
            continue
        path = root / rel
        if not path.is_file():
            continue
        original = path.read_text(encoding="utf-8")
        updated, counts = apply_rewrites(original, include_bounded=include_bounded)
        if updated != original:
            path.write_text(updated, encoding="utf-8")
            files_changed += 1
            for k, v in counts.items():
                totals[k] += v
    return {
        "enabled": True,
        "include_bounded": include_bounded,
        "files_changed": files_changed,
        "rewrites": {
            name: {"count": totals[name], "level": level}
            for name, level in REWRITE_LEVELS.items()
        },
        "total_rewrites": sum(totals.values()),
    }
