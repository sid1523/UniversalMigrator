"""Checked ABI-preserving ``proved`` idiomatic C# rewrites for ``umig java-csharp``.

Implements the four strictly semantics-preserving rewrites specified in
``docs/design/IDIOMATIC_CSHARP.md``:
- ``#8``  ``if (x is T) { T s = (T)x; ... }`` -> ``if (x is T s) { ... }``
- ``#11`` redundant ``Box.valueOf(literal).<prim>Value()`` elimination
- ``#13`` pure local null-ternary ``x == null ? def : x`` -> ``(x ?? (def))``
- ``#15`` redundant ``if (cond) { return true; } else { return false; }`` -> ``return cond;``

Every rewrite skips string literals, character literals, and comments.
"""
from __future__ import annotations

from pathlib import Path
import re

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
    "Boolean": re.compile(r"true|false"),
}
_TYPE_PAT = r"(?:global::)?[A-Za-z_][A-Za-z_0-9.]*"
_IDENT_PAT = r"[A-Za-z_][A-Za-z_0-9]*"

_IS_CAST_RE = re.compile(
    rf"\bif\s*\(\s*({_IDENT_PAT})\s+is\s+({_TYPE_PAT})\s*\)\s*\{{\s*\2\s+({_IDENT_PAT})\s*=\s*\(\s*\2\s*\)\s*\1\s*;"
)
_BOOL_RET_RE = re.compile(
    r"\bif\s*\(([^;{}]+?)\)\s*\{\s*return\s+(true|false)\s*;\s*\}\s*else\s*\{\s*return\s+(true|false)\s*;\s*\}"
)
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

REWRITE_LEVELS = {
    "pattern_match_is_cast": "proved",
    "redundant_boxing_unboxing": "proved",
    "null_coalescing_ternary": "proved",
    "redundant_boolean_return": "proved",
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


def _strip_boxing(chunk: str) -> tuple[str, int]:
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
            # Only a literal of exactly the primitive type: ``valueOf(text)`` parses, and
            # ``Long.valueOf(i)`` widens, so removing either changes the program.
            if _LITERALS.get(box) and _LITERALS[box].fullmatch(inner):
                out.append(chunk[pos:m.start()])
                out.append(f"({inner})")
                pos = close_idx + len(suffix)
                count += 1
                continue
        out.append(chunk[pos:m.end()])
        pos = m.end()
    return "".join(out), count


def _rewrite_code_chunk(chunk: str, counts: dict[str, int]) -> str:
    # 11. Redundant boxing/unboxing round-trip
    chunk, n = _strip_boxing(chunk)
    counts["redundant_boxing_unboxing"] += n

    # 8. if (x is T) { T s = (T)x; -> if (x is T s) {
    def repl_is(m: re.Match[str]) -> str:
        ident, ty, var = m.groups()
        if ident == var or _has_else(chunk, chunk.index("{", m.start())):
            return m.group(0)
        counts["pattern_match_is_cast"] += 1
        return f"if ({ident} is {ty} {var}) {{"

    chunk = _IS_CAST_RE.sub(repl_is, chunk)

    # 15. if (cond) { return true; } else { return false; } -> return cond;
    def repl_bool(m: re.Match[str]) -> str:
        cond, first, second = m.groups()
        if first == second:
            return m.group(0)
        # Only rewrite when cond has balanced parentheses.
        depth = 0
        for ch in cond:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth < 0:
                    return m.group(0)
        if depth != 0:
            return m.group(0)
        counts["redundant_boolean_return"] += 1
        expr = cond.strip()
        return f"return {expr};" if first == "true" else f"return !({expr});"

    chunk = _BOOL_RET_RE.sub(repl_bool, chunk)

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
    return chunk


def apply_rewrites(source: str) -> tuple[str, dict[str, int]]:
    """Apply all ``proved`` ABI-preserving rewrites to one C# source string."""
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
                out_parts.append(_rewrite_code_chunk("".join(buf), counts))
                buf.clear()
            out_parts.append(part)
        else:
            buf.append(part)
    if buf:
        out_parts.append(_rewrite_code_chunk("".join(buf), counts))
    result = "".join(out_parts)
    if literals:
        token_re = re.compile(re.escape(prefix) + r"\d+__")
        result = token_re.sub(lambda m: literals[m.group(0)], result)
    return result, counts


def rewrite_files(root: Path, relative_files: list[str]) -> dict[str, object]:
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
        updated, counts = apply_rewrites(original)
        if updated != original:
            path.write_text(updated, encoding="utf-8")
            files_changed += 1
            for k, v in counts.items():
                totals[k] += v
    return {
        "enabled": True,
        "files_changed": files_changed,
        "rewrites": {
            name: {"count": totals[name], "level": level}
            for name, level in REWRITE_LEVELS.items()
        },
        "total_rewrites": sum(totals.values()),
    }
