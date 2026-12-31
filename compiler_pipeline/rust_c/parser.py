"""Rust 2021 lexer and recursive-descent AST parser for `umig rust-c` / `umig rust-cpp`.

Fails closed with ``file:line: unsupported Rust construct: ...`` on constructs
outside the supported safe Rust subset (``unsafe``, ``async``/``await``,
``macro_rules!``, ``extern``, ``asm!``, ``dyn Trait``).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import NoReturn


class RustParseError(ValueError):
    """Raised when input Rust fails parsing or uses an unsupported construct."""

    def __init__(self, message: str, filename: str = "<input>", line: int = 1):
        self.filename = filename
        self.line = line
        super().__init__(f"{filename}:{line}: {message}")


# ---------------------------------------------------------------------------
# Tokens & Lexer
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Token:
    kind: str  # "IDENT", "INT", "FLOAT", "STR", "BYTE_STR", "CHAR", "BYTE", "LIFETIME", "SYM", "EOF"
    text: str
    line: int
    col: int
    suffix: str = ""
    raw_value: object = None


KEYWORDS = frozenset({
    "as", "async", "await", "break", "const", "continue", "crate", "dyn",
    "else", "enum", "extern", "false", "fn", "for", "if", "impl", "in",
    "let", "loop", "match", "mod", "move", "mut", "pub", "ref", "return",
    "self", "Self", "static", "struct", "super", "trait", "true", "type",
    "unsafe", "use", "where", "while",
})

_MULTI_SYMS = (
    "<<=", ">>=", "..=", "...",
    "->", "=>", "::", "..", "&&", "||",
    "==", "!=", "<=", ">=", "<<", ">>",
    "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=",
)
_SINGLE_SYMS = set("+-*/%&|^!~=<>,.;:?()[]{}@#$_")


def _unescape_char(src: str, pos: int, filename: str, line: int) -> tuple[str, int]:
    ch = src[pos]
    if ch != "\\":
        return ch, pos + 1
    if pos + 1 >= len(src):
        raise RustParseError("unterminated escape sequence", filename, line)
    nxt = src[pos + 1]
    simple = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", "'": "'", '"': '"', "0": "\0"}
    if nxt in simple:
        return simple[nxt], pos + 2
    if nxt == "x":
        if pos + 4 > len(src):
            raise RustParseError("incomplete \\x escape", filename, line)
        return chr(int(src[pos + 2:pos + 4], 16)), pos + 4
    if nxt == "u" and pos + 2 < len(src) and src[pos + 2] == "{":
        end = src.find("}", pos + 3)
        if end == -1:
            raise RustParseError("unterminated \\u{} escape", filename, line)
        code = src[pos + 3:end].replace("_", "")
        return chr(int(code, 16)), end + 1
    return nxt, pos + 2


def tokenize(source: str, filename: str = "<input>") -> list[Token]:
    tokens: list[Token] = []
    n = len(source)
    i = 0
    line = 1
    col = 1

    def advance(count: int = 1) -> None:
        nonlocal i, line, col
        for _ in range(count):
            if i < n and source[i] == "\n":
                line += 1
                col = 1
            else:
                col += 1
            i += 1

    while i < n:
        ch = source[i]
        # Whitespace
        if ch in " \t\r\n":
            advance()
            continue
        # Line comment
        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            while i < n and source[i] != "\n":
                advance()
            continue
        # Nested block comment
        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            depth = 1
            advance(2)
            while i < n and depth > 0:
                if source[i] == "/" and i + 1 < n and source[i + 1] == "*":
                    depth += 1
                    advance(2)
                elif source[i] == "*" and i + 1 < n and source[i + 1] == "/":
                    depth -= 1
                    advance(2)
                else:
                    advance()
            if depth != 0:
                raise RustParseError("unterminated block comment", filename, line)
            continue

        start_line, start_col = line, col

        # Raw string r#"..."# or br#"..."#
        if (ch == "r" and i + 1 < n and source[i + 1] in ('"', "#")) or (
            ch == "b" and i + 1 < n and source[i + 1] == "r" and i + 2 < n and source[i + 2] in ('"', "#")
        ):
            is_byte = ch == "b"
            j = i + (2 if is_byte else 1)
            hashes = 0
            while j < n and source[j] == "#":
                hashes += 1
                j += 1
            if j < n and source[j] == '"':
                j += 1
                closing = '"' + "#" * hashes
                end = source.find(closing, j)
                if end == -1:
                    raise RustParseError("unterminated raw string literal", filename, start_line)
                val = source[j:end]
                text = source[i:end + len(closing)]
                for k in text:
                    if k == "\n":
                        line += 1
                        col = 1
                    else:
                        col += 1
                i = end + len(closing)
                tokens.append(Token("BYTE_STR" if is_byte else "STR", text, start_line, start_col, raw_value=val))
                continue

        # Byte string b"..."
        if ch == "b" and i + 1 < n and source[i + 1] == '"':
            advance(2)
            buf: list[str] = []
            while i < n and source[i] != '"':
                if source[i] == "\n":
                    buf.append("\n")
                    advance()
                else:
                    c, nxt = _unescape_char(source, i, filename, line)
                    buf.append(c)
                    advance(nxt - i)
            if i >= n:
                raise RustParseError("unterminated byte string literal", filename, start_line)
            advance()
            tokens.append(Token("BYTE_STR", "".join(buf), start_line, start_col, raw_value="".join(buf)))
            continue

        # Byte literal b'a'
        if ch == "b" and i + 1 < n and source[i + 1] == "'":
            advance(2)
            c, nxt = _unescape_char(source, i, filename, line)
            advance(nxt - i)
            if i >= n or source[i] != "'":
                raise RustParseError("unterminated byte literal", filename, start_line)
            advance()
            tokens.append(Token("BYTE", c, start_line, start_col, suffix="u8", raw_value=ord(c)))
            continue

        # String literal "..."
        if ch == '"':
            advance()
            buf = []
            while i < n and source[i] != '"':
                if source[i] == "\\" and i + 1 < n and source[i + 1] == "\n":
                    advance(2)
                    while i < n and source[i] in " \t\r\n":
                        advance()
                    continue
                if source[i] == "\n":
                    buf.append("\n")
                    advance()
                else:
                    c, nxt = _unescape_char(source, i, filename, line)
                    buf.append(c)
                    advance(nxt - i)
            if i >= n:
                raise RustParseError("unterminated string literal", filename, start_line)
            advance()
            tokens.append(Token("STR", "".join(buf), start_line, start_col, raw_value="".join(buf)))
            continue

        # Char literal or lifetime
        if ch == "'":
            # Look ahead to distinguish 'a' / '\n' from lifetime 'a
            if i + 2 < n and source[i + 1] == "\\":
                advance()
                c, nxt = _unescape_char(source, i, filename, line)
                advance(nxt - i)
                if i >= n or source[i] != "'":
                    raise RustParseError("unterminated char literal", filename, start_line)
                advance()
                tokens.append(Token("CHAR", c, start_line, start_col, raw_value=ord(c)))
                continue
            if i + 2 < n and source[i + 2] == "'":
                c = source[i + 1]
                advance(3)
                tokens.append(Token("CHAR", c, start_line, start_col, raw_value=ord(c)))
                continue
            if i + 1 < n and (source[i + 1].isalpha() or source[i + 1] == "_"):
                j = i + 1
                while j < n and (source[j].isalnum() or source[j] == "_"):
                    j += 1
                lt = source[i:j]
                advance(j - i)
                tokens.append(Token("LIFETIME", lt, start_line, start_col))
                continue
            raise RustParseError("unterminated char literal", filename, start_line)

        # Numbers
        if ch.isdigit():
            j = i
            base = 10
            if ch == "0" and j + 1 < n and source[j + 1] in "xXoObB":
                base_ch = source[j + 1].lower()
                base = {"x": 16, "o": 8, "b": 2}[base_ch]
                j += 2
                while j < n and (source[j] in "0123456789abcdefABCDEF_"):
                    j += 1
                digits = source[i:j].replace("_", "")
                val = int(digits, base)
                k = j
                while k < n and (source[k].isalnum() or source[k] == "_"):
                    k += 1
                suffix = source[j:k]
                advance(k - i)
                tokens.append(Token("INT", digits, start_line, start_col, suffix=suffix, raw_value=val))
                continue

            is_float = False
            while j < n and (source[j].isdigit() or source[j] == "_"):
                j += 1
            if j < n and source[j] == "." and (j + 1 >= n or source[j + 1] != "."):
                if j + 1 < n and source[j + 1].isdigit():
                    is_float = True
                    j += 1
                    while j < n and (source[j].isdigit() or source[j] == "_"):
                        j += 1
                elif j + 1 >= n or not (source[j + 1].isalpha() or source[j + 1] == "_"):
                    # 1. as float literal (not 1.abs())
                    is_float = True
                    j += 1
            if j < n and source[j] in "eE":
                is_float = True
                j += 1
                if j < n and source[j] in "+-":
                    j += 1
                while j < n and (source[j].isdigit() or source[j] == "_"):
                    j += 1
            digits = source[i:j].replace("_", "")
            k = j
            while k < n and (source[k].isalnum() or source[k] == "_"):
                k += 1
            suffix = source[j:k]
            if suffix in ("f32", "f64"):
                is_float = True
            advance(k - i)
            if is_float:
                tokens.append(Token("FLOAT", digits, start_line, start_col, suffix=suffix, raw_value=float(digits)))
            else:
                tokens.append(Token("INT", digits, start_line, start_col, suffix=suffix, raw_value=int(digits, 10)))
            continue

        # Identifiers / raw identifiers r#foo
        if ch == "r" and i + 1 < n and source[i + 1] == "#" and i + 2 < n and (source[i + 2].isalpha() or source[i + 2] == "_"):
            j = i + 2
            while j < n and (source[j].isalnum() or source[j] == "_"):
                j += 1
            text = source[i + 2:j]
            advance(j - i)
            tokens.append(Token("IDENT", text, start_line, start_col))
            continue

        if ch.isalpha() or ch == "_":
            j = i
            while j < n and (source[j].isalnum() or source[j] == "_"):
                j += 1
            text = source[i:j]
            advance(j - i)
            tokens.append(Token("IDENT", text, start_line, start_col))
            continue

        # Multi-character symbols
        matched = False
        for sym in _MULTI_SYMS:
            if source.startswith(sym, i):
                tokens.append(Token("SYM", sym, start_line, start_col))
                advance(len(sym))
                matched = True
                break
        if matched:
            continue

        if ch in _SINGLE_SYMS:
            tokens.append(Token("SYM", ch, start_line, start_col))
            advance()
            continue

        raise RustParseError(f"unexpected character {ch!r}", filename, start_line)

    tokens.append(Token("EOF", "", line, col))
    return tokens


# ---------------------------------------------------------------------------
# AST Nodes
# ---------------------------------------------------------------------------

@dataclass
class TypeRef:
    kind: str  # "path", "tuple", "array", "slice", "ref", "unit", "never", "infer", "fn"
    name: str = ""
    args: list["TypeRef"] = field(default_factory=list)
    length: object = None
    mutable: bool = False


@dataclass
class Pattern:
    kind: str  # "wild", "ident", "lit", "range", "or", "tuple", "tuple_struct", "struct", "ref"
    name: str = ""
    value: object = None
    end: object = None
    inclusive: bool = False
    mutable: bool = False
    sub: list["Pattern"] = field(default_factory=list)
    fields: list[tuple[str, "Pattern"]] = field(default_factory=list)
    rest: bool = False


@dataclass
class Expr:
    kind: str
    line: int = 1
    data: dict = field(default_factory=dict)


@dataclass
class Stmt:
    kind: str  # "let", "expr", "semi", "item"
    line: int = 1
    data: dict = field(default_factory=dict)


@dataclass
class Block:
    stmts: list[Stmt] = field(default_factory=list)
    tail: Expr | None = None
    line: int = 1


@dataclass
class MatchArm:
    pattern: Pattern
    guard: Expr | None
    body: Expr
    line: int = 1


@dataclass
class Param:
    pattern: Pattern
    ty: TypeRef | None
    is_self: bool = False
    self_ref: bool = False
    self_mut: bool = False


@dataclass
class FnDef:
    name: str
    params: list[Param]
    ret_ty: TypeRef | None
    body: Block | None
    is_pub: bool = False
    generics: list[str] = field(default_factory=list)
    line: int = 1
    attrs: list[str] = field(default_factory=list)


@dataclass
class StructField:
    name: str
    ty: TypeRef
    is_pub: bool = False


@dataclass
class StructDef:
    name: str
    fields: list[StructField]  # empty for unit struct; names "_0", "_1" for tuple struct
    is_tuple: bool = False
    is_pub: bool = False
    generics: list[str] = field(default_factory=list)
    derives: list[str] = field(default_factory=list)
    line: int = 1


@dataclass
class EnumVariant:
    name: str
    kind: str  # "unit", "tuple", "struct"
    tuple_types: list[TypeRef] = field(default_factory=list)
    struct_fields: list[StructField] = field(default_factory=list)
    discriminant: Expr | None = None


@dataclass
class EnumDef:
    name: str
    variants: list[EnumVariant]
    is_pub: bool = False
    generics: list[str] = field(default_factory=list)
    derives: list[str] = field(default_factory=list)
    line: int = 1


@dataclass
class TraitDef:
    name: str
    methods: list[FnDef]
    is_pub: bool = False
    line: int = 1


@dataclass
class ImplBlock:
    target: TypeRef
    trait_name: str | None
    methods: list[FnDef]
    generics: list[str] = field(default_factory=list)
    line: int = 1


@dataclass
class ConstDef:
    name: str
    ty: TypeRef
    value: Expr
    is_static: bool = False
    is_mut: bool = False
    is_pub: bool = False
    line: int = 1


@dataclass
class TypeAlias:
    name: str
    ty: TypeRef
    is_pub: bool = False
    line: int = 1


@dataclass
class ModDef:
    name: str
    items: list[object] | None  # None means external `mod name;`
    is_pub: bool = False
    line: int = 1


@dataclass
class UseDef:
    paths: list[str]
    line: int = 1


@dataclass
class CrateFile:
    filename: str
    items: list[object]


# ---------------------------------------------------------------------------
# Recursive-Descent Parser
# ---------------------------------------------------------------------------

_BLOCK_EXPR_KINDS = frozenset({"if", "if_let", "while", "while_let", "for", "loop", "match", "block"})


class Parser:
    def __init__(self, tokens: list[Token], filename: str = "<input>"):
        self.tokens = tokens
        self.filename = filename
        self.pos = 0
        self._no_struct = False

    def peek(self, offset: int = 0) -> Token:
        idx = self.pos + offset
        if idx >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[idx]

    def at(self, kind: str, text: str | None = None, offset: int = 0) -> bool:
        tok = self.peek(offset)
        if tok.kind != kind:
            return False
        return text is None or tok.text == text

    def eat(self, kind: str, text: str | None = None) -> Token:
        tok = self.peek()
        if not self.at(kind, text):
            want = f"{text!r}" if text else kind
            raise RustParseError(f"expected {want}, got {tok.kind}({tok.text!r})", self.filename, tok.line)
        self.pos += 1
        return tok

    def match(self, kind: str, text: str | None = None) -> Token | None:
        if self.at(kind, text):
            tok = self.tokens[self.pos]
            self.pos += 1
            return tok
        return None

    def fail_unsupported(self, what: str, tok: Token | None = None) -> NoReturn:
        t = tok or self.peek()
        raise RustParseError(f"unsupported Rust construct: {what}", self.filename, t.line)

    # ---- Top-level / Items ----
    def parse_file(self) -> CrateFile:
        items: list[object] = []
        while not self.at("EOF"):
            attrs = self._parse_attrs(inner_allowed=True)
            item = self._parse_item(attrs)
            if item is not None:
                items.append(item)
        return CrateFile(self.filename, items)

    def _parse_attrs(self, inner_allowed: bool = False) -> list[str]:
        attrs: list[str] = []
        while self.at("SYM", "#"):
            if self.peek(1).kind == "SYM" and self.peek(1).text == "!" and inner_allowed:
                self.pos += 2
            elif self.peek(1).kind == "SYM" and self.peek(1).text == "[":
                self.pos += 1
            else:
                break
            self.eat("SYM", "[")
            depth = 1
            parts: list[str] = []
            while not self.at("EOF") and depth > 0:
                tok = self.peek()
                self.pos += 1
                if tok.kind == "SYM" and tok.text == "[":
                    depth += 1
                elif tok.kind == "SYM" and tok.text == "]":
                    depth -= 1
                    if depth == 0:
                        break
                parts.append(tok.text)
            attrs.append("".join(parts))
        return attrs

    def _parse_derives(self, attrs: list[str]) -> list[str]:
        out: list[str] = []
        for a in attrs:
            if a.startswith("derive(") and a.endswith(")"):
                inner = a[len("derive("):-1]
                for part in inner.split(","):
                    p = part.strip()
                    if p:
                        out.append(p)
        return out

    def _eat_vis(self) -> bool:
        if self.match("IDENT", "pub"):
            if self.match("SYM", "("):
                depth = 1
                while not self.at("EOF") and depth > 0:
                    t = self.peek()
                    self.pos += 1
                    if t.kind == "SYM" and t.text == "(":
                        depth += 1
                    elif t.kind == "SYM" and t.text == ")":
                        depth -= 1
            return True
        return False

    def _eat_generics(self) -> list[str]:
        if not self.match("SYM", "<"):
            return []
        names: list[str] = []
        depth = 1
        while not self.at("EOF") and depth > 0:
            t = self.peek()
            if t.kind == "SYM" and t.text == "<":
                depth += 1
                self.pos += 1
            elif t.kind == "SYM" and t.text == ">":
                depth -= 1
                self.pos += 1
            elif t.kind == "SYM" and t.text == ">>":
                depth -= 2
                self.tokens[self.pos] = Token("SYM", ">", t.line, t.col)
                if depth < 0:
                    self.pos += 1
                elif depth == 0:
                    self.pos += 1
            elif depth == 1 and t.kind == "IDENT" and (not names or self.peek(-1).text in ("<", ",")):
                names.append(t.text)
                self.pos += 1
            else:
                self.pos += 1
        return names

    def _eat_where_clause(self) -> None:
        if not self.match("IDENT", "where"):
            return
        while not self.at("EOF") and not self.at("SYM", "{") and not self.at("SYM", ";"):
            self.pos += 1

    def _parse_item(self, attrs: list[str] | None = None) -> object | None:
        if attrs is None:
            attrs = self._parse_attrs()
        is_pub = self._eat_vis()
        tok = self.peek()

        if self.at("IDENT", "unsafe"):
            self.fail_unsupported("unsafe", tok)
        if self.at("IDENT", "async"):
            self.fail_unsupported("async/await", tok)
        if self.at("IDENT", "extern"):
            self.fail_unsupported("extern", tok)
        if self.at("IDENT", "macro_rules"):
            self.fail_unsupported("macro_rules!", tok)

        if self.at("IDENT", "fn"):
            return self._parse_fn(is_pub, attrs)
        if self.at("IDENT", "struct"):
            return self._parse_struct(is_pub, attrs)
        if self.at("IDENT", "enum"):
            return self._parse_enum(is_pub, attrs)
        if self.at("IDENT", "trait"):
            return self._parse_trait(is_pub)
        if self.at("IDENT", "impl"):
            return self._parse_impl()
        if self.at("IDENT", "const"):
            if self.at("IDENT", "fn", offset=1):
                self.eat("IDENT", "const")
                return self._parse_fn(is_pub, attrs)
            return self._parse_const(is_pub, is_static=False)
        if self.at("IDENT", "static"):
            return self._parse_const(is_pub, is_static=True)
        if self.at("IDENT", "type"):
            return self._parse_type_alias(is_pub)
        if self.at("IDENT", "mod"):
            return self._parse_mod(is_pub)
        if self.at("IDENT", "use"):
            return self._parse_use()
        if self.at("SYM", ";"):
            self.pos += 1
            return None
        # Check for top-level macro invocation like asm!(...)
        if self.at("IDENT") and self.at("SYM", "!", offset=1):
            if tok.text in ("asm", "global_asm", "macro_rules"):
                self.fail_unsupported(f"{tok.text}!", tok)
            self._skip_macro_call()
            self.match("SYM", ";")
            return None
        self.fail_unsupported(f"top-level item {tok.text!r}", tok)

    def _skip_macro_call(self) -> None:
        self.eat("IDENT")
        self.eat("SYM", "!")
        if self.at("IDENT"):
            self.pos += 1
        opener = self.peek().text
        if opener not in ("(", "[", "{"):
            self.fail_unsupported(f"macro delimiter {opener!r}")
        closer = {"(": ")", "[": "]", "{": "}"}[opener]
        self.pos += 1
        depth = 1
        while not self.at("EOF") and depth > 0:
            t = self.peek()
            self.pos += 1
            if t.kind == "SYM" and t.text == opener:
                depth += 1
            elif t.kind == "SYM" and t.text == closer:
                depth -= 1

    def _parse_fn(self, is_pub: bool, attrs: list[str]) -> FnDef:
        tok = self.eat("IDENT", "fn")
        name = self.eat("IDENT").text
        generics = self._eat_generics()
        params = self._parse_params()
        ret_ty = None
        if self.match("SYM", "->"):
            ret_ty = self._parse_type()
        self._eat_where_clause()
        body = None
        if self.at("SYM", "{"):
            body = self._parse_block()
        else:
            self.eat("SYM", ";")
        return FnDef(name=name, params=params, ret_ty=ret_ty, body=body, is_pub=is_pub, generics=generics, line=tok.line, attrs=attrs)

    def _parse_params(self) -> list[Param]:
        self.eat("SYM", "(")
        params: list[Param] = []
        while not self.at("SYM", ")"):
            # Handle &self, &mut self, mut self, self
            if self.at("SYM", "&") and (
                self.at("IDENT", "self", offset=1)
                or (self.at("LIFETIME", offset=1) and self.at("IDENT", "self", offset=2))
                or (self.at("IDENT", "mut", offset=1) and self.at("IDENT", "self", offset=2))
                or (self.at("LIFETIME", offset=1) and self.at("IDENT", "mut", offset=2) and self.at("IDENT", "self", offset=3))
            ):
                self.pos += 1
                if self.at("LIFETIME"):
                    self.pos += 1
                is_mut = bool(self.match("IDENT", "mut"))
                self.eat("IDENT", "self")
                params.append(Param(Pattern("ident", name="self"), None, is_self=True, self_ref=True, self_mut=is_mut))
            elif self.at("IDENT", "self") and not self.at("SYM", ":", offset=1):
                self.eat("IDENT", "self")
                params.append(Param(Pattern("ident", name="self"), None, is_self=True))
            elif self.at("IDENT", "mut") and self.at("IDENT", "self", offset=1):
                self.eat("IDENT", "mut")
                self.eat("IDENT", "self")
                params.append(Param(Pattern("ident", name="self", mutable=True), None, is_self=True, self_mut=True))
            else:
                pat = self._parse_pattern()
                self.eat("SYM", ":")
                ty = self._parse_type()
                params.append(Param(pat, ty))
            if not self.match("SYM", ","):
                break
        self.eat("SYM", ")")
        return params

    def _parse_struct(self, is_pub: bool, attrs: list[str]) -> StructDef:
        tok = self.eat("IDENT", "struct")
        name = self.eat("IDENT").text
        generics = self._eat_generics()
        derives = self._parse_derives(attrs)
        self._eat_where_clause()
        if self.match("SYM", ";"):
            return StructDef(name, [], is_tuple=False, is_pub=is_pub, generics=generics, derives=derives, line=tok.line)
        if self.match("SYM", "("):
            fields: list[StructField] = []
            idx = 0
            while not self.at("SYM", ")"):
                self._parse_attrs()
                fpub = self._eat_vis()
                fty = self._parse_type()
                fields.append(StructField(f"_{idx}", fty, is_pub=fpub))
                idx += 1
                if not self.match("SYM", ","):
                    break
            self.eat("SYM", ")")
            self.eat("SYM", ";")
            return StructDef(name, fields, is_tuple=True, is_pub=is_pub, generics=generics, derives=derives, line=tok.line)
        self.eat("SYM", "{")
        fields = []
        while not self.at("SYM", "}"):
            self._parse_attrs()
            fpub = self._eat_vis()
            fname = self.eat("IDENT").text
            self.eat("SYM", ":")
            fty = self._parse_type()
            fields.append(StructField(fname, fty, is_pub=fpub))
            if not self.match("SYM", ","):
                break
        self.eat("SYM", "}")
        return StructDef(name, fields, is_tuple=False, is_pub=is_pub, generics=generics, derives=derives, line=tok.line)

    def _parse_enum(self, is_pub: bool, attrs: list[str]) -> EnumDef:
        tok = self.eat("IDENT", "enum")
        name = self.eat("IDENT").text
        generics = self._eat_generics()
        derives = self._parse_derives(attrs)
        self._eat_where_clause()
        self.eat("SYM", "{")
        variants: list[EnumVariant] = []
        while not self.at("SYM", "}"):
            self._parse_attrs()
            vname = self.eat("IDENT").text
            if self.match("SYM", "("):
                types: list[TypeRef] = []
                while not self.at("SYM", ")"):
                    types.append(self._parse_type())
                    if not self.match("SYM", ","):
                        break
                self.eat("SYM", ")")
                variants.append(EnumVariant(vname, "tuple", tuple_types=types))
            elif self.match("SYM", "{"):
                sfields: list[StructField] = []
                while not self.at("SYM", "}"):
                    fname = self.eat("IDENT").text
                    self.eat("SYM", ":")
                    fty = self._parse_type()
                    sfields.append(StructField(fname, fty))
                    if not self.match("SYM", ","):
                        break
                self.eat("SYM", "}")
                variants.append(EnumVariant(vname, "struct", struct_fields=sfields))
            else:
                disc = None
                if self.match("SYM", "="):
                    disc = self._parse_expr()
                variants.append(EnumVariant(vname, "unit", discriminant=disc))
            if not self.match("SYM", ","):
                break
        self.eat("SYM", "}")
        return EnumDef(name, variants, is_pub=is_pub, generics=generics, derives=derives, line=tok.line)

    def _parse_trait(self, is_pub: bool) -> TraitDef:
        tok = self.eat("IDENT", "trait")
        name = self.eat("IDENT").text
        self._eat_generics()
        if self.match("SYM", ":"):
            while not self.at("SYM", "{") and not self.at("IDENT", "where"):
                self.pos += 1
        self._eat_where_clause()
        self.eat("SYM", "{")
        methods: list[FnDef] = []
        while not self.at("SYM", "}"):
            attrs = self._parse_attrs()
            if self.at("IDENT", "type"):
                self._parse_type_alias(False)
                continue
            if self.at("IDENT", "const"):
                self._parse_const(False, False)
                continue
            methods.append(self._parse_fn(False, attrs))
        self.eat("SYM", "}")
        return TraitDef(name, methods, is_pub=is_pub, line=tok.line)

    def _parse_impl(self) -> ImplBlock:
        tok = self.eat("IDENT", "impl")
        generics = self._eat_generics()
        first = self._parse_type()
        trait_name: str | None = None
        target = first
        if self.match("IDENT", "for"):
            trait_name = first.name
            target = self._parse_type()
        self._eat_where_clause()
        self.eat("SYM", "{")
        methods: list[FnDef] = []
        while not self.at("SYM", "}"):
            attrs = self._parse_attrs()
            mpub = self._eat_vis()
            if self.at("IDENT", "unsafe"):
                self.fail_unsupported("unsafe", self.peek())
            if self.at("IDENT", "async"):
                self.fail_unsupported("async/await", self.peek())
            if self.at("IDENT", "type"):
                self._parse_type_alias(mpub)
                continue
            if self.at("IDENT", "const") and not self.at("IDENT", "fn", offset=1):
                self._parse_const(mpub, False)
                continue
            if self.at("IDENT", "const"):
                self.eat("IDENT", "const")
            methods.append(self._parse_fn(mpub, attrs))
        self.eat("SYM", "}")
        return ImplBlock(target=target, trait_name=trait_name, methods=methods, generics=generics, line=tok.line)

    def _parse_const(self, is_pub: bool, is_static: bool) -> ConstDef:
        tok = self.eat("IDENT", "static" if is_static else "const")
        is_mut = bool(self.match("IDENT", "mut")) if is_static else False
        name = self.eat("IDENT").text
        self.eat("SYM", ":")
        ty = self._parse_type()
        if self.match("SYM", "="):
            val = self._parse_expr()
        else:
            val = Expr("unit", tok.line)
        self.eat("SYM", ";")
        return ConstDef(name, ty, val, is_static=is_static, is_mut=is_mut, is_pub=is_pub, line=tok.line)

    def _parse_type_alias(self, is_pub: bool) -> TypeAlias:
        tok = self.eat("IDENT", "type")
        name = self.eat("IDENT").text
        self._eat_generics()
        if self.match("SYM", ":"):
            while not self.at("SYM", "=") and not self.at("SYM", ";"):
                self.pos += 1
        ty = TypeRef("unit")
        if self.match("SYM", "="):
            ty = self._parse_type()
        self.eat("SYM", ";")
        return TypeAlias(name, ty, is_pub=is_pub, line=tok.line)

    def _parse_mod(self, is_pub: bool) -> ModDef:
        tok = self.eat("IDENT", "mod")
        name = self.eat("IDENT").text
        if self.match("SYM", ";"):
            return ModDef(name, None, is_pub=is_pub, line=tok.line)
        self.eat("SYM", "{")
        items: list[object] = []
        while not self.at("SYM", "}"):
            attrs = self._parse_attrs(inner_allowed=True)
            item = self._parse_item(attrs)
            if item is not None:
                items.append(item)
        self.eat("SYM", "}")
        return ModDef(name, items, is_pub=is_pub, line=tok.line)

    def _parse_use(self) -> UseDef:
        tok = self.eat("IDENT", "use")
        paths = self._parse_use_tree("")
        self.eat("SYM", ";")
        return UseDef(paths, line=tok.line)

    def _parse_use_tree(self, prefix: str) -> list[str]:
        parts: list[str] = []
        while True:
            if self.match("SYM", "::"):
                continue
            if self.match("SYM", "*"):
                return [f"{prefix}::*" if prefix else "*"]
            if self.match("SYM", "{"):
                out: list[str] = []
                while not self.at("SYM", "}"):
                    cur = "::".join([p for p in [prefix, "::".join(parts)] if p])
                    out.extend(self._parse_use_tree(cur))
                    if not self.match("SYM", ","):
                        break
                self.eat("SYM", "}")
                return out
            if self.at("IDENT"):
                seg = self.eat("IDENT").text
                if seg == "as":
                    alias = self.eat("IDENT").text
                    full = "::".join([p for p in [prefix, "::".join(parts)] if p])
                    return [f"{full} as {alias}"]
                parts.append(seg)
            else:
                break
            if not self.at("SYM", "::") and not self.at("IDENT", "as"):
                break
        full = "::".join([p for p in [prefix, "::".join(parts)] if p])
        return [full] if full else []

    # ---- Types ----
    def _parse_type(self) -> TypeRef:
        if self.at("IDENT", "dyn"):
            self.fail_unsupported("dyn Trait", self.peek())
        if self.match("SYM", "!"):
            return TypeRef("never")
        if self.match("SYM", "_"):
            return TypeRef("infer")
        if self.match("SYM", "&"):
            if self.at("LIFETIME"):
                self.pos += 1
            is_mut = bool(self.match("IDENT", "mut"))
            inner = self._parse_type()
            return TypeRef("ref", args=[inner], mutable=is_mut)
        if self.match("SYM", "("):
            if self.match("SYM", ")"):
                return TypeRef("unit")
            elems = [self._parse_type()]
            is_tup = False
            while self.match("SYM", ","):
                is_tup = True
                if self.at("SYM", ")"):
                    break
                elems.append(self._parse_type())
            self.eat("SYM", ")")
            if is_tup or len(elems) != 1:
                return TypeRef("tuple", args=elems)
            return elems[0]
        if self.match("SYM", "["):
            elem = self._parse_type()
            if self.match("SYM", ";"):
                length_expr = self._parse_expr()
                self.eat("SYM", "]")
                return TypeRef("array", args=[elem], length=length_expr)
            self.eat("SYM", "]")
            return TypeRef("slice", args=[elem])
        if self.at("IDENT", "impl"):
            self.pos += 1
            # e.g. impl Display -> treat as path/infer
            return self._parse_type()
        if self.at("IDENT", "fn"):
            self.pos += 1
            self.eat("SYM", "(")
            args: list[TypeRef] = []
            while not self.at("SYM", ")"):
                args.append(self._parse_type())
                if not self.match("SYM", ","):
                    break
            self.eat("SYM", ")")
            ret = self._parse_type() if self.match("SYM", "->") else TypeRef("unit")
            return TypeRef("fn", args=[*args, ret])
        # Path type
        segs: list[str] = []
        if self.match("SYM", "::"):
            pass
        segs.append(self.eat("IDENT").text)
        while self.match("SYM", "::"):
            if self.at("SYM", "<"):
                break
            segs.append(self.eat("IDENT").text)
        args = []
        if self.match("SYM", "<"):
            while not self.at("SYM", ">") and not self.at("SYM", ">>"):
                if self.at("LIFETIME"):
                    self.pos += 1
                    self.match("SYM", ",")
                    continue
                if self.at("IDENT") and self.at("SYM", "=", offset=1):
                    self.pos += 2
                    self._parse_type()
                    self.match("SYM", ",")
                    continue
                args.append(self._parse_type())
                if not self.match("SYM", ","):
                    break
            if self.at("SYM", ">>"):
                t = self.peek()
                self.tokens[self.pos] = Token("SYM", ">", t.line, t.col)
            else:
                self.eat("SYM", ">")
        return TypeRef("path", name="::".join(segs), args=args)

    # ---- Patterns ----
    def _parse_pattern(self) -> Pattern:
        pats = [self._parse_single_pattern()]
        while self.match("SYM", "|"):
            pats.append(self._parse_single_pattern())
        if len(pats) == 1:
            return pats[0]
        return Pattern("or", sub=pats)

    def _parse_single_pattern(self) -> Pattern:
        if self.match("SYM", "|"):
            return self._parse_single_pattern()
        if self.match("SYM", "&"):
            is_mut = bool(self.match("IDENT", "mut"))
            return Pattern("ref", mutable=is_mut, sub=[self._parse_single_pattern()])
        if self.match("SYM", "_") or self.match("IDENT", "_"):
            return Pattern("wild")
        if self.match("SYM", "("):
            if self.match("SYM", ")"):
                return Pattern("lit", value=None)
            sub: list[Pattern] = []
            while not self.at("SYM", ")"):
                if self.match("SYM", ".."):
                    sub.append(Pattern("wild"))
                else:
                    sub.append(self._parse_pattern())
                if not self.match("SYM", ","):
                    break
            self.eat("SYM", ")")
            if len(sub) == 1:
                return sub[0]
            return Pattern("tuple", sub=sub)
        if self.at("IDENT", "ref"):
            self.pos += 1
            is_mut = bool(self.match("IDENT", "mut"))
            name = self.eat("IDENT").text
            return Pattern("ident", name=name, mutable=is_mut)
        if self.at("IDENT", "mut"):
            self.pos += 1
            name = self.eat("IDENT").text
            return Pattern("ident", name=name, mutable=True)
        # Negative number literal or range
        if self.at("SYM", "-") and self.peek(1).kind in ("INT", "FLOAT"):
            self.pos += 1
            tok = self.peek()
            self.pos += 1
            val = -tok.raw_value  # type: ignore[operator]
            if self.match("SYM", "..="):
                end = self._parse_pat_lit_val()
                return Pattern("range", value=val, end=end, inclusive=True)
            if self.match("SYM", ".."):
                end = self._parse_pat_lit_val()
                return Pattern("range", value=val, end=end, inclusive=False)
            return Pattern("lit", value=val)
        if self.peek().kind in ("INT", "FLOAT", "CHAR", "BYTE", "STR"):
            tok = self.peek()
            self.pos += 1
            val = tok.raw_value
            if self.match("SYM", "..="):
                end = self._parse_pat_lit_val()
                return Pattern("range", value=val, end=end, inclusive=True)
            if self.match("SYM", ".."):
                end = self._parse_pat_lit_val()
                return Pattern("range", value=val, end=end, inclusive=False)
            return Pattern("lit", value=val)
        if self.match("IDENT", "true"):
            return Pattern("lit", value=True)
        if self.match("IDENT", "false"):
            return Pattern("lit", value=False)
        if self.at("IDENT"):
            segs = [self.eat("IDENT").text]
            while self.match("SYM", "::"):
                segs.append(self.eat("IDENT").text)
            full = "::".join(segs)
            if self.match("SYM", "("):
                sub = []
                rest = False
                while not self.at("SYM", ")"):
                    if self.match("SYM", ".."):
                        rest = True
                        break
                    sub.append(self._parse_pattern())
                    if not self.match("SYM", ","):
                        break
                self.eat("SYM", ")")
                return Pattern("tuple_struct", name=full, sub=sub, rest=rest)
            if self.match("SYM", "{"):
                pfields: list[tuple[str, Pattern]] = []
                rest = False
                while not self.at("SYM", "}"):
                    if self.match("SYM", ".."):
                        rest = True
                        break
                    is_mut = bool(self.match("IDENT", "mut"))
                    fname = self.eat("IDENT").text
                    if self.match("SYM", ":"):
                        fpat = self._parse_pattern()
                    else:
                        fpat = Pattern("ident", name=fname, mutable=is_mut)
                    pfields.append((fname, fpat))
                    if not self.match("SYM", ","):
                        break
                self.eat("SYM", "}")
                return Pattern("struct", name=full, fields=pfields, rest=rest)
            if "::" in full or full in ("None", "Some", "Ok", "Err"):
                return Pattern("tuple_struct", name=full, sub=[])
            if self.match("SYM", "@"):
                inner = self._parse_single_pattern()
                return Pattern("ident", name=full, sub=[inner])
            return Pattern("ident", name=full)
        tok = self.peek()
        raise RustParseError(f"unexpected token in pattern: {tok.kind}({tok.text!r})", self.filename, tok.line)

    def _parse_pat_lit_val(self) -> object:
        neg = bool(self.match("SYM", "-"))
        tok = self.peek()
        if tok.kind in ("INT", "FLOAT", "CHAR", "BYTE"):
            self.pos += 1
            return -tok.raw_value if neg else tok.raw_value  # type: ignore[operator]
        raise RustParseError(f"expected literal in range pattern, got {tok.text!r}", self.filename, tok.line)

    # ---- Blocks & Statements ----
    def _parse_block(self) -> Block:
        tok = self.eat("SYM", "{")
        stmts: list[Stmt] = []
        tail: Expr | None = None
        while not self.at("SYM", "}"):
            if self.at("EOF"):
                raise RustParseError("unterminated block", self.filename, tok.line)
            if self.match("SYM", ";"):
                continue
            attrs = self._parse_attrs()
            if self.at("IDENT", "unsafe"):
                self.fail_unsupported("unsafe", self.peek())
            if self.at("IDENT", "let"):
                lt = self.eat("IDENT", "let")
                pat = self._parse_pattern()
                ty = self._parse_type() if self.match("SYM", ":") else None
                init = self._parse_expr() if self.match("SYM", "=") else None
                else_block = None
                if self.match("IDENT", "else"):
                    else_block = self._parse_block()
                self.eat("SYM", ";")
                stmts.append(Stmt("let", lt.line, {"pattern": pat, "ty": ty, "init": init, "else": else_block}))
                continue
            # Local items (fn, const, struct, enum, use, type)
            if self.peek().text in ("fn", "struct", "enum", "const", "static", "type", "use", "impl", "mod") and self.peek().kind == "IDENT":
                if not (self.peek().text == "const" and self.peek(1).text == "fn") and not self.at("SYM", "!", offset=1):
                    item = self._parse_item(attrs)
                    if item is not None:
                        stmts.append(Stmt("item", tok.line, {"item": item}))
                    continue
            if self.peek().kind == "IDENT" and self.peek().text in ("if", "match", "while", "loop", "for"):
                expr = self._parse_primary()
            elif self.at("SYM", "{"):
                expr = self._parse_primary()
            elif self.at("LIFETIME") and self.at("SYM", ":", offset=1):
                expr = self._parse_primary()
            else:
                expr = self._parse_expr()
            # `match x { .. }.method()` is one statement, unlike `match x { .. } (y)` or `match x { .. } -1`.
            if expr.kind in _BLOCK_EXPR_KINDS and (self.at("SYM", ".") or self.at("SYM", "?")):
                expr = self._parse_postfix_ops(expr)
            if self.match("SYM", ";"):
                stmts.append(Stmt("semi", expr.line, {"expr": expr}))
            elif self.at("SYM", "}"):
                tail = expr
            elif expr.kind in _BLOCK_EXPR_KINDS:
                stmts.append(Stmt("expr", expr.line, {"expr": expr}))
            else:
                stmts.append(Stmt("semi", expr.line, {"expr": expr}))
        self.eat("SYM", "}")
        return Block(stmts=stmts, tail=tail, line=tok.line)

    # ---- Expressions (precedence climbing) ----
    def _parse_expr(self) -> Expr:
        return self._parse_assign()

    def _parse_assign(self) -> Expr:
        lhs = self._parse_range()
        for op in ("=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="):
            if self.match("SYM", op):
                rhs = self._parse_assign()
                return Expr("assign", lhs.line, {"op": op, "lhs": lhs, "rhs": rhs})
        return lhs

    def _parse_range(self) -> Expr:
        if self.match("SYM", "..="):
            end = self._parse_logic_or()
            return Expr("range", end.line, {"start": None, "end": end, "inclusive": True})
        if self.match("SYM", ".."):
            if self.at("SYM", ";") or self.at("SYM", ")") or self.at("SYM", "]") or self.at("SYM", ",") or self.at("SYM", "{") or self.at("SYM", "}"):
                return Expr("range", self.peek().line, {"start": None, "end": None, "inclusive": False})
            end = self._parse_logic_or()
            return Expr("range", end.line, {"start": None, "end": end, "inclusive": False})
        lhs = self._parse_logic_or()
        if self.match("SYM", "..="):
            end = self._parse_logic_or()
            return Expr("range", lhs.line, {"start": lhs, "end": end, "inclusive": True})
        if self.match("SYM", ".."):
            if self.at("SYM", ";") or self.at("SYM", ")") or self.at("SYM", "]") or self.at("SYM", ",") or self.at("SYM", "{") or self.at("SYM", "}"):
                return Expr("range", lhs.line, {"start": lhs, "end": None, "inclusive": False})
            end = self._parse_logic_or()
            return Expr("range", lhs.line, {"start": lhs, "end": end, "inclusive": False})
        return lhs

    def _parse_logic_or(self) -> Expr:
        lhs = self._parse_logic_and()
        while self.match("SYM", "||"):
            rhs = self._parse_logic_and()
            lhs = Expr("binop", lhs.line, {"op": "||", "lhs": lhs, "rhs": rhs})
        return lhs

    def _parse_logic_and(self) -> Expr:
        lhs = self._parse_cmp()
        while self.match("SYM", "&&"):
            rhs = self._parse_cmp()
            lhs = Expr("binop", lhs.line, {"op": "&&", "lhs": lhs, "rhs": rhs})
        return lhs

    def _parse_cmp(self) -> Expr:
        lhs = self._parse_bitor()
        while True:
            for op in ("==", "!=", "<=", ">=", "<", ">"):
                if self.match("SYM", op):
                    rhs = self._parse_bitor()
                    lhs = Expr("binop", lhs.line, {"op": op, "lhs": lhs, "rhs": rhs})
                    break
            else:
                break
        return lhs

    def _parse_bitor(self) -> Expr:
        lhs = self._parse_bitxor()
        while self.match("SYM", "|"):
            rhs = self._parse_bitxor()
            lhs = Expr("binop", lhs.line, {"op": "|", "lhs": lhs, "rhs": rhs})
        return lhs

    def _parse_bitxor(self) -> Expr:
        lhs = self._parse_bitand()
        while self.match("SYM", "^"):
            rhs = self._parse_bitand()
            lhs = Expr("binop", lhs.line, {"op": "^", "lhs": lhs, "rhs": rhs})
        return lhs

    def _parse_bitand(self) -> Expr:
        lhs = self._parse_shift()
        while self.match("SYM", "&"):
            rhs = self._parse_shift()
            lhs = Expr("binop", lhs.line, {"op": "&", "lhs": lhs, "rhs": rhs})
        return lhs

    def _parse_shift(self) -> Expr:
        lhs = self._parse_add()
        while True:
            if self.match("SYM", "<<"):
                rhs = self._parse_add()
                lhs = Expr("binop", lhs.line, {"op": "<<", "lhs": lhs, "rhs": rhs})
            elif self.match("SYM", ">>"):
                rhs = self._parse_add()
                lhs = Expr("binop", lhs.line, {"op": ">>", "lhs": lhs, "rhs": rhs})
            else:
                break
        return lhs

    def _parse_add(self) -> Expr:
        lhs = self._parse_mul()
        while True:
            if self.match("SYM", "+"):
                rhs = self._parse_mul()
                lhs = Expr("binop", lhs.line, {"op": "+", "lhs": lhs, "rhs": rhs})
            elif self.match("SYM", "-"):
                rhs = self._parse_mul()
                lhs = Expr("binop", lhs.line, {"op": "-", "lhs": lhs, "rhs": rhs})
            else:
                break
        return lhs

    def _parse_mul(self) -> Expr:
        lhs = self._parse_cast()
        while True:
            if self.match("SYM", "*"):
                rhs = self._parse_cast()
                lhs = Expr("binop", lhs.line, {"op": "*", "lhs": lhs, "rhs": rhs})
            elif self.match("SYM", "/"):
                rhs = self._parse_cast()
                lhs = Expr("binop", lhs.line, {"op": "/", "lhs": lhs, "rhs": rhs})
            elif self.match("SYM", "%"):
                rhs = self._parse_cast()
                lhs = Expr("binop", lhs.line, {"op": "%", "lhs": lhs, "rhs": rhs})
            else:
                break
        return lhs

    def _parse_cast(self) -> Expr:
        expr = self._parse_unary()
        while self.match("IDENT", "as"):
            ty = self._parse_type()
            expr = Expr("cast", expr.line, {"expr": expr, "ty": ty})
        return expr

    def _parse_unary(self) -> Expr:
        tok = self.peek()
        if self.match("SYM", "-"):
            return Expr("unop", tok.line, {"op": "-", "expr": self._parse_unary()})
        if self.match("SYM", "!"):
            return Expr("unop", tok.line, {"op": "!", "expr": self._parse_unary()})
        if self.match("SYM", "*"):
            return Expr("deref", tok.line, {"expr": self._parse_unary()})
        if self.match("SYM", "&"):
            is_mut = bool(self.match("IDENT", "mut"))
            return Expr("ref", tok.line, {"mutable": is_mut, "expr": self._parse_unary()})
        return self._parse_postfix()

    def _parse_postfix(self) -> Expr:
        starts_paren = self.at("SYM", "(")
        return self._parse_postfix_ops(self._parse_primary(), starts_paren)

    def _parse_postfix_ops(self, expr: Expr, starts_paren: bool = False) -> Expr:
        while True:
            if self.match("SYM", "?"):
                expr = Expr("try", expr.line, {"expr": expr})
            elif self.match("SYM", "."):
                if self.at("IDENT", "await"):
                    self.fail_unsupported("async/await", self.peek())
                if self.peek().kind == "INT":
                    idx_tok = self.eat("INT")
                    expr = Expr("tuple_field", expr.line, {"obj": expr, "index": int(idx_tok.raw_value)})  # type: ignore[arg-type]
                else:
                    name = self.eat("IDENT").text
                    targs: list[TypeRef] = []
                    if self.match("SYM", "::"):
                        targs = self._parse_turbofish()
                    if self.at("SYM", "("):
                        args = self._parse_call_args()
                        expr = Expr("method", expr.line, {"obj": expr, "name": name, "args": args, "targs": targs})
                    else:
                        expr = Expr("field", expr.line, {"obj": expr, "name": name})
            elif self.at("SYM", "("):
                if not starts_paren and expr.kind in _BLOCK_EXPR_KINDS:
                    break
                args = self._parse_call_args()
                expr = Expr("call", expr.line, {"callee": expr, "args": args})
            elif self.match("SYM", "["):
                idx = self._parse_expr()
                self.eat("SYM", "]")
                expr = Expr("index", expr.line, {"obj": expr, "index": idx})
            else:
                break
        return expr

    def _parse_turbofish(self) -> list[TypeRef]:
        targs: list[TypeRef] = []
        if not self.match("SYM", "<"):
            return targs
        while not self.at("SYM", ">") and not self.at("SYM", ">>"):
            targs.append(self._parse_type())
            if not self.match("SYM", ","):
                break
        if self.at("SYM", ">>"):
            t = self.peek()
            self.tokens[self.pos] = Token("SYM", ">", t.line, t.col)
        else:
            self.eat("SYM", ">")
        return targs

    def _parse_call_args(self) -> list[Expr]:
        self.eat("SYM", "(")
        args: list[Expr] = []
        while not self.at("SYM", ")"):
            args.append(self._parse_expr())
            if not self.match("SYM", ","):
                break
        self.eat("SYM", ")")
        return args

    def _parse_primary(self) -> Expr:
        tok = self.peek()
        # Unsupported keywords
        if self.at("IDENT", "unsafe"):
            self.fail_unsupported("unsafe", tok)
        if self.at("IDENT", "async"):
            self.fail_unsupported("async/await", tok)

        # Control flow expressions
        if self.at("IDENT", "if"):
            return self._parse_if()
        if self.at("IDENT", "match"):
            return self._parse_match()
        if self.at("IDENT", "while"):
            return self._parse_while(None)
        if self.at("IDENT", "loop"):
            return self._parse_loop(None)
        if self.at("IDENT", "for"):
            return self._parse_for(None)
        if self.at("LIFETIME") and self.at("SYM", ":", offset=1):
            label = self.eat("LIFETIME").text
            self.eat("SYM", ":")
            if self.at("IDENT", "loop"):
                return self._parse_loop(label)
            if self.at("IDENT", "while"):
                return self._parse_while(label)
            if self.at("IDENT", "for"):
                return self._parse_for(label)
            blk = self._parse_block()
            return Expr("block", tok.line, {"block": blk, "label": label})

        if self.match("IDENT", "return"):
            val = None
            if not self.at("SYM", ";") and not self.at("SYM", "}") and not self.at("SYM", ","):
                val = self._parse_expr()
            return Expr("return", tok.line, {"value": val})
        if self.match("IDENT", "break"):
            label = self.eat("LIFETIME").text if self.at("LIFETIME") else None
            val = None
            if not self.at("SYM", ";") and not self.at("SYM", "}") and not self.at("SYM", ","):
                val = self._parse_expr()
            return Expr("break", tok.line, {"label": label, "value": val})
        if self.match("IDENT", "continue"):
            label = self.eat("LIFETIME").text if self.at("LIFETIME") else None
            return Expr("continue", tok.line, {"label": label})

        # Closures
        if self.at("IDENT", "move") and (self.at("SYM", "|", offset=1) or self.at("SYM", "||", offset=1)):
            self.pos += 1
            return self._parse_closure(is_move=True)
        if self.at("SYM", "|") or self.at("SYM", "||"):
            return self._parse_closure(is_move=False)

        # Block
        if self.at("SYM", "{"):
            return Expr("block", tok.line, {"block": self._parse_block()})

        # Tuple or parenthesized expr
        if self.match("SYM", "("):
            if self.match("SYM", ")"):
                return Expr("unit", tok.line)
            elems = [self._parse_expr()]
            is_tuple = False
            while self.match("SYM", ","):
                is_tuple = True
                if self.at("SYM", ")"):
                    break
                elems.append(self._parse_expr())
            self.eat("SYM", ")")
            if is_tuple:
                return Expr("tuple", tok.line, {"elems": elems})
            return elems[0]

        # Array literal
        if self.match("SYM", "["):
            if self.match("SYM", "]"):
                return Expr("array", tok.line, {"elems": []})
            first = self._parse_expr()
            if self.match("SYM", ";"):
                count = self._parse_expr()
                self.eat("SYM", "]")
                return Expr("array_repeat", tok.line, {"value": first, "count": count})
            elems = [first]
            while self.match("SYM", ","):
                if self.at("SYM", "]"):
                    break
                elems.append(self._parse_expr())
            self.eat("SYM", "]")
            return Expr("array", tok.line, {"elems": elems})

        # Literals
        if tok.kind == "INT":
            self.pos += 1
            return Expr("int", tok.line, {"value": tok.raw_value, "suffix": tok.suffix})
        if tok.kind == "FLOAT":
            self.pos += 1
            return Expr("float", tok.line, {"value": tok.raw_value, "suffix": tok.suffix})
        if tok.kind == "STR":
            self.pos += 1
            return Expr("str", tok.line, {"value": tok.raw_value})
        if tok.kind == "BYTE_STR":
            self.pos += 1
            return Expr("bytes", tok.line, {"value": tok.raw_value})
        if tok.kind == "CHAR":
            self.pos += 1
            return Expr("char", tok.line, {"value": tok.raw_value})
        if tok.kind == "BYTE":
            self.pos += 1
            return Expr("int", tok.line, {"value": tok.raw_value, "suffix": "u8"})
        if self.match("IDENT", "true"):
            return Expr("bool", tok.line, {"value": True})
        if self.match("IDENT", "false"):
            return Expr("bool", tok.line, {"value": False})

        # Path / macro / struct literal
        if self.at("IDENT") or self.at("SYM", "::"):
            segs: list[str] = []
            if self.match("SYM", "::"):
                pass
            if self.at("IDENT"):
                segs.append(self.eat("IDENT").text)
            targs: list[TypeRef] = []
            while self.match("SYM", "::"):
                if self.at("SYM", "<"):
                    targs = self._parse_turbofish()
                    break
                segs.append(self.eat("IDENT").text)
            full = "::".join(segs)
            if self.match("SYM", "!"):
                return self._parse_macro(full, tok.line)
            if not self._no_struct and self.at("SYM", "{") and (full[0].isupper() or "::" in full):
                # Struct literal if `{ }` or `{ ident: ... }` or `{ ident, ... }` or `{ ..base }`
                if self._looks_like_struct_lit():
                    return self._parse_struct_lit(full, tok.line)
            return Expr("path", tok.line, {"name": full, "targs": targs})

        raise RustParseError(f"unexpected token in expression: {tok.kind}({tok.text!r})", self.filename, tok.line)

    def _looks_like_struct_lit(self) -> bool:
        if self.peek(1).kind == "SYM" and self.peek(1).text == "}":
            return True
        if self.peek(1).kind == "SYM" and self.peek(1).text == "..":
            return True
        if self.peek(1).kind == "IDENT":
            t2 = self.peek(2)
            if t2.kind == "SYM" and t2.text in (":", ",", "}"):
                return True
        return False

    def _parse_struct_lit(self, name: str, line: int) -> Expr:
        self.eat("SYM", "{")
        fields: list[tuple[str, Expr]] = []
        base: Expr | None = None
        while not self.at("SYM", "}"):
            if self.match("SYM", ".."):
                base = self._parse_expr()
                break
            fname = self.eat("IDENT").text
            if self.match("SYM", ":"):
                val = self._parse_expr()
            else:
                val = Expr("path", line, {"name": fname, "targs": []})
            fields.append((fname, val))
            if not self.match("SYM", ","):
                break
        self.eat("SYM", "}")
        return Expr("struct_lit", line, {"name": name, "fields": fields, "base": base})

    def _parse_macro(self, name: str, line: int) -> Expr:
        if name in ("asm", "global_asm"):
            self.fail_unsupported(f"{name}!", Token("IDENT", name, line, 1))
        opener = self.peek().text
        if opener not in ("(", "[", "{"):
            self.fail_unsupported(f"macro {name}! delimiter {opener!r}")
        closer = {"(": ")", "[": "]", "{": "}"}[opener]
        self.pos += 1
        args: list[Expr] = []
        old_ns = self._no_struct
        self._no_struct = False
        if name == "matches":
            target = self._parse_expr()
            self.eat("SYM", ",")
            pat = self._parse_pattern()
            guard = self._parse_expr() if self.match("IDENT", "if") else None
            self.match("SYM", ",")
            self.eat("SYM", closer)
            return Expr("macro", line, {"name": "matches", "target": target, "pattern": pat, "guard": guard})
        if name == "vec" and not self.at("SYM", closer):
            first = self._parse_expr()
            if self.match("SYM", ";"):
                cnt = self._parse_expr()
                self.eat("SYM", closer)
                return Expr("macro", line, {"name": "vec_repeat", "args": [first, cnt]})
            args.append(first)
            while self.match("SYM", ","):
                if self.at("SYM", closer):
                    break
                args.append(self._parse_expr())
            self.eat("SYM", closer)
            return Expr("macro", line, {"name": "vec", "args": args})
        while not self.at("SYM", closer):
            if self.at("EOF"):
                raise RustParseError(f"unterminated macro {name}!", self.filename, line)
            args.append(self._parse_expr())
            if not self.match("SYM", ","):
                break
        self.eat("SYM", closer)
        self._no_struct = old_ns
        return Expr("macro", line, {"name": name, "args": args})

    def _parse_closure(self, is_move: bool) -> Expr:
        tok = self.peek()
        params: list[Param] = []
        if not self.match("SYM", "||"):
            self.eat("SYM", "|")
            while not self.at("SYM", "|"):
                pat = self._parse_single_pattern()
                ty = self._parse_type() if self.match("SYM", ":") else None
                params.append(Param(pat, ty))
                if not self.match("SYM", ","):
                    break
            self.eat("SYM", "|")
        ret_ty = self._parse_type() if self.match("SYM", "->") else None
        body = self._parse_expr()
        return Expr("closure", tok.line, {"params": params, "ret_ty": ret_ty, "body": body, "is_move": is_move})

    def _parse_cond_expr(self) -> Expr:
        old = self._no_struct
        self._no_struct = True
        try:
            return self._parse_expr()
        finally:
            self._no_struct = old

    def _parse_if(self) -> Expr:
        tok = self.eat("IDENT", "if")
        if self.match("IDENT", "let"):
            pat = self._parse_pattern()
            self.eat("SYM", "=")
            scrut = self._parse_cond_expr()
            then_blk = self._parse_block()
            else_expr = None
            if self.match("IDENT", "else"):
                if self.at("IDENT", "if"):
                    else_expr = self._parse_if()
                else:
                    else_expr = Expr("block", self.peek().line, {"block": self._parse_block()})
            return Expr("if_let", tok.line, {"pattern": pat, "scrut": scrut, "then": then_blk, "else": else_expr})
        cond = self._parse_cond_expr()
        then_blk = self._parse_block()
        else_expr = None
        if self.match("IDENT", "else"):
            if self.at("IDENT", "if"):
                else_expr = self._parse_if()
            else:
                else_expr = Expr("block", self.peek().line, {"block": self._parse_block()})
        return Expr("if", tok.line, {"cond": cond, "then": then_blk, "else": else_expr})

    def _parse_match(self) -> Expr:
        tok = self.eat("IDENT", "match")
        scrut = self._parse_cond_expr()
        self.eat("SYM", "{")
        arms: list[MatchArm] = []
        while not self.at("SYM", "}"):
            arm_line = self.peek().line
            pat = self._parse_pattern()
            guard = self._parse_expr() if self.match("IDENT", "if") else None
            self.eat("SYM", "=>")
            body = self._parse_expr()
            arms.append(MatchArm(pat, guard, body, line=arm_line))
            if self.match("SYM", ","):
                continue
            if body.kind in ("block", "if", "if_let", "match", "loop", "while", "while_let", "for"):
                continue
            break
        self.eat("SYM", "}")
        return Expr("match", tok.line, {"scrut": scrut, "arms": arms})

    def _parse_while(self, label: str | None) -> Expr:
        tok = self.eat("IDENT", "while")
        if self.match("IDENT", "let"):
            pat = self._parse_pattern()
            self.eat("SYM", "=")
            scrut = self._parse_cond_expr()
            body = self._parse_block()
            return Expr("while_let", tok.line, {"pattern": pat, "scrut": scrut, "body": body, "label": label})
        cond = self._parse_cond_expr()
        body = self._parse_block()
        return Expr("while", tok.line, {"cond": cond, "body": body, "label": label})

    def _parse_loop(self, label: str | None) -> Expr:
        tok = self.eat("IDENT", "loop")
        body = self._parse_block()
        return Expr("loop", tok.line, {"body": body, "label": label})

    def _parse_for(self, label: str | None) -> Expr:
        tok = self.eat("IDENT", "for")
        pat = self._parse_pattern()
        self.eat("IDENT", "in")
        it = self._parse_cond_expr()
        body = self._parse_block()
        return Expr("for", tok.line, {"pattern": pat, "iter": it, "body": body, "label": label})


def parse_rust(source: str, filename: str = "<input>") -> CrateFile:
    """Tokenize and parse a Rust 2021 source file."""
    tokens = tokenize(source, filename)
    return Parser(tokens, filename).parse_file()
