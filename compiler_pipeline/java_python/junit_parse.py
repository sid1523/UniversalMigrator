"""Reading JUnit test sources: tokens, annotations, test classes and methods."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from compiler_pipeline.routes.contract import RouteError

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

# Standard Java annotations permitted on test classes and methods.
_STD_JAVA_ANNOTATIONS = frozenset({
    "Override",
    "SuppressWarnings",
    "Deprecated",
    "SafeVarargs",
    "FunctionalInterface",
    "java.lang.Override",
    "java.lang.SuppressWarnings",
    "java.lang.Deprecated",
    "java.lang.SafeVarargs",
    "java.lang.FunctionalInterface",
})
# JUnit 5 annotations supported by this gate (mapped by simple name).
_SUPPORTED_JUNIT_ANNOTATIONS = {
    "Test": "Test",
    "org.junit.jupiter.api.Test": "Test",
    "BeforeEach": "BeforeEach",
    "org.junit.jupiter.api.BeforeEach": "BeforeEach",
    "AfterEach": "AfterEach",
    "org.junit.jupiter.api.AfterEach": "AfterEach",
    "Disabled": "Disabled",
    "org.junit.jupiter.api.Disabled": "Disabled",
    "ParameterizedTest": "ParameterizedTest",
    "org.junit.jupiter.params.ParameterizedTest": "ParameterizedTest",
    "ValueSource": "ValueSource",
    "org.junit.jupiter.params.provider.ValueSource": "ValueSource",
}
_ALLOWED_VALUE_SOURCE_ATTRS = frozenset({"ints", "strings", "longs", "doubles", "booleans"})
_TYPE_COMPAT = {
    "ints": frozenset({"int", "Integer", "java.lang.Integer", "long", "double"}),
    "longs": frozenset({"long", "Long", "java.lang.Long", "double"}),
    "doubles": frozenset({"double", "Double", "java.lang.Double"}),
    "strings": frozenset({"String", "java.lang.String", "CharSequence", "java.lang.CharSequence", "Object", "java.lang.Object"}),
    "booleans": frozenset({"boolean", "Boolean", "java.lang.Boolean"}),
}
_TYPE_TAG = {
    "int": "I",
    "Integer": "java_lang_Integer",
    "java.lang.Integer": "java_lang_Integer",
    "long": "J",
    "Long": "java_lang_Long",
    "java.lang.Long": "java_lang_Long",
    "double": "D",
    "Double": "java_lang_Double",
    "java.lang.Double": "java_lang_Double",
    "boolean": "Z",
    "Boolean": "java_lang_Boolean",
    "java.lang.Boolean": "java_lang_Boolean",
    "String": "java_lang_String",
    "java.lang.String": "java_lang_String",
    "CharSequence": "java_lang_CharSequence",
    "java.lang.CharSequence": "java_lang_CharSequence",
    "Object": "java_lang_Object",
    "java.lang.Object": "java_lang_Object",
}
_JAVA_KEYWORDS_PY = frozenset({
    "False", "None", "True", "and", "as", "assert", "async", "await", "break", "class",
    "continue", "def", "del", "elif", "else", "except", "finally", "for", "from", "global",
    "if", "import", "in", "is", "lambda", "nonlocal", "not", "or", "pass", "raise",
    "return", "try", "while", "with", "yield", "match", "case", "type", "self",
})
_MODIFIER_WORDS = frozenset({
    "public", "protected", "private", "abstract", "static", "final",
    "synchronized", "native", "strictfp", "default", "transient", "volatile",
    "sealed", "non-sealed",
})


@dataclass(frozen=True)
class Token:
    kind: str  # IDENT, NUM, STR, CHAR, PUNCT
    value: str
    line: int


@dataclass(frozen=True)
class AnnotationSpec:
    name: str
    raw_args: str | None
    arg_tokens: tuple[Token, ...]
    line: int


@dataclass(frozen=True)
class TestMethodSpec:
    name: str
    is_parameterized: bool
    param_name: str | None
    param_type: str | None
    value_source_kind: str | None
    value_source_values: tuple[Any, ...]
    disabled_reason: str | None
    line: int

    def case_count(self) -> int:
        return len(self.value_source_values) if self.is_parameterized else 1


@dataclass
class TestClassSpec:
    package: str
    class_name: str
    fqcn: str
    py_class_name: str
    file_path: Path
    disabled_reason: str | None = None
    before_each: list[str] = field(default_factory=list)
    after_each: list[str] = field(default_factory=list)
    tests: list[TestMethodSpec] = field(default_factory=list)


@dataclass(frozen=True)
class ParsedTestFile:
    file_path: Path
    package: str
    top_level_py_classes: tuple[str, ...]
    test_classes: tuple[TestClassSpec, ...]


def _java_py_class_name(fqcn: str) -> str:
    s = fqcn.replace(".", "_").replace("$", "_")
    return f"{s}_" if s in _JAVA_KEYWORDS_PY else s


def _safe_py_id(name: str) -> str:
    s = name.replace("$", "_")
    return f"{s}_" if s in _JAVA_KEYWORDS_PY else s


def _snake_case(name: str) -> str:
    s1 = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    s2 = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", s1)
    return re.sub(r"[^a-zA-Z0-9_]+", "_", s2).strip("_").lower() or "suite"


def _tokenize_java(src: str, file_path: Path) -> list[Token]:
    tokens: list[Token] = []
    n = len(src)
    i = 0
    line = 1
    while i < n:
        ch = src[i]
        if ch in " \t\r\f":
            i += 1
            continue
        if ch == "\n":
            line += 1
            i += 1
            continue
        if ch == "/" and i + 1 < n and src[i + 1] == "/":
            i += 2
            while i < n and src[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and src[i + 1] == "*":
            i += 2
            while i + 1 < n and not (src[i] == "*" and src[i + 1] == "/"):
                if src[i] == "\n":
                    line += 1
                i += 1
            i += 2
            continue
        # Text block """..."""
        if src.startswith('"""', i):
            start_line = line
            j = i + 3
            while j < n:
                if src[j] == "\n":
                    line += 1
                if src[j] == "\\":
                    j += 2
                    continue
                if src.startswith('"""', j):
                    tokens.append(Token("STR", src[i:j + 3], start_line))
                    i = j + 3
                    break
                j += 1
            else:
                raise RouteError(f"{file_path}:{start_line}: unterminated Java text block")
            continue
        # String literal "..."
        if ch == '"':
            start_line = line
            j = i + 1
            while j < n:
                c = src[j]
                if c == "\\":
                    if j + 1 < n and src[j + 1] == "\n":
                        line += 1
                    j += 2
                    continue
                if c == '"':
                    tokens.append(Token("STR", src[i:j + 1], start_line))
                    i = j + 1
                    break
                if c == "\n":
                    line += 1
                j += 1
            else:
                raise RouteError(f"{file_path}:{start_line}: unterminated string literal")
            continue
        # Char literal '...'
        if ch == "'":
            start_line = line
            j = i + 1
            while j < n:
                c = src[j]
                if c == "\\":
                    j += 2
                    continue
                if c == "'":
                    tokens.append(Token("CHAR", src[i:j + 1], start_line))
                    i = j + 1
                    break
                j += 1
            else:
                raise RouteError(f"{file_path}:{start_line}: unterminated char literal")
            continue
        # Identifier
        if ch.isalpha() or ch in "_$":
            j = i + 1
            while j < n and (src[j].isalnum() or src[j] in "_$"):
                j += 1
            tokens.append(Token("IDENT", src[i:j], line))
            i = j
            continue
        # Number literal (including hex, bin, floats, exponents, suffixes)
        if ch.isdigit() or (ch == "." and i + 1 < n and src[i + 1].isdigit()):
            j = i + 1
            while j < n:
                c = src[j]
                if c in "eEpP" and j + 1 < n and src[j + 1] in "+-":
                    j += 2
                    continue
                if c.isalnum() or c in "_.":
                    j += 1
                    continue
                break
            tokens.append(Token("NUM", src[i:j], line))
            i = j
            continue
        tokens.append(Token("PUNCT", ch, line))
        i += 1
    return tokens


def _decode_java_string(raw: str, file_path: Path, line: int) -> str:
    if raw.startswith('"""') and raw.endswith('"""'):
        body = raw[3:-3]
        if body.startswith("\r\n"):
            body = body[2:]
        elif body.startswith("\n"):
            body = body[1:]
        # Simple Java text block escape decoding (strip incidental indent via textwrap.dedent not exact for trailing)
        import textwrap
        body = textwrap.dedent(body)
    else:
        body = raw[1:-1]
    out: list[str] = []
    i = 0
    n = len(body)
    while i < n:
        c = body[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        if i + 1 >= n:
            raise RouteError(f"{file_path}:{line}: invalid trailing escape in string literal")
        nxt = body[i + 1]
        if nxt == "n":
            out.append("\n")
            i += 2
        elif nxt == "r":
            out.append("\r")
            i += 2
        elif nxt == "t":
            out.append("\t")
            i += 2
        elif nxt == "b":
            out.append("\b")
            i += 2
        elif nxt == "f":
            out.append("\f")
            i += 2
        elif nxt == '"':
            out.append('"')
            i += 2
        elif nxt == "'":
            out.append("'")
            i += 2
        elif nxt == "\\":
            out.append("\\")
            i += 2
        elif nxt == "s":
            out.append(" ")
            i += 2
        elif nxt == "u":
            if i + 6 > n:
                raise RouteError(f"{file_path}:{line}: invalid unicode escape in string literal")
            try:
                out.append(chr(int(body[i + 2:i + 6], 16)))
            except ValueError as exc:
                raise RouteError(f"{file_path}:{line}: invalid unicode escape in string literal") from exc
            i += 6
        elif nxt in "01234567":
            j = i + 1
            while j < n and j < i + 4 and body[j] in "01234567":
                j += 1
            out.append(chr(int(body[i + 1:j], 8)))
            i = j
        else:
            raise RouteError(f"{file_path}:{line}: unsupported escape '\\{nxt}' in string literal")
    return "".join(out)


def _match_delim(tokens: list[Token], idx: int, open_ch: str, close_ch: str, file_path: Path) -> int:
    depth = 0
    for j in range(idx, len(tokens)):
        if tokens[j].kind == "PUNCT" and tokens[j].value == open_ch:
            depth += 1
        elif tokens[j].kind == "PUNCT" and tokens[j].value == close_ch:
            depth -= 1
            if depth == 0:
                return j
    raise RouteError(f"{file_path}:{tokens[idx].line}: unmatched '{open_ch}'")


def _parse_annotation(tokens: list[Token], idx: int, file_path: Path) -> tuple[AnnotationSpec, int]:
    """Parse `@Name` or `@pkg.Name(...)` starting at `@` token."""
    line = tokens[idx].line
    j = idx + 1
    parts: list[str] = []
    if j >= len(tokens) or tokens[j].kind != "IDENT":
        raise RouteError(f"{file_path}:{line}: malformed annotation")
    parts.append(tokens[j].value)
    j += 1
    while j + 1 < len(tokens) and tokens[j].kind == "PUNCT" and tokens[j].value == "." and tokens[j + 1].kind == "IDENT":
        parts.append(tokens[j + 1].value)
        j += 2
    name = ".".join(parts)
    if j < len(tokens) and tokens[j].kind == "PUNCT" and tokens[j].value == "(":
        end = _match_delim(tokens, j, "(", ")", file_path)
        arg_tokens = tuple(tokens[j + 1:end])
        raw_args = " ".join(t.value for t in arg_tokens)
        return AnnotationSpec(name=name, raw_args=raw_args, arg_tokens=arg_tokens, line=line), end + 1
    return AnnotationSpec(name=name, raw_args=None, arg_tokens=(), line=line), j


def _split_top_level(tokens: Sequence[Token], sep: str) -> list[list[Token]]:
    parts: list[list[Token]] = []
    cur: list[Token] = []
    depth_p = depth_b = depth_c = depth_a = 0
    for tok in tokens:
        if tok.kind == "PUNCT":
            if tok.value == "(":
                depth_p += 1
            elif tok.value == ")":
                depth_p -= 1
            elif tok.value == "[":
                depth_b += 1
            elif tok.value == "]":
                depth_b -= 1
            elif tok.value == "{":
                depth_c += 1
            elif tok.value == "}":
                depth_c -= 1
            elif tok.value == "<":
                depth_a += 1
            elif tok.value == ">":
                if depth_a > 0:
                    depth_a -= 1
            elif tok.value == sep and depth_p == 0 and depth_b == 0 and depth_c == 0 and depth_a == 0:
                parts.append(cur)
                cur = []
                continue
        cur.append(tok)
    if cur or parts:
        parts.append(cur)
    return parts


def _parse_int_literal(tokens: Sequence[Token], file_path: Path, line: int, *, allow_long: bool = False) -> int:
    sign = 1
    i = 0
    if i < len(tokens) and tokens[i].kind == "PUNCT" and tokens[i].value in ("+", "-"):
        if tokens[i].value == "-":
            sign = -1
        i += 1
    if i != len(tokens) - 1 or tokens[i].kind != "NUM":
        raise RouteError(f"{file_path}:{line}: unsupported integer literal in @ValueSource: {' '.join(t.value for t in tokens)}")
    raw = tokens[i].value.replace("_", "")
    is_long = raw.endswith(("l", "L"))
    if is_long:
        if not allow_long:
            raise RouteError(f"{file_path}:{line}: long literal '{raw}' not allowed in @ValueSource(ints=...)")
        raw = raw[:-1]
    try:
        if raw.startswith(("0x", "0X")):
            val = int(raw, 16)
        elif raw.startswith(("0b", "0B")):
            val = int(raw, 2)
        elif raw.startswith("0") and len(raw) > 1 and all(c in "01234567" for c in raw):
            val = int(raw, 8)
        else:
            val = int(raw, 10)
    except ValueError as exc:
        raise RouteError(f"{file_path}:{line}: invalid integer literal '{raw}' in @ValueSource") from exc
    return sign * val


def _parse_double_literal(tokens: Sequence[Token], file_path: Path, line: int) -> float:
    text = "".join(t.value for t in tokens)
    if text in ("Double.NaN", "Float.NaN"):
        return float("nan")
    if text in ("Double.POSITIVE_INFINITY", "Float.POSITIVE_INFINITY", "+Double.POSITIVE_INFINITY"):
        return float("inf")
    if text in ("Double.NEGATIVE_INFINITY", "Float.NEGATIVE_INFINITY", "-Double.POSITIVE_INFINITY"):
        return float("-inf")
    sign = 1.0
    i = 0
    if i < len(tokens) and tokens[i].kind == "PUNCT" and tokens[i].value in ("+", "-"):
        if tokens[i].value == "-":
            sign = -1.0
        i += 1
    if i != len(tokens) - 1 or tokens[i].kind != "NUM":
        raise RouteError(f"{file_path}:{line}: unsupported double literal in @ValueSource: {text}")
    raw = tokens[i].value.replace("_", "")
    if raw.endswith(("d", "D", "f", "F")):
        raw = raw[:-1]
    try:
        val = float(raw)
    except ValueError as exc:
        raise RouteError(f"{file_path}:{line}: invalid double literal '{raw}' in @ValueSource") from exc
    return sign * val


def _parse_value_source(ann: AnnotationSpec, file_path: Path) -> tuple[str, tuple[Any, ...]]:
    if ann.raw_args is None or not ann.arg_tokens:
        raise RouteError(f"{file_path}:{ann.line}: @ValueSource requires one supported attribute ({', '.join(sorted(_ALLOWED_VALUE_SOURCE_ATTRS))})")
    attrs = _split_top_level(ann.arg_tokens, ",")
    if len(attrs) != 1:
        raise RouteError(f"{file_path}:{ann.line}: @ValueSource must specify exactly one attribute")
    pair = attrs[0]
    eq_idx = next((k for k, t in enumerate(pair) if t.kind == "PUNCT" and t.value == "="), None)
    if eq_idx is None or eq_idx != 1 or pair[0].kind != "IDENT":
        raise RouteError(f"{file_path}:{ann.line}: malformed @ValueSource attribute")
    attr = pair[0].value
    if attr not in _ALLOWED_VALUE_SOURCE_ATTRS:
        raise RouteError(
            f"{file_path}:{ann.line}: unsupported @ValueSource attribute '{attr}'; "
            f"supported: {', '.join(sorted(_ALLOWED_VALUE_SOURCE_ATTRS))}"
        )
    rhs = pair[eq_idx + 1:]
    if not rhs:
        raise RouteError(f"{file_path}:{ann.line}: empty @ValueSource({attr}=...)")
    if rhs[0].kind == "PUNCT" and rhs[0].value == "{":
        if rhs[-1].kind != "PUNCT" or rhs[-1].value != "}":
            raise RouteError(f"{file_path}:{ann.line}: malformed array in @ValueSource({attr}=...)")
        inner = rhs[1:-1]
        elements = [e for e in _split_top_level(inner, ",") if e]
    else:
        elements = [rhs]
    if not elements:
        raise RouteError(f"{file_path}:{ann.line}: @ValueSource({attr}={{}}) must not be empty")
    parsed: list[Any] = []
    for elem in elements:
        if attr == "ints":
            parsed.append(_parse_int_literal(elem, file_path, ann.line, allow_long=False))
        elif attr == "longs":
            parsed.append(_parse_int_literal(elem, file_path, ann.line, allow_long=True))
        elif attr == "doubles":
            parsed.append(_parse_double_literal(elem, file_path, ann.line))
        elif attr == "strings":
            if len(elem) == 1 and elem[0].kind == "STR":
                parsed.append(_decode_java_string(elem[0].value, file_path, ann.line))
            elif len(elem) == 1 and elem[0].kind == "IDENT" and elem[0].value == "null":
                parsed.append(None)
            else:
                raise RouteError(f"{file_path}:{ann.line}: unsupported string literal in @ValueSource: {' '.join(t.value for t in elem)}")
        elif attr == "booleans":
            if len(elem) == 1 and elem[0].kind == "IDENT" and elem[0].value in ("true", "false"):
                parsed.append(elem[0].value == "true")
            else:
                raise RouteError(f"{file_path}:{ann.line}: unsupported boolean literal in @ValueSource: {' '.join(t.value for t in elem)}")
    return attr, tuple(parsed)


def _parse_disabled(ann: AnnotationSpec, file_path: Path) -> str:
    if ann.raw_args is None or not ann.arg_tokens:
        return "disabled in JUnit test"
    toks = ann.arg_tokens
    if len(toks) == 3 and toks[0].kind == "IDENT" and toks[0].value == "value" and toks[1].value == "=" and toks[2].kind == "STR":
        return _decode_java_string(toks[2].value, file_path, ann.line)
    if len(toks) == 1 and toks[0].kind == "STR":
        return _decode_java_string(toks[0].value, file_path, ann.line)
    raise RouteError(f"{file_path}:{ann.line}: unsupported @Disabled argument: {ann.raw_args}")


def _classify_annotation(ann: AnnotationSpec, file_path: Path) -> str | None:
    """Return canonical JUnit annotation name, None for standard Java annotations, or raise RouteError."""
    if ann.name in _STD_JAVA_ANNOTATIONS:
        return None
    mapped = _SUPPORTED_JUNIT_ANNOTATIONS.get(ann.name)
    if mapped is not None:
        return mapped
    raise RouteError(f"{file_path}:{ann.line}: unsupported annotation @{ann.name} in JUnit 5 test file")


def _parse_single_param(param_tokens: Sequence[Token], file_path: Path, line: int) -> tuple[str, str]:
    """Return (param_type, param_name) from a single formal parameter token list."""
    toks = list(param_tokens)
    # Strip leading annotations (e.g. final) and modifiers
    i = 0
    while i < len(toks):
        if toks[i].kind == "PUNCT" and toks[i].value == "@":
            _, i = _parse_annotation(toks, i, file_path)
            continue
        if toks[i].kind == "IDENT" and toks[i].value in _MODIFIER_WORDS:
            i += 1
            continue
        break
    toks = toks[i:]
    if len(toks) < 2 or toks[-1].kind != "IDENT":
        raise RouteError(f"{file_path}:{line}: malformed method parameter: {' '.join(t.value for t in param_tokens)}")
    param_name = toks[-1].value
    param_type = "".join(t.value for t in toks[:-1])
    return param_type, param_name


def _parse_class_body(
    tokens: list[Token],
    open_brace: int,
    close_brace: int,
    *,
    package: str,
    class_name: str,
    class_anns: list[AnnotationSpec],
    file_path: Path,
) -> TestClassSpec:
    fqcn = f"{package}.{class_name}" if package else class_name
    spec = TestClassSpec(
        package=package,
        class_name=class_name,
        fqcn=fqcn,
        py_class_name=_java_py_class_name(fqcn),
        file_path=file_path,
    )
    for ann in class_anns:
        kind = _classify_annotation(ann, file_path)
        if kind == "Disabled":
            spec.disabled_reason = _parse_disabled(ann, file_path)
        elif kind is not None:
            raise RouteError(f"{file_path}:{ann.line}: @{ann.name} is not supported on test classes")

    i = open_brace + 1
    anns: list[AnnotationSpec] = []
    mods: list[str] = []
    while i < close_brace:
        tok = tokens[i]
        if tok.kind == "PUNCT" and tok.value == "@":
            ann, i = _parse_annotation(tokens, i, file_path)
            anns.append(ann)
            continue
        if tok.kind == "IDENT" and tok.value in _MODIFIER_WORDS:
            mods.append(tok.value)
            i += 1
            continue
        if tok.kind == "PUNCT" and tok.value == ";":
            anns.clear()
            mods.clear()
            i += 1
            continue
        # Static or instance initializer block
        if tok.kind == "PUNCT" and tok.value == "{":
            end = _match_delim(tokens, i, "{", "}", file_path)
            anns.clear()
            mods.clear()
            i = end + 1
            continue
        # Nested type declaration
        if tok.kind == "IDENT" and tok.value in ("class", "interface", "enum", "record"):
            for ann in anns:
                kind = _classify_annotation(ann, file_path)
                if kind is not None:
                    raise RouteError(f"{file_path}:{ann.line}: unsupported annotation @{ann.name} on nested type")
            # Advance to opening brace or semicolon
            j = i + 1
            while j < close_brace and not (tokens[j].kind == "PUNCT" and tokens[j].value in ("{", ";")):
                j += 1
            if j < close_brace and tokens[j].value == "{":
                end = _match_delim(tokens, j, "{", "}", file_path)
                i = end + 1
            else:
                i = j + 1
            anns.clear()
            mods.clear()
            continue

        # Skip optional generic method type parameters <T extends ...>
        j = i
        if j < close_brace and tokens[j].kind == "PUNCT" and tokens[j].value == "<":
            depth = 0
            while j < close_brace:
                if tokens[j].kind == "PUNCT" and tokens[j].value == "<":
                    depth += 1
                elif tokens[j].kind == "PUNCT" and tokens[j].value == ">":
                    depth -= 1
                    if depth == 0:
                        j += 1
                        break
                j += 1

        # Scan member header up to '(' or ';' or '{' or '='
        member_start = j
        paren_idx = None
        while j < close_brace:
            tk = tokens[j]
            if tk.kind == "PUNCT" and tk.value == "(":
                paren_idx = j
                break
            if tk.kind == "PUNCT" and tk.value in (";", "{", "="):
                break
            j += 1

        if paren_idx is None:
            # Field declaration — reject any JUnit annotation on fields
            for ann in anns:
                kind = _classify_annotation(ann, file_path)
                if kind is not None:
                    raise RouteError(f"{file_path}:{ann.line}: unsupported annotation @{ann.name} on field")
            while j < close_brace:
                if tokens[j].kind == "PUNCT" and tokens[j].value == "{":
                    j = _match_delim(tokens, j, "{", "}", file_path) + 1
                    continue
                if tokens[j].kind == "PUNCT" and tokens[j].value == ";":
                    j += 1
                    break
                j += 1
            i = j
            anns.clear()
            mods.clear()
            continue

        # Method or constructor header!
        header = tokens[member_start:paren_idx]
        if not header or header[-1].kind != "IDENT":
            # Probably a weird field initializer; advance to ';'
            while j < close_brace and not (tokens[j].kind == "PUNCT" and tokens[j].value == ";"):
                if tokens[j].kind == "PUNCT" and tokens[j].value == "{":
                    j = _match_delim(tokens, j, "{", "}", file_path) + 1
                    continue
                j += 1
            i = j + 1
            anns.clear()
            mods.clear()
            continue

        method_name = header[-1].value
        method_line = header[-1].line
        close_paren = _match_delim(tokens, paren_idx, "(", ")", file_path)
        param_toks = tokens[paren_idx + 1:close_paren]
        params = [p for p in _split_top_level(param_toks, ",") if p]

        # Skip throws clause until '{' or ';'
        k = close_paren + 1
        while k < close_brace and not (tokens[k].kind == "PUNCT" and tokens[k].value in ("{", ";")):
            k += 1
        if k < close_brace and tokens[k].kind == "PUNCT" and tokens[k].value == "{":
            body_end = _match_delim(tokens, k, "{", "}", file_path)
            next_i = body_end + 1
        else:
            next_i = k + 1

        junit_kinds: list[tuple[str, AnnotationSpec]] = []
        for ann in anns:
            kind = _classify_annotation(ann, file_path)
            if kind is not None:
                junit_kinds.append((kind, ann))

        if junit_kinds:
            kind_map = {k: a for k, a in junit_kinds}
            if "static" in mods:
                raise RouteError(f"{file_path}:{method_line}: JUnit lifecycle/test method '{method_name}' must not be static")
            if "abstract" in mods:
                raise RouteError(f"{file_path}:{method_line}: JUnit lifecycle/test method '{method_name}' must not be abstract")
            has_test = "Test" in kind_map
            has_param = "ParameterizedTest" in kind_map
            has_vs = "ValueSource" in kind_map
            has_before = "BeforeEach" in kind_map
            has_after = "AfterEach" in kind_map
            disabled_reason = _parse_disabled(kind_map["Disabled"], file_path) if "Disabled" in kind_map else None

            if has_before:
                if params:
                    raise RouteError(f"{file_path}:{method_line}: @BeforeEach method '{method_name}' must take no parameters")
                if has_test or has_param or has_vs or has_after:
                    raise RouteError(f"{file_path}:{method_line}: @BeforeEach cannot be combined with other JUnit lifecycle/test annotations on '{method_name}'")
                spec.before_each.append(method_name)
            elif has_after:
                if params:
                    raise RouteError(f"{file_path}:{method_line}: @AfterEach method '{method_name}' must take no parameters")
                if has_test or has_param or has_vs:
                    raise RouteError(f"{file_path}:{method_line}: @AfterEach cannot be combined with other JUnit lifecycle/test annotations on '{method_name}'")
                spec.after_each.append(method_name)
            elif has_test:
                test_ann = kind_map["Test"]
                if test_ann.raw_args is not None:
                    raise RouteError(f"{file_path}:{test_ann.line}: @Test({test_ann.raw_args}) arguments (JUnit 4 style) are not supported")
                if has_param or has_vs:
                    raise RouteError(f"{file_path}:{method_line}: @Test cannot be combined with @ParameterizedTest/@ValueSource on '{method_name}'")
                if params:
                    raise RouteError(f"{file_path}:{method_line}: @Test method '{method_name}' must take no parameters")
                spec.tests.append(TestMethodSpec(
                    name=method_name,
                    is_parameterized=False,
                    param_name=None,
                    param_type=None,
                    value_source_kind=None,
                    value_source_values=(),
                    disabled_reason=disabled_reason,
                    line=method_line,
                ))
            elif has_param:
                param_ann = kind_map["ParameterizedTest"]
                if param_ann.raw_args is not None and param_ann.arg_tokens:
                    raise RouteError(f"{file_path}:{param_ann.line}: @ParameterizedTest({param_ann.raw_args}) arguments are not supported")
                if not has_vs:
                    raise RouteError(f"{file_path}:{method_line}: @ParameterizedTest '{method_name}' requires @ValueSource")
                if len(params) != 1:
                    raise RouteError(f"{file_path}:{method_line}: @ParameterizedTest '{method_name}' with @ValueSource must take exactly 1 parameter")
                vs_kind, vs_vals = _parse_value_source(kind_map["ValueSource"], file_path)
                p_type, p_name = _parse_single_param(params[0], file_path, method_line)
                if p_type not in _TYPE_COMPAT[vs_kind]:
                    raise RouteError(
                        f"{file_path}:{method_line}: @ValueSource({vs_kind}=...) is incompatible with parameter type '{p_type}' on '{method_name}'"
                    )
                spec.tests.append(TestMethodSpec(
                    name=method_name,
                    is_parameterized=True,
                    param_name=p_name,
                    param_type=p_type,
                    value_source_kind=vs_kind,
                    value_source_values=vs_vals,
                    disabled_reason=disabled_reason,
                    line=method_line,
                ))
            elif has_vs:
                raise RouteError(f"{file_path}:{method_line}: @ValueSource on '{method_name}' requires @ParameterizedTest")
            elif "Disabled" in kind_map:
                raise RouteError(f"{file_path}:{method_line}: @Disabled on non-test method '{method_name}'")

        i = next_i
        anns.clear()
        mods.clear()

    return spec


def parse_junit_files(test_files: Sequence[Path]) -> list[ParsedTestFile]:
    """Parse JUnit 5 Java test files and fail closed on any unsupported annotation/construct."""
    parsed_files: list[ParsedTestFile] = []
    total_test_methods = 0
    for fp in test_files:
        src = fp.read_text(encoding="utf-8")
        tokens = _tokenize_java(src, fp)
        package = ""
        i = 0
        n = len(tokens)
        anns: list[AnnotationSpec] = []
        top_py_classes: list[str] = []
        test_classes: list[TestClassSpec] = []

        while i < n:
            tok = tokens[i]
            if tok.kind == "PUNCT" and tok.value == "@":
                ann, i = _parse_annotation(tokens, i, fp)
                anns.append(ann)
                continue
            if tok.kind == "IDENT" and tok.value == "package":
                j = i + 1
                parts: list[str] = []
                while j < n and not (tokens[j].kind == "PUNCT" and tokens[j].value == ";"):
                    if tokens[j].kind == "IDENT":
                        parts.append(tokens[j].value)
                    j += 1
                package = ".".join(parts)
                i = j + 1
                anns.clear()
                continue
            if tok.kind == "IDENT" and tok.value == "import":
                j = i + 1
                while j < n and not (tokens[j].kind == "PUNCT" and tokens[j].value == ";"):
                    j += 1
                i = j + 1
                anns.clear()
                continue
            if tok.kind == "IDENT" and tok.value in _MODIFIER_WORDS:
                i += 1
                continue
            if tok.kind == "IDENT" and tok.value in ("class", "interface", "enum", "record"):
                decl_kind = tok.value
                if i + 1 >= n or tokens[i + 1].kind != "IDENT":
                    raise RouteError(f"{fp}:{tok.line}: malformed {decl_kind} declaration")
                cls_name = tokens[i + 1].value
                j = i + 2
                while j < n and not (tokens[j].kind == "PUNCT" and tokens[j].value == "{"):
                    j += 1
                if j >= n:
                    raise RouteError(f"{fp}:{tok.line}: missing body for {decl_kind} {cls_name}")
                close_brace = _match_delim(tokens, j, "{", "}", fp)
                fqcn = f"{package}.{cls_name}" if package else cls_name
                top_py_classes.append(_java_py_class_name(fqcn))
                if decl_kind == "class":
                    cls_spec = _parse_class_body(
                        tokens,
                        j,
                        close_brace,
                        package=package,
                        class_name=cls_name,
                        class_anns=anns,
                        file_path=fp,
                    )
                    if cls_spec.tests or cls_spec.before_each or cls_spec.after_each or cls_spec.disabled_reason is not None:
                        test_classes.append(cls_spec)
                        total_test_methods += len(cls_spec.tests)
                else:
                    for ann in anns:
                        kind = _classify_annotation(ann, fp)
                        if kind is not None:
                            raise RouteError(f"{fp}:{ann.line}: unsupported annotation @{ann.name} on {decl_kind} {cls_name}")
                i = close_brace + 1
                anns.clear()
                continue
            i += 1

        parsed_files.append(ParsedTestFile(
            file_path=fp,
            package=package,
            top_level_py_classes=tuple(top_py_classes),
            test_classes=tuple(test_classes),
        ))

    if total_test_methods == 0:
        raise RouteError("no JUnit 5 @Test or @ParameterizedTest methods found in --tests inputs")
    return parsed_files
