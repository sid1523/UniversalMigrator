"""Real-world Java 17 -> UIR frontend."""
from __future__ import annotations

import re

from universal_migrator.uir.frontends.brace_base import BraceBaseParser
from universal_migrator.uir.frontends.brace_tokens import tokenize
from universal_migrator.uir.maps import key_order
from universal_migrator.uir.math_ops import SHARED_MATH
from universal_migrator.uir.nodes import (
    T_ANY,
    T_BOOL,
    T_BYTES,
    T_F64,
    T_I32,
    T_I64,
    T_STR,
    T_U8,
    T_U32,
    T_U64,
    T_VOID,
    Binary,
    Cast,
    ExprStmt,
    Intrinsic,
    Lit,
    MethodCall,
    Print,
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
    Var,
    t_dict,
    t_list,
    t_struct,
)
from universal_migrator.uir.sequences import DEQUE, STACK, ends

_ENDS = {"Queue": DEQUE, "Deque": DEQUE, "ArrayDeque": DEQUE, "Stack": STACK}
_JAVA_MODS = frozenset({"public", "private", "protected", "static", "final", "abstract", "synchronized", "native", "transient", "volatile", "strictfp", "default"})

_JAVA_PRIM: dict[str, UIRType] = {
    "void": T_VOID, "boolean": T_BOOL, "Boolean": T_BOOL,
    "byte": T_U8, "Byte": T_U8, "short": t_struct("short"), "Short": t_struct("short"),
    "char": T_I64, "Character": T_I64, "int": T_I32, "Integer": T_I32,
    "long": T_I64, "Long": T_I64, "float": t_struct("float"), "Float": t_struct("float"),
    "double": T_F64, "Double": T_F64, "String": T_STR, "CharSequence": T_STR,
    "StringBuilder": T_STR, "StringBuffer": T_STR, "var": T_ANY, "Object": T_ANY,
}


class JavaFrontend(BraceBaseParser):
    def __init__(self, text: str, module_name: str = "module", *, sibling_math: bool = False) -> None:
        super().__init__(tokenize(text, lang="java"), "java")
        self.module_name = module_name
        self.local_math = sibling_math
        self.struct_names |= self.declared_classes()
        for i, tok in enumerate(self.tokens[:-1]):
            if tok.text != "Math" or self.tokens[i + 1].text == ".":
                continue
            # A single-type import takes precedence over a sibling class.
            prefix = [t.text for t in self.tokens[max(i - 5, 0):i]]
            self.local_math = prefix != ["import", "java", ".", "lang", "."]
            if self.local_math:
                break

    def _skip_annotations(self) -> None:
        while self.peek() == "@":
            self.pop()
            if self.peek_kind() == "IDENT":
                self.pop()
                while self.take(".") and self.peek_kind() == "IDENT":
                    self.pop()
            if self.peek() == "(":
                self.skip_balanced("(", ")")

    def try_parse_type(self) -> UIRType | None:
        saved = self.i
        self._skip_annotations()
        tok = self.peek()
        ty: UIRType | None = _JAVA_PRIM.get(tok)
        if ty is not None:
            self.pop()
        elif tok in ("Set", "HashSet", "LinkedHashSet", "TreeSet", "PriorityQueue", "Optional") and self.peek(1) != ".":
            self.pop()   # not a list: a set drops duplicates, a queue has two ends
            if self.peek() == "<":
                self.skip_angles()
            ty = t_struct(tok)
        elif tok in ("List", "ArrayList", "Collection", "Iterable", "LinkedList", *_ENDS) and self.peek(1) != ".":
            self.pop()
            et = T_ANY
            if self.peek() == "<":
                saved_ang = self.i
                self.pop()
                if self.peek() == "?":
                    self.pop()
                    if self.take("extends") or self.take("super"):
                        et = self.try_parse_type() or T_ANY
                else:
                    et = self.try_parse_type() or T_ANY
                if self.peek() == ">":
                    self.pop()
                else:
                    self.i = saved_ang
                    self.skip_angles()
            ty = ends(et, _ENDS[tok]) if tok in _ENDS else t_list(et)
        elif tok in ("Map", "HashMap", "LinkedHashMap", "TreeMap", "ConcurrentHashMap") and self.peek(1) != ".":
            self.pop()
            kt, vt = T_STR, T_ANY
            if self.peek() == "<":
                saved_ang = self.i
                self.pop()
                kt = (self.try_parse_type() or T_STR) if self.peek() != "?" else T_ANY
                if self.peek() == "?":
                    self.pop()
                self.take(",")
                vt = (self.try_parse_type() or T_ANY) if self.peek() != "?" else T_ANY
                if self.peek() == ">":
                    self.pop()
                else:
                    self.i = saved_ang
                    self.skip_angles()
            ty = t_dict(kt, vt)
        elif tok in self.struct_names:
            self.pop()
            if self.peek() == "<":
                self.skip_angles()
            ty = t_struct(tok)
        elif tok in self.enum_names:
            self.pop(); ty = T_I64
        elif self.peek_kind() == "IDENT" and tok[0].isupper():
            # Qualified or unknown class type
            self.pop()
            while self.take(".") and self.peek_kind() == "IDENT":
                tok = self.pop().text
            if self.peek() == "<":
                self.skip_angles()
            ty = t_struct(tok) if tok in self.struct_names else T_ANY
        else:
            self.i = saved
            return None

        self._skip_annotations()
        while self.peek() == "[" and self.peek(1) == "]":
            self.pop(); self.pop()
            self._skip_annotations()
            ty = T_BYTES if ty == T_U8 else t_list(ty)
        self._skip_annotations()
        if self.peek() == "...":
            self.pop()
            ty = t_list(ty)
        # Java's byte is signed; no UIR scalar is. Casts and array elements are handled, variables are not.
        return t_struct("byte") if ty == T_U8 else ty

    def parse(self) -> UIRModule:
        mod = UIRModule(name=self.module_name, source_lang="java", key_order=key_order("java", {t.text for t in self.tokens}))
        # Skip package and imports
        while self.peek_kind() != "EOF":
            self._skip_annotations()
            if self.peek() in ("package", "import"):
                while self.peek() != ";" and self.peek_kind() != "EOF":
                    self.pop()
                self.take(";"); continue
            while self.peek() in _JAVA_MODS:
                self.pop()
            if self.peek() == "enum":
                self._parse_enum(mod)
            elif self.peek() in ("class", "interface", "record"):
                self._parse_class(mod)
            else:
                self.pop()
        return mod

    def _parse_enum(self, mod: UIRModule) -> None:
        self.need("enum")
        name = self.pop().text
        self.enum_names.add(name)
        if self.take("implements"):
            while self.peek() != "{" and self.peek_kind() != "EOF":
                self.pop()
        self.need("{")
        variants: list[tuple[str, int]] = []
        idx = 0
        while not self.take("}") and self.peek_kind() != "EOF":
            self._skip_annotations()
            if self.peek() == "}":
                self.pop(); break
            if self.peek() == ";":
                while self.peek() != "}" and self.peek_kind() != "EOF":
                    if self.peek() == "{":
                        self.skip_balanced("{", "}")
                    else:
                        self.pop()
                self.take("}")
                break
            if self.peek_kind() == "IDENT":
                vname = self.pop().text
                if self.peek() == "(":
                    self.skip_balanced("(", ")")
                if self.peek() == "{":
                    self.skip_balanced("{", "}")
                variants.append((vname, idx))
                idx += 1
            elif self.peek() != ",":
                self.pop()
            self.take(",")
        mod.enums.append(UIREnum(name=name, variants=variants))

    def _parse_class(self, mod: UIRModule) -> None:
        kind = self.pop().text  # class/interface/record
        name = self.pop().text
        self.struct_names.add(name)
        if self.peek() == "<":
            self.skip_angles()
        if kind == "record" and self.peek() == "(":
            self.skip_balanced("(", ")")
        bases = self.parse_bases()
        if not self.take("{"):
            self.take(";"); return

        fields: list[UIRField] = []
        methods: list[UIRFunc] = []
        static_methods: list[UIRFunc] = []
        constants: list[UIRConst] = []

        while not self.take("}") and self.peek_kind() != "EOF":
            self._skip_annotations()
            if self.peek() == ";":
                self.pop(); continue
            mods: set[str] = set()
            while self.peek() in _JAVA_MODS:
                mods.add(self.pop().text)
            # Static initializer block
            if self.peek() == "{":
                mod.main_body.append(ExprStmt(self.unparsed("initializer block")))
                self.skip_balanced("{", "}"); continue
            # Nested class / enum
            if self.peek() in ("class", "interface", "record"):
                self._parse_class(mod); continue
            if self.peek() == "enum":
                self._parse_enum(mod); continue
            # Method type params <T>
            if self.peek() == "<":
                self.skip_angles()
            # Constructor
            if self.peek() == name and self.peek(1) == "(":
                self.pop()
                params = self._parse_params()
                if self.take("throws"):
                    while self.peek() not in ("{", ";") and self.peek_kind() != "EOF":
                        self.pop()
                body = self.parse_block() if self.peek() == "{" else []
                self.take(";")
                methods.append(UIRFunc(name=name, params=params, return_ty=T_VOID, body=body, is_ctor=True))
                continue
            ty = self.try_parse_type()
            if ty is None:
                self.pop(); continue
            if self.peek_kind() != "IDENT":
                while self.peek() not in (";", "}") and self.peek_kind() != "EOF":
                    self.pop()
                self.take(";"); continue
            mname = self.pop().text
            if self.peek() == "(":
                params = self._parse_params()
                if self.take("throws"):
                    while self.peek() not in ("{", ";") and self.peek_kind() != "EOF":
                        self.pop()
                if self.peek() != "{" and self.take(";") and "native" not in mods:
                    methods.append(UIRFunc(name=mname, params=params, return_ty=ty, body=[], abstract=True))
                elif self.peek() == "{":
                    body = self.parse_block()
                    if mname == "main" and "static" in mods:
                        mod.main_body.extend(body)
                    elif "static" in mods:
                        fn = UIRFunc(name=mname, params=params, return_ty=ty, body=body, is_static=True)
                        static_methods.append(fn)
                        mod.functions.append(fn)
                    else:
                        methods.append(UIRFunc(name=mname, params=params, return_ty=ty, body=body, virtual=True))
                else:
                    self.take(";")
            else:
                if self.peek() == "[" and self.peek(1) == "]":
                    self.pop(); self.pop()
                    ty = T_BYTES if ty == T_U8 else t_list(ty)
                dv = self.parse_expr() if self.take("=") else None
                while self.peek() == "," and self.peek_kind(1) == "IDENT" and self.peek(2) in (",", ";", "=") and "static" not in mods and kind != "interface":
                    fields.append(UIRField(mname, ty, dv))
                    self.pop()
                    mname = self.pop().text
                    dv = self.parse_expr() if self.take("=") else None
                while self.peek() not in (";", "}") and self.peek_kind() != "EOF":
                    self.pop()
                self.take(";")
                if ("static" in mods or kind == "interface") and dv is not None:
                    c = UIRConst(mname, ty, dv)
                    constants.append(c)
                    mod.constants.append(c)
                else:
                    fields.append(UIRField(mname, ty, dv))

        if fields or methods or bases or kind == "interface" or (static_methods and not mod.main_body):
            mod.structs.append(UIRStruct(name=name, fields=fields, methods=methods, static_methods=static_methods, constants=constants,
                                         bases=bases, interface=kind == "interface"))

    def _parse_params(self) -> list[UIRParam]:
        self.need("(")
        params: list[UIRParam] = []
        if not self.take(")"):
            while True:
                self._skip_annotations()
                self.take("final")
                ty = self.try_parse_type()
                if ty is None:
                    while self.peek() not in (",", ")") and self.peek_kind() != "EOF":
                        self.pop()
                    if not self.take(","): break
                    continue
                pname = self.pop().text if self.peek_kind() == "IDENT" else f"arg{len(params)}"
                if self.peek() == "[" and self.peek(1) == "]":
                    self.pop(); self.pop()
                    ty = T_BYTES if ty == T_U8 else t_list(ty)
                params.append(UIRParam(pname, ty))
                if not self.take(","):
                    break
            self.need(")")
        return params

    def parse_stmt(self) -> list[UIRStmt]:
        self._skip_annotations()
        # Intercept System.out.println / System.out.print
        if self.peek() == "System" and self.peek(1) == "." and self.peek(2) in ("out", "err") and self.peek(3) == "." and self.peek(4) in ("println", "print"):
            is_err = self.peek(2) == "err"
            nl = self.peek(4) == "println"
            for _ in range(5):
                self.pop()
            args = self.parse_arg_list()
            self.take(";")
            return [Print(args=args, newline=nl, stderr=is_err)]
        if [self.peek(k) for k in range(5)] in (["System", ".", w, ".", m] for w in ("out", "err") for m in ("printf", "format")):
            is_err = self.peek(2) == "err"
            for _ in range(5):
                self.pop()
            parts = self._formatted(self.parse_arg_list())
            self.take(";")
            return [Print(args=parts, newline=False, stderr=is_err, sep="")]
        return super().parse_stmt()

    @staticmethod
    def _formatted(args: list[UIRExpr]) -> list[UIRExpr]:
        """The parts of ``String.format("%5d %s", n, name)``. Java rounds ``%.2f`` in a way of its own, so that is refused."""
        if not args or not (isinstance(args[0], Lit) and isinstance(args[0].value, str)):
            raise ValueError("unsupported Java format whose text is not written out")
        parts: list[UIRExpr] = []
        values, at, fmt = args[1:], 0, args[0].value
        for m in re.finditer(r"%([-0]?)([1-9]\d?)?([a-zA-Z%])|%", fmt):
            if m.start() > at:
                parts.append(Lit(T_STR, fmt[at:m.start()]))
            at, side, width, kind = m.end(), m[1], m[2], m[3]
            if kind in ("n", "%") and not side and not width:
                parts.append(Lit(T_STR, "\n" if kind == "n" else "%"))
                continue
            if kind not in ("d", "s") or (side and not width) or (side == "0" and kind == "s") or not values:
                raise ValueError(f"unsupported Java format {m[0]}")
            value, values = values[0], values[1:]
            spec = {"": ">", "-": "<", "0": "0"}[side] + width if width else ""
            parts.append(MethodCall(value if kind == "d" else Cast(value, T_STR), "format to", [Lit(T_STR, spec), Lit(T_STR, "signed" if kind == "d" else "text")], T_STR if spec else T_ANY))
        if at < len(fmt):
            parts.append(Lit(T_STR, fmt[at:]))
        if values:
            raise ValueError("unsupported Java format with values that are not shown")
        return parts

    _MATH_ARITY = {**SHARED_MATH, "round": 1, "min": 2, "max": 2, "abs": 1}
    _JAVA_STATIC_MAP = {
        ("Math", "floorDiv"): ("fdiv", T_I64), ("Math", "floorMod"): ("fmod_py", T_I64),
        ("Integer", "numberOfLeadingZeros"): ("clz32", T_I64), ("Integer", "numberOfTrailingZeros"): ("ctz32", T_I64),
        ("Integer", "bitCount"): ("popcount32", T_I64), ("Integer", "rotateLeft"): ("rotl32", T_U32),
        ("Integer", "rotateRight"): ("rotr32", T_U32), ("Integer", "reverseBytes"): ("bswap32", T_U32),
        ("Integer", "toHexString"): ("str_hex_lower", T_STR),
        ("Long", "numberOfLeadingZeros"): ("clz64", T_I64), ("Long", "numberOfTrailingZeros"): ("ctz64", T_I64),
        ("Long", "bitCount"): ("popcount64", T_I64), ("Long", "rotateLeft"): ("rotl64", T_U64),
        ("Long", "rotateRight"): ("rotr64", T_U64), ("Long", "reverseBytes"): ("bswap64", T_U64),
        ("Long", "toHexString"): ("str_hex_lower", T_STR),
        ("Character", "isDigit"): ("char_is_digit", T_BOOL), ("Character", "isLetter"): ("char_is_alpha", T_BOOL),
        ("Character", "isLetterOrDigit"): ("char_is_alnum", T_BOOL), ("Character", "isWhitespace"): ("char_is_space", T_BOOL),
        ("Character", "toLowerCase"): ("char_to_lower", T_I64), ("Character", "toUpperCase"): ("char_to_upper", T_I64),
        ("Double", "isNaN"): ("isnan", T_BOOL), ("Double", "isInfinite"): ("isinf", T_BOOL),
        ("Double", "parseDouble"): ("str_to_float", T_F64),
    }
    def map_member_call(self, recv: UIRExpr, method: str, args: list[UIRExpr]) -> UIRExpr:
        if isinstance(recv, Var):
            r = recv.name
            if r == "String" and method == "format":
                whole: UIRExpr = Lit(T_STR, "")
                for part in self._formatted(args):
                    whole = Binary("+", whole, part, T_STR)
                return whole
            if r == "Math" and self.local_math:
                return MethodCall(recv, method, args)
            if (spec := self._JAVA_STATIC_MAP.get((r, method))) is not None:
                return Intrinsic(spec[0], args, spec[1])
            if r == "Math":
                if method.endswith("Exact"):
                    raise ValueError(f"Math.{method}: checked overflow cannot be lowered to plain arithmetic")
                if method in self._MATH_ARITY:
                    arity = self._MATH_ARITY[method]
                    if len(args) != arity:
                        raise ValueError(f"Math.{method}: expected {arity} arguments")
                    if method == "round":   # a whole number, and half goes up
                        return Cast(Intrinsic("round_up", args, T_F64), T_I64)
                    return Intrinsic(method, args, args[0].ty if method in ("abs", "min", "max") else T_F64)
                return Intrinsic("Math." + method, args, T_F64)
            if r in ("Integer", "Long"):
                if method in ("parseInt", "parseLong"):
                    return Intrinsic("str_to_int_base" if len(args) == 2 else "str_to_int", args, T_I32 if method == "parseInt" else T_I64)
                if method == "toString": return Cast(args[0], T_STR)
            if r == "String" and method == "valueOf" and args:
                return Cast(args[0], T_STR)
        return MethodCall(recv, method, args)


def parse_java_to_uir(source: str, module_name: str = "module") -> UIRModule:
    return JavaFrontend(source, module_name).parse()
