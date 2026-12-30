"""Real-world C & C++ -> UIR frontend."""
from __future__ import annotations

import pathlib
import re

from universal_migrator.uir.classes import POINTER
from universal_migrator.uir.frontends.brace_base import BraceBaseParser
from universal_migrator.uir.frontends.brace_tokens import tokenize
from universal_migrator.uir.frontends.c_preproc import CPreprocessor
from universal_migrator.uir.maps import key_order
from universal_migrator.uir.nodes import (
    T_ANY,
    T_BOOL,
    T_BYTES,
    T_CHAR,
    T_F64,
    T_I32,
    T_I64,
    T_STR,
    T_U8,
    T_U16,
    T_U32,
    T_U64,
    T_VOID,
    Assign,
    AugAssign,
    Binary,
    Call,
    Cast,
    Decl,
    DoWhile,
    ExprStmt,
    FieldAccess,
    ForEach,
    ForRange,
    If,
    Index,
    Intrinsic,
    ListLit,
    Lit,
    MethodCall,
    NewStruct,
    Print,
    Return,
    StaticCall,
    Switch,
    TryCatch,
    UIRConst,
    UIREnum,
    UIRExpr,
    UIRField,
    UIRFunc,
    UIRModule,
    UIRParam,
    UIRStmt,
    UIRStruct,
    UIRType,
    Unary,
    Var,
    While,
    t_dict,
    t_list,
    t_struct,
)
from universal_migrator.uir.pointers import settle_pointers
from universal_migrator.uir.sequences import QUEUE, STACK, ends

_PRINTF_SPEC_RE = re.compile(r"%%|%[-+0 #]*(?:\*|\d*)(?:\.(?:\*|\d+))?(?:ll|hh|[hljzt])?[diuoxXfFeEgGaAcs]")

_C_INT_WORDS = frozenset({"signed", "unsigned", "short", "long", "int", "char", "const", "volatile", "inline", "static", "extern", "constexpr", "register", "struct", "enum", "class"})

_MEMBER_TYPES = {"size_type": T_U64, "difference_type": T_I64, "off_type": T_I64}

_C_STDLIB_MATH = frozenset({
    "sqrt", "pow", "exp", "log", "log2", "log10", "sin", "cos", "tan",
    "asin", "acos", "atan", "atan2", "sinh", "cosh", "tanh",
    "floor", "ceil", "round", "fabs", "fmod", "isnan", "isinf",
})

T_SCHAR, T_SHORT = UIRType("i32", bits=8), UIRType("i32", bits=16)
_C_SIMPLE_TYPES: dict[str, UIRType] = {
    "void": T_VOID,
    "bool": T_BOOL,
    "_Bool": T_BOOL,
    "double": T_F64,
    "float": t_struct("float"),
    "int8_t": T_SCHAR,
    "int16_t": T_SHORT,
    "int32_t": T_I32,
    "int64_t": T_I64,
    "ssize_t": T_I64,
    "ptrdiff_t": T_I64,
    "uint8_t": T_U8,
    "BYTE": T_U8,
    "byte": T_U8,
    "uint16_t": T_U16,
    "uint32_t": T_U32,
    "WORD": T_U32,
    "DWORD": T_U32,
    "uint64_t": T_U64,
    "size_t": T_U64,
    "auto": T_ANY,
    "string": T_STR,
    "string_view": T_STR,
}

_C_TYPE_QUALIFIERS = frozenset({
    "const", "volatile", "restrict", "__restrict", "__restrict__",
    "constexpr", "inline", "__inline", "__inline__", "__forceinline",
    "static", "extern", "typename", "struct", "enum", "class", "mutable",
    "virtual", "explicit", "friend", "thread_local", "register",
})


class CCppFrontend(BraceBaseParser):
    def __init__(self, text: str, lang: str = "c", module_name: str = "module",
                 include_dirs: list[pathlib.Path] | None = None,
                 defines: dict[str, str] | None = None,
                 current_file: pathlib.Path | None = None, *, read_include=None, linked=False,
                 long_bytes: int = 8) -> None:
        pp = CPreprocessor(include_dirs=include_dirs, defines=defines, is_cpp=(lang == "cpp"),
                           emit_includes=(lang != "cpp" or linked), read_include=read_include)
        pp.keep_lines = True
        expanded = pp.process(text, current_file=current_file)
        tokens = tokenize(expanded, lang=lang)
        super().__init__(tokens, lang)
        self.module_name = module_name
        self.long_bytes = long_bytes
        self.static_method_names: set[tuple[str, str]] = set()
        self.enumerators: dict[str, int] = {}
        self.enum_types: dict[str, UIRType] = {}

    def _skip_cpp_attrs(self) -> None:
        while True:
            tok = self.peek()
            if tok in ("__attribute__", "__attribute", "__declspec"):
                self.pop()
                if self.peek() == "(":
                    self.skip_balanced("(", ")")
            elif tok == "[" and self.peek(1) == "[":
                self.pop(); self.pop()
                depth = 2
                while depth > 0 and self.peek_kind() != "EOF":
                    t = self.pop().text
                    if t == "[": depth += 1
                    elif t == "]": depth -= 1
            else:
                break

    def _qualified_type(self, name: str) -> UIRType:
        """The type that the last word of ``A::B`` or ``A<T>`` names. One the program does not define is unknown, not an integer."""
        if name in self.enum_names:
            return self.enum_types.get(name, T_I64)
        return _MEMBER_TYPES.get(name) or t_struct(name)

    def try_parse_type(self) -> UIRType | None:
        saved = self.i
        # Skip qualifiers & attributes
        while True:
            self._skip_cpp_attrs()
            if self.peek() in _C_TYPE_QUALIFIERS:
                self.pop()
            else:
                break
        if self.peek() == "std" and self.peek(1) == "::":
            self.pop()
            self.pop()
        tok = self.peek()
        ty: UIRType | None = _C_SIMPLE_TYPES.get(tok)
        if ty is not None:
            self.pop()
        elif tok in ("vector", "array", "deque", "list", "span", "queue", "stack") and self.peek(1) == "<":
            self.pop()
            saved_a = self.i
            self.pop()  # '<'
            et = self.try_parse_type()
            if et is None or self.peek() != ">":
                self.i = saved_a
                self.skip_angles()
                et = et or T_I64
            else:
                self.pop()  # '>'
            ty = ends(et, QUEUE if tok == "queue" else STACK) if tok in ("queue", "stack") else T_BYTES if et == T_U8 else t_list(et)
        elif tok in ("map", "unordered_map") and self.peek(1) == "<":
            self.pop()
            saved_a = self.i
            self.pop()
            kt = self.try_parse_type() or T_STR
            if self.take(","):
                vt = self.try_parse_type() or T_I64
            else:
                vt = T_I64
            if self.peek() != ">":
                self.i = saved_a
                self.skip_angles()
            else:
                self.pop()
            ty = t_dict(kt, vt)
        elif tok in ("shared_ptr", "unique_ptr") and self.peek(1) == "<" and self.peek(2) in self.struct_names and self.peek(3) in (">", ">>"):
            # Both hold the object itself, as every variable of a class does in the targets.
            self.pop(); self.pop()
            ty = UIRType("struct", name=self.pop().text, bits=POINTER)
            self.take(">")   # a ">>" closes the type around it too, which skips to it
            self.smart = True
        elif tok in ("shared_ptr", "unique_ptr", "weak_ptr", "optional", "set", "unordered_set", "pair", "tuple", "initializer_list") and self.peek(1) == "<":
            self.pop()
            self.skip_angles()
            ty = T_ANY
        elif tok in ("unsigned", "signed", "short", "long", "int", "char"):
            words = []
            while self.peek() in ("unsigned", "signed", "short", "long", "int", "char"):
                words.append(self.pop().text)
            if "char" in words:
                ty = T_U8 if "unsigned" in words else T_SCHAR
            elif "short" in words:
                ty = T_U16 if "unsigned" in words else T_SHORT
            elif "unsigned" in words:
                is_wide = words.count("long") >= 2 or ("long" in words and self.long_bytes >= 8)
                ty = T_U64 if is_wide else T_U32
            elif words.count("long") >= 2 or ("long" in words and self.long_bytes >= 8):
                ty = T_I64
            else:
                ty = T_I32
        elif tok in self.typedefs:
            self.pop(); ty = self.typedefs[tok]
            if self.lang == "cpp" and self.peek() == "<":
                self.skip_angles()
        elif self.lang == "c" and tok in self.enum_types and self.i and self.tokens[self.i - 1].text == "enum":
            self.pop(); ty = self.enum_types[tok]
        elif tok in self.struct_names:
            self.pop(); ty = t_struct(tok)
            if self.lang == "cpp" and self.peek() == "<":
                self.skip_angles()
        elif tok in self.enum_names:
            self.pop(); ty = self.enum_types.get(tok, T_I64)
        elif self.lang == "cpp" and tok == "decltype" and self.peek(1) == "(":
            self.pop()
            self.skip_balanced("(", ")")
            ty = T_ANY
        elif self.lang == "cpp" and self.peek_kind() == "IDENT" and self.peek(1) in ("::", "<", "..."):
            # C++ qualified type like std::string::size_type, or unknown template/pack type Foo<T> / Args...
            last_seg = self.pop().text
            if self.peek() == "<":
                self.skip_angles()
            while self.take("::") and self.peek_kind() == "IDENT":
                last_seg = self.pop().text
                if self.peek() == "<":
                    self.skip_angles()
            ty = self._qualified_type(last_seg)
        else:
            self.i = saved
            return None

        # Trailing C++ nested type like std::string::size_type or QrCode::Ecc
        if self.lang == "cpp" and self.peek() == "::":
            # Only consume ::IDENT if not followed by '(' (which is an out-of-line method name Class::method!)
            while self.peek() == "::" and self.peek_kind(1) == "IDENT" and self.peek(2) != "(":
                self.pop()
                seg = self.pop().text
                if self.peek() == "<":
                    self.skip_angles()
                ty = self._qualified_type(seg)

        # Trailing const / pointers / references / unnamed function-pointer cast (*)(...)
        if self.peek() == "(" and self.peek(1) == "*":
            saved_fp = self.i
            self.pop(); self.pop()
            while self.peek() in ("*", "const", "volatile", "restrict", "__restrict", "__restrict__"):
                self.pop()
            if self.take(")") and self.peek() == "(":
                self.skip_balanced("(", ")")
                return T_ANY
            self.i = saved_fp
        is_ptr = False
        while self.peek() in ("const", "volatile", "restrict", "__restrict", "__restrict__", "*", "&", "&&"):
            if self.peek() == "*":
                is_ptr = True
            self.pop()
        while self.peek() == "[" and self.peek(1) == "]":
            self.pop(); self.pop()
            ty = T_BYTES if ty == T_U8 else t_list(ty)
        if self.lang == "cpp":
            self.take("...")
        if is_ptr:
            if ty == T_I32 or ty == T_CHAR:
                # char* -> str
                if any(self.tokens[k].text == "char" for k in range(saved, self.i)):
                    return T_STR
            if ty == T_U8:
                return T_BYTES
            if ty in (T_I32, T_I64, T_U32, T_U64, T_F64):
                return t_list(ty)
        return ty

    def parse(self) -> UIRModule:
        mod = UIRModule(name=self.module_name, source_lang=self.lang, key_order=key_order(self.lang, {t.text for t in self.tokens}) if self.lang == "cpp" else "")
        self._namespace_members: set[tuple[str, str]] = set()
        self.readers: dict[str, tuple[str, str]] = {}   # streams that are read word by word
        self.structs = mod.structs
        self._parse_top_items(mod)
        settle_pointers(mod)
        if self.lang == "c" and mod.enums:
            self._bind_enumerators(mod)
        if self._namespace_members:
            from collections import Counter

            from universal_migrator.uir.closure import rewrite_children

            counts = Counter(fn.name for fn in mod.functions)
            def bind(node):
                node = rewrite_children(node, bind)
                if isinstance(node, StaticCall) and (node.owner, node.method) in self._namespace_members:
                    if counts[node.method] != 1:
                        raise ValueError(f"ambiguous C++ namespace function: {node.owner}::{node.method}")
                    return Call(node.method, node.args)
                return node

            bind(mod)
        return mod

    def _parse_template_header(self) -> None:
        self.need("template")
        if self.peek() != "<":
            return
        self.pop()
        depth = 1
        while depth > 0 and self.peek_kind() != "EOF":
            t = self.pop().text
            if t == "<":
                depth += 1
            elif t == ">":
                depth -= 1
            elif depth == 1 and t in ("typename", "class"):
                self.take("...")
                if self.peek_kind() == "IDENT" and self.peek() not in ("=", ",", ">"):
                    self.typedefs[self.pop().text] = T_ANY

    def _parse_top_items(self, mod: UIRModule, end_tok: str = "<eof>") -> None:
        while self.peek() != end_tok and self.peek_kind() != "EOF":
            self._skip_cpp_attrs()
            tok = self.peek()
            if tok == ";":
                self.pop(); continue
            if tok == "extern" and self.peek_kind(1) == "STR":
                # extern "C" { ... }
                self.pop(); self.pop()
                if self.take("{"):
                    self._parse_top_items(mod, end_tok="}")
                    self.take("}")
                continue
            if tok == "using":
                self.pop()
                if self.peek_kind() == "IDENT" and self.peek(1) == "=":
                    alias = self.pop().text
                    self.pop()
                    ty = self.try_parse_type() or T_ANY
                    self.typedefs[alias] = ty
                while self.peek() != ";" and self.peek_kind() != "EOF":
                    self.pop()
                self.take(";"); continue
            if tok == "namespace":
                self.pop()
                path = []
                while self.peek_kind() == "IDENT":
                    path.append(self.pop().text)
                    if not self.take("::"):
                        break
                if self.take("{"):
                    start = len(mod.functions)
                    self._parse_top_items(mod, end_tok="}")
                    self.take("}")
                    if len(path) == 1 and end_tok == "<eof>":
                        self._namespace_members.update((path[0], f.name) for f in mod.functions[start:])
                continue
            if tok == "template":
                self._parse_template_header()
                continue
            if tok == "typedef":
                self._parse_typedef(mod)
                continue
            if tok == "enum":
                self._parse_enum(mod)
                continue
            if tok in ("struct", "class"):
                # Forward decl `class Foo;` or definition `class Foo [final] [: Base] {`
                if self.peek_kind(1) == "IDENT" and self.peek(2) == ";":
                    self.pop()
                    self.struct_names.add(self.pop().text)
                    self.pop()
                    continue
                if self.peek(1) == "{" or (
                    self.peek_kind(1) == "IDENT" and (
                        self.peek(2) in ("{", ":", "<") or
                        (self.peek(2) == "final" and self.peek(3) in ("{", ":"))
                    )
                ):
                    self._parse_struct(mod)
                    continue
            # Function or global constant/variable
            self._parse_func_or_global(mod)

    def _parse_typedef(self, mod: UIRModule) -> None:
        self.need("typedef")
        if self.peek() in ("struct", "union"):
            self.pop()
            tag = self.pop().text if self.peek_kind() == "IDENT" else ""
            if self.peek() == "{":
                fields = self._parse_struct_fields()
                alias = self.pop().text if self.peek_kind() == "IDENT" else tag
                while self.peek() != ";" and self.peek_kind() != "EOF":
                    self.pop()
                self.take(";")
                if alias:
                    self.struct_names.add(alias)
                    mod.structs.append(UIRStruct(name=alias, fields=fields))
                return
            if tag:
                self.struct_names.add(tag)
            while self.peek() in ("*", "const"):
                self.pop()
            if self.peek_kind() == "IDENT":
                alias = self.pop().text
                self.struct_names.add(alias)
                self.typedefs[alias] = t_struct(tag or alias)
            while self.peek() != ";" and self.peek_kind() != "EOF":
                self.pop()
            self.take(";")
            return
        if self.peek() == "enum":
            self.pop()
            tag = self.pop().text if self.peek_kind() == "IDENT" else ""
            if self.peek() == "{":
                variants = self._parse_enum_body()
                alias = self.pop().text if self.peek_kind() == "IDENT" else tag
                self.take(";")
                if alias:
                    self.enum_names |= {alias, tag} - {""}
                    if self.lang == "c":
                        self.enum_types[alias] = self.enum_types[tag] = self._enum_type(variants)
                    mod.enums.append(UIREnum(name=alias, variants=variants))
                return
            if tag:
                self.enum_names.add(tag)
            if self.peek_kind() == "IDENT":
                alias = self.pop().text
                self.enum_names.add(alias)
                self.typedefs[alias] = self.enum_types.get(tag, T_I64)
            while self.peek() != ";" and self.peek_kind() != "EOF":
                self.pop()
            self.take(";")
            return
        ty = self.try_parse_type()
        # Handle function pointer typedef: typedef ret (*alias)(params);
        if ty is not None and self.peek() == "(" and self.peek(1) == "*":
            self.pop(); self.pop()
            if self.peek_kind() == "IDENT":
                self.typedefs[self.pop().text] = T_ANY
            while self.peek() != ";" and self.peek_kind() != "EOF":
                self.pop()
            self.take(";"); return
        if ty is not None and self.peek_kind() == "IDENT":
            alias = self.pop().text
            self.typedefs[alias] = ty
        while self.peek() != ";" and self.peek_kind() != "EOF":
            self.pop()
        self.take(";")

    def _enum_number(self, e: UIRExpr) -> int | None:
        if isinstance(e, Lit) and isinstance(e.value, int):
            return int(e.value)
        if isinstance(e, Var):
            return self.enumerators.get(e.name)
        if isinstance(e, Unary) and (of := self._enum_number(e.operand)) is not None:
            return {"-": -of, "+": of, "~": ~of}.get(e.op)
        if isinstance(e, Binary):
            left, right = self._enum_number(e.left), self._enum_number(e.right)
            if left is not None and right is not None:
                if e.op == "<<":
                    return left << right if 0 <= right < 31 else None
                return {"+": left + right, "-": left - right, "*": left * right, "|": left | right, "&": left & right}.get(e.op)
        return None

    def _enum_type(self, variants: list[tuple[str, int]]) -> UIRType:
        """gcc keeps an enum of C as an unsigned int, unless it has a negative value."""
        if any(not -(1 << 31) <= v < 1 << 31 for _, v in variants):
            raise ValueError(f"{self.lang} line {self.cur().line}: an enum value of more than 32 bits")
        return T_I32 if any(v < 0 for _, v in variants) else T_U32

    def _bind_enumerators(self, mod: UIRModule) -> None:
        """C uses the names of an enum on their own. They are ints, unless something nearer has the name."""
        from universal_migrator.uir.closed import _locals, _rewrite, walk

        taken = {f.name for f in mod.functions} | {s.name for s in mod.structs} | {c.name for c in mod.constants}
        for part in (mod.functions, mod.main_body):
            taken |= {n.name for n in walk(part) if isinstance(n, (Var, Decl, UIRParam))}
        owner: dict[str, str] = {}
        for enum in mod.enums:
            while enum.name in taken or enum.name in owner:   # C keeps the names of enums apart from those of variables
                enum.name += "Enum"
            taken.add(enum.name)
            owner |= {name: enum.name for name, _ in enum.variants}

        def bind(part, local):
            def constant(e):
                return isinstance(e, FieldAccess) and isinstance(e.receiver, Var) and owner.get(e.field_name) == e.receiver.name

            def change(node):
                if isinstance(node, Var) and node.name in owner and node.name not in local:
                    return FieldAccess(Var(owner[node.name]), node.name)
                if isinstance(node, Binary) and node.op not in ("==", "!="):
                    node.left, node.right = (Cast(e, T_I32) if constant(e) else e for e in (node.left, node.right))
                if isinstance(node, MethodCall) and node.method == "format to" and constant(node.receiver):
                    node.receiver = Cast(node.receiver, T_I32)
                return node

            _rewrite(part, change)

        bind(mod.constants, set())
        bind(mod.main_body, _locals(None, mod.main_body))
        for func in mod.functions:
            bind(func.body, _locals(func, func.body))

    def _parse_enum_body(self) -> list[tuple[str, int]]:
        self.need("{")
        variants: list[tuple[str, int]] = []
        val = 0
        while not self.take("}") and self.peek_kind() != "EOF":
            if self.peek_kind() == "IDENT":
                name = self.pop().text
                if self.take("="):
                    given = self._enum_number(self.parse_expr())
                    if given is None:
                        raise ValueError(f"{self.lang} line {self.cur().line}: the value of {name} is not a plain whole number")
                    val = given
                variants.append((name, val))
                self.enumerators[name] = val
                val += 1
            if not self.take(","):
                if self.peek() != "}":
                    self.pop()
        return variants

    def _parse_enum(self, mod: UIRModule) -> None:
        self.need("enum")
        self.take("class")
        name = self.pop().text if self.peek_kind() == "IDENT" else f"Enum_{self.i}"
        if self.peek() == "{":
            variants = self._parse_enum_body()
            self.enum_names.add(name)
            if self.lang == "c":
                self.enum_types[name] = self._enum_type(variants)
            mod.enums.append(UIREnum(name=name, variants=variants))
        self.take(";")

    def _parse_struct_fields(self) -> list[UIRField]:
        self.need("{")
        fields: list[UIRField] = []
        while not self.take("}") and self.peek_kind() != "EOF":
            if self.peek() in ("public", "private", "protected") and self.peek(1) == ":":
                self.pop(); self.pop(); continue
            ty = self.try_parse_type()
            if ty is None:
                self.pop(); continue
            if self.peek_kind() == "IDENT":
                fname = self.pop().text
                base, length, from_ = ty, None, self.i
                while True:
                    if self.take("["):
                        if self.peek_kind() in ("INT", "NUMBER") and self.peek(1) == "]":
                            raw_len = self.peek().rstrip("uUlL")
                            try:
                                parsed_len = int(raw_len, 0)
                                if parsed_len >= 0:
                                    length = parsed_len
                            except ValueError:
                                pass
                        elif self.peek(1) == "]" and self.peek() in getattr(self, "enumerators", {}):
                            length = self.enumerators[self.peek()]
                        while self.peek() != "]" and self.peek_kind() != "EOF":
                            if self.peek() == "[":
                                self.skip_balanced("[", "]")
                            else:
                                self.pop()
                        self.take("]")
                        ty = T_BYTES if ty == T_U8 else t_list(ty)
                    dv = self.parse_expr() if self.take("=") else None
                    fields.append(UIRField(fname, ty, dv))
                    if length is not None and self.peek() != "[":
                        fields[-1].length = length
                    if self.peek() != "," or self.tokens[from_ - 2].text == "*" or self.peek_kind(1) != "IDENT":   # int w, h;
                        break
                    self.pop()
                    fname, ty, length = self.pop().text, base, None
            while self.peek() not in (";", "}") and self.peek_kind() != "EOF":
                self.pop()
            self.take(";")
        return fields

    def _skip_cpp_method_tail(self) -> None:
        while self.peek() in ("const", "noexcept", "override", "final", "volatile", "&", "&&"):
            self.pop()
            if self.peek() == "(" and self.tokens[self.i - 1].text == "noexcept":
                self.skip_balanced("(", ")")
        if self.take("->"):
            self.try_parse_type()
        if self.peek() == "=" and self.peek(1) in ("0", "default", "delete"):
            self.pop(); self.pop()

    def _parse_struct(self, mod: UIRModule) -> None:
        self.pop()  # struct/class
        self._skip_cpp_attrs()
        name = self.pop().text if self.peek_kind() == "IDENT" else f"Struct_{self.i}"
        self.struct_names.add(name)
        if self.lang == "cpp" and self.peek() in ("<", "<<"):
            self.skip_angles()
        self.take("final")
        bases: list[str] = []
        if self.take(":"):
            last = None
            while self.peek() not in ("{", ";") and self.peek_kind() != "EOF":
                if self.peek() in ("<", "<<"):
                    self.skip_angles()
                    last = f"{last}<>"
                elif self.peek() == "(":
                    self.skip_balanced("(", ")")
                elif (tok := self.pop()).text == "," and last:
                    bases.append(last)
                    last = None
                elif tok.text == "virtual":
                    last = "virtual"
                    bases.append(last)
                elif tok.kind == "IDENT" and tok.text not in ("public", "private", "protected"):
                    last = tok.text
            bases += [last] if last else []
        if not self.take("{"):
            self.take(";"); return
        fields: list[UIRField] = []
        methods: list[UIRFunc] = []
        static_methods: list[UIRFunc] = []
        constants: list[UIRConst] = []
        set_first: list[tuple[list[UIRStmt], dict[str, UIRExpr], list[UIRStmt]]] = []
        while not self.take("}") and self.peek_kind() != "EOF":
            self._skip_cpp_attrs()
            if self.peek() in ("public", "private", "protected") and self.peek(1) == ":":
                self.pop(); self.pop(); continue
            if self.peek() == ";":
                self.pop(); continue
            if self.peek() == "template":
                self._parse_template_header(); continue
            if self.peek() == "friend":
                while self.peek() not in (";", "{", "}") and self.peek_kind() != "EOF":
                    self.pop()
                if self.peek() == "{":
                    self.skip_balanced("{", "}")
                else:
                    self.take(";")
                continue
            if self.peek() == "using":
                self.pop()
                if self.peek_kind() == "IDENT" and self.peek(1) == "=":
                    alias = self.pop().text
                    self.pop()
                    self.typedefs[alias] = self.try_parse_type() or T_ANY
                while self.peek() != ";" and self.peek_kind() != "EOF":
                    self.pop()
                self.take(";"); continue
            if self.peek() == "typedef":
                self._parse_typedef(mod); continue
            if self.peek() == "enum" and "{" in (self.peek(1), self.peek(2), self.peek(3)):
                self._parse_enum(mod); continue
            if self.peek() in ("struct", "class") and (
                self.peek(1) == "{" or (
                    self.peek_kind(1) == "IDENT" and (
                        self.peek(2) in ("{", ":", ";", "<") or
                        (self.peek(2) == "final" and self.peek(3) in ("{", ":"))
                    )
                )
            ):
                if self.peek_kind(1) == "IDENT" and self.peek(2) == ";":
                    self.pop(); self.struct_names.add(self.pop().text); self.pop()
                else:
                    self._parse_struct(mod)
                continue
            if self.peek() in ("virtual", "explicit", "inline"):
                # handled below, but check destructor `virtual ~Name()`
                if self.peek(1) == "~" and self.peek(2) == name:
                    self.pop()
            if self.peek() == "~" and self.peek(1) == name:
                start = self.i
                self.pop(); self.pop()
                if self.take("(") and self.take(")"):
                    while self.peek() in ("noexcept", "override", "final"):
                        self.pop()
                    if self.peek() == "=" and self.peek(1) == "default" and self.peek(2) == ";":
                        self.pop(); self.pop(); self.pop(); continue
                    if self.peek() == "{" and self.peek(1) == "}":
                        self.pop(); self.pop(); continue
                self.i = start
                raise ValueError(f"unsupported C++ destructor for {name}: cleanup effects require lowering")
            # Constructor (possibly with explicit/inline/constexpr)
            saved_ctor = self.i
            while self.peek() in ("explicit", "inline", "constexpr"):
                self.pop()
            if self.peek() == name and self.peek(1) == "(":
                self.pop()
                params = self._parse_params()
                self._skip_cpp_method_tail()
                begins: dict[str, UIRExpr] = {}
                ups: list[UIRStmt] = []
                if self.take(":"):
                    while True:
                        member = self.pop().text
                        while self.take("::"):
                            member = self.pop().text
                        if self.peek() in ("<", "<<"):
                            self.skip_angles()
                        if self.peek() == "{":
                            given = self.parse_brace_init().items
                        elif self.peek() == "(":
                            given = self.parse_arg_list()
                        else:
                            given = []
                        if member in bases or member == name:
                            if member == name:
                                given = [self.unparsed("a constructor that calls another")]
                            ups.append(ExprStmt(Call("super", given)))
                            if not self.take(","):
                                break
                            continue
                        begins[member] = given[0] if len(given) == 1 else self.unparsed(f"initializer of {member}")
                        if not self.take(","):
                            break
                if self.peek() == "{":
                    body = self.parse_block()
                    # C++ sets the members in the order the class declares them, whatever the list says.
                    set_first.append((body, begins, ups))
                    methods.append(UIRFunc(name=name, params=params, return_ty=T_VOID, body=body, is_ctor=True))
                else:
                    self.take(";")
                continue
            # Conversion operator: [explicit] operator Type() const { ... }
            if self.peek() == "operator":
                while self.peek() not in ("{", ";", "}") and self.peek_kind() != "EOF":
                    self.pop()
                if self.peek() == "{":
                    self.skip_balanced("{", "}")
                else:
                    self.take(";")
                continue
            self.i = saved_ctor
            is_static = virtual = False
            while self.peek() in ("static", "virtual", "explicit", "inline", "constexpr", "mutable"):
                if self.peek() == "static":
                    is_static = True
                virtual |= self.pop().text == "virtual"
            ty = self.try_parse_type()
            if ty is None:
                self.pop(); continue
            # Overloaded operator: Ret operator=(...) / operator[](...) / operator()(...)
            if self.peek() == "operator":
                self.pop()
                while self.peek() not in ("{", ";", "}") and self.peek_kind() != "EOF":
                    if self.peek() == "(":
                        self.skip_balanced("(", ")")
                    else:
                        self.pop()
                if self.peek() == "{":
                    self.skip_balanced("{", "}")
                else:
                    self.take(";")
                continue
            if self.peek_kind() != "IDENT":
                while self.peek() not in (";", "}") and self.peek_kind() != "EOF":
                    self.pop()
                self.take(";"); continue
            mname = self.pop().text
            if self.peek() == "(":
                params = self._parse_params()
                tail = self.i
                self._skip_cpp_method_tail()
                words = [t.text for t in self.tokens[tail:self.i]]
                if is_static:
                    self.static_method_names.add((name, mname))
                if self.peek() == "{":
                    body = self.parse_block()
                    fn = UIRFunc(name=mname, params=params, return_ty=ty, body=body, is_static=is_static, virtual=virtual or "override" in words, override="override" in words)
                    (static_methods if is_static else methods).append(fn)
                else:
                    self.take(";")
                    if "=" in words and words[-1] == "0":
                        methods.append(UIRFunc(name=mname, params=params, return_ty=ty, body=[], abstract=True, virtual=True))
            else:
                length = None
                if self.take("["):
                    if self.peek(1) == "]":
                        length = int(self.peek()) if self.peek().isdigit() else getattr(self, "enumerators", {}).get(self.peek())
                    while self.peek() != "]" and self.peek_kind() != "EOF":
                        self.pop()
                    self.take("]")
                    ty = T_BYTES if ty == T_U8 else t_list(ty)
                dv = self.parse_expr() if self.take("=") else None
                while self.peek() == "," and self.peek_kind(1) == "IDENT" and self.peek(2) in (",", ";", "=") and not is_static and not ty.kind in ("list", "bytes"):
                    fields.append(UIRField(mname, ty, dv))
                    self.pop()
                    mname = self.pop().text
                    dv = self.parse_expr() if self.take("=") else None
                self.take(";")
                if is_static and dv is not None:
                    constants.append(UIRConst(mname, ty, dv))
                else:
                    fields.append(UIRField(mname, ty, dv))
                    if length is not None:
                        fields[-1].length = length
        for body, begins, ups in set_first:
            known = [f.name for f in fields if f.name in begins]
            body[:0] = [Assign(FieldAccess(Var("this", t_struct(name)), n), begins[n]) for n in known]
            body[:0] = [ExprStmt(self.unparsed(f"initializer of {n}")) for n in begins if n not in known]
            body[:0] = ups
        self.take(";")
        mod.structs.append(UIRStruct(name=name, fields=fields, methods=methods, static_methods=static_methods, constants=constants, bases=bases))

    def _parse_params(self) -> list[UIRParam]:
        self.need("(")
        params: list[UIRParam] = []
        self._const_chars = set()
        if not self.take(")"):
            if self.peek() == "void" and self.peek(1) == ")":
                self.pop(); self.pop(); return []
            while True:
                is_ref = False
                type_start = self.i
                ty = self.try_parse_type()
                param_type = [t.text for t in self.tokens[type_start:self.i]]
                if ty is None and self.lang == "cpp":
                    saved_up = self.i
                    while self.peek() in ("const", "volatile", "typename"):
                        self.pop()
                    if self.peek_kind() == "IDENT":
                        self.pop()
                        if self.peek() in ("<", "<<"):
                            self.skip_angles()
                        while self.take("::") and self.peek_kind() == "IDENT":
                            self.pop()
                            if self.peek() in ("<", "<<"):
                                self.skip_angles()
                        while self.peek() in ("const", "volatile", "*", "&", "&&", "..."):
                            if self.pop().text in ("&", "&&"):
                                is_ref = True
                        if self.peek() in (",", ")", "=") or (self.peek_kind() == "IDENT" and self.peek(1) in (",", ")", "=", "[")):
                            ty = T_ANY
                        else:
                            self.i = saved_up
                    else:
                        self.i = saved_up
                if ty is None:
                    while self.peek() not in (",", ")") and self.peek_kind() != "EOF":
                        prev_p = self.i
                        if self.peek() == "(": self.skip_balanced("(", ")")
                        elif self.peek() in ("<", "<<"): self.skip_angles()
                        if self.i == prev_p:
                            self.pop()
                    if not self.take(","):
                        break
                    continue
                if self.tokens[self.i - 1].text == "&" or (self.tokens[self.i - 1].text == "*" and ty.kind == "struct"):
                    is_ref = True
                if self.lang == "cpp":
                    self.take("...")
                if self.peek() == "(" and self.peek(1) in ("*", "&"):
                    self.pop(); self.pop()
                    pname = f"arg{len(params)}"
                    while self.peek() != ")" and self.peek_kind() != "EOF":
                        if self.peek_kind() == "IDENT":
                            pname = self.pop().text
                        else:
                            self.pop()
                    self.take(")")
                    while self.peek() in ("(", "["):
                        if self.peek() == "(":
                            self.skip_balanced("(", ")")
                        else:
                            self.skip_balanced("[", "]")
                    ty = T_ANY
                else:
                    pname = self.pop().text if self.peek_kind() == "IDENT" else f"arg{len(params)}"
                by_address = param_type[-1:] == ["*"] or self.peek() == "["
                while self.take("["):
                    while self.peek() != "]" and self.peek_kind() != "EOF":
                        self.pop()
                    self.take("]")
                    ty = T_BYTES if ty == T_U8 else t_list(ty)
                if by_address and ty.kind in ("list", "bytes") and "const" not in param_type:
                    is_ref = True   # what the function writes there, its caller sees
                dv = self.parse_expr() if self.take("=") else None
                if self.lang == "c" and param_type in (["const", "char", "*"], ["char", "const", "*"]):
                    self._const_chars.add(pname)
                params.append(UIRParam(pname, ty, dv, is_ref=is_ref))
                if not self.take(","):
                    break
            self.need(")")
        return params

    @staticmethod
    def _check_cursors(body):
        from universal_migrator.uir.closure import walk_ir
        reads = {id(n.args[0]): n.args[0].name for n in walk_ir(body)
                 if isinstance(n, Intrinsic) and n.name in ("c_char_peek", "c_char_next")}
        names = set(reads.values())
        for n in walk_ir(body):
            if isinstance(n, Var) and n.name in names and id(n) not in reads:
                raise ValueError(f"unsupported pointer increment or alias of {n.name}")

    def parse_primary(self) -> UIRExpr:
        at = 2 if self.peek() == "std" and self.peek(1) == "::" else 0
        if self.lang == "cpp" and self.peek(at) == "vector" and self.peek(at + 1) == "<":
            saved = self.i
            ty = self.try_parse_type()
            if ty is not None and ty.kind == "list" and ty.params and self.peek() == "(" and ty.params[0].kind in ("i32", "i64", "u32", "u64", "f64", "bool", "str"):
                given = self.parse_arg_list()
                if len(given) > 2 or (given and given[0].ty.kind in ("list", "str")):
                    return self.unparsed("construction of a std::vector from other values")
                return self._filled(given, ty) if given else ListLit(ty.params[0], [])
            self.i = saved
        if (self.lang == "cpp" and self.peek(at) in ("make_unique", "make_shared") and self.peek(at + 1) == "<"
                and self.peek(at + 2) in self.struct_names and self.peek(at + 3) == ">" and self.peek(at + 4) == "("):
            name = self.peek(at + 2)
            for _ in range(at + 4):
                self.pop()
            self.smart = True
            return NewStruct(name, self.parse_arg_list())
        return super().parse_primary()

    def _global_variables(self, start: int, mod: UIRModule) -> bool:
        """``static int count, table[64];`` read as the same words inside a function are."""
        end, words = self.i, {t.text for t in self.tokens[start:self.i]}
        if "extern" in words:
            return False
        self.i = start
        while self.peek() == "static":
            self.pop()
        try:
            found = self.parse_decl_or_expr_stmt()
        except ValueError:
            found = []
        if not found or not all(isinstance(d, Decl) and not getattr(d, "is_reference", False) and not getattr(d, "points", False) for d in found):
            self.i = end
            return False
        for d in found:
            if isinstance(d.init, ListLit) and d.ty == T_BYTES:
                d.init.elem_ty = T_U8
                d.init.ty = T_BYTES
                for it in d.init.items:
                    if isinstance(it, Lit) and it.ty.is_int:
                        it.ty = T_U8
            elif isinstance(d.init, ListLit) and d.ty.kind == "list" and d.ty.params:
                d.init.elem_ty, d.init.ty = d.ty.params[0], d.ty
                for it in d.init.items:
                    if isinstance(it, Lit) and it.ty.is_int and d.ty.params[0].is_int:
                        it.ty = d.ty.params[0]
            mod.constants.append(UIRConst(name=d.name, ty=d.ty, value=d.init))
        return True

    def _parse_func_or_global(self, mod: UIRModule) -> None:
        # Check out-of-line C++ constructor/destructor: Class::Class(...) or Class::~Class(...)
        if self.lang == "cpp" and self.peek_kind() == "IDENT" and self.peek() in self.struct_names and self.peek(1) == "::":
            cname = self.peek()
            if (self.peek(2) == cname and self.peek(3) == "(") or (self.peek(2) == "~" and self.peek(3) == cname):
                self.pop(); self.pop()
                is_dtor = self.take("~")
                self.pop()
                params = self._parse_params() if self.peek() == "(" else []
                self._skip_cpp_method_tail()
                first = []
                if self.take(":"):
                    first = [ExprStmt(self.unparsed("the initializers of a constructor outside its class"))]
                    while self.peek() not in ("{", ";") and self.peek_kind() != "EOF":
                        if self.peek() == "(": self.skip_balanced("(", ")")
                        elif self.peek() == "{": self.skip_balanced("{", "}")
                        else: self.pop()
                if self.peek() == "{":
                    if is_dtor:
                        if self.peek(1) != "}":
                            mod.main_body.append(ExprStmt(self.unparsed("a destructor with code")))
                        self.skip_balanced("{", "}")
                    else:
                        body = [*first, *self.parse_block()]
                        for s in mod.structs:
                            if s.name == cname:
                                s.methods.append(UIRFunc(name=cname, params=params, return_ty=T_VOID, body=body, is_ctor=True))
                                break
                else:
                    self.take(";")
                return
        start = self.i
        ty = self.try_parse_type()
        if ty is None:
            self.pop(); return
        if self.peek_kind() == "IDENT" and self.peek(1) in ("=", ";", ",", "[") + (("{",) if self.lang == "cpp" else ()) and self._global_variables(start, mod):
            return
        if self.peek() == "operator":
            while self.peek() not in (";", "{", "}") and self.peek_kind() != "EOF":
                if self.peek() == "(": self.skip_balanced("(", ")")
                else: self.pop()
            if self.peek() == "{": self.skip_balanced("{", "}")
            else: self.take(";")
            return
        if self.peek_kind() != "IDENT":
            while self.peek() not in (";", "{", "}") and self.peek_kind() != "EOF":
                self.pop()
            self.take(";"); return
        name = self.pop().text
        # Handle out-of-line C++ method Class::method(...) or Class::Nested::method(...)
        owner = None
        while self.take("::"):
            if self.peek() == "operator":
                while self.peek() not in (";", "{", "}") and self.peek_kind() != "EOF":
                    if self.peek() == "(": self.skip_balanced("(", ")")
                    else: self.pop()
                if self.peek() == "{": self.skip_balanced("{", "}")
                else: self.take(";")
                return
            if self.peek_kind() == "IDENT":
                owner = name
                name = self.pop().text
            else:
                break
        if self.peek() == "(":
            params = self._parse_params()
            self._skip_cpp_method_tail()
            if self.peek() == "{":
                # A private, read-only char cursor cannot alias writable memory
                # through this parameter. Prove all uses are direct reads.
                self._char_cursors = set()
                if self._const_chars:
                    depth = 0
                    for i in range(self.i, len(self.tokens)):
                        tok = self.tokens[i].text
                        depth += (tok == "{") - (tok == "}")
                        if depth == 0:
                            break
                        if tok == "++" and self.tokens[i - 2].text == "*" and self.tokens[i - 1].text in self._const_chars:
                            self._char_cursors.add(self.tokens[i - 1].text)
                try:
                    body = self.parse_block()
                    if self._char_cursors:
                        self._check_cursors(body)
                finally:
                    self._char_cursors = set()
                if name == "main" and owner is None:
                    mod.main_body.extend(self._lower_main_returns(body, mod, top_level=True))
                elif owner is not None:
                    is_st = (owner, name) in self.static_method_names
                    for s in mod.structs:
                        if s.name == owner:
                            fn = UIRFunc(name=name, params=params, return_ty=ty, body=body, is_static=is_st)
                            (s.static_methods if is_st else s.methods).append(fn)
                            break
                    else:
                        mod.functions.append(UIRFunc(name=f"{owner}_{name}", params=params, return_ty=ty, body=body))
                else:
                    mod.functions.append(UIRFunc(name=name, params=params, return_ty=ty, body=body))
            else:
                self.take(";")
            return
        # Global constant / table (e.g. static const uint32_t k[64] = {...};)
        sizes: list[UIRExpr | None] = []
        while self.take("["):
            sizes.append(None if self.peek() == "]" else self.parse_expr())
            self.need("]")
            ty = T_BYTES if ty == T_U8 else t_list(ty)
        if self.take("="):
            val = self.parse_expr()
            val = self._whole_array(val, sizes, ty)
            if isinstance(val, ListLit):
                if ty == T_BYTES:
                    val.elem_ty = T_U8
                    val.ty = T_BYTES
                    for it in val.items:
                        if isinstance(it, Lit) and it.ty.is_int:
                            it.ty = T_U8
                elif ty.kind == "list" and ty.params:
                    val.elem_ty = ty.params[0]
                    val.ty = ty
                    for it in val.items:
                        if isinstance(it, Lit) and it.ty.is_int and ty.params[0].is_int:
                            it.ty = ty.params[0]
            mod.constants.append(UIRConst(name=name, ty=ty, value=val))
        while self.peek() != ";" and self.peek_kind() != "EOF":
            self.pop()
        self.take(";")

    def parse_while(self) -> list[UIRStmt]:
        """``while (in >> word)`` over the words of a std::istringstream."""
        t = [self.peek(k) for k in range(6)]
        if self.lang != "cpp" or t[1] != "(" or t[2] not in self.readers or t[3] != ">>" or t[5] != ")":
            return super().parse_while()
        words, at = self.readers[t[2]]
        for _ in range(6):
            self.pop()
        body = self.parse_stmt_or_block()
        step = [Assign(Var(t[4]), Index(Var(words, t_list(T_STR)), Var(at, T_I64), T_STR)), AugAssign(Var(at, T_I64), "+", Lit(T_I64, 1))]
        step[0].is_word = True   # >> into a number would read a number
        return [While(Binary("<", Var(at, T_I64), Intrinsic("list_len", [Var(words, t_list(T_STR))], T_I64), T_BOOL), [*step, *body])]

    def parse_decl_or_expr_stmt(self, consume_semi: bool = True) -> list[UIRStmt]:
        at = 2 if self.peek() == "std" and self.peek(1) == "::" else 0
        if self.lang == "cpp" and self.peek(at) in ("istringstream", "stringstream") and self.peek_kind(at + 1) == "IDENT" and self.peek(at + 2) == "(":
            for _ in range(at + 1):
                self.pop()
            name = self.pop().text
            given = self.parse_arg_list()
            self.take(";")
            words, place = f"um_words_{self.i}", f"um_place_{self.i}"
            self.readers[name] = (words, place)
            text = given[0] if len(given) == 1 else self.unparsed("a stream of something else than a text")
            return [Decl(words, t_list(T_STR), Call("_um_plain_words", [text], t_list(T_STR))), Decl(place, T_I64, Lit(T_I64, 0))]
        stmts = super().parse_decl_or_expr_stmt(consume_semi=consume_semi)
        return [part for st in stmts for part in self._in_order(self._lower_c_print_stmt(st), st)]

    # What these give can be worked out before or after something is printed.
    _STD_READS = frozenset({"to_string", "std::to_string", "size", "length", "empty", "at", "count", "substr", "find", "rfind", "front", "back", "c_str", "abs", "min", "max", "strlen"})

    def _in_order(self, made: UIRStmt, st: UIRStmt) -> list[UIRStmt]:
        """``cout << a << f()`` prints a and then calls f, which may print or change something itself."""
        if not (isinstance(made, Print) and made is not st and isinstance(st, ExprStmt) and isinstance(st.expr, Binary)):
            return [made]
        from universal_migrator.uir.closed import walk

        def acts(e: UIRExpr) -> bool:
            return any((isinstance(n, Call) and n.callee not in self._STD_READS) or (isinstance(n, MethodCall) and n.method not in self._STD_READS)
                       or (isinstance(n, Intrinsic) and n.name.startswith(("post_", "pre_"))) for n in walk(e))

        groups: list[list[UIRExpr]] = [[]]
        for item in made.args:
            if groups[-1] and acts(item):
                groups.append([])
            groups[-1].append(item)
        return [Print(args=g, newline=made.newline and g is groups[-1], stderr=made.stderr, sep="") for g in groups]

    def _lower_c_print_stmt(self, st: UIRStmt) -> UIRStmt:
        if not isinstance(st, ExprStmt):
            return st
        expr = st.expr
        if isinstance(expr, Call):
            if expr.callee == "puts" and len(expr.args) == 1:
                return Print(args=list(expr.args), newline=True)
            if expr.callee == "putchar" and len(expr.args) == 1:
                return Print(args=[Call("_um_c_char", [expr.args[0]], T_STR)], newline=False, sep="")
            if expr.callee == "fputs" and len(expr.args) == 2 and isinstance(expr.args[1], Var) and expr.args[1].name in ("stderr", "stdout"):
                return Print(args=[expr.args[0]], newline=False, stderr=expr.args[1].name == "stderr", sep="")
            is_err = False
            pargs = expr.args
            if expr.callee == "fprintf" and len(pargs) >= 2 and isinstance(pargs[0], Var) and pargs[0].name in ("stderr", "stdout"):
                is_err = pargs[0].name == "stderr"
                pargs = pargs[1:]
            elif expr.callee != "printf":
                pargs = []
            if pargs and isinstance(pargs[0], Lit) and pargs[0].ty == T_STR:
                fmt = str(pargs[0].value)
                nl = fmt.endswith("\n")
                body = fmt[:-1] if nl else fmt
                val_args = pargs[1:]
                parts: list[UIRExpr] = []
                arg_idx = 0
                pos = 0
                ok = True
                for m in _PRINTF_SPEC_RE.finditer(body):
                    if "%" in body[pos:m.start()]:
                        raise ValueError("unsupported printf field")
                    if m.start() > pos:
                        parts.append(Lit(T_STR, body[pos:m.start()]))
                    tok = m.group(0)
                    if tok == "%%":
                        parts.append(Lit(T_STR, "%"))
                    else:
                        if arg_idx >= len(val_args):
                            ok = False
                            break
                        value = val_args[arg_idx]
                        if tok in ("%*s", "%-*s"):
                            if arg_idx + 1 >= len(val_args):
                                ok = False
                                break
                            width_expr, str_expr = val_args[arg_idx], val_args[arg_idx + 1]
                            parts.append(MethodCall(str_expr, "format to", [Lit(T_STR, "*<" if tok == "%-*s" else "*>"), Lit(T_STR, "text"), width_expr], T_STR))
                            arg_idx += 2
                            pos = m.end()
                            continue
                        if re.fullmatch(r"%[-+0 #]*\*(?:ll|hh|[hlz])?[diuoxX]", tok):
                            if arg_idx + 1 >= len(val_args):
                                ok = False
                                break
                            parts.append(Intrinsic("printf_integer", [Lit(T_STR, tok), val_args[arg_idx], val_args[arg_idx + 1]], T_STR))
                            arg_idx += 2
                            pos = m.end()
                            continue
                        if re.fullmatch(r"%[-+0 #]*\d*\.\*l?[fFeEgG]", tok):
                            if arg_idx + 1 >= len(val_args):
                                ok = False
                                break
                            parts.append(Intrinsic("printf_float", [Lit(T_STR, tok), val_args[arg_idx], val_args[arg_idx + 1]], T_STR))
                            arg_idx += 2
                            pos = m.end()
                            continue
                        if padded := re.fullmatch(r"%([-0]?)([1-9]\d*)?(ll|hh|[hljzt])?([dius])", tok):
                            side, width, size, kind = padded.groups()
                            if (side and not width) or (side == "0" and kind != "d" and kind != "i"):
                                raise ValueError(f"unsupported printf conversion {tok}: format would be lost")
                            if size in ("hh", "h") and kind in ("d", "i", "u"):
                                parts.append(Intrinsic("printf_integer", [Lit(T_STR, tok), value], T_STR))
                            else:
                                kind = {"s": "text", "u": "unsigned"}.get(kind, "signed") + (" 32" if size is None else "")
                                spec = {"": ">", "-": "<", "0": "0"}[side] + width if width else ""
                                parts.append(MethodCall(value, "format to", [Lit(T_STR, spec), Lit(T_STR, kind)], T_STR if width else T_ANY))
                        elif padded := re.fullmatch(r"%(-?)([1-9]\d*)?(\.\d{1,2})?l?[fF]", tok):
                            spec = (("<" if padded[1] else ">") + padded[2] if padded[2] else "") + (padded[3] or ".6") + "f"
                            parts.append(MethodCall(value, "format to", [Lit(T_STR, spec)], T_STR))
                        elif tok == "%c":
                            parts.append(Call("_um_c_char", [value], T_STR))
                        elif re.fullmatch(r"%[-+0 #]*(?:[1-9]\d*)?(?:ll|hh|[hlz])?[diuoxX]", tok):
                            parts.append(Intrinsic("printf_integer", [Lit(T_STR, tok), value], T_STR))
                        elif re.fullmatch(r"%[-+0 #]*(?:[1-9]\d*)?(?:\.\d+)?l?[fFeEgG]", tok):
                            parts.append(Intrinsic("printf_float", [Lit(T_STR, tok), value], T_STR))
                        else:
                            raise ValueError(f"unsupported printf conversion {tok}: format would be lost")
                        arg_idx += 1
                    pos = m.end()
                if "%" in body[pos:] or not ok or arg_idx != len(val_args):
                    raise ValueError("unsupported printf field or argument count")
                if pos < len(body):
                    parts.append(Lit(T_STR, body[pos:]))
                return Print(args=parts, newline=nl, stderr=is_err, sep="")
        if self.lang == "cpp" and isinstance(expr, Binary) and expr.op == "<<":
            chunks: list[UIRExpr] = []
            cur: UIRExpr = expr
            while isinstance(cur, Binary) and cur.op == "<<":
                chunks.append(cur.right)
                cur = cur.left
            chunks.reverse()
            stream_name = None
            if getattr(cur, "name", None) in ("cout", "cerr"):
                stream_name = cur.name
            elif getattr(cur, "field_name", None) in ("cout", "cerr") and getattr(getattr(cur, "receiver", None), "name", None) == "std":
                stream_name = cur.field_name
            if stream_name is not None:
                is_err = stream_name == "cerr"
                nl = False
                items: list[UIRExpr] = []
                for idx, ch in enumerate(chunks):
                    is_endl = getattr(ch, "name", None) == "endl" or (
                        getattr(ch, "field_name", None) == "endl" and getattr(getattr(ch, "receiver", None), "name", None) == "std"
                    )
                    if is_endl:
                        if idx == len(chunks) - 1:
                            nl = True
                        else:
                            items.append(Lit(T_STR, "\n"))
                    elif idx == len(chunks) - 1 and isinstance(ch, Lit) and ch.ty == T_STR and str(ch.value).endswith("\n"):
                        nl = True
                        trimmed = str(ch.value)[:-1]
                        if trimmed:
                            items.append(Lit(T_STR, trimmed))
                    else:
                        items.append(ch)
                return Print(args=items, newline=nl, stderr=is_err, sep="")
        return st

    def _lower_main_returns(self, stmts: list[UIRStmt], mod: UIRModule, *, top_level: bool = False) -> list[UIRStmt]:
        """Preserve main() exit codes via cli_exit, dropping only redundant trailing `return 0;`."""
        out: list[UIRStmt] = []
        last_idx = len(stmts) - 1
        for idx, st in enumerate(stmts):
            if isinstance(st, Return):
                is_zero = st.value is None or (isinstance(st.value, Lit) and st.value.value == 0)
                if top_level and idx == last_idx and is_zero and (len(stmts) > 1 or mod.main_body):
                    continue
                mod.uses_cli = True
                exit_val = st.value if st.value is not None else Lit(T_I64, 0)
                out.append(ExprStmt(Intrinsic("cli_exit", [exit_val], T_VOID)))
            elif isinstance(st, If):
                st.then_body = self._lower_main_returns(st.then_body, mod)
                st.else_body = self._lower_main_returns(st.else_body, mod)
                out.append(st)
            elif isinstance(st, (While, DoWhile, ForRange, ForEach)):
                st.body = self._lower_main_returns(st.body, mod)
                out.append(st)
            elif isinstance(st, Switch):
                for c in st.cases:
                    c.body = self._lower_main_returns(c.body, mod)
                out.append(st)
            elif isinstance(st, TryCatch):
                st.try_body = self._lower_main_returns(st.try_body, mod)
                st.catch_body = self._lower_main_returns(st.catch_body, mod)
                st.finally_body = self._lower_main_returns(st.finally_body, mod)
                out.append(st)
            else:
                out.append(st)
        return out

    def map_call(self, callee: str, args: list[UIRExpr]) -> UIRExpr:
        if callee == "assert" and len(args) == 1:
            return Intrinsic("assert", args, T_VOID)
        if callee in _C_STDLIB_MATH:
            return Intrinsic(callee, args, T_F64)
        if callee in ("abs", "labs", "llabs") and len(args) == 1:
            return Intrinsic("abs", args, args[0].ty)
        if callee in ("INT64_C", "INT32_C", "UINT32_C", "UINT64_C") and len(args) == 1 and isinstance(args[0], Lit):
            return Lit({"INT64_C": T_I64, "INT32_C": T_I32, "UINT32_C": T_U32, "UINT64_C": T_U64}[callee], args[0].value)
        if callee == "strlen" and len(args) == 1:
            return Intrinsic("str_len", args, T_I64)
        if callee == "isdigit" and len(args) == 1:
            return Intrinsic("char_is_digit", args, T_BOOL)
        if callee == "isalpha" and len(args) == 1:
            return Intrinsic("char_is_alpha", args, T_BOOL)
        if callee == "isalnum" and len(args) == 1:
            return Intrinsic("char_is_alnum", args, T_BOOL)
        if callee == "isspace" and len(args) == 1:
            return Intrinsic("char_is_space", args, T_BOOL)
        if callee == "tolower" and len(args) == 1:
            return Intrinsic("char_to_lower", args, T_I64)
        if callee == "toupper" and len(args) == 1:
            return Intrinsic("char_to_upper", args, T_I64)
        if callee == "puts" and len(args) == 1:
            return Call("puts", args)
        return Call(callee, args)

    def map_static_call(self, owner: str, method: str, args: list[UIRExpr]) -> UIRExpr:
        if owner == "std":
            if method in _C_STDLIB_MATH:
                return Intrinsic(method, args, T_F64)
            if method in ("min", "max") and len(args) == 2:
                return Intrinsic(method, args, args[0].ty)
            if method == "abs" and len(args) == 1:
                return Intrinsic("abs", args, args[0].ty)
            if method == "sort" and len(args) == 2 and all(isinstance(a, MethodCall) and a.method == end and not a.args for a, end in zip(args, ("begin", "end"))) and args[0].receiver == args[1].receiver:
                return Intrinsic("list_sort", [args[0].receiver], T_VOID)
            if method in ("string", "move") and len(args) == 1:   # what is moved from is not read again, so a copy is the same
                return args[0]
            if method in ("isdigit", "isalpha", "isalnum", "isspace", "tolower", "toupper") and len(args) == 1:
                return self.map_call(method, args)
            if method == "to_string" and len(args) == 1:
                return Cast(args[0], T_STR)
            if method in ("domain_error", "invalid_argument", "out_of_range", "length_error",
                          "runtime_error", "logic_error", "overflow_error", "underflow_error", "range_error"):
                return args[0] if args else Lit(T_STR, method)
        return StaticCall(owner, method, args)

    def map_member_call(self, recv: UIRExpr, method: str, args: list[UIRExpr]) -> UIRExpr:
        return MethodCall(recv, method, args)


def parse_c_to_uir(source: str, module_name: str = "module", *,
                   include_dirs: list[pathlib.Path] | None = None,
                   defines: dict[str, str] | None = None,
                   current_file: pathlib.Path | None = None,
                   long_bytes: int = 8) -> UIRModule:
    return CCppFrontend(source, "c", module_name, include_dirs, defines, current_file, long_bytes=long_bytes).parse()


def parse_cpp_to_uir(source: str, module_name: str = "module", *,
                     include_dirs: list[pathlib.Path] | None = None,
                     defines: dict[str, str] | None = None,
                     current_file: pathlib.Path | None = None) -> UIRModule:
    return CCppFrontend(source, "cpp", module_name, include_dirs, defines, current_file).parse()
