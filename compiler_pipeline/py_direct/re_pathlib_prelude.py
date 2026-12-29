"""Pure-Python `re` and `pathlib` helpers compiled by py_direct across JS/TS/Rust/C++17.

Covers the deterministic, widely-used subset of Python's `re` module (literals, `.`,
`^`, `$`, `\\A`, `\\Z`, character classes `[...]`/`[^...]`, `\\d`/`\\D`/`\\w`/`\\W`/`\\s`/`\\S`/`\\b`,
alternation `|`, groups `(...)`/`(?:...)`/`(?P<name>...)`, quantifiers `*`/`+`/`?`/`{m,n}`
with greedy and lazy modes, `IGNORECASE`, `MULTILINE`, `DOTALL`, `VERBOSE`, and `re.escape`).
Unsupported constructs (backreferences, lookarounds, inline flags) fail loudly with exit 70
or `ValueError`.
"""
from __future__ import annotations

RE_PATHLIB_PRELUDE = '''
def _py_re_escape(pattern: str) -> str:
    special = ".^$*+?{}[]\\\\|()&~#- "
    out = []
    for ch in pattern:
        if ch in special or ch == "\\t" or ch == "\\n" or ch == "\\r":
            out.append("\\\\" + ch)
        else:
            out.append(ch)
    return "".join(out)

def _py_path_norm(raw: str) -> str:
    if raw == "":
        return "."
    is_abs = raw.startswith("/")
    parts = []
    for seg in raw.split("/"):
        if seg == "" or seg == ".":
            continue
        parts.append(seg)
    if is_abs:
        return "/" + "/".join(parts)
    if not parts:
        return "."
    return "/".join(parts)

def _py_path_join(base: str, other: str) -> str:
    if other.startswith("/"):
        return _py_path_norm(other)
    if base == "." or base == "":
        return _py_path_norm(other)
    if base.endswith("/"):
        return _py_path_norm(base + other)
    return _py_path_norm(base + "/" + other)

def _py_path_name(raw: str) -> str:
    p = _py_path_norm(raw)
    if p == "/" or p == ".":
        return ""
    idx = p.rfind("/")
    return p[idx + 1:] if idx >= 0 else p

def _py_path_parent(raw: str) -> str:
    p = _py_path_norm(raw)
    if p == "/" or p == ".":
        return p
    idx = p.rfind("/")
    if idx < 0:
        return "."
    if idx == 0:
        return "/"
    return p[:idx]

def _py_path_suffix(raw: str) -> str:
    name = _py_path_name(raw)
    idx = name.rfind(".")
    if idx <= 0:
        return ""
    return name[idx:]

def _py_path_stem(raw: str) -> str:
    name = _py_path_name(raw)
    idx = name.rfind(".")
    if idx <= 0:
        return name
    return name[:idx]

def _py_path_with_name(raw: str, new_name: str) -> str:
    parent = _py_path_parent(raw)
    if parent == "." or parent == "":
        return _py_path_norm(new_name)
    return _py_path_join(parent, new_name)

def _py_path_with_suffix(raw: str, suffix: str) -> str:
    stem = _py_path_stem(raw)
    return _py_path_with_name(raw, stem + suffix)

def _py_path_is_absolute(raw: str) -> bool:
    return raw.startswith("/")

def _py_path_parts(raw: str) -> list[str]:
    p = _py_path_norm(raw)
    if p == ".":
        return []
    out = []
    if p.startswith("/"):
        out.append("/")
        rest = p[1:]
        if rest:
            for seg in rest.split("/"):
                out.append(seg)
    else:
        for seg in p.split("/"):
            out.append(seg)
    return out
'''
