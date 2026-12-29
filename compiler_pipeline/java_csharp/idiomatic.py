"""Post-emission idiomatic C# rewrites for ``umig java-csharp``.

Proved expression/statement rewrites whose soundness depends on exact ``javac``
types, purity, and scope now run directly in ``Emitter.java`` when
``--idiomatic`` is enabled:
- ``#8``  ``pattern_match_is_cast`` (``if (x is T s) { ... }``)
- ``#11`` ``redundant_boxing_unboxing`` (``Box.valueOf(prim).<prim>Value()``)
- ``#13`` ``null_coalescing_ternary`` (``(x ?? (def))``)
- ``#14`` ``redundant_double_cast`` (``(T)(T)expr`` -> ``(T)expr``)
- ``#14b`` ``redundant_typed_cast`` (unambiguous redundant casts proved by ``javac`` types)
- ``#15`` ``redundant_boolean_return`` (``return cond;`` / ``return !(cond);``)
- ``#15b`` ``redundant_boolean_ternary`` (``cond ? true : false`` -> ``cond``, ``cond ? false : true`` -> ``!cond``)

This module keeps only the remaining structural ``proved`` rewrites (``#6``
indexed array ``foreach``, ``#10`` constant-returning ``switch`` expression)
and the opt-in literal-only ``bounded`` rewrites (``--idiomatic-bounded``):
- ``#12`` ``new StringBuilder().append("a").append("b")...toString()`` -> ``string.Concat(...)``
- ``#20`` ``JavaString.{indexOf,startsWith,endsWith}(s, "lit")`` -> ``Ordinal`` .NET calls
- ``#21`` ``JavaString.replace(s, "nonempty", "rep")`` -> ``s.Replace("nonempty", "rep")``
- ``#22`` ``JavaString.join("sep", new string[] { "a", ... })`` -> ``string.Join(...)``
- ``#23`` ``JavaString.format(Locale.ROOT, "%0Nd", <nonneg_int>)`` -> ``(<lit>).ToString("DN", CultureInfo.InvariantCulture)``
- ``#24`` ``JavaMath.{abs,ceil,floor,sqrt}(<safe_literal>)`` -> ``System.Math.*``
- ``#25`` ``JavaString.{compareTo,equalsIgnoreCase}(s, "lit")`` -> ``Ordinal`` / ASCII-guarded ``OrdinalIgnoreCase``

Every rewrite skips string literals, character literals, and comments.
"""
from __future__ import annotations

import re
from pathlib import Path

_TYPE_PAT = r"(?:global::)?[A-Za-z_][A-Za-z_0-9.]*"
_IDENT_PAT = r"[A-Za-z_][A-Za-z_0-9]*"

_FOR_ARRAY_HEAD_RE = re.compile(
    rf"\bfor\s*\(\s*int\s+({_IDENT_PAT})\s*=\s*0\s*;\s*\1\s*<\s*({_IDENT_PAT})\.Length\s*;\s*(?:\1\+\+|\+\+\1|\1\s*\+=\s*1)\s*\)\s*\{{"
)
_SWITCH_HEAD_RE = re.compile(r"\bswitch\s*\(")
_SWITCH_ARM_RE = re.compile(
    r"^(?:case\s+([^:;{}]+?)|default)\s*:\s*return\s+([^;{}]+?)\s*;\s*$"
)
_CONST_CASE_RE = re.compile(r"^(?:-?[0-9]+[lLfFdD]?|'(?:\\.|[^'\\])'|__umig_lit_\d+__|true|false|null)$")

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

AST_REWRITES: tuple[str, ...] = (
    "pattern_match_is_cast",
    "redundant_boxing_unboxing",
    "null_coalescing_ternary",
    "redundant_double_cast",
    "redundant_boolean_return",
)

OPTIONAL_AST_REWRITES: tuple[str, ...] = (
    "redundant_typed_cast",
    "redundant_boolean_ternary",
)

TEXT_REWRITE_LEVELS: dict[str, str] = {
    "indexed_array_foreach": "proved",
    "constant_switch_expression": "proved",
    "local_stringbuilder_concat": "bounded",
    "ordinal_string_calls": "bounded",
    "nonempty_string_replace": "bounded",
    "nonnull_string_join": "bounded",
    "nonneg_zero_pad_format": "bounded",
    "safe_math_calls": "bounded",
    "j2n_ordinal_string_compare": "bounded",
}

REWRITE_LEVELS: dict[str, str] = {
    "indexed_array_foreach": "proved",
    "pattern_match_is_cast": "proved",
    "constant_switch_expression": "proved",
    "redundant_boxing_unboxing": "proved",
    "null_coalescing_ternary": "proved",
    "redundant_double_cast": "proved",
    "redundant_typed_cast": "proved",
    "redundant_boolean_return": "proved",
    "redundant_boolean_ternary": "proved",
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
    return literals[token].startswith(('"', '@"'))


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
        return f"string.CompareOrdinal(JRT.nonNull({recv}), {tok})"

    def repl_eq_ic(m: re.Match[str]) -> str:
        recv, tok = m.groups()
        if not _is_str_literal(tok, literals):
            return m.group(0)
        raw = literals[tok]
        body = raw[2:-1] if raw.startswith('@"') else raw[1:-1]
        if any(ord(ch) < 0x20 or ord(ch) > 0x7E for ch in body):
            return m.group(0)
        if set(body) & set("iIkKsS"):  # Java also matches dotless i, the Kelvin sign and long s; ordinal .NET does not
            return m.group(0)
        counts["j2n_ordinal_string_compare"] += 1
        return f"JRT.nonNull({recv}).Equals({tok}, System.StringComparison.OrdinalIgnoreCase)"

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
    # 6. for (int i = 0; i < arr.Length; i++) { T x = arr[i]; ... } -> foreach (T x in arr) { ... }
    chunk, n = _rewrite_indexed_foreach(chunk)
    counts["indexed_array_foreach"] += n

    # 10. switch (expr) { case c: return v; default: return d; } -> return expr switch { ... };
    chunk, n = _rewrite_switch_expressions(chunk)
    counts["constant_switch_expression"] += n

    if include_bounded:
        chunk = _rewrite_bounded_chunk(chunk, counts, literals)
    return chunk


def apply_rewrites(source: str, *, include_bounded: bool = False) -> tuple[str, dict[str, int]]:
    """Apply remaining text-level ``proved`` (and optionally ``bounded``) rewrites."""
    counts = {name: 0 for name in TEXT_REWRITE_LEVELS}
    prefix = "__umig_lit_"
    while prefix in source:
        prefix += "x"
    literals: dict[str, str] = {}
    masked_parts: list[str] = []
    for is_code, chunk in _code_segments(source):
        if is_code or chunk.startswith(("//", "/*")):
            masked_parts.append(chunk)
        else:
            token = f"{prefix}{len(literals)}__"
            literals[token] = chunk
            masked_parts.append(token)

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
    totals = {name: 0 for name in TEXT_REWRITE_LEVELS}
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
            name: {"count": totals[name], "level": level, "source": "text"}
            for name, level in TEXT_REWRITE_LEVELS.items()
        },
        "total_rewrites": sum(totals.values()),
    }


def merge_ast_counts(text_summary: dict[str, object], ast_counts: dict[str, int]) -> dict[str, object]:
    """Merge AST-level counts from ``Emitter.java`` with post-emission text counts."""
    raw_rewrites = dict(text_summary["rewrites"])
    ast_names = set(AST_REWRITES) | set(OPTIONAL_AST_REWRITES)
    merged: dict[str, dict[str, object]] = {}
    for name in sorted(REWRITE_LEVELS):
        level = REWRITE_LEVELS[name]
        if name in ast_names:
            merged[name] = {
                "count": int(ast_counts.get(name, 0)),
                "level": level,
                "source": "ast",
            }
        else:
            merged[name] = dict(raw_rewrites[name])
    return {
        "enabled": True,
        "include_bounded": bool(text_summary["include_bounded"]),
        "files_changed": int(text_summary["files_changed"]),
        "rewrites": merged,
        "total_rewrites": sum(int(item["count"]) for item in merged.values()),
    }
