"""C++17 subset -> syntax tree. g++ has already accepted the source, so this only has to read valid programs."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import NoReturn

from universal_migrator.uir.frontends.brace_tokens import Tok, tokenize
from universal_migrator.uir.frontends.c_preproc import CPreprocessor


class Unsupported(ValueError):
    pass


def reject(node, reason) -> NoReturn:
    where = getattr(node, "at", node if isinstance(node, str) else None) or "C++ input"
    raise Unsupported(f"{where}: {reason}")


@dataclass(frozen=True)
class Ty:
    name: str
    args: tuple = ()
    const: bool = False


class N:
    """A syntax node: a kind, where it is, and named parts."""

    def __init__(self, kind, at, **parts):
        self.kind, self.at = kind, at
        self.__dict__.update(parts)

    def __repr__(self):
        return f"{self.kind}@{self.at}"


BUILTIN = {"void", "bool", "char", "short", "int", "long", "float", "double", "signed", "unsigned", "auto", "wchar_t"}
STD_TYPES = {
    "string", "vector", "array", "deque", "list", "map", "unordered_map", "set", "unordered_set", "multiset", "multimap", "pair", "tuple",
    "optional", "unique_ptr", "shared_ptr", "weak_ptr", "function", "queue", "stack", "priority_queue", "ostream", "istream",
    "ostringstream", "istringstream", "stringstream", "exception", "runtime_error", "logic_error", "invalid_argument",
    "out_of_range", "domain_error", "length_error", "range_error", "overflow_error", "underflow_error", "bad_alloc",
    "bad_optional_access", "bad_function_call", "size_t", "ptrdiff_t", "int8_t", "int16_t", "int32_t", "int64_t", "uint8_t", "uint16_t",
    "uint32_t", "uint64_t", "intptr_t", "uintptr_t", "intmax_t", "uintmax_t", "initializer_list", "numeric_limits", "greater", "less", "string_view", "variant",
    "nullptr_t", "bad_variant_access", "equal_to", "plus", "multiplies", "any", "hash", "bitset", "byte", "mt19937", "thread", "mutex",
    "ifstream", "ofstream", "fstream", "regex", "complex", "future", "atomic", "filesystem",
}
STD_FUNCTION_TEMPLATES = {"make_unique", "make_shared", "make_pair", "get", "max", "min", "static_pointer_cast", "dynamic_pointer_cast",
                          "accumulate", "move", "forward", "swap", "clamp", "holds_alternative", "get_if", "is_same_v", "is_integral_v"}
CASTS = {"static_cast", "dynamic_cast", "const_cast", "reinterpret_cast"}
LEVELS = [("||",), ("&&",), ("|",), ("^",), ("&",), ("==", "!="), ("<", ">", "<=", ">="), ("<<", ">>"), ("+", "-"), ("*", "/", "%")]
ASSIGN = {"=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="}
SPECIFIERS = {"static", "virtual", "inline", "constexpr", "explicit", "extern", "mutable", "friend", "register", "thread_local"}
_LINE = re.compile(r'#line (\d+) "([^"]*)"')


_STDINT_OBJ_MACROS = {
    "INT8_MIN": "(-128)",
    "INT8_MAX": "127",
    "UINT8_MAX": "255",
    "INT16_MIN": "(-32768)",
    "INT16_MAX": "32767",
    "UINT16_MAX": "65535",
    "INT32_MIN": "(-2147483647 - 1)",
    "INT32_MAX": "2147483647",
    "UINT32_MAX": "4294967295u",
    "INT64_MIN": "(-9223372036854775807LL - 1LL)",
    "INT64_MAX": "9223372036854775807LL",
    "UINT64_MAX": "18446744073709551615ULL",
    "INTMAX_MIN": "(-9223372036854775807LL - 1LL)",
    "INTMAX_MAX": "9223372036854775807LL",
    "UINTMAX_MAX": "18446744073709551615ULL",
}
_STDINT_FN_MACROS = {
    "INT8_C": (["x"], "(x)"),
    "UINT8_C": (["x"], "(x)"),
    "INT16_C": (["x"], "(x)"),
    "UINT16_C": (["x"], "(x)"),
    "INT32_C": (["x"], "(x)"),
    "UINT32_C": (["x"], "(x##U)"),
    "INT64_C": (["x"], "(x##LL)"),
    "UINT64_C": (["x"], "(x##ULL)"),
    "INTMAX_C": (["x"], "(x##LL)"),
    "UINTMAX_C": (["x"], "(x##ULL)"),
}


def read_tokens(paths, include_dirs):
    """Tokens of all files as one program, each with its place in the original."""
    pre = CPreprocessor(include_dirs=include_dirs, is_cpp=True)
    for k, v in _STDINT_OBJ_MACROS.items():
        pre.obj_macros.setdefault(k, v)
    for k, v in _STDINT_FN_MACROS.items():
        pre.fn_macros.setdefault(k, v)
    pre.keep_lines = pre.line_markers = True
    out = []

    def flush(chunk, base, name):
        for tok in tokenize("\n".join(chunk), "cpp"):
            if tok.kind == "OP" and tok.text.startswith(">>>"):   # one token in other languages
                out.append((Tok("OP", ">", tok.line, tok.col), f"{name}:{tok.line + base - 1}:{tok.col}"))
                tok = Tok("OP", tok.text[1:], tok.line, tok.col + 1)
            if tok.kind != "EOF":
                out.append((tok, f"{name}:{tok.line + base - 1}:{tok.col}"))

    for path in paths:
        text = pre.process(path.read_text(encoding="utf-8-sig"), path)
        name, chunk, base = path.name, [], 1
        for line in text.split("\n"):
            if marker := _LINE.fullmatch(line):
                flush(chunk, base, name)
                chunk, base, name = [], int(marker[1]), marker[2]
            else:
                chunk.append(line)
        flush(chunk, base, name)
    return _join_numbers(out)


def _join_numbers(tokens):
    """``1'000``, ``1.f`` and ``1.e5`` reach here in pieces."""
    out = []
    for tok, at in tokens:
        if out:
            last, where = out[-1]
            gap = tok.col - last.col - len(last.text) if at.rsplit(":", 1)[0] == where.rsplit(":", 1)[0] else -1
            piece = tok.kind == "OP" and tok.text == "." and last.kind == "INT" and gap == 0
            piece |= tok.kind == "IDENT" and last.kind == "FLOAT" and last.text.endswith(".") and gap == 0
            if piece or tok.kind == "INT" and last.kind == "INT" and gap == 1:
                kind = "INT" if tok.kind == "INT" else "FLOAT"
                out[-1] = Tok(kind, last.text + ("'" if kind == "INT" else "") + tok.text, last.line, last.col), where
                continue
        out.append((tok, at))
    return out


class Parser:
    def __init__(self, tokens):
        self.toks = tokens
        self.i = 0
        self.types = set()
        self.templates = set()
        self.inside = 0   # how many classes are open
        self.using_std = False
        end = tokens[-1][1] if tokens else "C++ input"
        self.toks.append((Tok("EOF", "<eof>", 0, 0), end))

    # -- tokens ----------------------------------------------------------------------------------------------------

    @property
    def at(self):
        return self.toks[self.i][1]

    def peek(self, n=0):
        i = self.i + n
        return self.toks[i][0].text if i < len(self.toks) and self.toks[i][0].kind not in ("STR", "CHAR") else "<literal>"

    def kind(self, n=0):
        return self.toks[min(self.i + n, len(self.toks) - 1)][0].kind

    def pop(self):
        tok = self.toks[self.i][0]
        if tok.kind == "EOF":
            reject(self.at, "unexpected end of the source")
        self.i += 1
        return tok.text

    def take(self, text):
        if self.peek() == text:
            self.i += 1
            return True
        if text == ">" and self.peek() in (">>", ">>=", ">="):  # closes one of two template argument lists
            tok, at = self.toks[self.i]
            self.toks[self.i] = (Tok("OP", tok.text[1:], tok.line, tok.col + 1), at)
            return True
        return False

    def need(self, text):
        if not self.take(text):
            reject(self.at, f"expected {text!r}, got {self.peek()!r}")

    def ident(self):
        if self.kind() != "IDENT":
            reject(self.at, f"unsupported syntax near {self.peek()!r}")
        return self.pop()

    # -- types -----------------------------------------------------------------------------------------------------

    def type_start(self):
        tok = self.peek()
        if self.kind() != "IDENT":
            return tok == "::"
        if tok in BUILTIN or tok in ("const", "typename", "volatile", "struct", "class", "enum", "decltype") or tok in self.types:
            return True
        if tok == "std":
            return self.peek(1) == "::" and self.peek(2) in STD_TYPES
        return (self.using_std and tok in STD_TYPES) or tok in ("size_t", "int8_t", "int16_t", "int32_t", "int64_t", "uint8_t", "uint16_t", "uint32_t",
                                                                "uint64_t", "intptr_t", "uintptr_t", "intmax_t", "uintmax_t", "ptrdiff_t") or self.peek(1) == "::"

    def type_args(self):
        """After ``<``."""
        args = []
        while not self.take(">"):
            if self.peek() == "...":
                reject(self.at, "variadic templates are not supported")
            ty = self.try_type()
            args.append(self.arrays(ty) if ty else self.expr(LEVELS.index(("<<", ">>"))))
            if not self.take(","):
                self.need(">")
                break
        return tuple(args)

    def try_type(self):
        saved = self.i, list(self.toks)
        try:
            return self.type()
        except Unsupported as exc:
            if "not supported" in str(exc):
                raise
            self.i, self.toks = saved
            return None

    def type(self, declarators=True):
        const = False
        while self.peek() in ("const", "typename", "volatile", "struct", "class", "enum"):
            if self.peek() == "volatile":
                reject(self.at, "volatile is not supported")
            const |= self.pop() == "const"
        at, tok = self.at, self.peek()
        if not self.type_start():
            reject(at, f"expected a type, got {tok!r}")
        if tok == "decltype":
            self.pop()
            self.need("(")
            ty = Ty("decltype", (self.expr(),))
            self.need(")")
        elif tok in BUILTIN:
            words = []
            while self.peek() in BUILTIN or self.peek() == "const":
                word = self.pop()
                if word == "const":
                    const = True
                else:
                    words.append(word)
            ty = Ty(_builtin(words, at))
        else:
            path = []
            self.take("::")
            while True:
                name = self.ident()
                templated = name in self.templates or (path and path[0][0] == "std" and name in STD_TYPES) or (self.using_std and name in STD_TYPES)
                args = self.type_args() if templated and self.take("<") else None
                path.append((name, args))
                if self.peek() == "::" and self.kind(1) == "IDENT":
                    self.pop()
                    continue
                break
            name = path[-1][0]
            known = name in self.types or name in STD_TYPES or name in ("size_type", "value_type", "iterator", "const_iterator", "difference_type")
            if not known:
                reject(at, f"expected a type, got {name!r}")
            ty = Ty("?", (tuple(path), at))
        while self.take("const"):
            const = True
        if const:
            ty = Ty(ty.name, ty.args, True)
        if declarators:
            ty = self.pointers(ty)
            if self.peek() == "(" and self.type_after_paren():
                self.pop()
                args = []
                while not self.take(")"):
                    args.append(self.type())
                    if self.kind() == "IDENT":
                        self.pop()
                    self.take(",")
                ty = Ty("fn", (ty, *args))
        return ty

    def type_after_paren(self):
        """``R(A, B)`` inside template arguments."""
        if self.peek(1) == ")":
            return self.peek(2) in (">", ">>", ",")
        saved = self.i, list(self.toks)
        self.pop()
        ok = self.type_start() and self.try_type() is not None
        if ok and self.kind() == "IDENT":
            self.pop()
        ok = ok and self.peek() in (",", ")")
        self.i, self.toks = saved
        depth, i = 0, 0
        while ok:
            text = self.peek(i)
            depth += (text == "(") - (text == ")")
            i += 1
            if depth == 0:
                return self.peek(i) in (">", ">>", ",")
        return False

    def pointers(self, ty):
        while True:
            if self.take("*"):
                ty = Ty("ptr", (ty,), False)
                while self.take("const"):
                    ty = Ty("ptr", ty.args, True)
            elif self.take("&"):
                ty = Ty("ref", (ty,))
            elif self.take("&&"):
                ty = Ty("rref", (ty,))
            else:
                return ty

    def arrays(self, ty):
        sizes = []
        while self.peek() == "[" and self.peek(1) != "[":
            self.pop()
            sizes.append(None if self.peek() == "]" else self.expr())
            self.need("]")
        for size in reversed(sizes):
            ty = Ty("carray", (ty, size))
        return ty

    # -- expressions -----------------------------------------------------------------------------------------------

    def expr(self, level=0):
        """An expression without a comma or assignment when ``level`` is given."""
        left = self.unary() if level == len(LEVELS) else self.expr(level + 1)
        while level < len(LEVELS) and self.peek() in LEVELS[level]:
            at, op = self.at, self.pop()
            left = N("bin", at, op=op, a=left, b=self.expr(level + 1))
        return left

    def assignment(self):
        at = self.at
        if self.peek() == "throw":
            self.pop()
            return N("throw", at, e=None if self.peek() in (";", ")", ":", ",") else self.assignment())
        left = self.expr()
        if self.peek() == "?":
            self.pop()
            yes = self.assignment()
            self.need(":")
            return N("cond", at, c=left, a=yes, b=self.assignment())
        if self.peek() in ASSIGN:
            op = self.pop()
            return N("assign", at, op=op, a=left, b=self.initializer())
        return left

    def full(self):
        first = self.assignment()
        if self.peek() != ",":
            return first
        parts = [first]
        while self.take(","):
            parts.append(self.assignment())
        return N("comma", first.at, parts=parts)

    def initializer(self):
        return self.braces() if self.peek() == "{" else self.assignment()

    def braces(self):
        at, items = self.at, []
        self.need("{")
        while not self.take("}"):
            if self.peek() == "." and self.kind(1) == "IDENT":
                self.pop()
                name = self.pop()
                value = self.braces() if self.peek() == "{" else (self.need("="), self.initializer())[1]
                items.append(N("field", at, name=name, e=value))
            else:
                items.append(self.initializer())
            if not self.take(","):
                self.need("}")
                break
        return N("list", at, items=items)

    def arguments(self):
        args = []
        self.need("(")
        while not self.take(")"):
            args.append(self.initializer())
            if not self.take(","):
                self.need(")")
                break
        return args

    def unary(self):
        at, tok = self.at, self.peek()
        if self.kind() == "OP" and tok in ("!", "~", "-", "+", "*", "&", "++", "--"):
            self.pop()
            return N("un", at, op=tok, e=self.unary())
        if tok == "sizeof":
            self.pop()
            if self.peek() == "(" and (ty := self.parenthesized_type()):
                return N("sizeof", at, type=ty)
            return N("sizeof", at, e=self.unary())
        if tok == "new":
            self.pop()
            ty = self.pointers(self.type(declarators=False))
            if self.take("["):
                size = self.expr()
                self.need("]")
                return N("newarray", at, type=ty, size=size, init=self.braces() if self.peek() == "{" else (self.arguments() or True) if self.peek() == "(" else None)
            init = self.arguments() if self.peek() == "(" else self.braces() if self.peek() == "{" else []
            return N("new", at, type=ty, args=init)
        if tok == "delete":
            self.pop()
            many = self.take("[") and self.take("]")
            return N("delete", at, e=self.unary(), many=bool(many))
        if tok == "(" and (ty := self.parenthesized_type()):
            if self.peek() not in (")", ";", ",", "]", "}", "<eof>") and not (self.kind() == "OP" and self.peek() in (
                    "?", ":", "=", "==", "/", "%", "<", ">", "<<", ">>", ".", "->", "||", "&&", "|", "^", "+=", "-=")):
                return N("cast", at, how="c", type=ty, e=self.unary())
        return self.postfix(self.primary())

    def parenthesized_type(self):
        saved = self.i, list(self.toks)
        self.need("(")
        if self.type_start():
            ty = self.try_type()
            if ty is not None and self.take(")"):
                return ty
        self.i, self.toks = saved
        return None

    def postfix(self, e):
        while True:
            at, tok = self.at, self.peek()
            if tok == "(":
                e = N("call", at, f=e, args=self.arguments())
                e.at = e.f.at
            elif tok == "[":
                self.pop()
                e = N("idx", at, e=e, i=self.initializer())
                self.need("]")
            elif tok in (".", "->"):
                self.pop()
                self.take("template")
                if self.peek() == "~":
                    reject(at, "an explicit destructor call is not supported")
                if self.take("operator"):
                    name = "operator" + self.operator_name()
                else:
                    name = self.ident()
                while self.peek() == "::":  # p->Base::method()
                    self.pop()
                    e = N("cast", at, how="base", type=Ty("?", (((name, None),), at)), e=e, arrow=tok == "->")
                    name = self.ident()
                args = self.type_args() if name in self.templates and self.take("<") else None
                e = N("mem", at, e=e, name=name, arrow=tok == "->", targs=args)
            elif tok in ("++", "--"):
                self.pop()
                e = N("post", at, op=tok, e=e)
            else:
                return e

    def operator_name(self):
        if self.take("("):
            self.need(")")
            return "()"
        if self.take("["):
            self.need("]")
            return "[]"
        if self.kind() == "IDENT":
            reject(self.at, "conversion operators are not supported")
        return self.pop()

    def primary(self):
        at, tok, kind = self.at, self.peek(), self.kind()
        raw = self.toks[self.i][0].text
        if kind == "STR":
            text = ""
            while self.kind() == "STR":
                text += self.text(self.toks[self.i][0].text)
                self.i += 1
            return N("str", at, value=text)
        if kind == "CHAR":
            self.i += 1
            value = self.text(raw)
            if len(value) != 1:
                reject(at, "unsupported character literal")
            return N("chr", at, value=ord(value))
        if kind in ("INT", "FLOAT", "NUM", "NUMBER"):
            self.i += 1
            return N("num", at, text=raw.replace("'", ""))
        if tok == "(":
            self.pop()
            e = self.full()
            self.need(")")
            return N("paren", at, e=e)
        if tok == "[":
            return self.lambda_()
        if tok in ("true", "false"):
            return N("bool", at, value=self.pop() == "true")
        if tok == "nullptr":
            self.pop()
            return N("null", at)
        if tok == "this":
            self.pop()
            return N("this", at)
        if tok in CASTS:
            how = self.pop()
            self.need("<")
            ty = self.type()
            self.need(">")
            self.need("(")
            e = self.full()
            self.need(")")
            return N("cast", at, how=how, type=ty, e=e)
        if self.type_start():
            saved = self.i, list(self.toks)
            ty = self.try_type()
            if ty is not None and ty.name not in ("ref", "ptr") and self.peek() in ("(", "{"):
                brace = self.peek() == "{"
                return N("make", at, type=ty, brace=brace, args=self.braces() if brace else self.arguments())
            self.i, self.toks = saved
        if tok == "__LINE__":
            self.pop()
            return N("num", at, text=at.split(":")[-2])
        outermost = self.take("::")
        path = []
        while True:
            if self.peek() == "operator":
                self.pop()
                path.append(("operator" + self.operator_name(), None))
                break
            name = self.ident()
            standard = path and path[0][0] == "std" or self.using_std
            args = None
            if self.peek() == "<" and (name in self.templates or (standard and name in STD_FUNCTION_TEMPLATES | STD_TYPES)):
                self.pop()
                args = self.type_args()
            path.append((name, args))
            if not self.take("::"):
                break
        return N("name", at, path=path, outermost=outermost)

    @staticmethod
    def text(raw):
        """A literal as bytes, one character each. The tokenizer has already resolved the escapes."""
        return raw.encode("utf-8").decode("latin-1")

    def lambda_(self):
        at = self.at
        self.need("[")
        default, captures = None, []
        while not self.take("]"):
            if self.peek() in ("=", "&") and self.peek(1) in (",", "]"):
                default = self.pop()
            elif self.take("this") or (self.peek() == "*" and reject(self.at, "capturing *this is not supported")):
                captures.append(("this", True, None))
            else:
                by_ref = self.take("&")
                name = self.ident()
                captures.append((name, by_ref, (self.pop(), self.initializer())[1] if self.peek() == "=" else self.braces() if self.peek() == "{" else None))
            self.take(",")
        params = self.parameters() if self.peek() == "(" else []
        mutable = False
        while self.peek() in ("mutable", "noexcept", "constexpr"):
            mutable |= self.pop() == "mutable"
        ret = self.type() if self.take("->") else None
        return N("lambda", at, default=default, captures=captures, params=params, mutable=mutable, ret=ret, body=self.block())

    # -- statements ------------------------------------------------------------------------------------------------

    def block(self):
        at, items = self.at, []
        self.need("{")
        while not self.take("}"):
            items.append(self.statement())
        return N("block", at, items=items)

    def statement(self):
        at, tok = self.at, self.peek()
        self.attributes()
        tok = self.peek()
        if tok == "{":
            return self.block()
        if tok == ";":
            self.pop()
            return N("block", at, items=[])
        if tok == "if":
            self.pop()
            if self.take("constexpr"):
                reject(at, "if constexpr is not supported")
            init, cond = self.condition()
            yes = self.statement()
            return N("if", at, init=init, cond=cond, yes=yes, no=self.statement() if self.take("else") else None)
        if tok == "while":
            self.pop()
            init, cond = self.condition()
            return N("while", at, cond=cond, body=self.statement())
        if tok == "do":
            self.pop()
            body = self.statement()
            self.need("while")
            self.need("(")
            cond = self.full()
            self.need(")")
            self.need(";")
            return N("do", at, cond=cond, body=body)
        if tok == "for":
            return self.for_()
        if tok == "switch":
            self.pop()
            init, cond = self.condition()
            return N("switch", at, init=init, cond=cond, sections=self.sections())
        if tok == "return":
            self.pop()
            e = None if self.peek() == ";" else self.initializer()
            self.need(";")
            return N("return", at, e=e)
        if tok in ("break", "continue"):
            self.pop()
            self.need(";")
            return N(tok, at)
        if tok == "try":
            self.pop()
            body, handlers = self.block(), []
            while self.take("catch"):
                self.need("(")
                if self.take("..."):
                    ty = name = None
                else:
                    ty = self.type()
                    name = self.pop() if self.kind() == "IDENT" else None
                self.need(")")
                handlers.append(N("handler", at, type=ty, name=name, body=self.block()))
            return N("try", at, body=body, handlers=handlers)
        if tok in ("goto", "asm", "static_assert", "using", "typedef", "struct", "class", "enum"):
            if tok in ("goto", "asm"):
                reject(at, f"{tok} is not supported")
            if not (tok in ("struct", "class", "enum") and self.peek(1) in self.types and self.peek(2) not in ("{", ":")):
                items = self.item(local=True)
                return N("local", at, items=items)
        decl = self.declaration()
        if decl is not None:
            self.need(";")
            return decl
        e = self.full()
        self.need(";")
        return N("expr", at, e=e)

    def attributes(self):
        while self.peek() == "[" and self.peek(1) == "[":
            while not (self.peek() == "]" and self.peek(1) == "]"):
                self.pop()
            self.pop(), self.pop()

    def condition(self):
        self.need("(")
        init, cond = None, self.declaration() or self.full()
        if self.take(";"):
            init, cond = cond if cond.kind == "vars" else N("expr", cond.at, e=cond), self.declaration() or self.full()
        self.need(")")
        return init, cond

    def sections(self):
        self.need("{")
        sections = []
        while not self.take("}"):
            at = self.at
            if self.peek() in ("case", "default"):
                label = None if self.pop() == "default" else self.expr()
                self.need(":")
                if sections and not sections[-1].body:
                    sections[-1].labels.append(label)
                else:
                    sections.append(N("section", at, labels=[label], body=[]))
            elif not sections:
                reject(at, "a statement before the first case is not supported")
            else:
                sections[-1].body.append(self.statement())
        return sections

    def for_(self):
        at = self.at
        self.need("for")
        self.need("(")
        init = None
        if not self.take(";"):
            init = self.declaration(ranged=True)
            if init is not None and self.take(":"):
                over = self.initializer()
                self.need(")")
                return N("each", at, var=init, over=over, body=self.statement())
            init = init or N("expr", self.at, e=self.full())
            self.need(";")
        cond = None if self.peek() == ";" else self.full()
        self.need(";")
        step = None if self.peek() == ")" else self.full()
        self.need(")")
        return N("for", at, init=init, cond=cond, step=step, body=self.statement())

    def declaration(self, ranged=False):
        """Local variables, or None when an expression comes next."""
        saved, at = (self.i, list(self.toks)), self.at
        static = constexpr = False
        while self.peek() in ("static", "constexpr", "register", "thread_local"):
            static |= self.peek() == "static"
            constexpr |= self.pop() == "constexpr"
        if not self.type_start():
            if static or constexpr:
                reject(at, "expected a declaration")
            return None
        base = self.try_base()
        if base is None:
            self.i, self.toks = saved
            return None
        ty = self.pointers(base)
        if pointer := self.function_pointer(ty):
            how, init = ("default", None) if self.peek() == ";" else self.variable_init()
            return N("vars", at, vars=[N("var", at, name=pointer[0], names=None, type=pointer[1], init=init, how=how, static=static)])
        if self.peek() == "[" and _is_auto(ty):
            self.pop()
            names = []
            while not self.take("]"):
                names.append(self.ident())
                self.take(",")
            var = N("var", at, name=None, names=names, type=ty, init=None, how="copy", static=False)
            if self.peek() != ":" or not ranged:
                var.init = self.variable_init()[1]
            return N("vars", at, vars=[var])
        if self.kind() != "IDENT" or self.peek(1) not in ("=", ";", "(", "{", "[", ",", ":", ")"):
            self.i, self.toks = saved
            return None
        if self.peek(1) == ")" and not ranged:
            self.i, self.toks = saved
            return None
        out = []
        while True:
            where, name = self.at, self.ident()
            full = self.arrays(ty)
            how, init = ("default", None) if self.peek() in (";", ",", ":", ")") else self.variable_init()
            if constexpr:
                full = Ty(full.name, full.args, True)
            out.append(N("var", where, name=name, names=None, type=full, init=init, how=how, static=static))
            if not self.take(","):
                return N("vars", at, vars=out)
            ty = self.pointers(base)

    def try_base(self):
        saved = self.i, list(self.toks)
        try:
            return self.type(declarators=False)
        except Unsupported as exc:
            if "not supported" in str(exc):
                raise
            self.i, self.toks = saved
            return None

    def function_pointer(self, ty):
        """``R (*name)(A, B)`` after ``R``: the name and its type."""
        if not (self.peek() == "(" and self.peek(1) == "*" and self.kind(2) == "IDENT" and self.peek(3) == ")" and self.peek(4) == "("):
            return None
        self.pop(), self.pop()
        name = self.ident()
        self.need(")")
        return name, Ty("fn", (ty, *(p.type for p in self.parameters())))

    def variable_init(self):
        if self.take("="):
            return "copy", self.initializer()
        if self.peek() == "{":
            return "brace", self.braces()
        if self.peek() == "(" and self.peek(1) == ")":
            reject(self.at, "a function declared inside a function is not supported")
        return "paren", self.arguments()

    # -- functions, classes and the top level ----------------------------------------------------------------------

    def parameters(self):
        params = []
        self.need("(")
        if self.peek() == "void" and self.peek(1) == ")":
            self.pop()
        while not self.take(")"):
            at = self.at
            if self.peek() == "...":
                reject(at, "variadic functions are not supported")
            ty = self.type()
            if self.peek() == "...":
                reject(at, "variadic templates are not supported")
            if self.peek() == "(" and self.peek(1) == "*":
                self.pop(), self.pop()
                name = self.ident()
                self.need(")")
                ty = Ty("fn", (ty, *(p.type for p in self.parameters())))
            else:
                name = self.pop() if self.kind() == "IDENT" else None
                array = self.arrays(ty)
                ty = Ty("ptr", (array.args[0],)) if array.name == "carray" else array
            params.append(N("param", at, name=name, type=ty, default=self.initializer() if self.take("=") else None))
            if not self.take(","):
                self.need(")")
                break
        return params

    def template_header(self):
        self.need("template")
        self.need("<")
        params = []
        if self.peek() == ">":
            reject(self.at, "template specialization is not supported")
        while not self.take(">"):
            at = self.at
            if self.peek() in ("typename", "class"):
                self.pop()
                if self.peek() == "...":
                    reject(at, "variadic templates are not supported")
                name = self.ident()
                self.types.add(name)
                params.append(N("tparam", at, name=name, value=False, default=self.type() if self.take("=") else None))
            else:
                self.type()
                name = self.ident()
                params.append(N("tparam", at, name=name, value=True, default=self.expr(8) if self.take("=") else None))
            self.take(",")
        return params

    def program(self):
        items = []
        while self.kind() != "EOF":
            items += self.item()
        return items

    def item(self, local=False):
        self.attributes()
        at, tok = self.at, self.peek()
        if tok == ";":
            self.pop()
            return []
        if tok == "namespace":
            self.pop()
            path = []
            while self.kind() == "IDENT":
                path.append(self.pop())
                self.take("::")
            if self.peek() == "=":
                reject(at, "a namespace alias is not supported")
            self.need("{")
            items = []
            while not self.take("}"):
                items += self.item()
            return [N("namespace", at, path=path, items=items)]
        if tok == "using":
            self.pop()
            if self.take("namespace"):
                name = self.pop()
                while self.take("::"):
                    name = self.pop()
                self.need(";")
                self.using_std |= name == "std"
                return [N("using", at, name=name)]
            if self.peek(1) == "=":
                name = self.pop()
                self.pop()
                ty = self.type()
                self.need(";")
                self.types.add(name)
                return [N("alias", at, name=name, type=ty)]
            path = [self.pop()]
            while self.take("::"):
                path.append(self.pop())
            self.need(";")
            if path[-1] in STD_TYPES:
                self.types.add(path[-1])
            return [N("usename", at, path=path)]
        if tok == "typedef":
            self.pop()
            ty = self.type()
            name = self.ident()
            ty = self.arrays(ty)
            self.need(";")
            self.types.add(name)
            return [N("alias", at, name=name, type=ty)]
        if tok == "static_assert":
            self.pop()
            self.arguments()
            self.need(";")
            return []
        if tok == "enum":
            return self.enum()
        template = self.template_header() if tok == "template" else None
        if self.peek() in ("struct", "class", "union") and (self.peek(2) in ("{", ":", ";", "final") or self.peek(1) == "{"):
            return self.class_(template) or []
        return self.member(template, None)

    def enum(self):
        at = self.at
        self.need("enum")
        scoped = self.take("class") or self.take("struct")
        name = self.pop() if self.kind() == "IDENT" else None
        base = self.type() if self.take(":") else None
        if name:
            self.types.add(name)
        if self.take(";"):
            return []
        self.need("{")
        members = []
        while not self.take("}"):
            where, member = self.at, self.ident()
            members.append(N("enumerator", where, name=member, value=self.assignment() if self.take("=") else None))
            self.take(",")
        return self.with_variables(N("enum", at, name=name, scoped=scoped, base=base, members=members), at)

    def with_variables(self, node, at):
        """``struct S { .. } a, b;``: the type, then the variables."""
        if self.take(";"):
            return [node]
        if not node.name:
            reject(at, "variables of a type without a name are not supported")
        base, out = Ty("?", (((node.name, None),), at)), [node]
        while True:
            ty, where, name = self.pointers(base), self.at, self.ident()
            full = self.arrays(ty)
            how, init = ("default", None) if self.peek() in (";", ",") else self.variable_init()
            out.append(N("var", where, name=name, names=None, type=full, init=init, how=how, static=not self.inside, flags=set(), scope=[], template=None))
            if not self.take(","):
                self.need(";")
                return out

    def class_(self, template):
        at, word = self.at, self.pop()
        if word == "union":
            reject(at, "unions are not supported")
        name = self.ident()
        self.types.add(name)
        if template is not None:
            self.templates.add(name)
        if self.take(";"):
            return None
        self.take("final")
        bases = []
        if self.take(":"):
            while True:
                access = "public" if word == "struct" else "private"
                while self.peek() in ("public", "private", "protected", "virtual"):
                    access = self.pop()
                if access == "virtual":
                    reject(at, "virtual inheritance is not supported")
                bases.append(self.type())
                if not self.take(","):
                    break
        self.need("{")
        node = N("class", at, name=name, template=template, bases=bases, members=[])
        # Types named later in the class can be used by the bodies before them.
        depth, i = 0, 0
        while depth >= 0:
            text = self.peek(i)
            if self.kind(i) == "EOF":
                reject(at, "unterminated class")
            depth += (text == "{") - (text == "}")
            if depth == 0 and text in ("struct", "class", "enum"):
                j = i + 1 + (self.peek(i + 1) == "class")
                if self.kind(j) == "IDENT":
                    self.types.add(self.peek(j))
            if depth == 0 and text == "using" and self.peek(i + 2) == "=":
                self.types.add(self.peek(i + 1))
            i += 1
        self.inside += 1
        while not self.take("}"):
            if self.peek() in ("public", "private", "protected") and self.peek(1) == ":":
                self.pop(), self.pop()
                continue
            self.attributes()
            if self.peek() in ("struct", "class", "enum", "using", "typedef", "static_assert", ";"):
                node.members += self.item()
                continue
            inner = self.template_header() if self.peek() == "template" else None
            node.members += self.member(inner, name)
        self.inside -= 1
        return self.with_variables(node, at)

    def member(self, template, owner):
        """A function or variables, at file scope (``owner`` None) or in a class."""
        at, flags = self.at, set()
        while self.peek() in SPECIFIERS:
            flags.add(self.pop())
            self.attributes()
        if "friend" in flags and self.peek() in ("class", "struct"):
            while not self.take(";"):
                self.pop()
            return []
        node = dict(template=template, flags=flags, scope=[])
        if self.peek() == "~" or (owner and self.peek() == owner and self.peek(1) == "("):
            dtor = self.take("~")
            self.pop()
            return [self.function(at, "~" if dtor else "()", None, node)]
        # Foo::Foo(..), Foo<T>::~Foo() outside the class
        saved = self.i, list(self.toks)
        if owner is None and self.peek() in self.types:
            name = self.pop()
            args = self.type_args() if self.peek() == "<" and self.take("<") else None
            if self.peek() == "::" and (self.peek(1) == "~" or self.peek(1) == name):
                self.pop()
                dtor = self.take("~")
                self.pop()
                node["scope"] = [(name, args)]
                return [self.function(at, "~" if dtor else "()", None, node)]
            self.i, self.toks = saved
        if self.peek() == "operator":
            self.pop()
            reject(at, "conversion operators are not supported")
        base = self.type(declarators=False)
        ty = self.pointers(base)
        while self.kind() == "IDENT" and (self.peek(1) == "::" or (self.peek() in self.templates and self.peek(1) == "<")):
            name = self.pop()
            node["scope"].append((name, self.type_args() if self.take("<") else None))
            self.need("::")
        if self.take("operator"):
            return [self.function(at, "operator" + self.operator_name(), ty, node)]
        if pointer := self.function_pointer(ty):
            name, ty = pointer
        else:
            name = self.ident()
        if self.peek() == "(" and self.parameters_follow():
            if template is not None and not node["scope"]:
                self.templates.add(name)
            return [self.function(at, name, ty, node)]
        out = []
        while True:
            full = self.arrays(ty)
            if self.peek() == ":":
                reject(at, "bit fields are not supported")
            how, init = ("default", None) if self.peek() in (";", ",") else self.variable_init()
            if "constexpr" in flags:
                full = Ty(full.name, full.args, True)
            out.append(N("var", at, name=name, names=None, type=full, init=init, how=how, static="static" in flags or owner is None,
                         flags=flags, scope=node["scope"], template=template))
            if not self.take(","):
                break
            ty, name = self.pointers(base), self.ident()
        self.need(";")
        return out

    def parameters_follow(self):
        saved = self.i, list(self.toks)
        self.pop()
        ok = self.peek() == ")" or (self.type_start() and self.try_type() is not None and (
            self.peek() in (",", ")", "=", "[", "...") or self.kind() == "IDENT" or (self.peek() == "(" and self.peek(1) == "*")))
        self.i, self.toks = saved
        return ok

    def function(self, at, name, ret, parts):
        params = self.parameters()
        const = pure = False
        gone = None
        flags = parts["flags"]
        while True:
            if self.take("const"):
                const = True
            elif self.peek() in ("override", "final"):
                flags.add(self.pop())
            elif self.take("noexcept"):
                if self.peek() == "(":
                    self.arguments()
            elif self.peek() in ("&", "&&"):
                reject(self.at, "ref-qualified member functions are not supported")
            else:
                break
        if self.take("->"):
            ret = self.type()
        inits, body = [], None
        if self.take(":"):
            while True:
                where, member = self.at, self.ident()
                while self.take("::"):
                    member = self.ident()
                args = self.type_args() if self.peek() == "<" and self.take("<") else None
                brace = self.peek() == "{"
                inits.append(N("meminit", where, name=member, targs=args, args=self.braces() if brace else self.arguments(), brace=brace))
                if not self.take(","):
                    break
        if self.peek() == "{":
            body = self.block()
        elif self.take("="):
            word = self.pop()
            if word == "0":
                pure = True
            else:
                gone = word
            self.need(";")
        elif self.peek() == "try":
            reject(self.at, "a function try block is not supported")
        else:
            self.need(";")
        return N("func", at, name=name, ret=ret, params=params, const=const, pure=pure, gone=gone, inits=inits, body=body, **parts)


def _is_auto(ty):
    while ty.name in ("ref", "rref"):
        ty = ty.args[0]
    return ty.name == "auto"


def _builtin(words, at):
    kinds = set(words)
    if kinds & {"wchar_t"}:
        reject(at, "wchar_t is not supported")
    if kinds & {"void", "bool", "float", "auto"}:
        return words[0]
    unsigned = "unsigned" in kinds
    if "double" in kinds:
        if "long" in kinds:
            reject(at, "long double is not supported")
        return "double"
    if "char" in kinds:
        return "uchar" if unsigned else "schar" if "signed" in kinds else "char"
    if "short" in kinds:
        return "ushort" if unsigned else "short"
    size = {0: "int", 1: "long", 2: "llong"}[words.count("long")]
    return "u" + size if unsigned else size


def parse(paths, include_dirs=None):
    paths = [Path(p) for p in paths]
    units = [p for p in paths if p.suffix.lower() not in (".h", ".hh", ".hpp", ".hxx")]
    return Parser(read_tokens(units, include_dirs or list(dict.fromkeys(p.parent for p in paths)))).program()
