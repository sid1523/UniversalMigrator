"""Real-world C# 10+ -> UIR frontend."""
from __future__ import annotations

from copy import deepcopy

from universal_migrator.uir.frontends.brace_base import BraceBaseParser
from universal_migrator.uir.frontends.brace_tokens import _scan_cs_interp, tokenize
from universal_migrator.uir.maps import key_order
from universal_migrator.uir.nodes import (
    T_ANY,
    T_BOOL,
    T_BYTES,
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
    Binary,
    Call,
    Cast,
    Decl,
    ExprStmt,
    ForEach,
    Index,
    Intrinsic,
    Lit,
    MethodCall,
    Print,
    Return,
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
from universal_migrator.uir.sequences import QUEUE, STACK, ends

_CS_MODS = frozenset({
    "public", "private", "protected", "internal", "static", "readonly", "const",
    "sealed", "partial", "abstract", "virtual", "override", "new", "async",
    "extern", "unsafe", "volatile", "ref", "file",
})

_ENDS = {"Queue": QUEUE, "Stack": STACK}
_CSHARP_PRIM: dict[str, UIRType] = {
    "void": T_VOID, "bool": T_BOOL, "Boolean": T_BOOL,
    "byte": T_U8, "Byte": T_U8, "sbyte": t_struct("sbyte"),
    "short": t_struct("short"), "Int16": t_struct("short"), "ushort": T_U16, "UInt16": T_U16,
    "char": T_I64, "Char": T_I64, "int": T_I32, "Int32": T_I32,
    "uint": T_U32, "UInt32": T_U32, "long": T_I64, "Int64": T_I64,
    "ulong": T_U64, "UInt64": T_U64, "float": t_struct("float"), "Single": t_struct("float"),
    "double": T_F64, "Double": T_F64, "decimal": t_struct("decimal"),
    "string": T_STR, "String": T_STR, "StringBuilder": T_STR,
    "var": T_ANY, "object": T_ANY, "Task": T_VOID,
}


class CSharpFrontend(BraceBaseParser):
    def __init__(self, text: str, module_name: str = "module") -> None:
        super().__init__(tokenize(text, lang="csharp"), "csharp")
        self.module_name = module_name
        self.struct_names |= self.declared_classes()

    def _accessors(self) -> tuple[bool, list[UIRStmt] | None]:
        """What the braces of a property hold: whether it is more than a field, and the code that reads it."""
        self.need("{")
        body, own = None, False
        while not self.take("}") and self.peek_kind() != "EOF":
            self._skip_attributes()
            what = self.pop().text
            if what in _CS_MODS:
                continue
            if self.take(";"):
                continue
            own = True
            read = self._parse_body(is_void=what != "get")
            body = read if what == "get" else [ExprStmt(self.unparsed("a property that runs code when it is set"))]
            if what != "get":
                while self.peek() != "}" and self.peek_kind() != "EOF":
                    self.pop()
        return own, body

    def _skip_attributes(self) -> None:
        while self.peek() == "[":
            self.skip_balanced("[", "]")

    def try_parse_type(self) -> UIRType | None:
        saved = self.i
        tok = self.peek()
        if self.peek() == "global" and self.peek(1) == "::":
            self.pop(); self.pop()
            tok = self.peek()
        if self.peek() == "(":
            # C# value tuple type (int a, string b)
            self.pop()
            first = self.try_parse_type()
            if first is not None and self.peek_kind() == "IDENT":
                self.pop()
            if first is None or self.peek() != ",":
                self.i = saved   # a value in parentheses
                return None
            self.i = saved
            self.skip_balanced("(", ")")
            self.take("?")
            while self.peek() == "[" and self.peek(1) == "]":
                self.pop(); self.pop()
            return T_ANY
        ty: UIRType | None = _CSHARP_PRIM.get(tok)
        if ty is not None and self.peek(1) != ".":
            self.pop()
            if tok == "Task" and self.peek() == "<":
                self.skip_angles()
                ty = T_ANY
        elif tok in (*_ENDS, "List", "IList", "IEnumerable", "IReadOnlyList", "IReadOnlyCollection", "ICollection", "ReadOnlySpan", "Span", "Memory", "ReadOnlyMemory", "ImmutableArray") and self.peek(1) != ".":
            self.pop()
            et = T_ANY
            if self.peek() in ("<", "<<"):
                saved_a = self.i
                self.pop()
                et = self.try_parse_type() or T_ANY
                if not self.take(">"):
                    self.i = saved_a
                    self.skip_angles()
            ty = ends(et, _ENDS[tok]) if tok in _ENDS else T_BYTES if et == T_U8 else t_list(et)
        elif tok in ("HashSet", "SortedSet", "ISet", "LinkedList", "ValueTask") and self.peek(1) != ".":
            self.pop()   # not a list: a set drops duplicates, a stack is read from its end
            if self.peek() in ("<", "<<"):
                self.skip_angles()
            ty = t_struct(tok)
        elif tok in ("Dictionary", "SortedDictionary", "IDictionary", "IReadOnlyDictionary", "ConcurrentDictionary") and self.peek(1) != ".":
            self.pop()
            kt, vt = T_STR, T_ANY
            if self.peek() in ("<", "<<"):
                saved_a = self.i
                self.pop()
                kt = self.try_parse_type() or T_STR
                self.take(",")
                vt = self.try_parse_type() or T_ANY
                if not self.take(">"):
                    self.i = saved_a
                    self.skip_angles()
            ty = t_dict(kt, vt)
        elif self.peek_kind() == "IDENT" and (tok in self.struct_names or tok in self.enum_names or tok[0].isupper()):
            self.pop()
            if self.peek() in ("<", "<<"):
                self.skip_angles()
            while self.take(".") and self.peek_kind() == "IDENT":
                tok = self.pop().text
                if self.peek() in ("<", "<<"):
                    self.skip_angles()
            if tok in self.enum_names:
                ty = T_I64
            elif tok in self.struct_names:
                ty = t_struct(tok)
            else:
                ty = T_ANY
        else:
            self.i = saved
            return None

        self.take("?")  # nullable annotation
        while self.peek() == "[" and self.peek(1) in ("]", ","):
            self.pop()
            while self.take(","):
                ty = t_list(ty)
                self.grids = True
            self.take("]")
            ty = T_BYTES if ty == T_U8 else t_list(ty)
        self.take("?")
        return ty

    def parse(self) -> UIRModule:
        mod = UIRModule(name=self.module_name, source_lang="csharp", key_order=key_order("csharp", {t.text for t in self.tokens}))
        self._parse_top(mod)
        mod.grids = self.grids
        return mod

    def _parse_top(self, mod: UIRModule, end_tok: str = "<eof>") -> None:
        while self.peek() != end_tok and self.peek_kind() != "EOF":
            self._skip_attributes()
            if self.peek() == end_tok or self.peek_kind() == "EOF":
                break
            tok = self.peek()
            if tok == "global" and self.peek(1) == "using":
                self.pop()
            if self.peek() == "using":
                while self.peek() != ";" and self.peek_kind() != "EOF":
                    self.pop()
                self.take(";"); continue
            if self.peek() == "namespace":
                self.pop()
                while self.peek() not in ("{", ";") and self.peek_kind() != "EOF":
                    self.pop()
                if self.take("{"):
                    self._parse_top(mod, end_tok="}")
                    self.take("}")
                else:
                    self.take(";")
                continue
            mods: set[str] = set()
            while self.peek() in _CS_MODS:
                mods.add(self.pop().text)
            if self.peek() == end_tok or self.peek_kind() == "EOF":
                break
            if self.peek() == "enum":
                self._parse_enum(mod); continue
            if self.peek() in ("class", "struct", "record", "interface"):
                self._parse_type_decl(mod); continue
            # Top-level statements
            if mods:
                continue
            mod.main_body.extend(self.parse_stmt())

    def _parse_enum(self, mod: UIRModule) -> None:
        self.need("enum")
        name = self.pop().text
        self.enum_names.add(name)
        if self.take(":"):
            self.pop()
        self.need("{")
        variants: list[tuple[str, int]] = []
        val = 0
        while not self.take("}") and self.peek_kind() != "EOF":
            self._skip_attributes()
            if self.peek() == "}":
                self.pop(); break
            if self.peek_kind() == "IDENT":
                vname = self.pop().text
                if self.take("="):
                    e = self.parse_expr()
                    if isinstance(e, Lit) and isinstance(e.value, int):
                        val = e.value
                variants.append((vname, val))
                val += 1
            elif self.peek() != ",":
                self.pop()
            self.take(",")
        mod.enums.append(UIREnum(name=name, variants=variants))

    def _skip_until_body(self) -> None:
        while self.peek() not in ("{", "=>", ";", "}") and self.peek_kind() != "EOF":
            tok = self.peek()
            if tok == "(":
                self.skip_balanced("(", ")")
            elif tok == "[":
                self.skip_balanced("[", "]")
            else:
                self.pop()

    def _parse_type_decl(self, mod: UIRModule) -> None:
        is_value = self.peek() == "struct"
        interface = self.pop().text == "interface"
        if self.peek() in ("class", "struct"):
            is_value = self.pop().text == "struct"
        name = self.pop().text
        self.struct_names.add(name)
        if self.peek() == "<":
            self.skip_angles()
        bases = self.parse_bases()
        if not self.take("{"):
            self.take(";"); return

        fields: dict[str, UIRField] = {}
        methods: list[UIRFunc] = []
        static_methods: list[UIRFunc] = []
        constants: dict[str, UIRConst] = {}

        while not self.take("}") and self.peek_kind() != "EOF":
            self._skip_attributes()
            if self.peek() == ";":
                self.pop(); continue
            mods: set[str] = set()
            while self.peek() in _CS_MODS:
                mods.add(self.pop().text)
            if self.peek() in ("class", "struct", "record", "interface"):
                self._parse_type_decl(mod); continue
            if self.peek() == "enum":
                self._parse_enum(mod); continue
            if self.peek() in ("operator", "implicit", "explicit"):
                if self.peek() != "operator" or self.peek(1) in ("==", "!=", "true", "false"):   # the others fail where they are used
                    mod.main_body.append(ExprStmt(self.unparsed("an operator of the program's own")))
                self._skip_until_body()
                self._parse_body(is_void=False)
                continue
            # Constructor
            if self.peek() == name and self.peek(1) == "(":
                self.pop()
                params = self._parse_params()
                first = []
                if self.take(":"):
                    if self.take("base"):
                        first = [*self._drain_pending(), ExprStmt(Call("super", self.parse_arg_list()))]
                    else:
                        first = [ExprStmt(self.unparsed("a constructor that calls another"))]
                        self._skip_until_body()
                body = [*first, *self._parse_body(is_void=True)]
                if "static" in mods:
                    mod.main_body.append(ExprStmt(self.unparsed("static constructor")))
                    continue
                methods.append(UIRFunc(name=name, params=params, return_ty=T_VOID, body=body, is_ctor=True))
                continue
            # Indexer / explicit operator / conversion operator
            if self.peek() == "this" and self.peek(1) == "[":
                self.pop(); self.skip_balanced("[", "]")
                if self.peek() == "{": self.skip_balanced("{", "}")
                elif self.take("=>"): self.parse_expr(); self.take(";")
                continue
            ty = self.try_parse_type()
            if ty is None:
                self.pop(); continue
            if self.peek() == "this" and self.peek(1) == "[":
                self.pop(); self.skip_balanced("[", "]")
                if self.peek() == "{": self.skip_balanced("{", "}")
                elif self.take("=>"): self.parse_expr(); self.take(";")
                continue
            if self.peek() in ("operator", "implicit", "explicit"):
                if self.peek() != "operator" or self.peek(1) in ("==", "!=", "true", "false"):   # the others fail where they are used
                    mod.main_body.append(ExprStmt(self.unparsed("an operator of the program's own")))
                self._skip_until_body()
                self._parse_body(is_void=False)
                continue
            if self.peek_kind() != "IDENT":
                while self.peek() not in (";", "}") and self.peek_kind() != "EOF":
                    self.pop()
                self.take(";"); continue
            mname = self.pop().text
            if self.peek() == ".":
                while self.take(".") and self.peek_kind() == "IDENT":
                    mname = self.pop().text
            if self.peek() in ("<", "<<"):
                self.skip_angles()
            if self.peek() == "(":
                params = self._parse_params()
                if self.peek() == "where":
                    self._skip_until_body()
                body = self._parse_body(is_void=(ty == T_VOID))
                if not body and ("abstract" in mods or interface) and self.tokens[self.i - 1].text == ";":
                    methods.append(UIRFunc(name=mname, params=params, return_ty=ty, body=[], abstract=True, override="override" in mods))
                elif mname == "Main" and "static" in mods:
                    mod.main_body.extend(body)
                elif "static" in mods:
                    fn = UIRFunc(name=mname, params=params, return_ty=ty, body=body, is_static=True)
                    static_methods.append(fn)
                    mod.functions.append(fn)
                else:
                    methods.append(UIRFunc(name=mname, params=params, return_ty=ty, body=body, virtual="virtual" in mods, override="override" in mods))
            elif self.peek() == "{":
                # Auto-property / getter-setter property
                own, body = self._accessors()
                if own or interface or "abstract" in mods or "virtual" in mods or "override" in mods:
                    if (not own and not (interface or "abstract" in mods)) or "static" in mods:
                        body = [ExprStmt(self.unparsed(f"the property {mname}"))]
                    methods.append(UIRFunc(name=mname, params=[], return_ty=ty, body=body or [], getter=True, abstract=not own,
                                           virtual="virtual" in mods, override="override" in mods))
                    continue
                dv = self.parse_expr() if self.take("=") else None
                self.take(";")
                if "static" in mods:
                    mod.main_body.append(ExprStmt(self.unparsed(f"the static property {mname}")))
                fields[mname] = UIRField(mname, ty, dv)
            elif self.take("=>"):
                # Expression-bodied property -> zero-arg method
                val = self.parse_expr()
                self.take(";")
                fn = UIRFunc(name=mname, params=[], return_ty=ty, body=[Return(val)], is_static=("static" in mods), getter="static" not in mods,
                             virtual="virtual" in mods, override="override" in mods)
                (static_methods if "static" in mods else methods).append(fn)
            else:
                dv = self.parse_expr() if self.take("=") else None
                while self.peek() == "," and self.peek_kind(1) == "IDENT" and self.peek(2) in (",", ";", "=") and not mods & {"static", "const"}:
                    fields[mname] = UIRField(mname, ty, dv)
                    self.pop()
                    mname = self.pop().text
                    dv = self.parse_expr() if self.take("=") else None
                self.take(";")
                if ("const" in mods or ("static" in mods and "readonly" in mods)) and dv is not None:
                    c = UIRConst(mname, ty, dv)
                    constants[mname] = c
                    mod.constants.append(c)
                else:
                    fields[mname] = UIRField(mname, ty, dv)

        if fields or methods or bases or interface or (static_methods and not mod.main_body):
            mod.structs.append(UIRStruct(name=name, fields=list(fields.values()), methods=methods, static_methods=static_methods, constants=list(constants.values()), is_value=is_value, bases=bases, interface=interface))

    def _parse_body(self, is_void: bool = False) -> list[UIRStmt]:
        if self.take("=>"):
            e = self.parse_expr()
            self.take(";")
            return [ExprStmt(e)] if is_void else [Return(e)]
        if self.peek() == "{":
            return self.parse_block()
        self.take(";")
        return []

    def _parse_params(self) -> list[UIRParam]:
        self.need("(")
        params: list[UIRParam] = []
        if not self.take(")"):
            while True:
                self._skip_attributes()
                is_ref = False
                while self.peek() in ("this", "ref", "out", "in", "params"):
                    if self.peek() in ("ref", "out"):
                        is_ref = True
                    self.pop()
                ty = self.try_parse_type()
                if ty is None:
                    while self.peek() not in (",", ")") and self.peek_kind() != "EOF":
                        self.pop()
                    if not self.take(","): break
                    continue
                pname = self.pop().text if self.peek_kind() == "IDENT" else f"arg{len(params)}"
                dv = self.parse_expr() if self.take("=") else None
                params.append(UIRParam(pname, ty, dv, is_ref=is_ref))
                if not self.take(","):
                    break
            self.need(")")
        return params

    def parse_stmt(self) -> list[UIRStmt]:
        if self.peek() == "yield":
            self.pop()
            if self.take("break"):
                self.take(";")
                return [Return(None)]
            if self.take("return"):
                val = self.parse_expr()
                self.take(";")
                return [Return(val)]
        if self.peek() == "using" and self.peek(1) == "(":
            self.pop()
            self.skip_balanced("(", ")")
            return self.parse_stmt_or_block()
        if self.peek() == "using" and self.peek(1) != ";":
            self.pop()
            return [ExprStmt(self.unparsed("using, which disposes")), *self.parse_decl_or_expr_stmt()]
        if self.peek() == "lock" and self.peek(1) == "(":
            self.pop()
            self.skip_balanced("(", ")")
            return self.parse_stmt_or_block()
        if self.peek() in ("checked", "unchecked") and self.peek(1) == "{":
            checks = self.pop().text == "checked"
            return [*([ExprStmt(self.unparsed("checked arithmetic"))] if checks else []), *self.parse_block()]
        if self.peek() == "fixed" and self.peek(1) == "(":
            self.pop(); self.skip_balanced("(", ")")
            return self.parse_stmt_or_block()
        if self.peek() == "await" and self.peek(1) == "foreach":
            self.pop()
        if self.peek_kind() == "IDENT" and self.peek() != "default" and self.peek(1) == ":":
            self.pop(); self.pop()
            if self.peek() in ("}", ";"):
                return []
            return self.parse_stmt()
        if self.peek() == "foreach":
            self.pop()
            self.need("(")
            unpack: list[str] = []
            if (self.peek() == "var" and self.peek(1) == "(") or self.peek() == "(":
                self.take("var")
                self.pop()
                while self.peek() != ")" and self.peek_kind() != "EOF":
                    if self.take("var"):
                        pass
                    else:
                        saved_fe = self.i
                        if self.try_parse_type() is not None and self.peek_kind() == "IDENT" and self.peek(1) in (",", ")"):
                            pass
                        else:
                            self.i = saved_fe
                    if self.peek_kind() == "IDENT":
                        unpack.append(self.pop().text)
                    else:
                        self.pop()
                    if not self.take(","):
                        if self.peek() != ")":
                            while self.peek() not in (",", ")") and self.peek_kind() != "EOF":
                                self.pop()
                            self.take(",")
                self.need(")")
                ty = T_ANY
                vname = f"_um_item_{self.i}"
            else:
                ty = self.try_parse_type() or T_ANY
                vname = self.pop().text
            self.need("in")
            it = self.parse_expr()
            self.need(")")
            body = self.parse_stmt_or_block()
            if unpack:
                prefix = [
                    Decl(u, T_ANY, Index(Var(vname, T_ANY), Lit(T_I64, idx)))
                    for idx, u in enumerate(unpack) if u != "_"
                ]
                body = [*prefix, *body]
            return [ForEach(vname, ty, it, body)]
        if self.peek() == "Console" and self.peek(1) == "." and self.peek(2) in ("WriteLine", "Write"):
            nl = self.peek(2) == "WriteLine"
            self.pop(); self.pop(); self.pop()
            args = self.parse_arg_list()
            self.take(";")
            if len(args) > 1:
                return [Print(args=self._composite_format(args), newline=nl, sep="")]
            return [Print(args=args, newline=nl)]
        if self.peek() == "(" or (self.peek() == "var" and self.peek(1) == "("):
            decon = self._try_parse_tuple_deconstruct()
            if decon is not None:
                return decon
        saved_lf = self.i
        while self.peek() in ("static", "async", "unsafe", "extern", "ref", "readonly"):
            self.pop()
        lf_ty = self.try_parse_type()
        if lf_ty is not None and self.peek_kind() == "IDENT":
            lf_name = self.pop().text
            if self.peek() in ("<", "<<"):
                self.skip_angles()
            if self.peek() == "(":
                self._parse_params()
                self._parse_body(is_void=(lf_ty == T_VOID))
                return [Decl(lf_name, T_ANY, Lit(T_ANY, None))]
        self.i = saved_lf
        return super().parse_stmt()

    def _try_parse_tuple_deconstruct(self) -> list[UIRStmt] | None:
        saved = self.i
        outer_var = self.take("var")
        if not self.take("("):
            self.i = saved
            return None
        elems: list[tuple[str, UIRType, bool]] = []
        while self.peek() != ")" and self.peek_kind() != "EOF":
            is_decl = outer_var
            ty: UIRType = T_ANY
            if self.take("var"):
                is_decl = True
            else:
                saved_el = self.i
                parsed_ty = self.try_parse_type()
                if parsed_ty is not None and self.peek_kind() == "IDENT" and self.peek(1) in (",", ")"):
                    ty = parsed_ty
                    is_decl = True
                else:
                    self.i = saved_el
            if self.peek_kind() != "IDENT":
                self.i = saved
                return None
            elems.append((self.pop().text, ty, is_decl))
            if not self.take(","):
                break
        if len(elems) < 2 or not self.take(")") or not self.take("="):
            self.i = saved
            return None
        rhs = self.parse_expr()
        pending = self._drain_pending()
        self.take(";")
        tmp = f"_um_tup_{saved}"
        stmts: list[UIRStmt] = [*pending, Decl(tmp, T_ANY, rhs)]
        for idx, (vname, vty, is_decl) in enumerate(elems):
            if vname == "_":
                continue
            val = Index(Var(tmp, T_ANY), Lit(T_I64, idx))
            stmts.append(Decl(vname, vty, val) if is_decl else Assign(Var(vname, vty), val))
        return stmts

    def _composite_format(self, args):
        """``Console.WriteLine("{0} of {1}", a, b)`` as the values to print in order."""
        import re

        if not isinstance(args[0], Lit) or args[0].ty != T_STR:
            return [self.unparsed("format string that is not a literal")]
        parts = []
        for piece in re.split(r"(\{\{|\}\}|\{[^{}]*\})", args[0].value):
            if piece in ("{{", "}}"):
                parts.append(Lit(T_STR, piece[0]))
            elif piece.startswith("{"):
                if not piece[1:-1].isdigit() or int(piece[1:-1]) + 1 >= len(args):
                    return [self.unparsed(f"format field {piece}")]
                parts.append(args[int(piece[1:-1]) + 1])
            elif piece:
                parts.append(Lit(T_STR, piece))
        return parts

    def map_interpolated_str(self, raw: str) -> UIRExpr:
        # Parse $"hello {expr} world"
        parts: list[UIRExpr] = []
        i, n = 0, len(raw)
        buf: list[str] = []
        while i < n:
            if raw[i] == "{" and i + 1 < n and raw[i + 1] == "{":
                buf.append("{"); i += 2
            elif raw[i] == "}" and i + 1 < n and raw[i + 1] == "}":
                buf.append("}"); i += 2
            elif raw[i] == "{":
                if buf:
                    parts.append(Lit(T_STR, "".join(buf))); buf = []
                j = i + 1
                depth, paren_d, brack_d = 1, 0, 0
                cut = -1
                end = -1
                while j < n and depth > 0:
                    c = raw[j]
                    if raw.startswith('$@"', j) or raw.startswith('@$"', j) or raw.startswith('$"', j):
                        _, j = _scan_cs_interp(raw, j)
                        continue
                    if raw.startswith('@"', j):
                        j += 2
                        while j < n:
                            if raw[j : j + 2] == '""':
                                j += 2
                            elif raw[j] == '"':
                                j += 1
                                break
                            else:
                                j += 1
                        continue
                    if c == '"':
                        j += 1
                        while j < n:
                            if raw[j] == "\\" and j + 1 < n:
                                j += 2
                            elif raw[j] == '"':
                                j += 1
                                break
                            else:
                                j += 1
                        continue
                    if c == "'":
                        j += 1
                        while j < n:
                            if raw[j] == "\\" and j + 1 < n:
                                j += 2
                            elif raw[j] == "'":
                                j += 1
                                break
                            else:
                                j += 1
                        continue
                    if c == "(":
                        paren_d += 1
                    elif c == ")":
                        if paren_d > 0:
                            paren_d -= 1
                    elif c == "[":
                        brack_d += 1
                    elif c == "]":
                        if brack_d > 0:
                            brack_d -= 1
                    elif c == "{":
                        depth += 1
                    elif c == "}":
                        depth -= 1
                        if depth == 0:
                            end = j
                            j += 1
                            break
                    elif depth == 1 and paren_d == 0 and brack_d == 0:
                        if c == ":":
                            if j + 1 < n and raw[j + 1] == ":":
                                j += 2
                                continue
                            if cut == -1:
                                cut = j
                        elif c == "," and cut == -1:
                            cut = j
                    j += 1
                if end == -1:
                    buf.append(raw[i:]); break
                expr_end = cut if cut != -1 else end
                inner_src = raw[i + 1 : expr_end].strip()
                sub = CSharpFrontend(inner_src)
                sub.struct_names = self.struct_names
                sub.enum_names = self.enum_names
                e = sub.parse_expr()
                parts.append(e if e.ty == T_STR else Cast(e, T_STR))
                i = j
            else:
                buf.append(raw[i]); i += 1
        if buf:
            parts.append(Lit(T_STR, "".join(buf)))
        if not parts:
            return Lit(T_STR, "")
        cur = parts[0]
        for p in parts[1:]:
            cur = Intrinsic("str_concat", [cur, p], T_STR)
        return cur

    _CS_MATH_F64 = frozenset({
        "sqrt", "pow", "exp", "log", "log10", "log2", "sin", "cos", "tan",
        "asin", "acos", "atan", "atan2", "sinh", "cosh", "tanh", "floor", "round",
    })
    _CS_CHAR_MAP = {
        "IsDigit": ("char_is_digit", T_BOOL), "IsLetter": ("char_is_alpha", T_BOOL),
        "IsLetterOrDigit": ("char_is_alnum", T_BOOL), "IsWhiteSpace": ("char_is_space", T_BOOL),
        "ToLower": ("char_to_lower", T_I64), "ToUpper": ("char_to_upper", T_I64),
    }

    def map_member_call(self, recv: UIRExpr, method: str, args: list[UIRExpr]) -> UIRExpr:
        if method == "TryGetValue" and len(args) == 2 and (given := getattr(args[1], "out_as", None)) is not None:
            from universal_migrator.uir.source_rules import _plain

            if not (_plain(recv) and _plain(args[0])):
                return self.unparsed("TryGetValue of something that is worked out")
            self._pending_stmts.append(Decl(args[1].name, given, MethodCall(recv, "value_or_zero", [args[0]])))
            return MethodCall(deepcopy(recv), "ContainsKey", [deepcopy(args[0])])
        if isinstance(recv, Var):
            r = recv.name
            if r == "Math":
                m = method.lower()
                if m in ("abs", "min", "max", "clamp"): return Intrinsic(m, args, args[0].ty)
                if m == "ceiling": return Intrinsic("ceil", args, T_F64)
                if m in self._CS_MATH_F64: return Intrinsic(m, args, T_F64)
            elif r in ("int", "Int32", "long", "Int64") and method == "Parse":
                return Intrinsic("str_to_int", [args[0]], T_I32 if r in ("int", "Int32") else T_I64)
            elif r in ("double", "Double"):
                if method == "IsNaN": return Intrinsic("isnan", args, T_BOOL)
                if method == "IsInfinity": return Intrinsic("isinf", args, T_BOOL)
                if method == "Parse": return Intrinsic("str_to_float", [args[0]], T_F64)
            elif r == "char" and (spec := self._CS_CHAR_MAP.get(method)) is not None:
                return Intrinsic(spec[0], args, spec[1])
            elif r in ("string", "String"):
                if method == "IsNullOrEmpty" and len(args) == 1:
                    return Binary("==", Intrinsic("str_len", args, T_I64), Lit(T_I64, 0), T_BOOL)
                if method == "Join" and len(args) == 2:
                    return Intrinsic("str_join", args, T_STR)
        if method == "ToString" and not args: return Cast(recv, T_STR)
        return MethodCall(recv, method, args)


def parse_csharp_to_uir(source: str, module_name: str = "module") -> UIRModule:
    return CSharpFrontend(source, module_name).parse()
