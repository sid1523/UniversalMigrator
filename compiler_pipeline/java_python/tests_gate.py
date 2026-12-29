"""JUnit 5 -> pytest translator and JVM vs pytest side-by-side differential gate."""
from __future__ import annotations

import ast
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Any, Mapping, Sequence

from compiler_pipeline.routes.conformance import utf8_env
from compiler_pipeline.routes.contract import RouteError, read_translation, source_files
from compiler_pipeline.routes.javac_toolchain import (
    DEFAULT_JVM_FLAGS,
    JAVAC_EXPORTS,
    java_binary,
    java_worker_request,
    javac_binary,
    run_java,
)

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

_ASSERTION_RUNTIME_NAMES = frozenset({
    "_jeq",
    "_invoke",
    "_jstr",
    "JObject",
    "JThrowable",
    "JException",
    "JRuntimeException",
    "JIllegalArgumentException",
    "JIllegalStateException",
    "JNumberFormatException",
    "JNullPointerException",
    "JArithmeticException",
    "JIndexOutOfBoundsException",
    "JArrayIndexOutOfBoundsException",
    "JStringIndexOutOfBoundsException",
    "JUnsupportedOperationException",
    "JNoSuchElementException",
    "JClassCastException",
    "JAssertionError",
    "JOutOfMemoryError",
    "JIOException",
})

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


# ---- Java tokenizer ------------------------------------------------------------------------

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


# ---- JUnit 5 pure-Java shim & runner (zero external jars) ----------------------------------

_SHIM_ANNOTATIONS = {
    "org/junit/jupiter/api/Test.java": """\
package org.junit.jupiter.api;
import java.lang.annotation.*;
@Retention(RetentionPolicy.RUNTIME)
@Target(ElementType.METHOD)
public @interface Test {}
""",
    "org/junit/jupiter/api/BeforeEach.java": """\
package org.junit.jupiter.api;
import java.lang.annotation.*;
@Retention(RetentionPolicy.RUNTIME)
@Target(ElementType.METHOD)
public @interface BeforeEach {}
""",
    "org/junit/jupiter/api/AfterEach.java": """\
package org.junit.jupiter.api;
import java.lang.annotation.*;
@Retention(RetentionPolicy.RUNTIME)
@Target(ElementType.METHOD)
public @interface AfterEach {}
""",
    "org/junit/jupiter/api/Disabled.java": """\
package org.junit.jupiter.api;
import java.lang.annotation.*;
@Retention(RetentionPolicy.RUNTIME)
@Target({ElementType.TYPE, ElementType.METHOD})
public @interface Disabled {
    String value() default "";
}
""",
    "org/junit/jupiter/api/function/Executable.java": """\
package org.junit.jupiter.api.function;
@FunctionalInterface
public interface Executable {
    void execute() throws Throwable;
}
""",
    "org/junit/jupiter/params/ParameterizedTest.java": """\
package org.junit.jupiter.params;
import java.lang.annotation.*;
@Retention(RetentionPolicy.RUNTIME)
@Target(ElementType.METHOD)
public @interface ParameterizedTest {}
""",
    "org/junit/jupiter/params/provider/ValueSource.java": """\
package org.junit.jupiter.params.provider;
import java.lang.annotation.*;
@Retention(RetentionPolicy.RUNTIME)
@Target(ElementType.METHOD)
public @interface ValueSource {
    int[] ints() default {};
    long[] longs() default {};
    double[] doubles() default {};
    String[] strings() default {};
    boolean[] booleans() default {};
}
""",
}

_ASSERTIONS_STUB_JAVA = """\
package org.junit.jupiter.api;
import org.junit.jupiter.api.function.Executable;
public final class Assertions {
    private Assertions() {}
    public static void assertEquals(int expected, int actual) {}
    public static void assertEquals(int expected, int actual, String message) {}
    public static void assertEquals(long expected, long actual) {}
    public static void assertEquals(long expected, long actual, String message) {}
    public static void assertEquals(double expected, double actual) {}
    public static void assertEquals(double expected, double actual, String message) {}
    public static void assertEquals(double expected, double actual, double delta) {}
    public static void assertEquals(double expected, double actual, double delta, String message) {}
    public static void assertEquals(float expected, float actual) {}
    public static void assertEquals(float expected, float actual, String message) {}
    public static void assertEquals(float expected, float actual, float delta) {}
    public static void assertEquals(float expected, float actual, float delta, String message) {}
    public static void assertEquals(boolean expected, boolean actual) {}
    public static void assertEquals(boolean expected, boolean actual, String message) {}
    public static void assertEquals(char expected, char actual) {}
    public static void assertEquals(char expected, char actual, String message) {}
    public static void assertEquals(byte expected, byte actual) {}
    public static void assertEquals(byte expected, byte actual, String message) {}
    public static void assertEquals(short expected, short actual) {}
    public static void assertEquals(short expected, short actual, String message) {}
    public static void assertEquals(Object expected, Object actual) {}
    public static void assertEquals(Object expected, Object actual, String message) {}

    public static void assertNotEquals(int unexpected, int actual) {}
    public static void assertNotEquals(int unexpected, int actual, String message) {}
    public static void assertNotEquals(long unexpected, long actual) {}
    public static void assertNotEquals(long unexpected, long actual, String message) {}
    public static void assertNotEquals(double unexpected, double actual) {}
    public static void assertNotEquals(double unexpected, double actual, String message) {}
    public static void assertNotEquals(float unexpected, float actual) {}
    public static void assertNotEquals(float unexpected, float actual, String message) {}
    public static void assertNotEquals(boolean unexpected, boolean actual) {}
    public static void assertNotEquals(boolean unexpected, boolean actual, String message) {}
    public static void assertNotEquals(char unexpected, char actual) {}
    public static void assertNotEquals(char unexpected, char actual, String message) {}
    public static void assertNotEquals(byte unexpected, byte actual) {}
    public static void assertNotEquals(byte unexpected, byte actual, String message) {}
    public static void assertNotEquals(short unexpected, short actual) {}
    public static void assertNotEquals(short unexpected, short actual, String message) {}
    public static void assertNotEquals(Object unexpected, Object actual) {}
    public static void assertNotEquals(Object unexpected, Object actual, String message) {}

    public static void assertTrue(boolean condition) {}
    public static void assertTrue(boolean condition, String message) {}
    public static void assertFalse(boolean condition) {}
    public static void assertFalse(boolean condition, String message) {}
    public static void assertNull(Object actual) {}
    public static void assertNull(Object actual, String message) {}
    public static void assertNotNull(Object actual) {}
    public static void assertNotNull(Object actual, String message) {}

    public static void assertArrayEquals(int[] expected, int[] actual) {}
    public static void assertArrayEquals(int[] expected, int[] actual, String message) {}
    public static void assertArrayEquals(long[] expected, long[] actual) {}
    public static void assertArrayEquals(long[] expected, long[] actual, String message) {}
    public static void assertArrayEquals(double[] expected, double[] actual) {}
    public static void assertArrayEquals(double[] expected, double[] actual, String message) {}
    public static void assertArrayEquals(double[] expected, double[] actual, double delta) {}
    public static void assertArrayEquals(double[] expected, double[] actual, double delta, String message) {}
    public static void assertArrayEquals(float[] expected, float[] actual) {}
    public static void assertArrayEquals(float[] expected, float[] actual, String message) {}
    public static void assertArrayEquals(float[] expected, float[] actual, float delta) {}
    public static void assertArrayEquals(float[] expected, float[] actual, float delta, String message) {}
    public static void assertArrayEquals(boolean[] expected, boolean[] actual) {}
    public static void assertArrayEquals(boolean[] expected, boolean[] actual, String message) {}
    public static void assertArrayEquals(byte[] expected, byte[] actual) {}
    public static void assertArrayEquals(byte[] expected, byte[] actual, String message) {}
    public static void assertArrayEquals(short[] expected, short[] actual) {}
    public static void assertArrayEquals(short[] expected, short[] actual, String message) {}
    public static void assertArrayEquals(char[] expected, char[] actual) {}
    public static void assertArrayEquals(char[] expected, char[] actual, String message) {}
    public static void assertArrayEquals(Object[] expected, Object[] actual) {}
    public static void assertArrayEquals(Object[] expected, Object[] actual, String message) {}

    public static <T extends Throwable> T assertThrows(Class<T> expectedType, Executable executable) { return null; }
    public static <T extends Throwable> T assertThrows(Class<T> expectedType, Executable executable, String message) { return null; }
}
"""

_ASSERTIONS_JVM_JAVA = """\
package org.junit.jupiter.api;
import java.util.Arrays;
import java.util.Objects;
import org.junit.jupiter.api.function.Executable;

public final class Assertions {
    private Assertions() {}
    private static void fail(String msg) { throw new AssertionError(msg); }
    private static String prefix(String msg, String detail) {
        return (msg == null || msg.isEmpty()) ? detail : msg + " ==> " + detail;
    }

    public static void assertEquals(int expected, int actual) { assertEquals(expected, actual, null); }
    public static void assertEquals(int expected, int actual, String message) {
        if (expected != actual) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(long expected, long actual) { assertEquals(expected, actual, null); }
    public static void assertEquals(long expected, long actual, String message) {
        if (expected != actual) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(double expected, double actual) { assertEquals(expected, actual, (String) null); }
    public static void assertEquals(double expected, double actual, String message) {
        if (Double.compare(expected, actual) != 0) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(double expected, double actual, double delta) { assertEquals(expected, actual, delta, null); }
    public static void assertEquals(double expected, double actual, double delta, String message) {
        if (Double.isNaN(delta) || delta < 0.0) fail(prefix(message, "positive delta expected but was: <" + delta + ">"));
        if (Double.compare(expected, actual) == 0) return;
        if (!(Math.abs(expected - actual) <= delta)) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(float expected, float actual) { assertEquals(expected, actual, (String) null); }
    public static void assertEquals(float expected, float actual, String message) {
        if (Float.compare(expected, actual) != 0) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(float expected, float actual, float delta) { assertEquals(expected, actual, delta, null); }
    public static void assertEquals(float expected, float actual, float delta, String message) {
        if (Float.isNaN(delta) || delta < 0.0f) fail(prefix(message, "positive delta expected but was: <" + delta + ">"));
        if (Float.compare(expected, actual) == 0) return;
        if (!(Math.abs(expected - actual) <= delta)) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(boolean expected, boolean actual) { assertEquals(expected, actual, null); }
    public static void assertEquals(boolean expected, boolean actual, String message) {
        if (expected != actual) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(char expected, char actual) { assertEquals(expected, actual, null); }
    public static void assertEquals(char expected, char actual, String message) {
        if (expected != actual) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(byte expected, byte actual) { assertEquals(expected, actual, null); }
    public static void assertEquals(byte expected, byte actual, String message) {
        if (expected != actual) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(short expected, short actual) { assertEquals(expected, actual, null); }
    public static void assertEquals(short expected, short actual, String message) {
        if (expected != actual) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(Object expected, Object actual) { assertEquals(expected, actual, null); }
    public static void assertEquals(Object expected, Object actual, String message) {
        if (!Objects.equals(expected, actual)) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }

    public static void assertNotEquals(int unexpected, int actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(int unexpected, int actual, String message) {
        if (unexpected == actual) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }
    public static void assertNotEquals(long unexpected, long actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(long unexpected, long actual, String message) {
        if (unexpected == actual) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }
    public static void assertNotEquals(double unexpected, double actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(double unexpected, double actual, String message) {
        if (Double.compare(unexpected, actual) == 0) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }
    public static void assertNotEquals(float unexpected, float actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(float unexpected, float actual, String message) {
        if (Float.compare(unexpected, actual) == 0) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }
    public static void assertNotEquals(boolean unexpected, boolean actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(boolean unexpected, boolean actual, String message) {
        if (unexpected == actual) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }
    public static void assertNotEquals(char unexpected, char actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(char unexpected, char actual, String message) {
        if (unexpected == actual) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }
    public static void assertNotEquals(byte unexpected, byte actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(byte unexpected, byte actual, String message) {
        if (unexpected == actual) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }
    public static void assertNotEquals(short unexpected, short actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(short unexpected, short actual, String message) {
        if (unexpected == actual) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }
    public static void assertNotEquals(Object unexpected, Object actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(Object unexpected, Object actual, String message) {
        if (Objects.equals(unexpected, actual)) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }

    public static void assertTrue(boolean condition) { assertTrue(condition, null); }
    public static void assertTrue(boolean condition, String message) {
        if (!condition) fail(prefix(message, "expected: <true> but was: <false>"));
    }
    public static void assertFalse(boolean condition) { assertFalse(condition, null); }
    public static void assertFalse(boolean condition, String message) {
        if (condition) fail(prefix(message, "expected: <false> but was: <true>"));
    }
    public static void assertNull(Object actual) { assertNull(actual, null); }
    public static void assertNull(Object actual, String message) {
        if (actual != null) fail(prefix(message, "expected: <null> but was: <" + actual + ">"));
    }
    public static void assertNotNull(Object actual) { assertNotNull(actual, null); }
    public static void assertNotNull(Object actual, String message) {
        if (actual == null) fail(prefix(message, "expected: not <null>"));
    }

    public static void assertArrayEquals(int[] expected, int[] actual) { assertArrayEquals(expected, actual, null); }
    public static void assertArrayEquals(int[] expected, int[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }
    public static void assertArrayEquals(long[] expected, long[] actual) { assertArrayEquals(expected, actual, null); }
    public static void assertArrayEquals(long[] expected, long[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }
    public static void assertArrayEquals(double[] expected, double[] actual) { assertArrayEquals(expected, actual, (String) null); }
    public static void assertArrayEquals(double[] expected, double[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }
    public static void assertArrayEquals(double[] expected, double[] actual, double delta) { assertArrayEquals(expected, actual, delta, null); }
    public static void assertArrayEquals(double[] expected, double[] actual, double delta, String message) {
        if (expected == null && actual == null) return;
        if (expected == null || actual == null || expected.length != actual.length) {
            fail(prefix(message, "array lengths or nullness differ"));
        }
        for (int i = 0; i < expected.length; i++) {
            assertEquals(expected[i], actual[i], delta, message);
        }
    }
    public static void assertArrayEquals(float[] expected, float[] actual) { assertArrayEquals(expected, actual, (String) null); }
    public static void assertArrayEquals(float[] expected, float[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }
    public static void assertArrayEquals(float[] expected, float[] actual, float delta) { assertArrayEquals(expected, actual, delta, null); }
    public static void assertArrayEquals(float[] expected, float[] actual, float delta, String message) {
        if (expected == null && actual == null) return;
        if (expected == null || actual == null || expected.length != actual.length) {
            fail(prefix(message, "array lengths or nullness differ"));
        }
        for (int i = 0; i < expected.length; i++) {
            assertEquals(expected[i], actual[i], delta, message);
        }
    }
    public static void assertArrayEquals(boolean[] expected, boolean[] actual) { assertArrayEquals(expected, actual, null); }
    public static void assertArrayEquals(boolean[] expected, boolean[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }
    public static void assertArrayEquals(byte[] expected, byte[] actual) { assertArrayEquals(expected, actual, null); }
    public static void assertArrayEquals(byte[] expected, byte[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }
    public static void assertArrayEquals(short[] expected, short[] actual) { assertArrayEquals(expected, actual, null); }
    public static void assertArrayEquals(short[] expected, short[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }
    public static void assertArrayEquals(char[] expected, char[] actual) { assertArrayEquals(expected, actual, null); }
    public static void assertArrayEquals(char[] expected, char[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }
    public static void assertArrayEquals(Object[] expected, Object[] actual) { assertArrayEquals(expected, actual, null); }
    public static void assertArrayEquals(Object[] expected, Object[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }

    @SuppressWarnings("unchecked")
    public static <T extends Throwable> T assertThrows(Class<T> expectedType, Executable executable) {
        return assertThrows(expectedType, executable, null);
    }

    @SuppressWarnings("unchecked")
    public static <T extends Throwable> T assertThrows(Class<T> expectedType, Executable executable, String message) {
        if (executable == null) fail(prefix(message, "executable must not be null"));
        try {
            executable.execute();
        } catch (Throwable actual) {
            if (expectedType.isInstance(actual)) {
                return (T) actual;
            }
            fail(prefix(message, "Unexpected exception type thrown: expected <" + expectedType.getName() + "> but was <" + actual.getClass().getName() + ">: " + actual.getMessage()));
        }
        fail(prefix(message, "Expected " + expectedType.getName() + " to be thrown, but nothing was thrown."));
        return null;
    }
}
"""

_UMIG_JUNIT_RUNNER_JAVA = """\
import java.io.*;
import java.lang.reflect.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.junit.jupiter.params.*;
import org.junit.jupiter.params.provider.*;

public final class UmigJunitRunner {
    private static String json(String s) {
        if (s == null) return "null";
        StringBuilder b = new StringBuilder("\\"");
        for (char c : s.toCharArray()) {
            if (c == '"' || c == '\\\\') b.append('\\\\').append(c);
            else if (c == '\\n') b.append("\\\\n");
            else if (c == '\\r') b.append("\\\\r");
            else if (c == '\\t') b.append("\\\\t");
            else if (c < 32) b.append(String.format("\\\\u%04x", (int) c));
            else b.append(c);
        }
        return b.append('"').toString();
    }

    private static void emit(BufferedWriter out, String id, String status, String error) throws IOException {
        out.write("{\\"id\\":" + json(id) + ",\\"status\\":" + json(status) + ",\\"error\\":" + json(error) + "}");
        out.newLine();
    }

    private static Object[] extractValues(ValueSource vs) {
        if (vs.ints().length > 0) {
            int[] arr = vs.ints();
            Object[] res = new Object[arr.length];
            for (int i = 0; i < arr.length; i++) res[i] = arr[i];
            return res;
        }
        if (vs.longs().length > 0) {
            long[] arr = vs.longs();
            Object[] res = new Object[arr.length];
            for (int i = 0; i < arr.length; i++) res[i] = arr[i];
            return res;
        }
        if (vs.doubles().length > 0) {
            double[] arr = vs.doubles();
            Object[] res = new Object[arr.length];
            for (int i = 0; i < arr.length; i++) res[i] = arr[i];
            return res;
        }
        if (vs.strings().length > 0) {
            return vs.strings();
        }
        if (vs.booleans().length > 0) {
            boolean[] arr = vs.booleans();
            Object[] res = new Object[arr.length];
            for (int i = 0; i < arr.length; i++) res[i] = arr[i];
            return res;
        }
        return new Object[0];
    }

    private static Object coerceArg(Object val, Class<?> paramType) {
        if (val == null) return null;
        if (paramType == long.class || paramType == Long.class) {
            if (val instanceof Number n) return n.longValue();
        }
        if (paramType == double.class || paramType == Double.class) {
            if (val instanceof Number n) return n.doubleValue();
        }
        return val;
    }

    private static void runOne(BufferedWriter out, String id, Class<?> cls, Method m,
                               List<Method> befores, List<Method> afters, Object[] args, String disabledReason) throws IOException {
        if (disabledReason != null) {
            emit(out, id, "skipped", disabledReason);
            return;
        }
        Throwable failure = null;
        try {
            Constructor<?> ctor = cls.getDeclaredConstructor();
            ctor.setAccessible(true);
            Object inst = ctor.newInstance();
            try {
                for (Method b : befores) {
                    b.setAccessible(true);
                    b.invoke(inst);
                }
                m.setAccessible(true);
                m.invoke(inst, args);
            } catch (InvocationTargetException ite) {
                failure = ite.getCause() != null ? ite.getCause() : ite;
            } catch (Throwable t) {
                failure = t;
            } finally {
                for (Method a : afters) {
                    try {
                        a.setAccessible(true);
                        a.invoke(inst);
                    } catch (InvocationTargetException ite) {
                        if (failure == null) failure = ite.getCause() != null ? ite.getCause() : ite;
                    } catch (Throwable t) {
                        if (failure == null) failure = t;
                    }
                }
            }
        } catch (InvocationTargetException ite) {
            failure = ite.getCause() != null ? ite.getCause() : ite;
        } catch (Throwable t) {
            failure = t;
        }
        if (failure == null) {
            emit(out, id, "passed", null);
        } else {
            emit(out, id, "failed", failure.getClass().getName() + (failure.getMessage() == null ? "" : ": " + failure.getMessage()));
        }
    }

    public static void main(String[] args) throws Exception {
        Path outPath = Path.of(args[0]);
        try (BufferedWriter out = Files.newBufferedWriter(outPath, StandardCharsets.UTF_8)) {
            for (int c = 1; c < args.length; c++) {
                Class<?> cls = Class.forName(args[c]);
                Disabled clsDisabled = cls.getAnnotation(Disabled.class);
                String clsReason = clsDisabled != null ? clsDisabled.value() : null;
                List<Method> befores = new ArrayList<>();
                List<Method> afters = new ArrayList<>();
                List<Method> methods = new ArrayList<>(Arrays.asList(cls.getDeclaredMethods()));
                methods.sort(Comparator.comparing(Method::getName));
                for (Method m : methods) {
                    if (m.isAnnotationPresent(BeforeEach.class)) befores.add(m);
                    if (m.isAnnotationPresent(AfterEach.class)) afters.add(m);
                }
                for (Method m : methods) {
                    Disabled md = m.getAnnotation(Disabled.class);
                    String reason = md != null ? md.value() : clsReason;
                    String baseId = args[c] + "." + m.getName();
                    if (m.isAnnotationPresent(Test.class)) {
                        runOne(out, baseId, cls, m, befores, afters, new Object[0], reason);
                    } else if (m.isAnnotationPresent(ParameterizedTest.class)) {
                        ValueSource vs = m.getAnnotation(ValueSource.class);
                        if (vs == null) {
                            emit(out, baseId, "failed", "missing @ValueSource");
                            continue;
                        }
                        Object[] vals = extractValues(vs);
                        Class<?> pt = m.getParameterTypes()[0];
                        for (int idx = 0; idx < vals.length; idx++) {
                            Object coerced = coerceArg(vals[idx], pt);
                            runOne(out, baseId + "[" + idx + "]", cls, m, befores, afters, new Object[]{coerced}, reason);
                        }
                    }
                }
            }
        }
    }
}
"""


def _write_junit_shim(shim_dir: Path, *, for_jvm: bool) -> list[Path]:
    files: list[Path] = []
    for rel, content in sorted(_SHIM_ANNOTATIONS.items()):
        target = shim_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        files.append(target)
    assertions_target = shim_dir / "org/junit/jupiter/api/Assertions.java"
    assertions_target.parent.mkdir(parents=True, exist_ok=True)
    assertions_target.write_text(_ASSERTIONS_JVM_JAVA if for_jvm else _ASSERTIONS_STUB_JAVA, encoding="utf-8")
    files.append(assertions_target)
    if for_jvm:
        runner_target = shim_dir / "UmigJunitRunner.java"
        runner_target.write_text(_UMIG_JUNIT_RUNNER_JAVA, encoding="utf-8")
        files.append(runner_target)
    return files


# ---- Python assertion runtime embedded cleanly in emitted test_*.py ------------------------

_PY_ASSERTIONS_RUNTIME = """\
import math as _umig_math

_UMIG_STD_EXCS = {
    "java.lang.Throwable": JThrowable,
    "java.lang.Exception": JException,
    "java.lang.RuntimeException": JRuntimeException,
    "java.lang.IllegalArgumentException": JIllegalArgumentException,
    "java.lang.IllegalStateException": JIllegalStateException,
    "java.lang.NumberFormatException": JNumberFormatException,
    "java.lang.NullPointerException": JNullPointerException,
    "java.lang.ArithmeticException": JArithmeticException,
    "java.lang.IndexOutOfBoundsException": JIndexOutOfBoundsException,
    "java.lang.ArrayIndexOutOfBoundsException": JArrayIndexOutOfBoundsException,
    "java.lang.StringIndexOutOfBoundsException": JStringIndexOutOfBoundsException,
    "java.lang.UnsupportedOperationException": JUnsupportedOperationException,
    "java.util.NoSuchElementException": JNoSuchElementException,
    "java.lang.ClassCastException": JClassCastException,
    "java.lang.AssertionError": JAssertionError,
    "java.lang.OutOfMemoryError": JOutOfMemoryError,
    "java.io.IOException": JIOException,
}


def _umig_prefix(msg, detail):
    return detail if msg is None or msg == "" else f"{msg} ==> {detail}"


def _umig_float_eq(a, b):
    fa, fb = float(a), float(b)
    if _umig_math.isnan(fa) and _umig_math.isnan(fb):
        return True
    if fa == 0.0 and fb == 0.0:
        return _umig_math.copysign(1.0, fa) == _umig_math.copysign(1.0, fb)
    return fa == fb


def _umig_val_eq(a, b, is_float=False):
    if is_float:
        return _umig_float_eq(a, b)
    if a is None or b is None:
        return a is b
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    return bool(_jeq(a, b))


def _umig_resolve_exc(expected):
    cls = getattr(expected, "_cls", None)
    if cls is not None:
        return cls
    name = expected.getName() if hasattr(expected, "getName") else str(expected)
    mapped = _UMIG_STD_EXCS.get(name)
    if mapped is not None:
        return mapped
    raise AssertionError(f"cannot resolve expected exception type: {name}")


class org_junit_jupiter_api_function_Executable(JObject):
    pass


class _UmigAssertions:
    def _assert_equals(self, sig, *args):
        is_float = sig.startswith(("D_D_", "F_F_"))
        has_delta = sig.startswith(("D_D_D_", "F_F_F_"))
        if has_delta:
            exp, act, delta = args[0], args[1], args[2]
            msg = args[3] if len(args) > 3 else None
            if _umig_math.isnan(delta) or delta < 0.0:
                raise AssertionError(_umig_prefix(msg, f"positive delta expected but was: <{delta}>"))
            if _umig_float_eq(exp, act):
                return
            if not (abs(exp - act) <= delta):
                raise AssertionError(_umig_prefix(msg, f"expected: <{exp}> but was: <{act}>"))
            return
        exp, act = args[0], args[1]
        msg = args[2] if len(args) > 2 else None
        if not _umig_val_eq(exp, act, is_float=is_float):
            raise AssertionError(_umig_prefix(msg, f"expected: <{exp}> but was: <{act}>"))

    def _assert_not_equals(self, sig, *args):
        is_float = sig.startswith(("D_D_", "F_F_"))
        unexp, act = args[0], args[1]
        msg = args[2] if len(args) > 2 else None
        if _umig_val_eq(unexp, act, is_float=is_float):
            raise AssertionError(_umig_prefix(msg, f"expected: not equal but was: <{act}>"))

    def _assert_true(self, sig, *args):
        cond = args[0]
        msg = args[1] if len(args) > 1 else None
        if not cond:
            raise AssertionError(_umig_prefix(msg, "expected: <true> but was: <false>"))

    def _assert_false(self, sig, *args):
        cond = args[0]
        msg = args[1] if len(args) > 1 else None
        if cond:
            raise AssertionError(_umig_prefix(msg, "expected: <false> but was: <true>"))

    def _assert_null(self, sig, *args):
        act = args[0]
        msg = args[1] if len(args) > 1 else None
        if act is not None:
            raise AssertionError(_umig_prefix(msg, f"expected: <null> but was: <{act}>"))

    def _assert_not_null(self, sig, *args):
        act = args[0]
        msg = args[1] if len(args) > 1 else None
        if act is None:
            raise AssertionError(_umig_prefix(msg, "expected: not <null>"))

    def _assert_array_equals(self, sig, *args):
        is_float = sig.startswith(("AD_AD_", "AF_AF_"))
        has_delta = sig.startswith(("AD_AD_D_", "AF_AF_F_"))
        exp, act = args[0], args[1]
        delta = args[2] if has_delta else None
        msg = (args[3] if len(args) > 3 else None) if has_delta else (args[2] if len(args) > 2 else None)
        if exp is None and act is None:
            return
        if exp is None or act is None:
            raise AssertionError(_umig_prefix(msg, f"arrays differ: <{exp}> != <{act}>"))
        if len(exp) != len(act):
            raise AssertionError(_umig_prefix(msg, f"array lengths differ: expected <{len(exp)}> but was <{len(act)}>"))
        for i in range(len(exp)):
            a, b = exp[i], act[i]
            if has_delta:
                if _umig_math.isnan(delta) or delta < 0.0:
                    raise AssertionError(_umig_prefix(msg, f"positive delta expected but was: <{delta}>"))
                if not (_umig_float_eq(a, b) or abs(a - b) <= delta):
                    raise AssertionError(_umig_prefix(msg, f"array contents differ at index [{i}]: expected <{a}> but was <{b}>"))
            elif not _umig_val_eq(a, b, is_float=is_float):
                raise AssertionError(_umig_prefix(msg, f"array contents differ at index [{i}]: expected <{a}> but was <{b}>"))

    def _assert_throws(self, sig, *args):
        expected, executable = args[0], args[1]
        msg = args[2] if len(args) > 2 else None
        if executable is None:
            raise AssertionError(_umig_prefix(msg, "executable must not be null"))
        exc_cls = _umig_resolve_exc(expected)
        try:
            _invoke(executable, "execute")
        except JThrowable as actual:
            if isinstance(actual, exc_cls):
                return actual
            raise AssertionError(_umig_prefix(msg, f"Unexpected exception type thrown: expected <{expected.getName()}> but was <{type(actual).__name__}>: {actual}"))
        raise AssertionError(_umig_prefix(msg, f"Expected {expected.getName()} to be thrown, but nothing was thrown."))

    def __getattr__(self, name):
        base, _, sig = name.partition("__")
        dispatch = {
            "assertEquals": self._assert_equals,
            "assertNotEquals": self._assert_not_equals,
            "assertTrue": self._assert_true,
            "assertFalse": self._assert_false,
            "assertNull": self._assert_null,
            "assertNotNull": self._assert_not_null,
            "assertArrayEquals": self._assert_array_equals,
            "assertThrows": self._assert_throws,
        }
        handler = dispatch.get(base)
        if handler is None:
            raise AttributeError(f"unsupported JUnit assertion: {name}")
        return lambda *args: handler(sig, *args)


org_junit_jupiter_api_Assertions = _UmigAssertions()
"""


# ---- Python test file emission -------------------------------------------------------------

def _extract_top_level_names(py_source: str) -> set[str]:
    tree = ast.parse(py_source)
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    names.add(t.id)
    return names


def _referenced_names(nodes: Sequence[ast.AST]) -> set[str]:
    refs: set[str] = set()
    for root in nodes:
        for node in ast.walk(root):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                refs.add(node.id)
    return refs


def _split_translated_test_module(
    test_py_source: str,
    prod_names: set[str],
) -> tuple[list[str], list[ast.stmt], dict[str, ast.ClassDef], set[str]]:
    """Separate extra imports, test-side statements, class ASTs, and imported runtime names."""
    tree = ast.parse(test_py_source)
    extra_imports: list[str] = []
    rt_names: set[str] = set()
    kept_stmts: list[ast.stmt] = []
    kept_classes: dict[str, ast.ClassDef] = {}
    kept_names: set[str] = set()

    # Pass 1: collect all kept definition names (excluding prod and org_junit_*).
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            if node.name in prod_names or node.name.startswith("org_junit_"):
                continue
            kept_names.add(node.name)
            kept_classes[node.name] = node
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in prod_names:
                continue
            kept_names.add(node.name)

    # Pass 2: collect imports and kept statements in original order.
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            continue
        if isinstance(node, ast.ImportFrom) and node.module == "java_rt":
            for alias in node.names:
                rt_names.add(alias.name)
            continue
        if isinstance(node, ast.Import):
            mod_names = {a.name for a in node.names}
            if mod_names <= {"sys", "java_rt"}:
                continue
            extra_imports.append(ast.unparse(node))
            continue
        if isinstance(node, ast.ImportFrom):
            extra_imports.append(ast.unparse(node))
            continue
        if isinstance(node, ast.If):
            # Drop `if __name__ == '__main__':`
            if (
                isinstance(node.test, ast.Compare)
                and isinstance(node.test.left, ast.Name)
                and node.test.left.id == "__name__"
            ):
                continue
        if isinstance(node, ast.ClassDef):
            if node.name in kept_names:
                kept_stmts.append(node)
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in kept_names:
                kept_stmts.append(node)
            continue
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value
            # Keep _java_name(Cls, ...) only for kept classes.
            if (
                isinstance(call.func, ast.Name)
                and call.func.id == "_java_name"
                and call.args
                and isinstance(call.args[0], ast.Name)
            ):
                if call.args[0].id in kept_names:
                    kept_stmts.append(node)
                continue
            # Keep Cls._clinit() only for kept classes.
            if (
                isinstance(call.func, ast.Attribute)
                and call.func.attr == "_clinit"
                and isinstance(call.func.value, ast.Name)
            ):
                if call.func.value.id in kept_names:
                    kept_stmts.append(node)
                continue
            continue
        if isinstance(node, ast.Assign):
            if all(isinstance(t, ast.Name) and t.id not in prod_names for t in node.targets):
                kept_stmts.append(node)

    return extra_imports, kept_stmts, kept_classes, rt_names


def _find_py_method(cls_node: ast.ClassDef, java_name: str, *, param_type: str | None = None) -> str:
    """Resolve the exact translated Python method name (handling overload mangling)."""
    methods = [n.name for n in cls_node.body if isinstance(n, ast.FunctionDef)]
    if param_type is None:
        if java_name in methods:
            return java_name
        overloaded_zero = f"{java_name}__"
        if overloaded_zero in methods:
            return overloaded_zero
    else:
        tag = _TYPE_TAG.get(param_type, param_type.replace(".", "_"))
        mangled = f"{java_name}__{tag}_"
        if mangled in methods:
            return mangled
        if java_name in methods:
            return java_name
        # Fallback: single matching prefix with 1 parameter
        prefix = f"{java_name}__"
        cands = [m for m in methods if m.startswith(prefix)]
        if len(cands) == 1:
            return cands[0]
    raise RouteError(f"translated method '{java_name}' not found in generated class '{cls_node.name}'")


def _find_py_ctor_factory(cls_node: ast.ClassDef) -> str:
    methods = [n.name for n in cls_node.body if isinstance(n, ast.FunctionDef)]
    if "_new" in methods:
        return "_new"
    if "_new__" in methods:
        return "_new__"
    raise RouteError(f"no zero-arg constructor factory found for test class '{cls_node.name}'")


def _py_literal(val: Any) -> str:
    if isinstance(val, float):
        import math
        if math.isnan(val):
            return "float('nan')"
        if math.isinf(val):
            return "float('inf')" if val > 0 else "float('-inf')"
    return repr(val)


def _assign_test_filenames(parsed_files: Sequence[ParsedTestFile]) -> dict[Path, str]:
    with_tests = [pf for pf in parsed_files if pf.test_classes]
    stems = [_snake_case(pf.file_path.stem) for pf in with_tests]
    counts: dict[str, int] = {}
    for s in stems:
        counts[s] = counts.get(s, 0) + 1
    out: dict[Path, str] = {}
    used: set[str] = set()
    for pf, stem in zip(with_tests, stems):
        base = stem
        if counts[stem] > 1 and pf.package:
            base = f"{_snake_case(pf.package.replace('.', '_'))}_{stem}"
        if not base.startswith("test_"):
            base = f"test_{base}"
        candidate = base
        idx = 2
        while candidate in used:
            candidate = f"{base}_{idx}"
            idx += 1
        used.add(candidate)
        out[pf.file_path] = f"tests/{candidate}.py"
    return out


def _translate_tests_with_javac(
    jdk_home: Path,
    jar: Path,
    src_files: list[Path],
    lib_files: list[Path],
    test_files: list[Path],
    classpath: list[str],
    adapters_jsonl: Path | None,
    *,
    use_daemon: bool,
    timeout: int,
) -> str:
    sep = ";" if sys.platform == "win32" else ":"
    cp_str = sep.join(str(c) for c in classpath)
    with TemporaryDirectory(prefix="umig-jp-tests-") as tmp:
        work = Path(tmp)
        shim_dir = work / "shim"
        stub_files = _write_junit_shim(shim_dir, for_jvm=False)
        gen_dir = work / "gen"
        gen_dir.mkdir()
        cfg = work / "args.txt"
        lines = [f"out {gen_dir}"]
        if cp_str:
            lines.append(f"classpath {cp_str}")
        if adapters_jsonl is not None and adapters_jsonl.is_file():
            lines.append(f"adapters {adapters_jsonl}")
        for p in test_files:
            lines.append(f"source {p}")
        for p in [*src_files, *lib_files, *stub_files]:
            lines.append(f"library {p}")
        cfg.write_text("\n".join(lines) + "\n", encoding="utf-8")

        if use_daemon:
            server_cmd = [
                str(java_binary(jdk_home)),
                "-Dfile.encoding=UTF-8",
                *DEFAULT_JVM_FLAGS,
                *JAVAC_EXPORTS,
                "-cp",
                str(jar),
                "JavaPythonTranslator",
                "--server",
            ]
            resp = java_worker_request(server_cmd, {"config": str(cfg)}, timeout=timeout)
            rc = int(resp.get("rc", 0 if resp.get("ok") else 1))
            err = str(resp.get("error") or "")
            proc = subprocess.CompletedProcess(server_cmd, rc, stdout=b"", stderr=err.encode("utf-8"))
        else:
            proc = run_java(
                jdk_home,
                jar,
                "JavaPythonTranslator",
                [str(cfg)],
                timeout=timeout,
                extra_jvm_flags=(*DEFAULT_JVM_FLAGS, *JAVAC_EXPORTS),
            )
        _, files = read_translation(gen_dir, proc, route="java-python tests", tool="JavaPythonTranslator")
        return files["migrated.py"].decode("utf-8")


def generate_pytest_files(
    jdk_home: Path,
    jar: Path,
    src_files: list[Path],
    lib_files: list[Path],
    test_paths,
    prod_migrated_src: str,
    classpath: list[str],
    adapters_jsonl: Path | None,
    *,
    use_daemon: bool = True,
    timeout: int = 180,
) -> tuple[dict[str, bytes], list[ParsedTestFile], dict[str, list[str]], set[str]]:
    """Parse JUnit 5 tests and emit clean, deterministic `tests/test_*.py` files.

    Returns ``(test_outputs, parsed_files, canonical_id_map, required_rt_names)``.
    ``canonical_id_map`` maps ``"<rel_path>::<pytest_fn_name>"`` -> ordered list of canonical
    Java test case IDs (length 1 for ``@Test``, length N for ``@ParameterizedTest``).
    """
    test_files = [
        p for p in source_files(test_paths, frozenset({".java"}))
        if p.name not in ("module-info.java", "package-info.java")
    ]
    if not test_files:
        raise RouteError("no Java test files found in --tests inputs")

    parsed_files = parse_junit_files(test_files)
    test_py_src = _translate_tests_with_javac(
        jdk_home,
        jar,
        src_files,
        lib_files,
        test_files,
        classpath,
        adapters_jsonl,
        use_daemon=use_daemon,
        timeout=timeout,
    )

    prod_names = _extract_top_level_names(prod_migrated_src)
    extra_imports, kept_stmts, kept_classes, test_rt_names = _split_translated_test_module(test_py_src, prod_names)
    needed_rt_names = set(test_rt_names) | _ASSERTION_RUNTIME_NAMES
    rt_import_list = ", ".join(sorted(needed_rt_names))

    # Determine which production symbols are referenced by test-side code.
    test_refs = _referenced_names(kept_stmts)
    imported_prod = sorted(n for n in prod_names if n in test_refs)

    # Render test-side implementation once per file; if multiple test files exist, include
    # all kept test-side helpers (deterministic, handles cross-file test helpers cleanly).
    rel_map = _assign_test_filenames(parsed_files)
    outputs: dict[str, bytes] = {}
    canonical_id_map: dict[str, list[str]] = {}

    for pf in parsed_files:
        if not pf.test_classes:
            continue
        rel = rel_map[pf.file_path]
        # Keep statements belonging to this test file's classes or shared helpers/anon classes.
        other_test_cls_names = {
            tc.py_class_name
            for other in parsed_files
            if other.file_path != pf.file_path
            for tc in other.test_classes
        }
        file_stmts: list[ast.stmt] = []
        for stmt in kept_stmts:
            if isinstance(stmt, ast.ClassDef) and stmt.name in other_test_cls_names:
                continue
            if (
                isinstance(stmt, ast.Expr)
                and isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Name)
                and stmt.value.func.id == "_java_name"
                and stmt.value.args
                and isinstance(stmt.value.args[0], ast.Name)
                and stmt.value.args[0].id in other_test_cls_names
            ):
                continue
            if (
                isinstance(stmt, ast.Expr)
                and isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Attribute)
                and stmt.value.func.attr == "_clinit"
                and isinstance(stmt.value.func.value, ast.Name)
                and stmt.value.func.value.id in other_test_cls_names
            ):
                continue
            file_stmts.append(stmt)

        lines: list[str] = [
            f"# Generated by umig java-python --tests from {pf.file_path.name}",
            "from __future__ import annotations",
            "from pathlib import Path",
            "import sys",
            "import pytest",
            "",
            "_UMIG_ROOT = str(Path(__file__).resolve().parent.parent)",
            "if _UMIG_ROOT not in sys.path:",
            "    sys.path.insert(0, _UMIG_ROOT)",
            "",
            "import java_rt as _rt",
            f"from java_rt import ({rt_import_list})",
            "import migrated as _migrated",
        ]
        for mod_imp in extra_imports:
            lines.append(mod_imp)
        for name in imported_prod:
            lines.append(f"{name} = _migrated.{name}")
        lines.append("")
        lines.append(_PY_ASSERTIONS_RUNTIME.rstrip())
        lines.append("")

        for stmt in file_stmts:
            lines.append(ast.unparse(stmt))
            lines.append("")

        for tc in pf.test_classes:
            lines.append(f"{tc.py_class_name}.__test__ = False")
        lines.append("")

        multi_cls = len(pf.test_classes) > 1
        used_fn_names: set[str] = set()
        for tc in pf.test_classes:
            cls_node = kept_classes.get(tc.py_class_name)
            if cls_node is None:
                raise RouteError(f"translated test class '{tc.py_class_name}' missing from translator output")
            factory = _find_py_ctor_factory(cls_node)
            before_names = [_find_py_method(cls_node, b) for b in tc.before_each]
            after_names = [_find_py_method(cls_node, a) for a in tc.after_each]

            for tm in sorted(tc.tests, key=lambda item: item.name):
                py_method = _find_py_method(cls_node, tm.name, param_type=tm.param_type)
                base_fn = f"{_snake_case(tc.class_name)}_{_snake_case(tm.name)}" if multi_cls else _snake_case(tm.name)
                if not base_fn.startswith("test_"):
                    base_fn = f"test_{base_fn}"
                fn_name = base_fn
                suffix = 2
                while fn_name in used_fn_names:
                    fn_name = f"{base_fn}_{suffix}"
                    suffix += 1
                used_fn_names.add(fn_name)

                base_id = f"{tc.fqcn}.{tm.name}"
                if tm.is_parameterized:
                    canonical_id_map[f"{rel}::{fn_name}"] = [
                        f"{base_id}[{idx}]" for idx in range(len(tm.value_source_values))
                    ]
                else:
                    canonical_id_map[f"{rel}::{fn_name}"] = [base_id]

                reason = tm.disabled_reason if tm.disabled_reason is not None else tc.disabled_reason
                if reason is not None:
                    lines.append(f"@pytest.mark.skip(reason={reason!r})")
                if tm.is_parameterized:
                    p_name = _safe_py_id(tm.param_name or "value")
                    vals_lit = ", ".join(_py_literal(v) for v in tm.value_source_values)
                    lines.append(f"@pytest.mark.parametrize({p_name!r}, [{vals_lit}])")
                    lines.append(f"def {fn_name}({p_name}):")
                    call_args = p_name
                else:
                    lines.append(f"def {fn_name}():")
                    call_args = ""

                lines.append(f"    _inst = {tc.py_class_name}.{factory}()")
                if before_names or after_names:
                    lines.append("    _err = None")
                    lines.append("    try:")
                    for bn in before_names:
                        lines.append(f"        _inst.{bn}()")
                    lines.append(f"        _inst.{py_method}({call_args})")
                    lines.append("    except BaseException as _exc:")
                    lines.append("        _err = _exc")
                    lines.append("        raise")
                    if after_names:
                        lines.append("    finally:")
                        lines.append("        _after_err = None")
                        for an in after_names:
                            lines.append("        try:")
                            lines.append(f"            _inst.{an}()")
                            lines.append("        except BaseException as _ae:")
                            lines.append("            if _after_err is None:")
                            lines.append("                _after_err = _ae")
                        lines.append("        if _err is None and _after_err is not None:")
                        lines.append("            raise _after_err")
                else:
                    lines.append(f"    _inst.{py_method}({call_args})")
                lines.append("")

        src_text = "\n".join(lines).rstrip() + "\n"
        compile(src_text, rel, "exec")
        outputs[rel] = src_text.encode("utf-8")

    return outputs, parsed_files, canonical_id_map, needed_rt_names


# ---- Side-by-side JVM vs pytest execution & comparison -------------------------------------

_PYTEST_HOOK_PY = """\
import json
import os

_RESULTS = []

def pytest_runtest_logreport(report):
    if report.when == "call":
        err = None
        if report.failed:
            err = str(report.longrepr)[-500:]
        _RESULTS.append({"nodeid": report.nodeid, "status": report.outcome, "error": err})
    elif report.when == "setup" and report.skipped:
        _RESULTS.append({"nodeid": report.nodeid, "status": "skipped", "error": None})
    elif report.when == "setup" and report.failed:
        _RESULTS.append({"nodeid": report.nodeid, "status": "failed", "error": str(report.longrepr)[-500:]})
    elif report.when == "teardown" and report.failed:
        _RESULTS.append({"nodeid": report.nodeid, "status": "failed", "error": str(report.longrepr)[-500:]})

def pytest_sessionfinish(session, exitstatus):
    out_path = os.environ.get("UMIG_PYTEST_RESULTS")
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(_RESULTS, fh, sort_keys=True)
"""


def compare_test_outcomes(
    jvm_outcomes: Mapping[str, Mapping[str, Any]],
    pytest_outcomes: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Compare per-test JVM and pytest outcomes side by side.

    Each mapping maps canonical test case ID -> ``{"status": "passed"|"failed"|"skipped", "error": str|None}``.
    """
    all_ids = sorted(set(jvm_outcomes) | set(pytest_outcomes))
    mismatches: list[str] = []
    failures: list[str] = []
    passed = 0
    skipped = 0
    failed = 0

    for tid in all_ids:
        jv = jvm_outcomes.get(tid)
        py = pytest_outcomes.get(tid)
        if jv is None:
            mismatches.append(f"{tid}: missing on JVM (pytest={py['status'] if py else None})")
            continue
        if py is None:
            mismatches.append(f"{tid}: missing in pytest (jvm={jv['status']})")
            continue
        if jv["status"] != py["status"]:
            mismatches.append(
                f"{tid}: JVM={jv['status']} ({jv.get('error')}) vs pytest={py['status']} ({py.get('error')})"
            )
        st = py["status"]
        if st == "passed":
            passed += 1
        elif st == "skipped":
            skipped += 1
        else:
            failed += 1
        if jv["status"] == "failed" or py["status"] == "failed":
            failures.append(f"{tid}: jvm={jv['status']} pytest={py['status']} err={py.get('error') or jv.get('error')}")

    return {
        "total": len(all_ids),
        "passed": passed,
        "skipped": skipped,
        "failed": failed,
        "jvm_matched": len(mismatches) == 0 and len(all_ids) > 0,
        "mismatches": mismatches,
        "failures": failures,
    }


def _map_pytest_results(
    raw_results: list[dict[str, Any]],
    canonical_id_map: Mapping[str, list[str]],
) -> dict[str, dict[str, Any]]:
    """Map pytest nodeids onto canonical Java test case IDs."""
    # Group parametrized items by "<rel>::<fn_name>" preserving pytest collection order.
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in raw_results:
        nodeid = item["nodeid"].replace("\\", "/")
        base = nodeid.split("[", 1)[0]
        grouped.setdefault(base, []).append(item)

    mapped: dict[str, dict[str, Any]] = {}
    for base, items in grouped.items():
        ids = canonical_id_map.get(base)
        if ids is None:
            # Try suffix match if pytest prepended a directory component.
            for key, cand_ids in canonical_id_map.items():
                if base.endswith(key):
                    ids = cand_ids
                    break
        if ids is None:
            raise RouteError(f"unexpected pytest test nodeid not mapped to Java test: {base}")
        if len(items) != len(ids):
            raise RouteError(f"test case count mismatch for {base}: pytest ran {len(items)}, expected {len(ids)}")
        for tid, item in zip(ids, items):
            mapped[tid] = {"status": item["status"], "error": item.get("error")}
    return mapped


def run_and_compare_tests(
    jdk_home: Path,
    src_files: list[Path],
    lib_files: list[Path],
    parsed_files: list[ParsedTestFile],
    classpath: list[str],
    run_root: Path,
    canonical_id_map: Mapping[str, list[str]],
    test_rel_files: list[str],
    *,
    timeout: int = 180,
) -> dict[str, Any]:
    """Run original JUnit 5 suite on JVM and generated pytest suite side by side."""
    test_files = [pf.file_path for pf in parsed_files]
    test_fqcns = [tc.fqcn for pf in parsed_files for tc in pf.test_classes]
    sep = ";" if sys.platform == "win32" else ":"
    cp_str = sep.join(str(c) for c in classpath)

    with TemporaryDirectory(prefix="umig-jp-junit-run-") as tmp:
        work = Path(tmp)
        shim_dir = work / "shim"
        shim_files = _write_junit_shim(shim_dir, for_jvm=True)
        classes_dir = work / "classes"
        classes_dir.mkdir()

        cmd = [
            str(javac_binary(jdk_home)),
            "-encoding", "UTF-8",
            "-proc:none",
            "-d", str(classes_dir),
        ]
        if cp_str:
            cmd += ["-cp", cp_str]
        cmd += [str(p) for p in [*src_files, *lib_files, *test_files, *shim_files]]
        comp = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if comp.returncode:
            raise RouteError(
                "javac compilation of JUnit 5 tests failed",
                [(comp.stderr or comp.stdout)[-4000:]],
            )

        jvm_jsonl = work / "jvm_results.jsonl"
        full_cp = str(classes_dir) + (sep + cp_str if cp_str else "")
        jvm_proc = run_java(
            jdk_home,
            full_cp,
            "UmigJunitRunner",
            [str(jvm_jsonl), *test_fqcns],
            timeout=timeout,
            extra_jvm_flags=("-Xshare:auto", "-XX:+UseSerialGC", "-XX:TieredStopAtLevel=1"),
        )
        if jvm_proc.returncode != 0 or not jvm_jsonl.is_file():
            err = (jvm_proc.stderr or jvm_proc.stdout).decode("utf-8", "replace")
            raise RouteError("JVM JUnit 5 test runner failed", [err[-4000:]])

        jvm_outcomes: dict[str, dict[str, Any]] = {}
        for line in jvm_jsonl.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            jvm_outcomes[row["id"]] = {"status": row["status"], "error": row.get("error")}

        hook_dir = work / "pytest_hook"
        hook_dir.mkdir()
        (hook_dir / "_umig_pytest_hook.py").write_text(_PYTEST_HOOK_PY, encoding="utf-8")
        pytest_json = work / "pytest_results.json"

        env = utf8_env()
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(hook_dir) + (os.pathsep + existing_pp if existing_pp else "")
        env["UMIG_PYTEST_RESULTS"] = str(pytest_json)

        pytest_targets = [str(run_root / rel) for rel in test_rel_files]
        py_proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                *pytest_targets,
                "-q",
                "-o", "addopts=",
                f"--rootdir={run_root}",
                "--cache-clear",
                "-p", "_umig_pytest_hook",
                "-p", "no:xdist",
            ],
            cwd=str(run_root),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if not pytest_json.is_file():
            raise RouteError(
                "pytest execution failed without producing results",
                [(py_proc.stderr or py_proc.stdout)[-4000:]],
            )
        raw_pytest = json.loads(pytest_json.read_text(encoding="utf-8"))
        pytest_outcomes = _map_pytest_results(raw_pytest, canonical_id_map)

    summary = compare_test_outcomes(jvm_outcomes, pytest_outcomes)
    summary["files"] = sorted(test_rel_files)
    if summary["mismatches"]:
        raise RouteError(
            f"JVM and pytest test outcomes differ ({len(summary['mismatches'])} mismatch(es))",
            summary["mismatches"][:20],
        )
    if summary["failures"]:
        raise RouteError(
            f"JUnit 5 / pytest test suite had {len(summary['failures'])} failing test(s)",
            summary["failures"][:20],
        )
    return {
        "total": summary["total"],
        "passed": summary["passed"],
        "skipped": summary["skipped"],
        "failed": summary["failed"],
        "jvm_matched": summary["jvm_matched"],
        "files": summary["files"],
    }


def summarize_unexecuted_tests(parsed_files: Sequence[ParsedTestFile], test_rel_files: list[str]) -> dict[str, Any]:
    """Summarize emitted pytest files when `--tests` is used without `--trusted`."""
    total = 0
    skipped = 0
    for pf in parsed_files:
        for tc in pf.test_classes:
            for tm in tc.tests:
                count = tm.case_count()
                total += count
                if tm.disabled_reason is not None or tc.disabled_reason is not None:
                    skipped += count
    return {
        "total": total,
        "passed": 0,
        "skipped": skipped,
        "failed": 0,
        "jvm_matched": False,
        "files": sorted(test_rel_files),
    }
