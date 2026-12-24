"""Ultra-fast compiled single-pass C-engine regex tokenizer for C, C++, Java, Rust, and C#.

Hot token classes (identifiers, horizontal whitespace, operators, numbers) are ordered
first in the compiled regex and scanned via `re.finditer` with zero per-token helper calls.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import re


@dataclass(frozen=True, slots=True)
class Tok:
    kind: str  # 'IDENT','INT','FLOAT','STR','CHAR','BSTR','BCHAR','ISTR','LIFETIME','OP','EOF'
    text: str
    line: int
    col: int


_SIMPLE_ESC = {
    "n": "\n", "r": "\r", "t": "\t", "\\": "\\", '"': '"', "'": "'",
    "0": "\0", "a": "\a", "b": "\b", "f": "\f", "v": "\v",
}
_ESC_RE = re.compile(r"\\(?:x[0-9a-fA-F]{2}|u\{[0-9a-fA-F]+\}|u[0-9a-fA-F]{4}|.)")


def decode_escapes(raw: str) -> str:
    if "\\" not in raw:
        return raw

    def _repl(m: re.Match[str]) -> str:
        seq = m.group(0)
        nx = seq[1]
        if nx in _SIMPLE_ESC:
            return _SIMPLE_ESC[nx]
        if nx == "x" and len(seq) == 4:
            return chr(int(seq[2:], 16))
        if nx == "u":
            if len(seq) >= 4 and seq[2] == "{":
                code = int(seq[3:-1], 16)
                return chr(code) if 0 <= code <= 0x10FFFF else seq
            if len(seq) == 6:
                return chr(int(seq[2:], 16))
        return nx

    return _ESC_RE.sub(_repl, raw)


_C_NUMBER = re.compile(r"\\(?:x([0-9a-fA-F]+)|([0-7]{1,3})|(?s:.))|[^\\]+")


def decode_c_escapes(raw: str, where: str) -> str:
    """C text. ``\\x`` takes every hex digit that follows and ``\\033`` is octal, and both name bytes, not characters."""
    if not re.search(r"\\[x0-7]", raw):
        return decode_escapes(raw)
    out = bytearray()
    for m in _C_NUMBER.finditer(raw):
        if m[1] is None and m[2] is None:
            out += decode_escapes(m[0]).encode("utf-8")
            continue
        value = int(m[1], 16) if m[1] is not None else int(m[2], 8)
        if value > 255:
            raise ValueError(f"{where}: an escape in a text that is more than a byte")
        out.append(value)
    try:
        return out.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"{where}: a text whose bytes are not UTF-8") from None


_OPS_PATTERN = (
    r"[(),;{}\[\]]|"
    r">>>=|<<=|>>=|\?\?=|\.\.=|\.\.\.|"
    r">>>|<<|>>|==|!=|<=|>=|&&|\|\||"
    r"\+=|-=|\*=|/=|%=|&=|\|=|\^=|\+\+|--|"
    r"->|=>|::|\.\.|\?\?|\?\.|"
    r"[+\-*/%&|^~!<>?:=.@#$\\]"
)

_NUM_PATTERN = (
    r"0[xX][0-9a-fA-F_]+(?:\.[0-9a-fA-F_]*)?(?:[pP][+-]?[0-9_]+)?[a-zA-Z0-9_]*|"
    r"0[bB][01_]+[a-zA-Z0-9_]*|"
    r"0[oO][0-7_]+[a-zA-Z0-9_]*|"
    r"[0-9][0-9_]*(?:\.(?!\.)(?![a-zA-Z_])[0-9_]*)?(?:[eE][+-]?[0-9_]+)?[a-zA-Z0-9_]*|"
    r"\.[0-9][0-9_]*(?:[eE][+-]?[0-9_]+)?[a-zA-Z0-9_]*"
)

# Order hot paths FIRST: horizontal spaces, identifiers, punctuation/ops, numbers, newlines!
_MASTER_C_CPP = re.compile(
    r"(?P<HWS>[ \t\r\f\v]+)|"
    r"(?P<NL>\n)|"
    r'(?P<CRAW>R"(?P<CDELIM>[^(\s\\]*)\([\s\S]*?\)(?P=CDELIM)")|'
    r"(?P<IDENT>[A-Za-z_][A-Za-z_0-9]*)|"
    r"(?P<LCOMM>//[^\n]*)|"
    r"(?P<BCOMM>/\*[\s\S]*?(?:\*/|$))|"
    r"(?P<NUM>" + _NUM_PATTERN + r")|"
    r'(?P<STR>"(?:[^"\\]|\\[\s\S])*")|'
    r"(?P<CHAR>'(?:[^'\\]|\\[\s\S])*')|"
    r"(?P<OP>" + _OPS_PATTERN + r")"
)

_MASTER_JAVA = re.compile(
    r"(?P<HWS>[ \t\r\f\v]+)|"
    r"(?P<NL>\n)|"
    r"(?P<IDENT>[A-Za-z_][A-Za-z_0-9]*)|"
    r"(?P<LCOMM>//[^\n]*)|"
    r"(?P<BCOMM>/\*[\s\S]*?(?:\*/|$))|"
    r"(?P<NUM>" + _NUM_PATTERN + r")|"
    r'(?P<JTEXT>"""[\s\S]*?""")|'
    r'(?P<STR>"(?:[^"\\]|\\[\s\S])*")|'
    r"(?P<CHAR>'(?:[^'\\]|\\[\s\S])*')|"
    r"(?P<OP>" + _OPS_PATTERN + r")"
)

_MASTER_CSHARP = re.compile(
    r"(?P<HWS>[ \t\r\f\v]+)|"
    r"(?P<NL>\n)|"
    r"(?P<IDENT>[A-Za-z_][A-Za-z_0-9]*)|"
    r"(?P<LCOMM>//[^\n]*)|"
    r"(?P<BCOMM>/\*[\s\S]*?(?:\*/|$))|"
    r"(?P<CSPP>#[^\n]*)|"
    r"(?P<NUM>" + _NUM_PATTERN + r")|"
    r'(?P<CSRAWI>\$+"""+)|'
    r'(?P<CSRAW>"""+)|'
    r'(?P<CSIVSTART>(?:\$@|@\$)")|'
    r'(?P<CSISTART>\$")|'
    r'(?P<CSVERB>@"(?:""|[^"])*")|'
    r"(?P<CSIDENT>@[A-Za-z_][A-Za-z_0-9]*)|"
    r'(?P<STR>"(?:[^"\\]|\\[\s\S])*")|'
    r"(?P<CHAR>'(?:[^'\\]|\\[\s\S])*')|"
    r"(?P<OP>" + _OPS_PATTERN + r")"
)

_MASTER_RUST = re.compile(
    r"(?P<HWS>[ \t\r\f\v]+)|"
    r"(?P<NL>\n)|"
    r'(?P<RRAW>r(?P<rhash>#*)"[\s\S]*?"(?P=rhash))|'
    r'(?P<BSTR>b"(?:[^"\\]|\\[\s\S])*")|'
    r"(?P<BCHAR>b'(?:[^'\\]|\\[\s\S])*')|"
    r"(?P<IDENT>[A-Za-z_][A-Za-z_0-9]*)|"
    r"(?P<LCOMM>//[^\n]*)|"
    r"(?P<BCOMM_START>/\*)|"
    r"(?P<NUM>" + _NUM_PATTERN + r")|"
    r"(?P<LIFETIME>'[A-Za-z_][A-Za-z_0-9]*(?!'))|"
    r'(?P<STR>"(?:[^"\\]|\\[\s\S])*")|'
    r"(?P<CHAR>'(?:[^'\\]|\\[\s\S])*')|"
    r"(?P<OP>" + _OPS_PATTERN + r")"
)

_SCANNERS = {
    "c": _MASTER_C_CPP,
    "cpp": _MASTER_C_CPP,
    "java": _MASTER_JAVA,
    "csharp": _MASTER_CSHARP,
    "rust": _MASTER_RUST,
}


def _scan_cs_raw(text: str, pos: int) -> int:
    """Scan a C# 11 raw string literal ($*\"\"\"+ ... \"\"\"+) starting at pos."""
    n = len(text)
    j = pos
    while j < n and text[j] == "$":
        j += 1
    q = 0
    while j < n and text[j] == '"':
        q += 1
        j += 1
    while j < n:
        if text[j] == '"':
            c = 0
            while j < n and text[j] == '"':
                c += 1
                j += 1
            if c >= q:
                return j
        else:
            j += 1
    return n


def _scan_cs_interp(text: str, pos: int) -> tuple[str, int]:
    """Scan a C# interpolated string ($\"...\", $@\"...\", @$\"...\") preserving nested strings/holes."""
    n = len(text)
    if text.startswith('$@"', pos) or text.startswith('@$"', pos):
        is_verbatim = True
        j = pos + 3
    else:
        is_verbatim = False
        j = pos + 2
    out: list[str] = []
    while j < n:
        ch = text[j]
        if is_verbatim and ch == '"' and j + 1 < n and text[j + 1] == '"':
            out.append('"')
            j += 2
            continue
        if ch == '"':
            j += 1
            return ("".join(out), j)
        if not is_verbatim and ch == "\\" and j + 1 < n:
            out.append(decode_escapes(text[j : j + 2]))
            j += 2
            continue
        if (ch == "{" and j + 1 < n and text[j + 1] == "{") or (ch == "}" and j + 1 < n and text[j + 1] == "}"):
            out.append(text[j : j + 2])
            j += 2
            continue
        if ch == "{":
            hole_start = j
            depth = 1
            j += 1
            while j < n and depth > 0:
                c = text[j]
                if c == "{":
                    depth += 1
                    j += 1
                elif c == "}":
                    depth -= 1
                    j += 1
                elif text.startswith('$"""', j) or text.startswith('"""', j):
                    j = _scan_cs_raw(text, j)
                elif text.startswith('$@"', j) or text.startswith('@$"', j) or text.startswith('$"', j):
                    _, j = _scan_cs_interp(text, j)
                elif text.startswith('@"', j):
                    j += 2
                    while j < n:
                        if text[j : j + 2] == '""':
                            j += 2
                        elif text[j] == '"':
                            j += 1
                            break
                        else:
                            j += 1
                elif c == '"':
                    j += 1
                    while j < n:
                        if text[j] == "\\" and j + 1 < n:
                            j += 2
                        elif text[j] == '"':
                            j += 1
                            break
                        else:
                            j += 1
                elif c == "'":
                    j += 1
                    while j < n:
                        if text[j] == "\\" and j + 1 < n:
                            j += 2
                        elif text[j] == "'":
                            j += 1
                            break
                        else:
                            j += 1
                else:
                    j += 1
            out.append(text[hole_start:j])
            continue
        out.append(ch)
        j += 1
    return ("".join(out), n)


def _iter_matches(scanner: re.Pattern[str], text: str, lang: str):
    """Yield (kind, raw, start, end, decoded_opt) pairs, handling nested C# interpolated/raw strings."""
    if lang != "csharp":
        for m in scanner.finditer(text):
            yield (m.lastgroup, m.group(), m.start(), m.end(), None)
        return
    pos = 0
    n = len(text)
    while pos < n:
        m = scanner.match(text, pos)
        if m is None:
            pos += 1
            continue
        kind = m.lastgroup
        start = m.start()
        if kind in ("CSRAWI", "CSRAW"):
            end = _scan_cs_raw(text, start)
            end = max(end, start + 1)
            yield ("STR", text[start:end], start, end, "")
            pos = end
        elif kind in ("CSIVSTART", "CSISTART"):
            decoded, end = _scan_cs_interp(text, start)
            end = max(end, start + 1)
            yield ("ISTR", text[start:end], start, end, decoded)
            pos = end
        else:
            end = max(m.end(), start + 1)
            yield (kind, m.group(), start, end, None)
            pos = end


def tokenize(text: str, lang: str = "c") -> list[Tok]:
    scanner = _SCANNERS.get(lang, _MASTER_C_CPP)
    tokens: list[Tok] = []
    append = tokens.append
    tok_cls = Tok
    line = 1
    line_start = 0

    if lang == "rust" and "/*" in text:
        # Rust supports nested block comments; strip them in one linear pass preserving newlines
        n = len(text)
        out_chars: list[str] = []
        i = 0
        while i < n:
            c = text[i]
            if c == '"' or c == "'":
                # Keep strings/chars intact (handle raw strings / lifetimes cleanly)
                j = i + 1
                if c == '"':
                    while j < n:
                        if text[j] == "\\" and j + 1 < n:
                            j += 2
                        elif text[j] == '"':
                            j += 1
                            break
                        else:
                            j += 1
                    out_chars.append(text[i:j])
                    i = j
                    continue
            if c == "/" and i + 1 < n and text[i + 1] == "/":
                end = text.find("\n", i + 2)
                if end == -1:
                    break
                out_chars.append("\n")
                i = end + 1
                continue
            if c == "/" and i + 1 < n and text[i + 1] == "*":
                depth = 1
                i += 2
                while i < n and depth > 0:
                    if text[i] == "/" and i + 1 < n and text[i + 1] == "*":
                        depth += 1
                        i += 2
                    elif text[i] == "*" and i + 1 < n and text[i + 1] == "/":
                        depth -= 1
                        i += 2
                    else:
                        if text[i] == "\n":
                            out_chars.append("\n")
                        i += 1
                out_chars.append(" ")
                continue
            out_chars.append(c)
            i += 1
        text = "".join(out_chars)

    for kind, raw, start, end, decoded_opt in _iter_matches(scanner, text, lang):
        if kind == "HWS" or kind == "LCOMM" or kind == "CSPP":
            continue
        if kind == "NL":
            line += 1
            line_start = end
            continue
        if kind == "IDENT":
            append(tok_cls("IDENT", raw, line, start - line_start + 1))
        elif kind == "OP":
            append(tok_cls("OP", raw, line, start - line_start + 1))
        elif kind == "NUM":
            col = start - line_start + 1
            is_hex = len(raw) >= 2 and raw[0] == "0" and raw[1] in "xX"
            is_other_base = len(raw) >= 2 and raw[0] == "0" and raw[1] in "bBoO"
            int_suf = raw.endswith(("usize", "isize", "u128", "i128", "u64", "i64", "u32", "i32", "u16", "i16", "u8", "i8"))
            if is_hex and ("." in raw or "p" in raw or "P" in raw):
                append(tok_cls("FLOAT", raw, line, col))
            elif not is_hex and not is_other_base and not int_suf and ("." in raw or "e" in raw or "E" in raw or raw[-1] in "fFdDmM" or raw.endswith(("f32", "f64"))):
                append(tok_cls("FLOAT", raw, line, col))
            else:
                append(tok_cls("INT", raw, line, col))
        elif kind == "BCOMM":
            nl = raw.count("\n")
            if nl:
                line += nl
                line_start = start + raw.rfind("\n") + 1
        elif kind == "STR":
            col = start - line_start + 1
            val = decoded_opt if decoded_opt is not None else (decode_c_escapes(raw[1:-1], f"{lang} line {line}") if lang in ("c", "cpp") else decode_escapes(raw[1:-1]))
            append(tok_cls("STR", val, line, col))
            nl = raw.count("\n")
            if nl:
                line += nl
                line_start = start + raw.rfind("\n") + 1
        elif kind == "ISTR":
            col = start - line_start + 1
            append(tok_cls("ISTR", decoded_opt if decoded_opt is not None else raw, line, col))
            nl = raw.count("\n")
            if nl:
                line += nl
                line_start = start + raw.rfind("\n") + 1
        elif kind == "CHAR":
            append(tok_cls("CHAR", decode_c_escapes(raw[1:-1], f"{lang} line {line}") if lang in ("c", "cpp") else decode_escapes(raw[1:-1]), line, start - line_start + 1))
        elif kind == "LIFETIME":
            append(tok_cls("LIFETIME", raw, line, start - line_start + 1))
        elif kind == "BSTR":
            append(tok_cls("BSTR", decode_escapes(raw[2:-1]), line, start - line_start + 1))
        elif kind == "BCHAR":
            append(tok_cls("BCHAR", decode_escapes(raw[2:-1]), line, start - line_start + 1))
        elif kind == "RRAW":
            col = start - line_start + 1
            q1 = raw.find('"')
            q2 = raw.rfind('"')
            append(tok_cls("STR", raw[q1 + 1 : q2], line, col))
            nl = raw.count("\n")
            if nl:
                line += nl
                line_start = start + raw.rfind("\n") + 1
        elif kind == "JTEXT":
            col = start - line_start + 1
            append(tok_cls("STR", raw[3:-3].lstrip("\r\n"), line, col))
            nl = raw.count("\n")
            if nl:
                line += nl
                line_start = start + raw.rfind("\n") + 1
        elif kind == "CRAW":
            col = start - line_start + 1
            lp = raw.find("(")
            rp = raw.rfind(")")
            append(tok_cls("STR", raw[lp + 1 : rp], line, col))
            nl = raw.count("\n")
            if nl:
                line += nl
                line_start = start + raw.rfind("\n") + 1
        elif kind == "CSVERB":
            col = start - line_start + 1
            append(tok_cls("STR", raw[2:-1].replace('""', '"'), line, col))
            nl = raw.count("\n")
            if nl:
                line += nl
                line_start = start + raw.rfind("\n") + 1
        elif kind == "CSIDENT":
            append(tok_cls("IDENT", raw[1:], line, start - line_start + 1))

    append(tok_cls("EOF", "<eof>", line, len(text) - line_start + 1))
    return tokens


@lru_cache(maxsize=512)
def parse_int_literal(text: str) -> tuple[int, str]:
    """Return (value, suffix_hint) for an integer literal in C/C++/Java/Rust/C#."""
    s = text.replace("_", "")
    hint = "i64"
    for suf, h in (
        ("usize", "u64"), ("isize", "i64"), ("u128", "u64"), ("i128", "i64"),
        ("u64", "u64"), ("i64", "i64"), ("u32", "u32"), ("i32", "i32"),
        ("u16", "u16"), ("i16", "i32"), ("u8", "u8"), ("i8", "i32"),
    ):
        if s.endswith(suf):
            s = s[: -len(suf)]
            hint = h
            break
    else:
        suf_chars = []
        while s and s[-1] in "uUlL":
            suf_chars.append(s[-1].lower())
            s = s[:-1]
        if "u" in suf_chars:
            hint = "u64" if suf_chars.count("l") >= 2 else "u32"
        elif "l" in suf_chars:
            hint = "i64"
    base = 10
    if s.startswith(("0x", "0X")):
        base = 16
        s = s[2:]
    elif s.startswith(("0b", "0B")):
        base = 2
        s = s[2:]
    elif s.startswith(("0o", "0O")):
        base = 8
        s = s[2:]
    elif len(s) > 1 and s.startswith("0"):
        base = 8
    val = int(s or "0", base)
    return val, hint


@lru_cache(maxsize=256)
def parse_float_literal(text: str) -> float:
    s = text.replace("_", "")
    for suf in ("f64", "f32", "f", "F", "d", "D", "m", "M"):
        if s.endswith(suf) and not (s.startswith(("0x", "0X")) and suf in ("f", "F", "d", "D")):
            if suf in ("f32", "f", "F", "m", "M"):   # their sums are not those of 64-bit floats
                raise ValueError(f"unsupported number {s}: only floats of 64 bits are modelled")
            s = s[: -len(suf)]
            break
    if s.startswith(("0x", "0X")):
        return float.fromhex(s)
    return float(s)
