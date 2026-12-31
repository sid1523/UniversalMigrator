"""Shared token stream & Pratt expression parser base for C, C++, Java, Rust, C#."""
from __future__ import annotations

from copy import deepcopy

from universal_migrator.uir.classes import caught
from universal_migrator.uir.frontends.brace_tokens import (
    Tok,
    parse_float_literal,
    parse_int_literal,
)
from universal_migrator.uir.library import grid
from universal_migrator.uir.nodes import (
    T_ANY,
    T_BOOL,
    T_BYTES,
    T_F64,
    T_I32,
    T_I64,
    T_LETTER,
    T_STR,
    T_U8,
    T_U16,
    T_U32,
    T_U64,
    T_VOID,
    Assign,
    AugAssign,
    Binary,
    Break,
    Call,
    Cast,
    Continue,
    Decl,
    DictLit,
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
    Return,
    Slice,
    StaticCall,
    Switch,
    SwitchCase,
    Ternary,
    Throw,
    TryCatch,
    TupleLit,
    UIRExpr,
    UIRStmt,
    UIRType,
    Unary,
    Var,
    While,
    t_list,
    t_struct,
)
from universal_migrator.uir.source_rules import block

_RUST_PREC = {"|": 62, "^": 64, "&": 66, "<": 50, "<=": 50, ">": 50, ">=": 50}   # these bind tighter than a comparison
BIN_PREC: dict[str, int] = {
    "??": 15,
    "||": 10,
    "&&": 20,
    "|": 30,
    "^": 35,
    "&": 40,
    "==": 50, "!=": 50,
    "<": 60, "<=": 60, ">": 60, ">=": 60,
    "<<": 70, ">>": 70, ">>>": 70,
    "+": 80, "-": 80,
    "*": 90, "/": 90, "%": 90,
}

AUG_OPS = frozenset({"+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>=", ">>>=", "??="})



def _step_before_continue(stmts: list[UIRStmt], step: list[UIRStmt]) -> list[UIRStmt]:
    """A ``for`` turned into ``while``: ``continue`` must still run the step."""
    out: list[UIRStmt] = []
    for st in stmts:
        if isinstance(st, Continue):
            out.extend(deepcopy(step))
        elif isinstance(st, If):
            st = If(st.cond, _step_before_continue(st.then_body, step), _step_before_continue(st.else_body, step))
        elif isinstance(st, Switch):
            for case in st.cases:
                case.body = _step_before_continue(case.body, step)
        elif isinstance(st, TryCatch):
            st.try_body = _step_before_continue(st.try_body, step)
            st.catch_body = _step_before_continue(st.catch_body, step)
        out.append(st)
    return out


# Catching these is catching whatever the body can raise.


def _leaves(body: list[UIRStmt]) -> bool:
    """Whether control never runs off the end of these statements."""
    if not body:
        return False
    last = body[-1]
    if isinstance(last, If):
        if getattr(last, "is_block", False):
            return _leaves(last.then_body)
        return _leaves(last.then_body) and _leaves(last.else_body)
    return isinstance(last, (Return, Throw, Break, Continue)) or (isinstance(last, While) and isinstance(last.cond, Lit) and last.cond.value is True and not any(isinstance(s, Break) for s in last.body))


def _root(e) -> str | None:
    while isinstance(e, (Index, FieldAccess)):
        e = e.receiver
    return e.name if isinstance(e, Var) else None


def _bounds_are_fixed(name: str, stop: UIRExpr, step: UIRExpr, body: list[UIRStmt]) -> bool:
    """A counted range fixes its bounds once; C checks them on every turn."""
    from universal_migrator.uir.closed import walk

    bounds = list(walk([stop, step]))
    names = {name} | {n.name for n in bounds if isinstance(n, Var)}
    simple = all(isinstance(n, (Var, Lit, Binary, Unary, Cast)) for n in bounds)
    for node in walk(body):
        if isinstance(node, (Assign, AugAssign)) and (_root(node.target) in names if isinstance(node.target, Var) or not simple else False):
            return False
        if isinstance(node, Intrinsic) and node.name in ("post_inc", "post_dec", "pre_inc", "pre_dec") and node.args and _root(node.args[0]) in names:
            return False
        if not simple and isinstance(node, (Call, MethodCall, StaticCall, Intrinsic)):
            touched = [*node.args, *([node.receiver] if isinstance(node, MethodCall) else [])]
            changes = not isinstance(node, Intrinsic) or (node.name.startswith(("list_", "dict_", "str_push")) and not node.name.endswith(("_len", "_get")))
            if changes and any(_root(a) in names for a in touched):
                return False
    return not any(
        isinstance(n, (Call, StaticCall)) or (isinstance(n, FieldAccess) and n.field_name not in ("length", "Length", "Count"))
        or (isinstance(n, MethodCall) and (n.args or n.method not in ("size", "length", "len"))) for n in bounds)


# ``long`` and pointers are left out: their size depends on the platform
_SIZES = {
    "char": 1, "bool": 1, "int8_t": 1, "uint8_t": 1, "short": 2, "int16_t": 2, "uint16_t": 2, "int": 4, "int32_t": 4,
    "uint32_t": 4, "float": 4, "double": 8, "long long": 8, "int64_t": 8, "uint64_t": 8,
}
# Signed types narrower than any UIR scalar: casts to them are handled, variables of them are rejected
NARROW = {"byte": 8, "sbyte": 8, "i8": 8, "short": 16, "i16": 16}


def sign_extend(value: UIRExpr, bits: int) -> UIRExpr:
    """The low ``bits`` of ``value`` as a signed number."""
    low = Binary("&", value, Lit(value.ty if value.ty in (T_I32, T_I64) else T_I32, (1 << bits) - 1), value.ty if value.ty in (T_I32, T_I64) else T_I32)
    sign = Lit(T_I32, 1 << (bits - 1))
    return Binary("-", Binary("^", Cast(low, T_I32), sign, T_I32), sign, T_I32)


_LIMITS = {"i8": (8, 1), "i16": (16, 1), "i32": (32, 1), "i64": (64, 1), "isize": (64, 1), "u8": (8, 0), "u16": (16, 0), "u32": (32, 0), "u64": (64, 0), "usize": (64, 0)}
_NUMBER_WORDS = {"byte", "short", "int", "long", "float", "double", "char", "uint", "ulong", "ushort", "sbyte",
                 "uint8_t", "uint16_t", "uint32_t", "uint64_t", "int8_t", "int16_t", "int32_t", "int64_t", "size_t"}


class BraceBaseParser:
    def __init__(self, tokens: list[Tok], lang: str) -> None:
        self.tokens = tokens
        self._n = len(tokens)
        self._last = self._n - 1
        self.lang = lang
        self.i = 0
        self.struct_names: set[str] = set()
        self._caught_names: list[str | None] = []
        self._tries = 0
        self.grids = False   # C#: whether ``int[,]`` is used
        self.enum_names: set[str] = set()
        self.typedefs: dict[str, UIRType] = {}
        self._pending_stmts: list[UIRStmt] = []
        self._no_struct_lit: bool = False

    def _drain_pending(self) -> list[UIRStmt]:
        if not self._pending_stmts:
            return []
        out = self._pending_stmts
        self._pending_stmts = []
        return out

    def part_of(self, of: UIRExpr, start: UIRExpr | None, stop: UIRExpr | None, closed: bool) -> UIRExpr:
        """``of[start..stop]``"""
        if closed:
            raise ValueError("a part whose end is included")
        return Slice(of, start, stop, None)

    def cur(self) -> Tok:
        return self.tokens[self.i] if self.i < self._n else self.tokens[-1]

    def peek(self, offset: int = 0) -> str:
        idx = self.i + offset
        if idx >= self._n:
            return "<eof>"
        t = self.tokens[idx]
        if t.kind in ("OP", "IDENT", "INT", "FLOAT"):
            return t.text
        return f"<{t.kind.lower()}>"

    def peek_kind(self, offset: int = 0) -> str:
        idx = self.i + offset
        return self.tokens[idx].kind if idx < self._n else "EOF"

    def pop(self) -> Tok:
        t = self.tokens[self.i] if self.i < self._n else self.tokens[-1]
        if self.i < self._last:
            self.i += 1
        return t

    def take(self, text: str) -> bool:
        if self.peek() == text:
            self.i += 1
            return True
        return False

    def need(self, text: str) -> Tok:
        if self.peek() != text:
            t = self.cur()
            raise ValueError(f"{self.lang} line {t.line}:{t.col}: expected {text!r}, got {t.text!r}")
        return self.pop()

    def skip_balanced(self, open_ch: str, close_ch: str) -> None:
        if not self.take(open_ch):
            return
        depth = 1
        while depth > 0 and self.peek_kind() != "EOF":
            tok = self.pop()
            if tok.kind != "OP":
                continue
            t = tok.text
            if t == open_ch:
                depth += 1
            elif t == close_ch:
                depth -= 1

    def skip_angles(self) -> None:
        if self.peek() not in ("<", "<<"):
            return
        saved = self.i
        tok0 = self.pop().text
        depth = 2 if tok0 == "<<" else 1
        nested = 0
        brace_in_generic = 0
        prev_text = tok0
        while depth > 0 and self.peek_kind() != "EOF":
            tok = self.pop()
            if tok.kind != "OP":
                prev_text = tok.text
                continue
            t = tok.text
            if t in ("(", "["):
                nested += 1
            elif t in (")", "]"):
                if nested > 0:
                    nested -= 1
            elif self.lang == "rust" and t == "{" and (brace_in_generic > 0 or prev_text in ("<", ",")):
                brace_in_generic += 1
            elif self.lang == "rust" and t == "}" and brace_in_generic > 0:
                brace_in_generic -= 1
            elif brace_in_generic > 0:
                pass
            elif nested == 0 and t == "<":
                depth += 1
            elif nested == 0 and t == "<<":
                depth += 2
            elif nested == 0 and t == ">":
                depth -= 1
            elif nested == 0 and t == ">>":
                depth -= 2
            elif nested == 0 and t == ">>>":
                depth -= 3
            elif nested == 0 and t in (";", "{", "}"):
                self.i = saved
                return
            prev_text = t

    # --- Hooks subclasses override ---
    def try_parse_type(self) -> UIRType | None:
        return None

    def map_call(self, callee: str, args: list[UIRExpr]) -> UIRExpr:
        return Call(callee, args)

    def map_member_call(self, recv: UIRExpr, method: str, args: list[UIRExpr]) -> UIRExpr:
        return MethodCall(recv, method, args)

    def map_static_call(self, owner: str, method: str, args: list[UIRExpr]) -> UIRExpr:
        return StaticCall(owner, method, args)

    def map_interpolated_str(self, raw: str) -> UIRExpr:
        return Lit(T_STR, raw)

    # --- Expression parsing ---
    def parse_expr(self, min_prec: int = 1) -> UIRExpr:
        left = self.parse_unary()
        while True:
            op = self.peek()
            kind = self.peek_kind()
            # Rust `as Type` cast
            if self.lang == "rust" and kind == "IDENT" and op == "as" and min_prec <= 95:
                self.pop()
                ty = self.try_parse_type()
                if ty is not None:
                    is_char = self.tokens[self.i - 1].text == "char"
                    left = self.cast_to(left, ty)
                    left.is_char = is_char
                    continue
            # Ternary ?:
            if kind == "OP" and op == "?" and min_prec <= 5 and self.lang != "rust":
                self.pop()
                yes = self.parse_expr(1)
                self.need(":")
                no = self.parse_expr(5)
                left = Ternary(left, yes, no)
                continue
            # C# switch expression, `as Type`, and `is` patterns
            if self.lang == "csharp" and kind == "IDENT" and op == "switch" and self.peek(1) == "{" and min_prec <= 5:
                self.pop()
                self.skip_balanced("{", "}")
                left = self.unparsed("switch expression")
                continue
            if self.lang == "csharp" and kind == "IDENT" and op == "as" and min_prec <= 60:
                self.pop()
                self.try_parse_type()
                continue
            # Java instanceof / C# is operator
            if self.lang in ("java", "csharp") and kind == "IDENT" and op in ("instanceof", "is") and min_prec <= 60:
                self.pop()
                if self.lang == "csharp" and op == "is":
                    left = self._parse_cs_is_pattern(left)
                    continue
                self.try_parse_type()
                if self.peek_kind() == "IDENT":
                    self.pop()
                left = Lit(T_BOOL, True)
                continue
            # C/C++/Java/C# assignment and compound-assignment inside expressions: (x = f()) / (x += k)
            if self.lang in ("c", "cpp", "java", "csharp") and kind == "OP" and op in ("=", *AUG_OPS) and min_prec <= 2 and isinstance(left, (Var, Index, FieldAccess)):
                self.pop()
                rhs = self.parse_expr(2)
                if op == "=":
                    self._pending_stmts.append(Assign(deepcopy(left), rhs))
                elif op == "??=":
                    self._pending_stmts.append(If(Binary("==", deepcopy(left), Lit(T_ANY, None), T_BOOL), [Assign(deepcopy(left), rhs)]))
                else:
                    self._pending_stmts.append(AugAssign(deepcopy(left), op[:-1], rhs))
                continue
            if kind != "OP":
                break
            if self.lang == "rust" and op in ("..", "..=") and min_prec <= 3:
                self.pop()
                last = self.parse_expr(4) if self.peek() not in (")", "]", "}", ",", ";", "{") else Lit(T_VOID, None)
                left = self.unparsed("range used as a value") if isinstance(left, Intrinsic) else Intrinsic("range_value", [left, last, Lit(T_BOOL, op == "..=")], T_ANY)
                continue
            prec = _RUST_PREC.get(op, BIN_PREC.get(op)) if self.lang == "rust" else BIN_PREC.get(op)
            if prec is None or prec < min_prec:
                break
            self.pop()
            if self.lang == "cpp" and self.peek() == "...":
                if self.peek(1) == ")":
                    self.pop()
                    return left
                if BIN_PREC.get(self.peek(1)) is not None:
                    self.pop()
                    continue
            right = self.parse_expr(prec + 1)
            if op == "??":
                left = Ternary(Binary("!=", left, Lit(T_ANY, None), T_BOOL), left, right)
            else:
                left = Binary(op, left, right)
            if self.lang == "cpp" and self.peek() == "...":
                self.pop()
        return left

    def _try_unknown_ptr_cast(self) -> UIRType | None:
        if self.lang not in ("c", "cpp"):
            return None
        saved = self.i
        while self.peek() in ("const", "volatile", "restrict", "__restrict", "__restrict__", "struct", "enum", "union"):
            self.pop()
        if self.peek_kind() == "IDENT":
            tname = self.pop().text
            stars = 0
            while self.peek() in ("const", "volatile", "restrict", "__restrict", "__restrict__", "*"):
                if self.pop().text == "*":
                    stars += 1
            if self.peek() == ")":
                if stars > 0:
                    return t_struct(tname) if tname in self.struct_names else T_ANY
                # Single-ident unknown typedef cast like (uint32x4)expr when followed by unary operand
                nxt_kind = self.peek_kind(1)
                nxt = self.peek(1)
                if nxt_kind in ("IDENT", "INT", "FLOAT", "STR", "CHAR") or nxt in ("(", "!", "~", "*", "&"):
                    return T_ANY
        self.i = saved
        return None

    def _zeros(self, sizes: list[UIRExpr | None], ty: UIRType) -> UIRExpr:
        size = sizes[0]
        if len(sizes) == 1 or self.lang not in ("c", "cpp"):
            return Intrinsic("bytes_new", [size], T_BYTES) if ty == T_BYTES else Intrinsic("list_zeros", [size], ty)
        if isinstance(size, Var) and size.name in getattr(self, "enumerators", {}):
            size = Lit(T_I64, self.enumerators[size.name])
        if not isinstance(size, Lit) or not isinstance(size.value, int) or size.value > 256 or ty.kind != "list":
            return self.unparsed("an array of arrays whose length is not a small number")
        rows = ListLit(ty.params[0], [self._zeros(sizes[1:], ty.params[0]) for _ in range(size.value)])
        rows.ty = ty
        return rows

    def _filled(self, given: list[UIRExpr], ty: UIRType) -> UIRExpr:
        """``std::vector<int>(count, value)``"""
        zero = Lit(ty.params[0], {"f64": 0.0, "bool": False, "str": ""}.get(ty.params[0].kind, 0))
        return Intrinsic("list_fill", [given[0], given[1] if len(given) == 2 else zero], ty)

    def _typed_rows(self, init: UIRExpr, ty: UIRType) -> None:
        """``{{1, 2}, {3, 4}}`` where an array of arrays is wanted: the numbers have the type of its items."""
        if not isinstance(init, ListLit) or ty.kind != "list" or not ty.params:
            return
        inner = ty.params[0]
        if inner.kind != "list" and init.ty.kind == "list" and not init.items:
            init.elem_ty, init.ty = inner, ty
        for item in init.items if inner.kind == "list" else ():
            self._typed_rows(item, inner)
        if inner.kind == "list":
            init.elem_ty, init.ty = inner, ty
        elif inner in (T_I32, T_I64, T_F64) and init.items:
            for item in init.items:
                if isinstance(item, Lit) and item.ty.is_int:
                    item.ty, item.value = inner, float(item.value) if inner == T_F64 else item.value
            init.elem_ty, init.ty = inner, ty

    def _whole_struct(self, init: ListLit, ty: UIRType) -> UIRExpr:
        """``{"bolts", 120, 0.25}`` or designated ``{.y = 5, .x = 2}`` for plain or nested structs."""
        fields = next((s.fields for s in getattr(self, "structs", ()) if s.name == ty.name), None)
        plain = {"str"} | {t.kind for t in (T_I32, T_I64, T_F64, T_U8, T_U16, T_U32, T_U64, T_BOOL)}
        if not fields or any(f.ty.kind not in plain and f.ty.kind != "struct" for f in fields):
            return self.unparsed(f"braces initialize a {ty.name}")
        by_name = {f.name: f for f in fields}
        has_desig = any(getattr(i, "designator", None) for i in init.items)
        if has_desig:
            assigned: dict[str, UIRExpr] = {}
            pos = 0
            for raw_item in init.items:
                fname = getattr(raw_item, "designator", None)
                if fname is not None:
                    if fname not in by_name:
                        return self.unparsed(f"braces initialize a {ty.name} with unknown field {fname}")
                    assigned[fname] = raw_item
                    pos = [f.name for f in fields].index(fname) + 1
                elif pos < len(fields):
                    assigned[fields[pos].name] = raw_item
                    pos += 1
                else:
                    return self.unparsed(f"braces initialize a {ty.name}")
            items = [
                assigned[f.name] if f.name in assigned
                else (ListLit(T_ANY, []) if f.ty.kind == "struct" else Lit(f.ty, 0.0 if f.ty == T_F64 else (False if f.ty == T_BOOL else 0)))
                for f in fields
            ]
        else:
            if len(init.items) > len(fields):
                return self.unparsed(f"braces initialize a {ty.name}")
            if any(isinstance(i, ListLit) and f.ty.kind != "struct" for i, f in zip(init.items, fields)):
                return self.unparsed(f"braces initialize a {ty.name}")
            items = list(init.items)
            for field in fields[len(items):]:
                if field.ty == T_STR:
                    return self.unparsed(f"braces initialize a {ty.name} without its text {field.name}")
                if field.ty.kind == "struct":
                    items.append(ListLit(T_ANY, []))
                else:
                    items.append(Lit(field.ty, 0.0 if field.ty == T_F64 else (False if field.ty == T_BOOL else 0)))
        made = []
        for item, field in zip(items, fields):
            if field.ty.kind == "struct":
                if isinstance(item, ListLit):
                    nested = self._whole_struct(item, field.ty)
                    if isinstance(nested, Intrinsic) and nested.name.startswith("unparsed:"):
                        return nested
                    item = nested
            elif isinstance(item, ListLit):
                return self.unparsed(f"braces initialize a {ty.name}")
            elif isinstance(item, Lit) and item.ty.is_int and field.ty == T_F64:
                item = Lit(T_F64, float(item.value))
            elif field.ty == T_STR and not (item.ty == T_STR or (isinstance(item, (Var, Index, FieldAccess)) and item.ty.kind == "any")):   # validate_closed looks at its type
                return self.unparsed(f"braces initialize a {ty.name} with a text that is not a literal")
            elif isinstance(item, Lit) and item.ty.is_int and field.ty.is_int:
                item = Lit(field.ty, item.value)
            elif field.ty != T_STR and not (isinstance(item, Lit) and item.ty == field.ty):
                item = Cast(item, field.ty)
            made.append(item)
        return NewStruct(ty.name, made)

    def _whole_array(self, init: UIRExpr | None, sizes: list[UIRExpr | None], ty: UIRType) -> UIRExpr | None:
        """``int a[6] = {1, 2}`` has six items, and the ones not named are zero."""
        if self.lang == "c" and ty.kind == "struct" and isinstance(init, ListLit):
            return self._whole_struct(init, ty)
        if self.lang in ("java", "csharp"):
            self._typed_rows(init, ty)
        if not sizes or not isinstance(init, ListLit) or self.lang not in ("c", "cpp"):
            return init
        inner = ty.params[0] if ty.kind == "list" and ty.params else T_U8
        size = sizes[0]
        if isinstance(size, Var) and size.name in getattr(self, "enumerators", {}):
            size = Lit(T_I64, self.enumerators[size.name])
        if size is not None:
            zero = Lit(inner, 0.0 if inner == T_F64 else 0) if len(sizes) == 1 and inner.is_numeric else None
            missing = size.value - len(init.items) if isinstance(size, Lit) and isinstance(size.value, int) else None
            if missing is None or missing < 0 or (missing and (zero is None or missing > 4096)):
                return self.unparsed("an array with fewer values than its size")
            init.items += [Lit(inner, zero.value) for _ in range(missing)]
        init.items = [self._whole_array(item, sizes[1:], inner) for item in init.items]
        if self.lang == "c" and inner.kind == "struct":
            init.elem_ty, init.ty = inner, ty
        if len(sizes) > 1 and ty.kind == "list":
            init.elem_ty, init.ty = inner, ty
            for item in init.items:
                if isinstance(item, ListLit) and inner.kind == "list":
                    item.elem_ty, item.ty = inner.params[0], inner
                    for value in item.items:
                        if isinstance(value, Lit) and value.ty.is_int and inner.params[0].is_int:
                            value.ty = inner.params[0]
        return init

    def _array_count(self) -> UIRExpr | None:
        """``sizeof a / sizeof a[0]``, with or without parentheses, of a name that only ever declares an array of known length."""
        words = [self.tokens[k].text for k in range(self.i, min(self.i + 14, self._n))]
        whole = 2 if words[1:2] != ["("] else 4
        name = words[1 if whole == 2 else 2] if len(words) > 4 else ""
        if words[:whole] != (["sizeof", name] if whole == 2 else ["sizeof", "(", name, ")"]) or words[whole:whole + 2] != ["/", "sizeof"]:
            return None
        rest = words[whole + 2:]
        for one in ([name, "[", "0", "]"], ["*", name]):
            for form in (one, ["(", *one, ")"]):
                if rest[:len(form)] == form and name.isidentifier() and self._is_fixed_array(name):
                    self.i += whole + 2 + len(form)
                    return Cast(Intrinsic("list_len", [Var(name)], T_I64), T_U64)
        return None

    def _is_fixed_array(self, name: str) -> bool:
        found = False
        for k in range(1, self._n - 1):
            before = self.tokens[k - 1]
            if self.tokens[k].text != name or self.tokens[k].kind != "IDENT" or not (before.kind == "IDENT" or before.text in ("*", "&", "]")):
                continue
            if before.text in ("return", "sizeof", "case", "else", "do", "goto"):
                continue
            if before.text in ("*", "&") and self.tokens[k - 2].kind != "IDENT" and self.tokens[k - 2].text not in ("*", ">"):
                continue   # a pointer that is read, not a declaration
            at = k + 1
            if self.tokens[at].text != "[":
                return False   # a pointer, a parameter or a plain variable of that name
            depth = 0
            while at < self._n:
                depth += {"[": 1, "]": -1}.get(self.tokens[at].text, 0)
                at += 1
                if depth == 0:
                    break
            if self.tokens[at].text not in ("=", ";") or before.text == "char" or self.tokens[at + 1].kind == "STR":
                return False
            found = True
        return found

    def _array_element_size(self, name: str) -> int | None:
        """The size of one element of ``name`` where that is only ever an array of known length of a type with a fixed size."""
        if not self._is_fixed_array(name):
            return None
        sizes = set()
        for k in range(1, self._n - 1):
            if self.tokens[k].text != name or self.tokens[k + 1].text != "[" or self.tokens[k - 1].kind != "IDENT" or self.tokens[k - 1].text in (
                    "return", "sizeof", "case", "else", "do", "goto"):
                continue
            words, at = [], k - 1
            while at >= 0 and self.tokens[at].kind == "IDENT":
                words.insert(0, self.tokens[at].text)
                at -= 1
            end = k + 1
            depth = 0
            while end < self._n:
                depth += {"[": 1, "]": -1}.get(self.tokens[end].text, 0)
                end += 1
                if depth == 0:
                    break
            many = self.tokens[k + 2:end]
            if any(t.text == "[" for t in many):
                return None   # an array of arrays
            sizes.add(_SIZES.get(" ".join(w for w in words if w not in ("static", "const", "signed", "unsigned", "register", "volatile")) or "int"))
        return sizes.pop() if len(sizes) == 1 else None

    def parse_unary(self) -> UIRExpr:
        tok = self.peek()
        kind = self.peek_kind()
        if kind == "OP" and tok in ("-", "+", "!", "~"):
            self.pop()
            if tok == "-" and self.lang == "csharp" and self.peek_kind() == "INT" and self.peek(1) != ".":
                digits = self.peek().lower().replace("_", "").rstrip("l")
                if digits in ("2147483648", "9223372036854775808"):   # the least int and long are one literal with their sign
                    long = self.peek().lower().endswith("l") or digits[0] == "9"
                    self.pop()
                    return Lit(T_I64 if long else T_I32, -int(digits))
            return Unary(tok, self.parse_unary())
        if kind == "OP" and tok == "^" and self.lang == "csharp":
            self.pop()
            return Unary("-", self.parse_unary())
        if kind == "OP" and tok in ("++", "--"):
            self.pop()
            operand = self.parse_unary()
            if self.lang in ("c", "cpp") and isinstance(operand, (Var, Index, FieldAccess)):
                self._pending_stmts.append(AugAssign(operand, "+" if tok == "++" else "-", Lit(T_I64, 1)))
                return operand
            return Intrinsic("pre_inc" if tok == "++" else "pre_dec", [operand])
        if kind == "OP" and tok in ("*", "&") and self.lang in ("c", "cpp", "rust"):
            # Pointer deref / address-of / Rust &mut
            self.pop()
            changing = self.lang == "rust" and self.take("mut")
            inner = self.parse_unary()
            if self.lang == "rust":
                if tok == "&":
                    inner.borrowed = "mut" if changing else "ref"
                elif isinstance(inner, Var):
                    inner.deref = True
                elif isinstance(inner, Index):
                    inner.borrowed = ""   # *map.entry(k).or_insert(0) is what is there now
            cursors = getattr(self, "_char_cursors", ())
            if tok == "*" and cursors:
                advance = isinstance(inner, Intrinsic) and inner.name == "post_inc"
                ptr = inner.args[0] if advance else inner
                if isinstance(ptr, Var) and ptr.name in cursors:
                    return Intrinsic("c_char_next" if advance else "c_char_peek", [ptr], T_I32)
            if self.lang == "c" and tok == "*" and isinstance(inner, Intrinsic) and inner.name == "post_inc" and isinstance(inner.args[0], Var):
                return Intrinsic("c_char_next", [inner.args[0]], T_I32)
            if isinstance(inner, Intrinsic) and inner.name in ("post_inc", "post_dec"):
                raise ValueError("unsupported pointer increment inside expression")
            if self.lang == "c" and tok == "*" and isinstance(inner, Var):
                inner.deref = True
            if self.lang == "cpp" and tok == "*":
                inner.starred = True
            if self.lang == "c" and tok == "&":
                inner.address = True
            return inner
        if kind == "IDENT" and tok == "typename" and self.lang == "cpp":
            self.pop()
            return self.parse_unary()
        if kind == "IDENT" and tok == "sizeof" and self.lang in ("c", "cpp"):
            if (counted := self._array_count()) is not None:
                return counted
            self.pop()
            if self.lang == "cpp":
                self.take("...")
            size = None
            if self.peek() == "(":
                words = []
                while words.count("(") == 0 or words.count("(") != words.count(")"):
                    words.append(self.pop().text)
                size = _SIZES.get(" ".join(w for w in words[1:-1] if w not in ("const", "signed", "unsigned")) or "int")
                if not size and len(words) == 3 and (element := self._array_element_size(words[1])):
                    return Binary("*", Cast(Intrinsic("list_len", [Var(words[1])], T_I64), T_U64), Lit(T_U64, element), T_U64)
                if not size and self.lang == "c":
                    return Var("sizeof " + ("*" + words[2] if words[1] == "*" else " ".join(words[1:-1])))   # only malloc and calloc take this
            elif self.lang == "c" and self.peek() == "*" and self.peek_kind(1) == "IDENT":
                self.pop()
                return Var("sizeof *" + self.pop().text)
            else:
                self.pop()
            return Lit(T_I64, size) if size else self.unparsed("sizeof something whose size depends on the platform")
        # C-style cast: (Type)expr or compound literal (Type){...}
        if kind == "OP" and tok == "(" and self.lang in ("c", "cpp", "java", "csharp"):
            saved = self.i
            self.pop()
            ty = self.try_parse_type()
            if ty is None:
                ty = self._try_unknown_ptr_cast()
            if ty is not None and self.take(")"):
                if self.lang in ("c", "cpp") and self.peek() == "{":
                    lit = self.parse_brace_init()
                    return lit if ty == T_ANY else self.cast_to(lit, ty)
                nxt = self.peek()
                nxt_kind = self.peek_kind()
                had_ptr_or_multi = (self.i - saved) >= 4 or any(self.tokens[k].text == "*" for k in range(saved + 1, self.i - 1))
                is_number = self.i - saved == 3 and self.tokens[saved + 1].text in _NUMBER_WORDS   # no variable can have such a name
                ambig_bin = (";", ",", ")", "]", "}", "==", "!=", "<", ">", "<=", ">=", "&&", "||", "/", "%")
                if not had_ptr_or_multi and not is_number:
                    ambig_bin = (*ambig_bin, "+", "-", "*")
                is_paren_call = (
                    (nxt == "(" and self.peek(1) == ")")
                    or (self.lang == "cpp" and nxt == "(" and any(self.tokens[k].text == "::" for k in range(saved + 1, self.i - 1)))
                )
                if not is_paren_call and not (nxt_kind == "OP" and nxt in ambig_bin):
                    is_char = self.lang != "c" and self.tokens[saved + 1].text in ("char", "Character") and self.i - saved == 3
                    value = self.parse_unary()
                    if is_char and self.lang != "cpp":
                        value = Binary("&", value, Lit(T_I64, 0xFFFF), T_I64)
                    out = self.cast_to(value, ty)
                    out.is_char = is_char
                    return out
            self.i = saved
        return self.parse_postfix()

    def parse_postfix(self, allow_inc: bool = True) -> UIRExpr:
        expr = self.parse_primary()
        while True:
            tok = self.peek()
            kind = self.peek_kind()
            if kind == "OP" and tok == "(":
                args = self.parse_arg_list()
                if isinstance(expr, Cast):
                    expr = expr.expr
                if isinstance(expr, Var):
                    expr = self.map_call(expr.name, args)
                elif isinstance(expr, FieldAccess):
                    if isinstance(expr.receiver, Var) and expr.receiver.name in self.struct_names:
                        expr = self.map_static_call(expr.receiver.name, expr.field_name, args)
                    else:
                        expr = self.map_member_call(expr.receiver, expr.field_name, args)
                else:
                    expr = MethodCall(expr, "call", args)
            elif self.lang == "rust" and kind == "FLOAT" and tok.startswith(".") and tok[1:].isdigit():
                idx_s = self.pop().text[1:]
                expr = Index(expr, Lit(T_I64, int(idx_s)))
                expr.tuple_part = True
            elif self.lang == "cpp" and kind == "OP" and tok == "{" and isinstance(expr, (Var, FieldAccess)):
                init = self.parse_brace_init()
                if isinstance(expr, FieldAccess) and isinstance(expr.receiver, Var) and expr.receiver.name == "std" and expr.field_name == "string":
                    expr = init.items[0] if isinstance(init, ListLit) and len(init.items) == 1 else Lit(T_STR, "")
                else:
                    if isinstance(expr, Var) and expr.name in self.struct_names:
                        init.of = expr.name
                    expr = init
            elif self.lang == "rust" and kind == "OP" and tok == "{" and not self._no_struct_lit and (
                (isinstance(expr, Var) and (expr.name[:1].isupper() or expr.name == "Self"))
                or (isinstance(expr, FieldAccess) and expr.field_name[:1].isupper())
            ):
                self.pop()
                sargs: list[UIRExpr] = []
                told: list[str] = []
                rest = None
                if not self.take("}"):
                    while self.peek() != "}" and self.peek_kind() != "EOF":
                        if hasattr(self, "_skip_attributes"):
                            self._skip_attributes()
                        if self.peek() == "}":
                            break
                        if self.take(".."):
                            if self.peek() != "}":
                                rest = self.parse_expr()
                            self.take(",")
                            break
                        if self.peek_kind() == "IDENT" and self.peek(1) == ":":
                            told.append(self.pop().text); self.pop()
                            sargs.append(self.parse_expr())
                        elif self.peek_kind() == "IDENT":
                            told.append(self.peek())
                            sargs.append(Var(self.pop().text))
                        else:
                            sargs.append(self.parse_expr())
                        if not self.take(","):
                            break
                    self.take("}")
                sname = expr.name if isinstance(expr, Var) else expr.field_name
                expr = self.with_fields(sname, told, sargs, rest) if sname in self.struct_names else self.unparsed(f"literal of unknown type {sname}")
            elif kind == "OP" and tok == "[":
                if self.lang in ("java", "csharp") and self.peek(1) == "]":
                    while self.peek() == "[" and self.peek(1) == "]":
                        self.pop(); self.pop()
                    if self.lang == "java" and self.peek() == "." and self.peek(1) == "class":
                        self.pop(); self.pop()
                    elif self.lang == "java" and self.peek() == "::" and self.peek(1) == "new":
                        self.pop(); self.pop()
                    expr = self.unparsed("array type used as a value")
                    continue
                self.pop()
                if self.lang in ("rust", "csharp") and self.peek() in ("..", "..="):
                    self.pop()
                    closed = self.lang == "rust" and self.tokens[self.i - 1].text == "..="
                    stop_e = None if self.peek() == "]" else self.parse_expr()
                    self.need("]")
                    expr = self.part_of(expr, None, stop_e, closed)
                    continue
                idx = self.parse_expr(4) if self.lang == "rust" else self.parse_expr()
                if self.lang == "csharp" and self.peek() == ",":
                    idxs = [idx]
                    while self.take(","):
                        idxs.append(self.parse_expr())
                    self.need("]")
                    self.grids = True
                    expr = Index(Index(expr, idx), idxs[1]) if len(idxs) == 2 else self.unparsed("an array with more than two dimensions")
                    continue
                if self.lang in ("rust", "csharp") and self.peek() in ("..", "..="):
                    self.pop()
                    closed = self.lang == "rust" and self.tokens[self.i - 1].text == "..="
                    stop_e = None if self.peek() == "]" else self.parse_expr()
                    self.need("]")
                    expr = self.part_of(expr, idx, stop_e, closed)
                    continue
                self.need("]")
                expr = Index(expr, idx)
            elif self.lang in ("cpp", "csharp", "java") and kind == "OP" and tok == "<" and isinstance(expr, (Var, FieldAccess)):
                saved_t = self.i
                self.skip_angles()
                nxt = self.peek()
                ok = nxt in ("::", "(", ".") or (self.lang == "cpp" and nxt == "{")
                if not ok and self.lang == "cpp" and self.i > saved_t + 2 and nxt in (")", ",", ";", "&&", "||", "==", "!=", "?", ":", "..."):
                    inner = self.tokens[saved_t + 1 : self.i - 1]
                    if not any(tk.text in ("&&", "||", "=", "+=", "-=", "*=", "/=", ";") for tk in inner):
                        ok = True
                if not ok and self.lang == "csharp" and self.i > saved_t + 2 and nxt in (")", ",", ";", "]"):
                    inner = self.tokens[saved_t + 1 : self.i - 1]
                    has_comma = any(tk.text == "," for tk in inner)
                    if all(tk.kind == "IDENT" or tk.text in (".", ",", "[", "]", "?", "::", "(", ")") for tk in inner):
                        if not has_comma or (inner[0].kind == "IDENT" and (inner[0].text[0].isupper() or inner[0].text in ("int", "long", "string", "bool", "double", "float", "byte", "char", "object", "decimal", "void"))):
                            ok = True
                if not ok:
                    self.i = saved_t
                    break
            elif self.lang == "csharp" and kind == "OP" and tok == "!" and self.peek(1) != "=":
                self.pop()
            elif self.lang in ("rust", "csharp") and kind == "OP" and tok == "?.":
                # In Rust `foo()?.bar` and C# `foo?.bar`, `?` + `.` tokenizes as `?.`
                self.pop()
                if self.lang == "csharp":
                    expr = self.unparsed("?.")
                if self.peek() == "<":
                    self.skip_angles()
                if self.peek_kind() == "EOF":
                    break
                member = self.pop().text
                if self.peek() == "::" and self.peek(1) in ("<", "<<"):
                    self.pop()
                    self.skip_angles()
                if self.peek() == "(":
                    args = self.parse_arg_list()
                    expr = self.map_member_call(expr, member, args)
                else:
                    expr = FieldAccess(expr, member)
            elif kind == "OP" and (tok in (".", "::") or (tok == "->" and self.lang in ("c", "cpp"))):
                sep = self.pop().text
                if self.peek() == "template":
                    self.pop()
                if self.peek() == "<" and not (self.lang == "rust" and sep == "::"):
                    self.skip_angles()
                if self.lang == "rust" and sep == "::" and self.peek() in ("<", "<<"):
                    while self.peek() in ("<", "<<"):
                        prev_a = self.i
                        self.skip_angles()
                        if self.i == prev_a:
                            break
                    if self.peek() == "(":
                        args = self.parse_arg_list()
                        if isinstance(expr, Var):
                            expr = self.map_call(expr.name, args)
                        elif isinstance(expr, FieldAccess):
                            expr = self.map_static_call(expr.receiver.name if isinstance(expr.receiver, Var) else "", expr.field_name, args)
                        else:
                            expr = MethodCall(expr, "call", args)
                        continue
                    if self.peek() == "::":
                        self.pop()
                    else:
                        continue
                if self.peek_kind() == "EOF":
                    break
                if sep == "::" and self.lang == "java" and self.peek() == "new":
                    member = self.pop().text
                else:
                    member = self.pop().text
                # Skip turbofish ::<T> in Rust or template call <T>(...) / <T>::... in C++
                if self.lang == "rust" and self.peek() == "::" and self.peek(1) in ("<", "<<"):
                    self.pop()
                    angle = self.i
                    self.pop()
                    fish = self.try_parse_type()
                    self.i = angle
                    self.skip_angles()
                    if self.peek() == "(" and self.peek(1) == ")":
                        self._fish = fish
                elif self.lang == "cpp" and self.peek() == "<":
                    saved_t = self.i
                    self.skip_angles()
                    if self.peek() not in ("(", "::"):
                        self.i = saved_t
                if self.peek() == "(":
                    args = self.parse_arg_list()
                    if sep == "::" and isinstance(expr, Var):
                        expr = self.map_static_call(expr.name, member, args)
                    else:
                        expr = self.map_member_call(expr, member, args)
                else:
                    expr = FieldAccess(expr, member)
            elif allow_inc and kind == "OP" and tok in ("++", "--"):
                if not isinstance(expr, (Var, Index, FieldAccess)) or self.lang == "cpp":
                    raise ValueError(f"unsupported postfix {tok} inside expression: side effect would be lost")
                self.pop()
                expr = Intrinsic("post_inc" if tok == "++" else "post_dec", [expr])
            elif kind == "OP" and tok == "!" and self.lang == "rust" and isinstance(expr, (Var, FieldAccess)) and self.peek(1) in ("(", "[", "{"):
                self.pop()
                mname = expr.name if isinstance(expr, Var) else expr.field_name
                expr = self.parse_rust_macro_expr(mname)
            elif kind == "OP" and tok == "?" and self.lang == "rust":
                self.pop()
                expr = Intrinsic("rust_try", [expr])
            else:
                break
        return expr

    def parse_rust_macro_expr(self, name: str) -> UIRExpr:
        open_ch = self.pop().text
        close_ch = {"(": ")", "[": "]", "{": "}"}[open_ch]
        writes = name in ("write", "writeln") and self.lang == "rust" and self._writer and self.peek() == self._writer and self.peek(1) in (",", ")")
        if writes:
            self.pop()
            self.take(",")
        if name in ("vec", "format") or writes:
            saved_m = self.i
            try:
                args: list[UIRExpr] = []
                if self.peek() != close_ch:
                    while True:
                        if self.peek() == close_ch:
                            break
                        args.append(self.parse_expr())
                        if name == "vec" and len(args) == 1 and self.take(";"):   # vec![value; count]
                            count, value = self.parse_expr(), args[0]
                            self.need(close_ch)
                            if isinstance(value, Intrinsic) and value.name == "list_fill":
                                return Intrinsic("grid_fill", [count, *value.args], t_list(value.ty))
                            if not isinstance(value, Lit) and self.lang != "rust":
                                return self.unparsed("vec! of a value that is worked out")
                            return Intrinsic("list_fill", [count, value], t_list(value.ty))
                        if not self.take(","):
                            break
                self.need(close_ch)
                if name == "vec":
                    et = args[0].ty if args else T_ANY if self.lang == "rust" else T_I64
                    return ListLit(et, args)
                from universal_migrator.uir.frontends.rust_fe import _format_parts

                parts = _format_parts(args)
                text: UIRExpr = Lit(T_STR, "")
                for k, part in enumerate(parts):
                    piece = part if isinstance(part, Lit) and part.ty == T_STR else Cast(part, T_STR)
                    text = Intrinsic("str_concat", [text, piece], T_STR) if k else piece
                if name == "writeln":
                    text = Intrinsic("str_concat", [text, Lit(T_STR, "\n")], T_STR)
                return Intrinsic("rust_write", [text]) if writes else text
            except ValueError:
                self.i = saved_m
        self.i -= 1
        self.skip_balanced(open_ch, close_ch)
        return self.unparsed(f"macro {name}!")

    def _parse_cs_is_pattern(self, left: UIRExpr) -> UIRExpr:
        while True:
            self.take("not")
            if self.peek() in ("<", "<=", ">", ">="):
                self.pop()
                self.parse_expr(70)
            elif self.peek() == "{":
                self.skip_balanced("{", "}")
                if self.peek_kind() == "IDENT" and self.peek() not in ("or", "and"):
                    self.pop()
            elif self.peek() == "[":
                self.skip_balanced("[", "]")
                if self.peek_kind() == "IDENT" and self.peek() not in ("or", "and"):
                    self.pop()
            elif self.peek() == "(":
                self.skip_balanced("(", ")")
            elif self.peek() in ("null", "true", "false"):
                self.pop()
            else:
                saved_p = self.i
                ty = self.try_parse_type()
                if ty is not None:
                    is_ternary_q = False
                    if self.i > saved_p and self.tokens[self.i - 1].text == "?" and self.peek() != "?":
                        scan = self.i
                        bd = 0
                        while scan < self._n:
                            st = self.tokens[scan].text
                            if st in ("(", "[", "{"):
                                bd += 1
                            elif st in (")", "]", "}"):
                                if bd == 0:
                                    break
                                bd -= 1
                            elif bd == 0:
                                if st == ":":
                                    is_ternary_q = True
                                    break
                                if st in (";", ",", "&&", "||", "=>"):
                                    break
                            scan += 1
                        if is_ternary_q:
                            self.i -= 1
                    if not is_ternary_q:
                        if self.peek() == "{":
                            self.skip_balanced("{", "}")
                        if self.peek_kind() == "IDENT" and self.peek() not in ("or", "and"):
                            self.pop()
                else:
                    self.i = saved_p
                    self.parse_expr(65)
            if self.peek() in ("and", "or"):
                self.pop()
                continue
            break
        return Lit(T_BOOL, True)

    def parse_arg_list(self) -> list[UIRExpr]:
        self.need("(")
        args: list[UIRExpr] = []
        if not self.take(")"):
            while True:
                if self.lang == "csharp":
                    if self.peek_kind() == "IDENT" and self.peek(1) == ":":
                        args.append(self.unparsed("named argument"))
                        self.pop(); self.pop()
                    if self.peek() in ("ref", "out", "in"):
                        mod_kw = self.pop().text
                        if mod_kw == "out":
                            saved_o = self.i
                            if (out_ty := self.try_parse_type()) is not None and self.peek_kind() == "IDENT":
                                args.append(Var(self.pop().text))
                                args[-1].out_as = out_ty   # what map_member_call declares for TryGetValue
                                if not self.take(","):
                                    break
                                if self.peek() == ")":
                                    break
                                continue
                            self.i = saved_o
                args.append(self.parse_expr())
                if self.lang == "cpp":
                    self.take("...")
                if not self.take(","):
                    break
                if self.peek() == ")":
                    break
            self.need(")")
        return args

    def cast_to(self, value: UIRExpr, ty: UIRType) -> UIRExpr:
        """A cast; narrow signed types wrap by sign extension."""
        if ty.kind == "struct" and ty.name in NARROW:
            return sign_extend(value, NARROW[ty.name])
        if self.lang in ("c", "cpp") and ty.bits in (8, 16):
            return sign_extend(value, ty.bits)
        return Cast(value, ty)

    def unparsed(self, what: str) -> UIRExpr:
        """Stands for source that was skipped. ``validate_closed`` rejects any that stay in the tree."""
        return Intrinsic(f"unparsed:{what} near line {self.cur().line}", [], T_ANY)

    def parse_primary(self) -> UIRExpr:
        t = self.cur()
        if t.kind == "INT":
            self.pop()
            val, hint = parse_int_literal(t.text)
            ty = {"u8": T_U8, "u16": T_U16, "i32": T_I32, "u32": T_U32, "i64": T_I64, "u64": T_U64}.get(hint, T_I64)
            if self.lang in ("c", "cpp") and getattr(self, "long_bytes", 4) >= 8:
                low_suf = t.text.lower()
                if low_suf.endswith(("ul", "lu")) and not low_suf.endswith(("ull", "llu")):
                    ty = T_U64
            if self.lang == "java":
                width = 64 if t.text.endswith(("L", "l")) else 32
                ty = T_I64 if width == 64 else T_I32
                if t.text.startswith("0") and val >= (1 << (width - 1)):
                    if val >= 1 << width:
                        raise ValueError("Java integer literal exceeds its declared width")
                    val -= 1 << width
            if self.lang == "csharp":   # the first of int, uint, long and ulong that holds it
                last = t.text.lower().replace("_", "")
                last = last[len(last.rstrip("ul")):]
                ty = next((k for k, bits, wide, sign in ((T_I32, 31, 0, 1), (T_U32, 32, 0, 0), (T_I64, 63, 1, 1), (T_U64, 64, 1, 0))
                           if val < 1 << bits and wide >= ("l" in last) and sign <= ("u" not in last)), T_U64)
            if self.lang == "rust" and t.text.endswith(("i64", "isize")):
                ty = UIRType("i64", bits=64)   # written, so not to be found from its use
            elif self.lang == "rust" and ty == T_I64 and val >= 2**63:
                ty = T_U64
            return Lit(ty, val)
        if t.kind == "FLOAT":
            self.pop()
            return Lit(T_F64, parse_float_literal(t.text))
        if t.kind == "STR":
            self.pop()
            # Concatenate adjacent string literals in C/C++
            s = t.text
            while self.lang in ("c", "cpp") and self.peek_kind() == "STR":
                s += self.pop().text
            return Lit(T_STR, s)
        if t.kind == "ISTR":
            self.pop()
            return self.map_interpolated_str(t.text)
        if t.kind == "BSTR":
            self.pop()
            return Lit(T_BYTES, t.text.encode("utf-8"))
        if t.kind in ("CHAR", "BCHAR"):
            self.pop()
            ch = t.text[0] if t.text else "\0"
            lit = Lit(T_U8 if t.kind == "BCHAR" else T_I64, ord(ch))
            lit.is_char = t.kind == "CHAR" and self.lang != "c"  # prints as a letter, unlike a number
            if lit.is_char and self.lang == "rust":
                lit.ty = T_LETTER
            return lit
        if t.text == "true":
            self.pop()
            return Lit(T_BOOL, True)
        if t.text == "false":
            self.pop()
            return Lit(T_BOOL, False)
        if t.text in ("null", "nullptr", "NULL"):
            self.pop()
            return Lit(T_ANY, None)
        if t.text in ("static_cast", "reinterpret_cast", "const_cast", "dynamic_cast", "bit_cast") and self.lang == "cpp":
            self.pop()
            saved_sc = self.i
            self.need("<")
            ty = self.try_parse_type()
            if ty is None or self.peek() != ">":
                self.i = saved_sc
                self.skip_angles()
                ty = None
            else:
                self.need(">")
            self.need("(")
            val = self.parse_expr()
            self.need(")")
            made = Cast(val, ty) if ty is not None else self.unparsed("cast to an unknown type")
            if ty is not None and [t.text for t in self.tokens[saved_sc:saved_sc + 3]] == ["<", "char", ">"]:
                made.is_char = True
            return made
        if self.lang == "rust" and (t.text in ("|", "||") or (t.text == "move" and self.peek(1) in ("|", "||"))):
            return self._closure()
        if self.lang == "rust" and t.text in ("..", "..="):
            closed = self.pop().text == "..="
            last = self.parse_expr(4) if self.peek() not in (")", "]", "}", ",", ";", "{") else Lit(T_VOID, None)
            return Intrinsic("range_value", [Lit(T_VOID, None), last, Lit(T_BOOL, closed)])
        if self.lang == "rust" and t.text in ("<", "<<"):
            self.skip_angles()
            if self.take("::") and self.peek_kind() == "IDENT":
                return Var(self.pop().text)
            return self.unparsed("qualified path")
        if self.lang == "rust" and self.peek(1) == "::" and self.peek(2) in ("MAX", "MIN") and t.text in _LIMITS:
            self.pop(); self.pop()
            bits, signed = _LIMITS[t.text]
            most, ty = 2**(bits - signed) - 1, UIRType(("i32" if bits < 64 else "i64") if signed else f"u{bits}", bits=64 if signed and bits == 64 else 0)
            return Lit(ty, most if self.pop().text == "MAX" else -most - 1 if signed else 0)
        if self.lang == "rust" and t.text == "::" and self.peek_kind(1) == "IDENT":
            self.pop()
            return Var(self.pop().text)
        if self.lang == "rust" and t.text == "unsafe" and self.peek(1) == "{":
            self.pop()
            self.skip_balanced("{", "}")
            return self.unparsed("unsafe block")
        if self.lang == "rust" and t.text == "{" and hasattr(self, "_parse_rust_block"):
            self.skip_balanced("{", "}")
            return self.unparsed("block used as a value")
        if self.lang == "rust" and t.text == "match" and hasattr(self, "_parse_match"):
            if self.rich():
                self._pending_stmts.extend(self.rich_match(False))
            else:
                self._pending_stmts.append(self._parse_match(implicit_return=False))
            return self.unparsed("match used as a value")
        if self.lang == "rust" and t.text == "if" and hasattr(self, "parse_if"):
            if hasattr(self, "_parse_rust_if_expr"):
                return self._parse_rust_if_expr()
            self._pending_stmts.extend(self.parse_if())
            return self.unparsed("if used as a value")
        if t.text == "::" and self.lang == "cpp" and self.peek_kind(1) == "IDENT":
            self.pop()
            if self.peek(1) not in ("::", "("):   # an inner variable may hide the name
                name = self.pop().text
                return self.unparsed(f"::{name}")
            return Var(self.pop().text)
        if self.lang == "csharp" and t.text in ("await", "ref", "stackalloc", "default", "typeof", "nameof", "sizeof", "checked", "unchecked", "throw"):
            kw = self.pop().text
            if kw == "unchecked" and self.peek() == "(":
                self.pop()
                inner = self.parse_expr()
                self.need(")")
                return inner
            if kw in ("typeof", "nameof", "sizeof", "default", "checked", "unchecked") and self.peek() == "(":
                self.skip_balanced("(", ")")
                return self.unparsed(kw)
            if kw in ("default", "throw"):
                if kw == "throw":
                    self.parse_expr()
                return self.unparsed(f"{kw} expression")
            if kw == "stackalloc":
                self.try_parse_type()
                if self.peek() == "[":
                    self.skip_balanced("[", "]")
                if self.peek() == "{":
                    self.skip_balanced("{", "}")
                return self.unparsed("stackalloc")
            return self.parse_expr()
        if t.text == "new" and self.lang in ("java", "csharp", "cpp"):
            return self.parse_new_expr()
        if self.lang == "csharp" and t.text in ("static", "async"):
            if self.peek_kind(1) == "IDENT" and self.peek(2) == "=>":
                self.pop()
                t = self.cur()
            elif self.peek(1) == "(":
                saved_lam = self.i
                self.pop()
                self.skip_balanced("(", ")")
                is_lam = self.peek() == "=>"
                self.i = saved_lam + 1 if is_lam else saved_lam
                t = self.cur()
        if t.kind == "IDENT" and self.lang in ("java", "csharp") and self.peek(1) == ("->" if self.lang == "java" else "=>"):
            self.pop()
            self.pop()
            if self.peek() == "{":
                self.parse_block()
            else:
                self.parse_expr()
            return self.unparsed("lambda")
        if t.text == "(":
            if self.lang in ("java", "csharp"):
                saved_lp = self.i
                self.skip_balanced("(", ")")
                if self.peek() == ("->" if self.lang == "java" else "=>"):
                    self.pop()
                    if self.peek() == "{":
                        self.parse_block()
                    else:
                        self.parse_expr()
                    return self.unparsed("lambda")
                self.i = saved_lp
            self.pop()
            if self.lang == "rust" and self.take(")"):
                return Lit(T_ANY, None)
            if self.lang == "csharp" and self.peek_kind() == "IDENT" and self.peek(1) == ":":
                self.pop(); self.pop()
            e = self.parse_expr()
            if self.lang in ("rust", "csharp") and self.peek() == ",":
                t_items: list[UIRExpr] = [e]
                while self.take(","):
                    if self.peek() == ")":
                        break
                    if self.lang == "csharp" and self.peek_kind() == "IDENT" and self.peek(1) == ":":
                        self.pop(); self.pop()
                    t_items.append(self.parse_expr())
                self.need(")")
                return TupleLit(t_items)
            while self.lang in ("c", "cpp") and self.take(","):
                self._pending_stmts.append(ExprStmt(e))
                e = self.parse_expr()
            self.need(")")
            return e
        if t.text == "{" and self.lang in ("c", "cpp", "java", "csharp"):
            return self.parse_brace_init()
        if t.text == "[" and self.lang == "cpp":
            # C++ lambda: [capture](params) [mutable] [-> ret] { body }
            self.skip_balanced("[", "]")
            if self.peek() == "(":
                self.skip_balanced("(", ")")
            while self.peek() in ("mutable", "const", "noexcept", "constexpr"):
                self.pop()
            if self.take("->"):
                self.try_parse_type()
            if self.peek() == "{":
                self.skip_balanced("{", "}")
            return self.unparsed("lambda")
        if t.text == "[" and self.lang in ("rust", "csharp"):
            self.pop()
            items: list[UIRExpr] = []
            if not self.take("]"):
                if self.lang == "csharp":
                    while self.peek() != "]" and self.peek_kind() != "EOF":
                        self.take("..")
                        items.append(self.parse_expr())
                        if not self.take(","):
                            break
                    self.need("]")
                    et = items[0].ty if items else T_ANY
                    return ListLit(et, items)
                first = self.parse_expr()
                if self.take(";"):
                    cnt = self.parse_expr()
                    self.need("]")
                    if isinstance(first, Intrinsic) and first.name == "list_fill":   # each row is a list of its own
                        made = Intrinsic("grid_fill", [cnt, *first.args], t_list(first.ty))
                    elif isinstance(first, (Lit, Unary)) or self.lang == "rust":
                        made = Intrinsic("list_fill", [cnt, first], t_list(first.ty))
                    else:
                        return self.unparsed("an array of a value that is worked out")
                    made.fixed = True
                    return made
                items.append(first)
                while self.take(","):
                    if self.peek() == "]":
                        break
                    items.append(self.parse_expr())
                self.need("]")
            et = items[0].ty if items else T_I64
            made = ListLit(et, items)
            made.fixed = self.lang == "rust"
            return made
        if self.lang == "cpp" and t.text == "...":
            self.pop()
            if self.peek() in BIN_PREC:
                self.pop()
                return self.parse_expr()
            return self.unparsed("parameter pack")
        if t.kind == "IDENT":
            self.pop()
            return Var("super" if t.text == "base" and self.lang == "csharp" and self.peek() == "." else t.text)
        raise ValueError(f"{self.lang} line {t.line}:{t.col}: unexpected token {t.text!r}")

    def parse_brace_init(self) -> UIRExpr:
        self.need("{")
        items: list[UIRExpr] = []
        if not self.take("}"):
            while True:
                if self.lang == "csharp":
                    if self.peek_kind() == "IDENT" and self.peek(1) == "=":
                        self.pop(); self.pop()
                    elif self.peek() == "[":
                        self.skip_balanced("[", "]")
                        self.take("=")
                if self.lang == "c" and self.peek() == "." and self.peek_kind(1) == "IDENT" and self.peek(2) == "=":
                    self.pop()
                    fname = self.pop().text
                    self.pop()
                    item = self.parse_expr()
                    item.designator = fname
                    items.append(item)
                else:
                    items.append(self.parse_expr())
                if self.lang == "cpp":
                    self.take("...")
                if not self.take(","):
                    break
                if self.peek() == "}":
                    break
            self.need("}")
        et = items[0].ty if items else T_I64
        return ListLit(et, items)

    def parse_new_expr(self) -> UIRExpr:
        self.need("new")
        made_of = self.peek()
        if self.lang == "csharp" and self.peek() in ("(", "{", "["):
            ty = T_ANY
            if self.peek() == "(":
                # In new (T, U)[n] the parentheses are the element type,
                # not constructor arguments followed by an index operation.
                start = self.i
                self.skip_balanced("(", ")")
                if self.peek() != "[":
                    self.i = start
        else:
            ty = self.try_parse_type()
        if self.peek() == "[":
            self.pop()
            if self.take("]") or self.peek() == ",":
                while self.take(","):
                    pass
                self.take("]")
                while self.peek() == "[" and self.peek(1) in ("]", ","):
                    self.pop()
                    while self.take(","):
                        pass
                    self.take("]")
                if self.peek() == "{":
                    lit = self.parse_brace_init()
                    if isinstance(lit, ListLit) and ty is not None:
                        lit.elem_ty = ty
                        lit.ty = t_list(ty)
                    return lit
                return ListLit(ty or T_I64, [])
            size = self.parse_expr()
            sizes = [size]
            while self.lang == "csharp" and self.take(","):
                self.grids = True
                sizes.append(self.parse_expr())
            self.need("]")
            while self.lang == "java" and self.peek() == "[" and self.peek(1) != "]":
                self.pop()
                sizes.append(self.parse_expr())
                self.need("]")
            if len(sizes) > 1:
                made = grid(*sizes, ty) if len(sizes) == 2 and ty is not None and self.peek() not in ("[", "{") else None
                while self.peek() == "[":
                    self.skip_balanced("[", "]")
                return made or self.unparsed("array with more than two dimensions, or of something else than numbers")
            while self.take("["):
                self.need("]")
                ty = t_list(ty or T_I64)
            if ty == T_U8:
                return Intrinsic("bytes_new", [size], T_BYTES)
            return Intrinsic("list_zeros", [size], t_list(ty or T_I64))
        args = self.parse_arg_list() if self.peek() == "(" else []
        if self.peek() == "{":
            if self.lang == "java" and self.tokens[self.i - 1].text != "]":
                self.skip_balanced("{", "}")
                return self.unparsed("anonymous class")
            # Collection initializer new List<T> { ... }
            init = self.parse_brace_init()
            if isinstance(init, ListLit) and ty is not None and ty.kind == "list" and not args:
                self._typed_rows(init, ty)
            if args or (ty is not None and ty.kind == "struct"):
                return self.unparsed("an object initializer")
            if isinstance(init, ListLit) and ty is not None and ty.kind == "dict":
                if not all(isinstance(x, ListLit) and len(x.items) == 2 for x in init.items):
                    return self.unparsed("the values of a map")
                if made_of == "SortedDictionary" and ty.params and ty.params[0] == T_STR:
                    return self.unparsed("a SortedDictionary in the order of a culture, without StringComparer.Ordinal")
                return DictLit(*(ty.params if len(ty.params) == 2 else (T_ANY, T_ANY)), [tuple(x.items) for x in init.items])
            return init
        if ty is not None and ty.kind == "struct":
            return NewStruct(ty.name, args)
        if ty == T_STR and self.lang in ("java", "csharp") and len(args) <= 1:
            made = Lit(T_STR, "") if not args or (isinstance(args[0], Lit) and args[0].ty.is_int) else args[0]   # StringBuilder, or its size to start with
            return Cast(made, T_STR)
        if ty is not None and ty.kind == "list":
            empty = ListLit(ty.params[0] if ty.params else T_ANY, [])
            empty.ty = ty
            if len(args) > 1:
                return self.unparsed("construction of a list from several values")
            return MethodCall(args[0], "new list", [empty]) if args else empty   # a copy, or a size to start with: library.py knows
        if ty is not None and ty.kind == "dict" and self.lang == "csharp":
            ordinal = len(args) == 1 and isinstance(args[0], FieldAccess) and args[0].field_name == "Ordinal" and getattr(args[0].receiver, "name", "") == "StringComparer"
            if made_of == "SortedDictionary" and ty.params and ty.params[0] == T_STR and not ordinal:
                return self.unparsed("a SortedDictionary in the order of a culture, without StringComparer.Ordinal")
            args = [] if ordinal and ty.params and ty.params[0] == T_STR else args
        if ty is not None and ty.kind == "dict" and not args:
            return DictLit(*(ty.params if len(ty.params) == 2 else (T_ANY, T_ANY)), [])
        return self.unparsed("construction of a library type")

    # --- Shared Statement Parsing ---
    def parse_block(self) -> list[UIRStmt]:
        self.need("{")
        stmts: list[UIRStmt] = []
        while not self.take("}") and self.peek_kind() != "EOF":
            stmts.extend(self.parse_stmt())
        return stmts

    def parse_stmt_or_block(self) -> list[UIRStmt]:
        if self.peek() == "{":
            return self.parse_block()
        return self.parse_stmt()

    def parse_stmt(self) -> list[UIRStmt]:
        tok = self.peek()
        if tok == ";":
            self.pop()
            return []
        if tok == "{":
            return block(self.parse_block())
        if tok == "if":
            return self.parse_if()
        if tok == "while":
            return self.parse_while()
        if tok == "do":
            return [self.parse_do_while()]
        if tok == "for":
            loop = self.parse_for()
            return block(loop) if len(loop) > 1 else loop
        if tok == "switch":
            sw = self.parse_switch()
            pre = self._drain_pending()
            return [*pre, sw] if pre else [sw]
        if tok == "try":
            return [self.parse_try()]
        if self.lang in ("c", "cpp") and tok == "case":
            self.pop()
            self.parse_expr()
            self.take(":")
            return []
        if self.lang in ("c", "cpp") and tok == "default" and self.peek(1) == ":":
            self.pop()
            self.pop()
            return []
        if tok == "throw":
            self.pop()
            if self.take(";"):
                return [Throw("rethrow", Lit(T_STR, ""))]
            if self.peek_kind() == "IDENT" and self.peek(1) == ";" and self._caught_names and self._caught_names[-1] == self.peek():
                if self.lang == "cpp":
                    return [ExprStmt(self.unparsed("a copy of the caught error thrown"))]
                self.pop(); self.pop()
                return [Throw("rethrow", Lit(T_STR, ""))]
            made = self._new_error()
            if made is not None:
                return [*self._drain_pending(), made]
            msg = self.parse_expr()
            self.take(";")
            pre = self._drain_pending()
            return [*pre, Throw("Exception", msg)]
        if tok == "return":
            self.pop()
            if self.take(";"):
                return [Return(None)]
            val = self.parse_expr()
            while self.lang in ("c", "cpp") and self.take(","):
                self._pending_stmts.append(ExprStmt(val))
                val = self.parse_expr()
            self.take(";")
            pre = self._drain_pending()
            return [*pre, Return(val)]
        if tok == "break":
            self.pop()
            if self.lang == "java" and self.peek_kind() == "IDENT":
                if self.pop().text != getattr(self, "_block_label", None):
                    self.take(";")
                    return [ExprStmt(self.unparsed("labeled break"))]
            elif self.lang == "rust":
                return self.leaving(Break())
            self.take(";")
            return [Break()]
        if tok == "continue":
            self.pop()
            if self.lang == "rust":
                return self.leaving(Continue())
            if self.lang == "java" and self.peek_kind() == "IDENT":
                self.pop()
                self.take(";")
                return [ExprStmt(self.unparsed("labeled continue"))]
            self.take(";")
            return [Continue()]
        if self.lang == "java" and tok == "synchronized":
            self.pop()
            if self.peek() == "(":
                self.skip_balanced("(", ")")
            return self.parse_stmt_or_block()
        if self.lang == "cpp" and tok == "delete":
            self.pop()
            if self.peek() == "[" and self.peek(1) == "]":
                self.pop(); self.pop()
            self.parse_expr()
            self.take(";")
            return []
        if self.lang == "cpp" and tok in ("using", "typedef"):
            self.pop()
            if tok == "using" and self.peek_kind() == "IDENT" and self.peek(1) == "=":
                alias = self.pop().text
                self.pop()
                ty = self.try_parse_type() or T_ANY
                self.typedefs[alias] = ty
            while self.peek() != ";" and self.peek_kind() != "EOF":
                self.pop()
            self.take(";")
            return []
        if self.lang in ("c", "cpp") and tok == "extern":
            while self.peek() != ";" and self.peek_kind() != "EOF":
                self.pop()
            self.take(";")
            return []
        if self.lang in ("c", "cpp") and tok == "goto":
            self.pop()
            if self.peek_kind() == "IDENT":
                self.pop()
            self.take(";")
            return [ExprStmt(self.unparsed("goto"))]
        if self.lang in ("c", "cpp", "java") and self.peek_kind() == "IDENT" and self.peek(1) == ":":
            label = self.peek()
            self.pop(); self.pop()
            start = self.i
            outer, self._block_label = getattr(self, "_block_label", None), label if self.peek() == "{" else None
            body = self.parse_stmt()
            self._block_label = outer
            if self.lang == "java" and self.tokens[start].text == "{":
                words = [t.text for t in self.tokens[start:self.i]]
                if any(a == "break" and b == label for a, b in zip(words, words[1:])):
                    # A one-shot loop supplies the block's exit. Never retarget
                    # a transfer that may cross another loop or switch.
                    if ({"for", "while", "do", "switch", "continue"} & set(words)
                            or any(a == "break" and b != label for a, b in zip(words, words[1:]))):
                        raise ValueError(f"unsupported nested transfer in labeled block {label}")
                    return [DoWhile(body, Lit(T_BOOL, False))]
            return body
        stmts = self.parse_decl_or_expr_stmt()
        pre = self._drain_pending()
        return [*pre, *stmts] if pre else stmts

    def parse_if(self) -> list[UIRStmt]:
        self.need("if")
        if self.lang == "cpp":
            self.take("constexpr")
        if self.lang in ("c", "cpp"):
            while self.peek_kind() == "IDENT" and self.peek(1) == "(":
                self.pop()
        init_stmts: list[UIRStmt] = []
        if self.lang != "rust":
            self.need("(")
            if self.lang == "cpp":
                saved_if = self.i
                ty = self.try_parse_type()
                if ty is not None and self.peek_kind() == "IDENT":
                    self.i = saved_if
                    init_stmts = self.parse_decl_or_expr_stmt(consume_semi=False)
                    if self.take(";"):
                        cond = self.parse_expr()
                    elif init_stmts and isinstance(init_stmts[-1], Decl):
                        cond = Var(init_stmts[-1].name, init_stmts[-1].ty)
                    else:
                        cond = Lit(T_BOOL, True)
                else:
                    self.i = saved_if
                    cond = self.parse_expr()
                    if self.take(";"):
                        init_stmts.append(ExprStmt(cond))
                        cond = self.parse_expr()
            else:
                cond = self.parse_expr()
            self.need(")")
        else:
            if self.peek() == "let":
                while self.peek() != "{" and self.peek_kind() != "EOF":
                    self.pop()
                cond = self.unparsed("if let")
            else:
                prev_ns = self._no_struct_lit
                self._no_struct_lit = True
                cond = self.parse_expr()
                self._no_struct_lit = prev_ns
        pre = self._drain_pending()
        then_b = self.parse_stmt_or_block()
        else_b: list[UIRStmt] = []
        if self.take("else"):
            else_b = self.parse_stmt_or_block()
        return [*init_stmts, *pre, If(cond, then_b, else_b)]

    def parse_while(self) -> list[UIRStmt]:
        self.need("while")
        if self.lang != "rust":
            self.need("(")
            cond = self.parse_expr()
            self.need(")")
        else:
            if self.peek() == "let":
                while self.peek() != "{" and self.peek_kind() != "EOF":
                    self.pop()
                cond = self.unparsed("while let")
            else:
                prev_ns = self._no_struct_lit
                self._no_struct_lit = True
                cond = self.parse_expr()
                self._no_struct_lit = prev_ns
        pre = self._drain_pending()
        body = self.parse_stmt_or_block()
        if pre:
            return [While(Lit(T_BOOL, True), [*pre, If(Unary("!", cond), [Break()]), *body])]
        return [While(cond, body)]

    def parse_do_while(self) -> DoWhile:
        self.need("do")
        body = self.parse_stmt_or_block()
        self.need("while")
        self.need("(")
        cond = self.parse_expr()
        self.need(")")
        self.take(";")
        return DoWhile(body, cond)

    def _pairs_loop(self, names: list[str], over: UIRExpr, body: list[UIRStmt], by_reference: bool = False) -> ForEach:
        """A loop that takes each entry of a map apart; maps.py settles it."""
        from universal_migrator.uir.closed import walk

        if len(names) != 2 or (by_reference and any(isinstance(n, (Assign, AugAssign)) and getattr(n.target, "name", None) in names for n in walk(body))):
            over = self.unparsed("a loop over pairs")
        whole = f"_um_pair_{self.i}"
        parts = [Decl(name, T_ANY, MethodCall(Var(whole), part, [])) for name, part in zip(names, ("getKey", "getValue")) if name != "_"]
        loop = ForEach(whole, T_ANY, over, [*parts, *body])
        return loop

    def parse_for(self) -> list[UIRStmt]:
        self.need("for")
        self.need("(")
        # Check enhanced for: for ([final] Type var : iterable)
        saved = self.i
        if self.lang == "java":
            self.take("final")
        ty = self.try_parse_type()
        if ty is not None and self.lang == "cpp" and self.peek() == "[":   # for (const auto& [word, n] : counts)
            by_reference = self.tokens[self.i - 1].text == "&" and "const" not in [t.text for t in self.tokens[saved:self.i]]
            self.pop()
            names = [self.pop().text]
            while self.take(","):
                names.append(self.pop().text)
            self.need("]")
            self.need(":")
            over = self.parse_expr()
            self.need(")")
            return [self._pairs_loop(names, over, self.parse_stmt_or_block(), by_reference)]
        if ty is not None and self.peek_kind() == "IDENT" and self.peek(1) == ":":
            vname = self.pop().text
            self.pop()  # ':'
            by_name = self.lang == "cpp" and self.tokens[self.i - 3].text in ("&", "&&")
            it = self.parse_expr()
            self.need(")")
            body = self.parse_stmt_or_block()
            loop = ForEach(vname, ty, it, body)
            loop.is_reference = by_name
            return [loop]
        self.i = saved

        init_stmts: list[UIRStmt] = []
        if not self.take(";"):
            init_stmts = self.parse_decl_or_expr_stmt(consume_semi=True)
            for d in init_stmts:
                d.of_loop = True   # its name ends with the loop, see ``settle_scopes``
        cond: UIRExpr = Lit(T_BOOL, True)
        cond_pre: list[UIRStmt] = []
        if not self.take(";"):
            cond = self.parse_expr()
            cond_pre = self._drain_pending()
            self.need(";")
        update_stmts: list[UIRStmt] = []
        if not self.take(")"):
            while True:
                update_stmts.extend(self.parse_simple_assign_or_expr())
                update_stmts.extend(self._drain_pending())
                if not self.take(","):
                    break
            self.need(")")
        body = self.parse_stmt_or_block()
        if self.lang in ("c", "cpp"):
            from universal_migrator.uir.closed import walk

            if {n.name for n in walk(body) if isinstance(n, Decl)} & {n.name for n in walk(update_stmts) if isinstance(n, Var)}:
                raise ValueError("a variable inside a loop hides the one that the loop counts with")
        stepped = [*_step_before_continue(body, update_stmts), *deepcopy(update_stmts)]
        if cond_pre:
            return [*init_stmts, While(Lit(T_BOOL, True), [*cond_pre, If(Unary("!", cond), [Break()]), *stepped])]
        # Lower C-style for cleanly to init + while(cond) { body; update }
        # Check if simple counted loop for cleaner ForRange
        if (len(init_stmts) == 1 and isinstance(init_stmts[0], Decl) and init_stmts[0].init is not None
                and isinstance(cond, Binary) and cond.op in ("<", "<=")
                and isinstance(cond.left, Var) and cond.left.name == init_stmts[0].name
                and len(update_stmts) == 1 and isinstance(update_stmts[0], AugAssign)
                and isinstance(update_stmts[0].target, Var) and update_stmts[0].target.name == init_stmts[0].name
                and update_stmts[0].op == "+"
                and _bounds_are_fixed(init_stmts[0].name, cond.right, update_stmts[0].value, body)):
            d = init_stmts[0]
            step = update_stmts[0].value
            is_one = isinstance(step, Lit) and step.value == 1
            return [ForRange(d.name, d.ty, d.init, cond.right, None if is_one else step, body, inclusive=(cond.op == "<="))]
        return [*init_stmts, While(cond, stepped)]

    def parse_switch(self) -> Switch:
        self.need("switch")
        self.need("(")
        scrut = self.parse_expr()
        self.need(")")
        self.need("{")
        cases: list[SwitchCase] = []
        ends: list[bool] = []
        while not self.take("}") and self.peek_kind() != "EOF":
            at = self.i
            arrow = False
            vals: list[UIRExpr] = []
            is_default = False
            while self.peek() in ("case", "default"):
                if self.take("case"):
                    if self.lang == "csharp":
                        saved_c = self.i
                        try:
                            vals.append(self.parse_expr())
                        except ValueError:
                            self.i = saved_c
                        if self.peek() != ":" or not isinstance(vals[-1] if vals else None, (Lit, Var, Unary, FieldAccess)):
                            vals.append(self.unparsed("case pattern"))
                        while self.peek() != ":" and self.peek_kind() != "EOF":
                            if self.peek() in ("{", "("):
                                ch = self.peek()
                                self.skip_balanced(ch, "}" if ch == "{" else ")")
                            else:
                                self.pop()
                        self.need(":")
                    else:
                        vals.append(self.parse_expr())
                        while self.lang == "java" and self.take(","):
                            vals.append(self.parse_expr())
                        arrow = self.lang == "java" and self.take("->")
                        if arrow:
                            break
                        self.need(":")
                elif self.take("default"):
                    is_default = True
                    arrow = self.lang == "java" and self.take("->")
                    if arrow:
                        break
                    self.need(":")
            body: list[UIRStmt] = []
            ended = arrow
            if arrow:
                body.extend(self.parse_stmt_or_block())
            while not arrow and self.peek() not in ("case", "default", "}") and self.peek_kind() != "EOF":
                if self.peek() == "break":
                    self.pop()
                    self.take(";")
                    ended = True
                    break
                body.extend(self.parse_stmt())
            if self.i == at:
                raise ValueError(f"{self.lang} line {self.cur().line}: unexpected token in switch: {self.peek()!r}")
            cases.append(SwitchCase([] if is_default else vals, body))
            ends.append(ended or _leaves(body))
        for i in range(len(cases) - 2, -1, -1):   # a case without an end goes on with the next one's statements
            if not ends[i]:
                cases[i].body = [*cases[i].body, *deepcopy(cases[i + 1].body)]
        return Switch(scrut, cases)

    def declared_classes(self) -> set[str]:
        """The names of the classes of the file, which may be used before they are declared."""
        return {b.text for a, b in zip(self.tokens, self.tokens[1:]) if a.text in ("class", "interface", "record", "struct") and b.kind == "IDENT"}

    def parse_bases(self) -> list[str]:
        """What stands between the name of a Java or C# class and its body."""
        bases, last = [], None
        while self.peek() not in ("{", ";") and self.peek_kind() != "EOF":
            if self.peek() == "where":
                while self.peek() not in ("{", ";") and self.peek_kind() != "EOF":
                    self.pop()
                break
            if self.peek() in ("<", "<<"):
                self.skip_angles()
            elif self.peek() == "(":
                self.skip_balanced("(", ")")
                last = "a class with arguments"
            elif (tok := self.pop()).text in ("extends", "implements", ",", ":", "permits"):
                if last:
                    bases.append(last)
                last = None
                if tok.text == "permits":
                    while self.peek() not in ("{", ";") and self.peek_kind() != "EOF":
                        self.pop()
            elif tok.kind == "IDENT":
                last = tok.text
        return [*bases, last] if last else bases

    def _new_error(self) -> Throw | None:
        """``new X("text")``, or ``X("text")`` in C++, right after ``throw``."""
        start = self.i
        if (self.lang in ("java", "csharp") and not self.take("new")) or self.lang not in ("java", "csharp", "cpp"):
            return None
        name = ""
        while self.peek_kind() == "IDENT":
            name = self.pop().text
            if not self.take("::" if self.lang == "cpp" else "."):
                break
        if name and self.peek() == "(":
            args = self.parse_arg_list()
            if self.peek() == ";" and len(args) <= 1:
                self.pop()
                return Throw(name, args[0] if args else Lit(T_ANY, None))
        self.i = start
        return None

    def parse_try(self) -> TryCatch:
        self.need("try")
        res_stmts: list[UIRStmt] = []
        if self.lang == "java" and self.peek() == "(":
            self.pop()
            self.i -= 1
            self.skip_balanced("(", ")")
            res_stmts.append(ExprStmt(self.unparsed("try with resources, which closes them")))
        try_b = res_stmts + self.parse_block()
        clauses: list[tuple[list[str], str | None, list[UIRStmt]]] = []
        fin_b: list[UIRStmt] = []
        anything = {"java": "Throwable", "csharp": "Exception", "cpp": "exception"}.get(self.lang, "Exception")
        while self.take("catch"):
            cvar, names = None, [anything]
            if self.take("("):
                names, words = [], []
                while self.peek() != ")" and self.peek_kind() != "EOF":
                    tok = self.pop()
                    if tok.text in ("final", "const", "&"):
                        continue
                    if tok.text in ("::", ".") and words:
                        words[-1:] = []
                    elif tok.text == "|":
                        names.append(words.pop() if words else "?")
                    elif tok.text == "...":
                        words.append(anything)
                    elif tok.kind == "IDENT":
                        words.append(tok.text)
                    else:
                        words += ["?", "?", "?"]   # *, <> and the like
                self.need(")")
                if len(words) == 2:
                    cvar = words.pop()
                names += words if len(words) == 1 else ["?"]
            if self.lang == "csharp" and self.take("when"):
                try_b.append(ExprStmt(self.unparsed("catch with a condition")))
                while self.peek() != "{" and self.peek_kind() != "EOF":
                    self.pop()
            self._caught_names.append(cvar)
            clauses.append((names, cvar, self.parse_block()))
            self._caught_names.pop()
        if self.take("finally"):
            fin_b = self.parse_block()
        self._tries += 1
        return caught(try_b, clauses, fin_b, self._tries)

    def parse_decl_or_expr_stmt(self, consume_semi: bool = True) -> list[UIRStmt]:
        saved = self.i
        is_const = False
        words = []
        while self.peek(len(words)) in ("const", "static", "volatile", "register", "inline", "constexpr"):
            words.append(self.peek(len(words)))
        if self.lang in ("c", "cpp") and "static" in words and self.peek(len(words)) not in ("const", "assert") and not {"const", "constexpr"} & set(words):
            self.i += len(words)
            return [ExprStmt(self.unparsed("static variable in a function")), *self.parse_decl_or_expr_stmt(consume_semi)]
        while self.peek() in ("const", "final", "static", "volatile", "register", "inline", "constexpr"):
            if self.peek() in ("const", "final", "constexpr"):
                is_const = True
            self.pop()
        ty = self.try_parse_type()
        by_name = self.lang == "cpp" and ty is not None and self.tokens[self.i - 1].text in ("&", "&&")
        if ty is None and self.lang in ("c", "cpp") and self.peek() in ("struct", "union"):
            # Local anonymous/inline struct or union variable declaration: struct { ... } t[] = ...;
            saved_st = self.i
            self.pop()
            if self.peek_kind() == "IDENT":
                self.pop()
            if self.peek() == "{":
                self.skip_balanced("{", "}")
                if self.peek_kind() == "IDENT":
                    ty = T_ANY
                else:
                    while self.peek() in ("{", "("):
                        if self.peek() == "{":
                            self.skip_balanced("{", "}")
                        else:
                            self.skip_balanced("(", ")")
                    self.take(";")
                    return []
            else:
                self.i = saved_st
        if ty is None and self.lang in ("c", "cpp") and self.peek_kind() == "IDENT":
            # Forward-referenced or template-param type: e.g. `Block* lastBlock = ...;` or `Item x = ...;`
            k = 1
            while self.peek(k) in ("*", "&", "const"):
                k += 1
            if self.peek_kind(k) == "IDENT" and (self.peek(k + 1) in ("=", ";", ",", "[") or (self.lang == "cpp" and self.peek(k + 1) == "{")):
                tname = self.pop().text
                while self.peek() in ("*", "&", "const"):
                    self.pop()
                ty = t_struct(tname)
        if ty is not None:
            # Skip local function-pointer declaration: static double (*const fn[2])(...) = ...;
            if self.lang in ("c", "cpp") and self.peek() == "(" and self.peek(1) == "*":
                while self.peek() != ";" and self.peek_kind() != "EOF":
                    if self.peek() == "{":
                        self.skip_balanced("{", "}")
                    else:
                        self.pop()
                if consume_semi:
                    self.take(";")
                return []
            # Skip any extra pointer stars before first declarator name
            while self.lang in ("c", "cpp") and self.peek() in ("*", "const"):
                self.pop()
            made = self.lang == "cpp" and self.peek(1) == "(" and self.peek(2) != ")" and (ty.kind in ("struct", "list") or ty.is_numeric)   # Box b(4);
            if self.peek_kind() == "IDENT" and (made or self.peek(1) in ("=", ";", ",", "[") or (self.lang == "cpp" and self.peek(1) == "{")):
                decls: list[UIRStmt] = []
                while True:
                    while self.lang in ("c", "cpp") and self.peek() in ("*", "const", "&"):
                        self.pop()
                    if self.peek_kind() != "IDENT":
                        break
                    back = self.i - 1
                    while self.tokens[back].text == "const":
                        back -= 1
                    points = self.lang in ("c", "cpp") and self.tokens[back].text == "*"
                    name = self.pop().text
                    vty = ty
                    arr_len = None
                    sizes: list[UIRExpr | None] = []
                    while self.take("["):
                        cur_len = None if self.peek() == "]" else self.parse_expr()
                        self.need("]")
                        sizes.append(cur_len)
                        if arr_len is None:
                            arr_len = cur_len
                        vty = T_BYTES if vty == T_U8 else t_list(vty)
                    update = None
                    if self.take("="):
                        if (self.lang in ("c", "java") and self.peek_kind() == "IDENT"
                                and self.peek(1) in ("++", "--") and self.peek(2) in (";", ",")):
                            init = Var(self.pop().text)
                            op = "+" if self.pop().text == "++" else "-"
                            update = AugAssign(Var(init.name), op, Lit(T_I32, 1))
                        else:
                            init = self.parse_expr()
                    elif self.lang == "cpp" and self.take("("):
                        given = [self.parse_expr()]
                        while self.take(","):
                            given.append(self.parse_expr())
                        self.need(")")
                        if vty.kind == "struct":
                            init = NewStruct(vty.name, given)
                        elif vty.kind == "list" and vty.params and vty.params[0].kind == "list":
                            row = given[1] if len(given) == 2 else None
                            of = vty.params[0].params
                            init = (grid(given[0], row.args[0], of[0], row.args[1]) if isinstance(row, Intrinsic) and row.name == "list_fill" and of else None
                                    ) or self.unparsed(f"the value of {name}")
                        elif vty.kind == "list" and len(given) <= 2 and vty.params:
                            init = self._filled(given, vty)
                        elif len(given) == 1 and vty.is_numeric:
                            init = given[0]
                        else:
                            init = self.unparsed(f"the value of {name}")
                    elif self.lang == "cpp" and self.peek() == "{":
                        init = self.parse_brace_init()
                        if self.peek() == "(":
                            self.skip_balanced("(", ")")
                    elif arr_len is not None:
                        init = self._zeros(sizes, vty)
                    else:
                        init = None
                    init = self._whole_array(init, sizes, vty)
                    if init is None and vty == T_STR and self.lang == "cpp":
                        init = Lit(T_STR, "")   # std::string starts out empty, each time round a loop
                    decls.append(Decl(name, vty, init, is_const=is_const))
                    decls[-1].is_reference = by_name
                    decls[-1].points = points and vty.kind == "struct"
                    if update is not None:
                        decls.append(update)
                    if not self.take(","):
                        break
                if consume_semi:
                    self.take(";")
                return decls
        self.i = saved
        stmts: list[UIRStmt] = []
        while True:
            stmts.extend(self.parse_simple_assign_or_expr())
            if self.lang in ("c", "cpp") and self.take(","):
                continue
            break
        if consume_semi:
            self.take(";")
        return stmts

    def parse_simple_assign_or_expr(self) -> list[UIRStmt]:
        # Prefix ++x / --x as statement
        if self.peek() in ("++", "--"):
            op = "+" if self.pop().text == "++" else "-"
            tgt = self.parse_unary()
            return [AugAssign(tgt, op, Lit(T_I64, 1))]
        # Check postfix ++/-- or assignment BEFORE full expr consumes it
        saved = self.i
        pre_inc_lhs: str | None = None
        if self.lang in ("c", "cpp"):
            has_deref = False
            while self.peek() == "*":
                self.pop()
                has_deref = True
            if has_deref:
                if self.peek() in ("++", "--"):
                    pre_inc_lhs = "+" if self.pop().text == "++" else "-"
                while self.peek() == "(":
                    saved_cast = self.i
                    self.pop()
                    cty = self.try_parse_type()
                    if cty is None:
                        cty = self._try_unknown_ptr_cast()
                    if cty is not None and self.take(")"):
                        continue
                    self.i = saved_cast
                    break
        lhs = self.parse_postfix(allow_inc=False)
        inc_tgt = Var(lhs.name, lhs.ty) if (self.lang == "c" and has_deref and isinstance(lhs, Var)) else lhs
        if self.lang == "c" and has_deref and isinstance(lhs, Var):
            lhs.deref = True
        pre_stmts: list[UIRStmt] = []
        if pre_inc_lhs is not None:
            pre_stmts.append(AugAssign(inc_tgt, pre_inc_lhs, Lit(T_I64, 1)))
        post_inc: list[UIRStmt] = []
        if self.peek_kind() == "OP" and self.peek() in ("++", "--"):
            if self.peek(1) == "=" or self.peek(1) in AUG_OPS:
                op_inc = "+" if self.pop().text == "++" else "-"
                post_inc.append(AugAssign(inc_tgt, op_inc, Lit(T_I64, 1)))
            else:
                if self.peek(1) != "=":
                    op = "+" if self.pop().text == "++" else "-"
                    return [*pre_stmts, AugAssign(inc_tgt, op, Lit(T_I64, 1))]
                self.pop()
        if self.take("="):
            # Support chained assignments: a = b = expr
            targets = [lhs]
            while True:
                saved_rhs = self.i
                try:
                    if self.lang in ("c", "cpp"):
                        while self.peek_kind() == "OP" and self.peek() == "*":
                            self.pop()
                    try_lhs = self.parse_postfix()
                    if self.take("="):
                        targets.append(try_lhs)
                        continue
                except ValueError:
                    pass
                self.i = saved_rhs
                break
            val = self.parse_expr()
            last_t = targets[-1]
            if isinstance(last_t, Ternary):
                out_stmts: list[UIRStmt] = [If(last_t.cond, [Assign(last_t.then_expr, val)], [Assign(last_t.else_expr, deepcopy(val))])]
            else:
                out_stmts = [Assign(last_t, val)]
            for idx in range(len(targets) - 2, -1, -1):
                out_stmts.append(Assign(targets[idx], deepcopy(targets[idx + 1])))
            return [*pre_stmts, *out_stmts, *post_inc]
        if self.peek() in AUG_OPS:
            op = self.pop().text[:-1]
            val = self.parse_expr()
            if op == "??":
                return [*pre_stmts, If(Binary("==", deepcopy(lhs), Lit(T_ANY, None), T_BOOL), [Assign(lhs, val)]), *post_inc]
            return [*pre_stmts, AugAssign(lhs, op, val), *post_inc]
        self.i = saved
        return [ExprStmt(self.parse_expr())]
