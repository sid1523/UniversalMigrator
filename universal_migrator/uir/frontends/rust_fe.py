"""Real-world Rust 2021 -> UIR frontend."""
from __future__ import annotations

import math
import re
from copy import deepcopy
from dataclasses import replace
from typing import Any

from universal_migrator.uir.closed import SCALARS, _rewrite, walk
from universal_migrator.uir.frontends.brace_base import BraceBaseParser
from universal_migrator.uir.frontends.brace_tokens import tokenize
from universal_migrator.uir.frontends.rust_blocks import Blocks
from universal_migrator.uir.frontends.rust_chains import (
    Chains,
    add_constructors,
    parse_trait,
)
from universal_migrator.uir.frontends.rust_enums import (
    BACK,
    Enums,
    implied,
    settle_results,
)
from universal_migrator.uir.frontends.rust_generics import (
    marked,
    one_type,
    takes_functions,
    type_names,
)
from universal_migrator.uir.frontends.rust_options import Options, _code, settle_options
from universal_migrator.uir.frontends.rust_records import Records
from universal_migrator.uir.frontends.rust_tuples import Tuples
from universal_migrator.uir.maps import key_order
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
    Call,
    Cast,
    Decl,
    DictLit,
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
    SwitchCase,
    Ternary,
    Throw,
    TupleLit,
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
    t_dict,
    t_list,
    t_struct,
)
from universal_migrator.uir.rust_library import HEAP, SET, SORTED
from universal_migrator.uir.rust_rules import settle_borrows
from universal_migrator.uir.rust_words import SPEC
from universal_migrator.uir.sequences import DEQUE, ends
from universal_migrator.uir.source_rules import block


def _format_parts(args):
    """Preserve literal text, positional fields and simple captured identifiers."""
    if not args:
        return []
    if not isinstance(args[0], Lit) or args[0].ty != T_STR:
        raise ValueError("Rust print requires a literal format string")
    fmt = args[0].value
    parts, index, named = [], 1, set()
    i = 0
    while i < len(fmt):
        if fmt.startswith(("{{", "}}"), i):
            parts.append(Lit(T_STR, fmt[i]))
            i += 2
        elif fmt[i] == "{":
            end = fmt.find("}", i + 1)
            key = fmt[i + 1:end]
            if end < 0:
                raise ValueError("unclosed Rust format field")
            if key.strip() == "" and index < len(args):
                parts.append(args[index])
                index += 1
            elif key.isidentifier():
                parts.append(Var(key))
            elif (padded := re.fullmatch(r"([A-Za-z_]\w*)?:((?:[^{}]?[<>^])?(?:[1-9]\d*)?(?:\.\d{1,2})?)", key)) and padded[2][-1:].isdigit() and (padded[1] or index < len(args)):
                parts.append(MethodCall(Var(padded[1]) if padded[1] else args[index], "format to", [Lit(T_STR, padded[2] + ("f" if "." in padded[2] else ""))], T_STR))
                index += not padded[1]
            elif (shown := re.fullmatch(r"([A-Za-z_]\w*)?:(\?|(0?)([1-9]\d?)?([xX]))", key)) and (shown[1] or index < len(args)):
                value = Var(shown[1]) if shown[1] else args[index]
                index += not shown[1]
                parts.append(MethodCall(value, "in debug", [], T_STR) if shown[2] == "?" else
                             MethodCall(value, "in hex", [Lit(T_I64, int(shown[4] or 0)), Lit(T_STR, shown[3] or " "), Lit(T_BOOL, shown[5] == "X")], T_STR))
            else:
                made, index = _written(key, args, index, named)
                parts.append(made)
            i = end + 1
        elif fmt[i] == "}":
            raise ValueError("unmatched Rust format brace")
        else:
            start = i
            while i < len(fmt) and fmt[i] not in "{}":
                i += 1
            parts.append(Lit(T_STR, fmt[start:i]))
    if any(k >= index and k not in named for k in range(1, len(args))):
        raise ValueError("unused Rust format argument")
    return parts


def _written(key: str, args: list, index: int, named: set) -> tuple[Any, int]:
    """A field with a width that is worked out, a sign, a base, or the number of its argument. rust_library.py makes the text."""
    if (m := SPEC.fullmatch(key)) is None:
        raise ValueError(f"unsupported Rust format field {{{key}}}")

    def at(what: str) -> Any:
        if not what.isdigit():
            return Var(what)
        if int(what) + 1 >= len(args) or not isinstance(args[int(what) + 1], (Var, Lit, FieldAccess)):
            raise ValueError(f"unsupported Rust format field {{{key}}}")
        named.add(int(what) + 1)
        return deepcopy(args[int(what) + 1])

    def following() -> Any:
        nonlocal index
        if index >= len(args):
            raise ValueError("missing Rust format argument")
        index += 1
        return args[index - 1]

    many = following() if m["star"] else at(m["many"]) if m["many"] else Lit(T_I64, int(m["exact"])) if m["exact"] else Lit(T_I64, -1)
    value = at(m["what"]) if m["what"] else following()
    made = MethodCall(value, "in format", [at(m["wide"]) if m["wide"] else Lit(T_I64, int(m["width"] or 0)), many], T_STR)
    made.spec = {k: m[k] for k in ("fill", "align", "sign", "alt", "zero", "how")}
    return made, index


_RUST_PRIM: dict[str, UIRType] = {
    "i8": t_struct("i8"), "i16": t_struct("i16"), "i32": T_I32, "i64": UIRType("i64", bits=64), "isize": UIRType("i64", bits=64), "i128": t_struct("i128"),
    "u8": T_U8, "u16": T_U16, "u32": T_U32, "u64": T_U64, "usize": T_U64, "u128": t_struct("u128"),
    "f32": t_struct("f32"), "f64": T_F64, "bool": T_BOOL, "char": T_LETTER,
    "str": T_STR, "String": T_STR, "Self": T_ANY,
}


_PANICS = {"panic", "unreachable", "todo", "unimplemented", "assert", "assert_eq", "assert_ne", "debug_assert", "debug_assert_eq", "debug_assert_ne"}


def _names_in(ty: UIRType) -> list[str]:
    return [ty.name, *(n for p in ty.params for n in _names_in(p))]


_OF_FLOATS = {**dict.fromkeys(("sqrt", "exp", "ln", "log10", "sin", "cos", "tan", "asin", "acos", "atan", "floor", "ceil", "round", "trunc", "fract", "to_degrees", "to_radians"), 0),
              "atan2": 1, "powf": 1}
_FLOATS = {"NAN": math.nan, "INFINITY": math.inf, "NEG_INFINITY": -math.inf, "MAX": 1.7976931348623157e308, "MIN": -1.7976931348623157e308, "MIN_POSITIVE": 2.2250738585072014e-308, "EPSILON": 2.0**-52}
_CONSTS = {"PI": math.pi, "TAU": math.tau, "E": math.e, "SQRT_2": 1.4142135623730951, "FRAC_1_SQRT_2": 0.7071067811865476, "LN_2": 0.6931471805599453, "LN_10": 2.302585092994046,
           **{f"FRAC_PI_{n}": math.pi / n for n in (2, 3, 4, 6, 8)}}
_ORDERING = "#[derive(Debug, Clone, Copy, PartialEq)] enum Ordering { Less = -1, Equal = 0, Greater = 1 }"


class RustFrontend(Records, Blocks, Tuples, Enums, Options, Chains, BraceBaseParser):
    _chained = False   # a loop was put before the statement being read
    _fn_ty = _let_ty = _let_all = None   # what the function returns, and what the variable being read is declared as
    _fish = None       # the type in ``.sum::<i32>()``

    def __init__(self, text: str, module_name: str = "module") -> None:
        tokens = one_type(tokenize(text, lang="rust"))
        texts = [t.text for t in tokens]
        if any(a == "Ordering" and b == "::" and c in ("Less", "Equal", "Greater") for a, b, c in zip(texts, texts[1:], texts[2:], strict=False)) and "enum Ordering" not in " ".join(texts) and "atomic" not in texts:
            tokens[-1:-1] = [replace(t, line=tokens[-1].line, col=tokens[-1].col) for t in tokenize(_ORDERING, lang="rust")[:-1]]
        super().__init__(tokens, "rust")
        self.module_name = module_name
        self.source = text.splitlines(keepends=True)

    def between(self, start: int, end: int) -> str:
        """What stands in the source from the start of one token up to the start of another."""
        from itertools import accumulate

        starts = [0, *accumulate(map(len, self.source))]
        a, b = (starts[t.line - 1] + t.col - 1 if t.kind != "EOF" else starts[-1] for t in (self.tokens[start], self.tokens[end]))
        return "".join(self.source)[a:b]

    def _skip_attributes(self) -> list[str]:
        attrs: list[str] = []
        while self.peek() == "#":
            self.pop()
            self.take("!")
            if self.peek() == "[":
                start = self.i
                self.skip_balanced("[", "]")
                attrs.append("".join(t.text for t in self.tokens[start : self.i]))
        return attrs

    def _skip_vis(self) -> bool:
        if not self.take("pub"):
            return False
        if self.peek() == "(":
            self.skip_balanced("(", ")")
        return True

    def _close(self) -> bool:
        """The ``>`` that ends a type. A ``>>`` ends this one and the one around it."""
        if self.peek() in (">>", ">>>"):
            end = self.tokens[self.i]
            self.tokens[self.i:self.i + 1] = [replace(end, text=">"), replace(end, text=end.text[1:])]
            self._n, self._last = self._n + 1, self._last + 1
        return self.take(">")

    def reverse_of(self, inner: UIRType) -> UIRType:
        if inner == T_ANY:
            return inner
        self.reverses[name := f"Reverse_{_code(inner)}"] = inner
        return t_struct(name)

    def try_parse_type(self) -> UIRType | None:
        saved = self.i
        # References & / &mut / &'a and raw pointers *const / *mut
        while self.peek() in ("&", "*"):
            p = self.pop().text
            if p == "&":
                if self.peek_kind() == "LIFETIME":
                    self.pop()
                self.take("mut")
            else:
                if self.peek() in ("const", "mut"):
                    self.pop()
        while self.peek() in ("dyn", "impl"):
            self.pop()
        if self.peek() == "for" and self.peek(1) in ("<", "<<"):
            self.pop()
            self.skip_angles()
        if self.peek() == "[":
            self.pop()
            et = self.try_parse_type() or T_U8
            if self.take(";"):
                while self.peek() != "]" and self.peek_kind() != "EOF":
                    self.pop()
            fixed = self.tokens[saved].text != "&" and any(t.text == ";" for t in self.tokens[saved:self.i])
            self.take("]")
            made = T_BYTES if et == T_U8 else t_list(et)
            return replace(made, bits=1) if fixed else made   # [T; N], which is copied
        if self.peek() == "(":
            if self.peek(1) == ")":
                self.pop(); self.pop(); return T_VOID
            return self.tuple_type()
        if self.peek() in ("<", "<<"):
            self.skip_angles()
            while self.take("::") and self.peek_kind() == "IDENT":
                self.pop()
                if self.peek() in ("<", "<<"):
                    self.skip_angles()
            return T_ANY
        if self.peek() == "!":
            self.pop(); return T_VOID
        if self.peek() == "_":
            self.pop(); return T_ANY
        if self.peek() == "fn" and self.peek(1) == "(":
            self.pop()
            self.skip_balanced("(", ")")
            if self.take("->"):
                self.try_parse_type()
            return T_ANY

        tok = self.peek()
        ty = _RUST_PRIM.get(tok) if self.peek(1) != "::" else None
        if ty is not None:
            self.pop()
            return ty
        if tok in ("Vec", "VecDeque") and self.peek(1) != "::":
            self.pop()
            et = T_I64
            if self.peek() in ("<", "<<"):
                saved_a = self.i
                self.pop()
                et = self.try_parse_type() or T_I64
                if not self._close():
                    self.i = saved_a
                    self.skip_angles()
            return ends(et, DEQUE) if tok == "VecDeque" else T_BYTES if et == T_U8 else t_list(et)
        if tok in ("BinaryHeap", "Reverse") and self.peek(1) == "<":
            self.pop(), self.pop()
            inner = self.try_parse_type() or T_ANY
            self._close()
            return ends(inner, HEAP) if tok == "BinaryHeap" else self.reverse_of(inner)
        if tok == "Box" and self.peek(1) == "<":
            self.pop(); self.pop()
            inner = self.try_parse_type() or T_ANY
            self._close()
            return inner
        if tok in ("HashSet", "BTreeSet") and self.peek(1) != "::":
            self.pop()
            kt = T_ANY
            if self.peek() in ("<", "<<"):
                saved_a = self.i
                self.pop()
                kt = self.try_parse_type() or T_ANY
                if not self._close():
                    self.i = saved_a
                    self.skip_angles()
            return replace(t_dict(kt, T_BOOL), bits=SET, name=SORTED if tok == "BTreeSet" else "")
        if tok in ("HashMap", "BTreeMap") and self.peek(1) != "::":
            self.pop()
            kt, vt = T_STR, T_I64
            if self.peek() in ("<", "<<"):
                saved_a = self.i
                self.pop()
                kt = self.try_parse_type() or T_STR
                self.take(",")
                vt = self.try_parse_type() or T_I64
                if not self._close():
                    self.i = saved_a
                    self.skip_angles()
            return replace(t_dict(kt, vt), name=SORTED if tok == "BTreeMap" else "")
        if tok in ("Option", "Result") and self.peek(1) != "::":
            self.pop()
            inner = T_ANY
            if self.peek() in ("<", "<<"):
                saved_a = self.i
                self.pop()
                inner = self.try_parse_type() or T_ANY
                if tok == "Option" and self._close():
                    return self.option_of(inner)
                self.i = saved_a
                self.skip_angles()
            return inner if tok == "Result" else T_ANY
        if self.peek() == "::":
            self.pop()
        if self.peek_kind() == "IDENT":
            name = self.pop().text
            if name in ("Fn", "FnMut", "FnOnce") and self.peek() == "(":
                self.skip_balanced("(", ")")
                if self.take("->"):
                    self.try_parse_type()
                return T_ANY
            while self.take("::") and self.peek_kind() == "IDENT":
                name = self.pop().text
                if name in ("Fn", "FnMut", "FnOnce") and self.peek() == "(":
                    self.skip_balanced("(", ")")
                    if self.take("->"):
                        self.try_parse_type()
                    return T_ANY
            if self.peek() in ("<", "<<"):
                self.skip_angles()
                while self.take("::") and self.peek_kind() == "IDENT":
                    name = self.pop().text
                    if self.peek() in ("<", "<<"):
                        self.skip_angles()
            if name in self.struct_names:
                return t_struct(name)
            return T_ANY
        self.i = saved
        return None

    def parse(self) -> UIRModule:
        self._dispositions: list[dict[str, str]] = []
        mod = UIRModule(name=self.module_name, source_lang="rust", key_order=key_order("rust", {t.text for t in self.tokens}))
        self.traits = {b.text for a, b in zip(self.tokens, self.tokens[1:]) if a.text == "trait"}
        self.struct_names |= self.traits
        self.tuples: dict[str, list[UIRType]] = {}
        self.find_options()
        self.find_enums(mod)
        self.lifted: list = []   # functions made of closures
        self.reverses: dict[str, UIRType] = {}
        self.generics: dict[str, tuple] = {}
        self.generic_names: set[str] = set()
        self.failing: dict[str, str] = {}   # the functions that give the error of parse, or any error
        self.parts_of: dict[str, Any] = {}
        mod.generics = self.generics
        self._parse_items(mod)
        self.settle_blocks(mod)
        for known in (self.tuples, self.options):   # those of a generic function, which are not types yet
            for name in [n for n, kinds in known.items() if any(k in self.generic_names and k not in self.struct_names for t in ([kinds] if isinstance(kinds, UIRType) else kinds) for k in _names_in(t))]:
                self.parts_of[name] = known.pop(name)
        for name, inner in self.reverses.items():
            made = UIRStruct(name=name, fields=[UIRField(BACK, inner)])
            made.copies = inner.kind in SCALARS
            mod.structs.append(made)
        self.held_fields(mod)
        for st in mod.structs:
            self.derived_default(st, getattr(st, "plain", False))
        for part in (mod.functions, mod.structs, mod.main_body, mod.constants):
            _rewrite(part, self.compared if "Ordering" in self.enum_names or "Ordering" in self.data_enums else self.of_maths)
        settle_options(mod, self.options, self)
        settle_borrows(mod)
        mod.failing = self.failing
        for part in (mod.functions, mod.structs, mod.main_body, mod.constants):
            _rewrite(part, lambda e: NewStruct(e.callee, e.args) if isinstance(e, Call) and e.callee in self.in_order else e)
        settle_results(mod, self.result_fns, self._main_result)
        add_constructors(mod)
        mod.dispositions.extend(self._dispositions)
        return mod

    def _parse_items(self, mod: UIRModule, end_tok: str = "<eof>") -> None:
        while self.peek() != end_tok and self.peek_kind() != "EOF":
            attrs = self._skip_attributes()
            is_cfg_test = any("cfg(test)" in a for a in attrs)
            self._skip_vis()
            while self.peek() in ("const", "unsafe", "async", "extern") and self.peek(1) == "fn":
                self.pop()
            tok = self.peek()
            if is_cfg_test:
                # Skip #[cfg(test)] item cleanly!
                self._dispositions.append({
                    "status": "retained",
                    "kind": "cfg_test_item",
                    "location": f"{self.module_name}:L{getattr(self.tokens[self.i], 'line', 0) if self.i < len(self.tokens) else 0}",
                    "detail": tok,
                })
                self._skip_item()
                continue
            if tok == "macro_rules" and self.peek(1) == "!":
                m_line = getattr(self.tokens[self.i], "line", 0) if self.i < len(self.tokens) else 0
                self.pop(); self.pop()
                m_name = self.pop().text if self.peek_kind() == "IDENT" else "<anon>"
                self._dispositions.append({
                    "status": "retained",
                    "kind": "macro_rules",
                    "location": f"{self.module_name}:L{m_line}",
                    "detail": m_name,
                })
                self._skip_macro_body()
                continue
            if self.peek_kind() == "IDENT" and self.peek(1) == "!":
                self.pop(); self.pop()
                self._skip_macro_body()
                continue
            if tok == "extern" and self.peek(1) != "fn":
                self.pop()
                if self.peek_kind() == "STR":
                    self.pop()
                if self.peek() == "{":
                    self.skip_balanced("{", "}")
                else:
                    while self.peek() != ";" and self.peek_kind() != "EOF":
                        self.pop()
                    self.take(";")
                continue
            if tok == "use":
                while self.peek() != ";" and self.peek_kind() != "EOF":
                    self.pop()
                self.take(";"); continue
            if tok == "mod":
                self.pop()
                if self.peek_kind() == "IDENT":
                    self.pop()
                if self.take("{"):
                    self._parse_items(mod, end_tok="}")
                    self.take("}")
                else:
                    self.take(";")
                continue
            if tok in ("const", "static"):
                self._parse_const(mod)
                continue
            if tok == "type":
                while self.peek() != ";" and self.peek_kind() != "EOF":
                    self.pop()
                self.take(";"); continue
            if tok == "struct":
                start = self.i
                self._parse_struct(mod)
                made = mod.structs[-1]
                made.plain = "[" not in [t.text for t in self.tokens[start:self.i]]
                made.copies = any("derive" in a and "Copy" in a for a in attrs)
                made.derives = {w for a in attrs if "derive" in a for w in re.findall(r"\w+", str(a))}
                made.told = (made.name, [f.name for f in made.fields])
                continue
            if tok == "enum":
                self._parse_enum(mod)
                continue
            if tok == "impl":
                self._parse_impl(mod)
                continue
            if tok == "trait":
                if not parse_trait(self, mod):
                    self._skip_item()
                continue
            if tok == "fn":
                fn = self._parse_fn()
                if fn.name in self.generics:
                    continue
                if fn.name == "main":
                    self._main_result = self.result_fns.pop(id(fn), None)
                    mod.main_body.extend(fn.body)
                else:
                    mod.functions.append(fn)
                continue
            self.pop()

    def _skip_macro_body(self) -> None:
        tok = self.peek()
        if tok in ("{", "(", "["):
            close = {"{": "}", "(": ")", "[": "]"}[tok]
            self.skip_balanced(tok, close)
            self.take("?")
            if tok != "{":
                self.take(";")
        else:
            self._skip_item()

    def _skip_item(self) -> None:
        while self.peek_kind() != "EOF":
            t = self.peek()
            if t == "{":
                self.skip_balanced("{", "}")
                return
            if t == ";":
                self.pop()
                return
            self.pop()

    def _parse_const(self, mod: UIRModule) -> None:
        self.pop()  # const/static
        self.take("mut")
        name = self.pop().text
        ty = T_ANY
        if self.take(":"):
            ty = self.try_parse_type() or T_ANY
        if self.take("="):
            val = self.parse_expr()
            mod.constants.append(UIRConst(name=name, ty=ty if ty != T_ANY else val.ty, value=val))
        self.take(";")

    def _parse_struct(self, mod: UIRModule) -> None:
        self.need("struct")
        name = self.pop().text
        self.struct_names.add(name)
        if self.peek() in ("<", "<<"):
            self.skip_angles()
        if self.peek() == "where":
            while self.peek() not in ("{", "(", ";") and self.peek_kind() != "EOF":
                self.pop()
        fields: list[UIRField] = []
        if self.take("{"):
            while not self.take("}") and self.peek_kind() != "EOF":
                self._skip_attributes()
                self._skip_vis()
                if self.peek_kind() == "IDENT":
                    fname = self.pop().text
                    self.need(":")
                    fty = self.try_parse_type() or T_I64
                    fields.append(UIRField(fname, fty))
                self.take(",")
        elif self.take("("):
            while not self.take(")"):
                self._skip_attributes()
                self._skip_vis()
                fields.append(UIRField(f"um_{len(fields)}", self.try_parse_type() or T_ANY))
                self.take(",")
            self.take(";")
        else:
            self.take(";")
        mod.structs.append(UIRStruct(name=name, fields=fields))
        mod.structs[-1].in_order = name in self.in_order

    def _parse_enum(self, mod: UIRModule) -> None:
        self.need("enum")
        name = self.pop().text
        if name in self.data_enums:
            self.skip_balanced("{", "}")
            return
        self.enum_names.add(name)
        if self.peek() in ("<", "<<"):
            self.skip_angles()
        if self.peek() == "where":
            while self.peek() not in ("{", ";") and self.peek_kind() != "EOF":
                self.pop()
        variants: list[tuple[str, int]] = []
        val = 0
        if self.take("{"):
            while not self.take("}") and self.peek_kind() != "EOF":
                self._skip_attributes()
                if self.peek_kind() == "IDENT":
                    vname = self.pop().text
                    if self.peek() == "(": self.skip_balanced("(", ")")
                    elif self.peek() == "{": self.skip_balanced("{", "}")
                    elif self.take("="):
                        e = self.parse_expr()
                        if isinstance(e, Lit) and isinstance(e.value, int):
                            val = e.value
                    variants.append((vname, val))
                    val += 1
                self.take(",")
        mod.enums.append(UIREnum(name=name, variants=variants))

    def _parse_impl(self, mod: UIRModule) -> None:
        self.need("impl")
        if self.peek() in ("<", "<<"):
            self.skip_angles()
        self.take("const")
        if self.peek() == "unsafe":
            self.pop()
        if self.peek() == "::":
            self.pop()
        first = self.pop().text
        while self.take("::") and self.peek_kind() == "IDENT":
            first = self.pop().text
        if self.peek() in ("<", "<<"):
            self.skip_angles()
        target_name = first
        if self.take("for"):
            if self.peek() == "&":
                while self.peek() == "&":
                    self.pop()
                    if self.peek_kind() == "LIFETIME":
                        self.pop()
                    self.take("mut")
            if self.peek() == "::":
                self.pop()
            if self.peek() == "(":
                self.skip_balanced("(", ")")
                target_name = ""
            else:
                target_name = self.pop().text
                while self.take("::") and self.peek_kind() == "IDENT":
                    target_name = self.pop().text
                if self.peek() in ("<", "<<"):
                    self.skip_angles()
        if self.peek() == "where":
            while self.peek() != "{" and self.peek_kind() != "EOF":
                self.pop()
        if not self.take("{"):
            return
        st = next((s for s in mod.structs if s.name == target_name), None)
        if st is None and target_name and target_name in self.struct_names:
            st = UIRStruct(name=target_name, fields=[])
            mod.structs.append(st)
        if st is not None and first in self.traits and first != target_name:
            st.bases.append(first)
        self._impl_name = target_name
        while not self.take("}") and self.peek_kind() != "EOF":
            self._skip_attributes()
            self._skip_vis()
            while self.peek() in ("const", "unsafe", "async", "default") and self.peek(1) == "fn":
                self.pop()
            if self.peek() == "fn":
                shown = first == "Display" and first != target_name
                if shown:
                    self._writer = next((self.tokens[k].text for k in range(self.i, self.i + 12) if self.tokens[k].kind == "IDENT" and self.tokens[k].text not in ("fn", "fmt", "self", "mut")), None)
                fn = self._parse_fn(owner_name=target_name)
                if shown:
                    self.settle_display(fn, self._writer)
                    self._writer = None
                if st is not None and first in ("Ord", "PartialOrd", "PartialEq") and first != target_name:
                    if fn.name in ("cmp", "partial_cmp"):
                        self.ordered(st, fn)
                elif st is not None:
                    has_self = any(p.name == "self" for p in fn.params)
                    if has_self:
                        st.methods.append(fn)
                    else:
                        fn.is_static = True
                        st.static_methods.append(fn)
                else:
                    mod.functions.append(fn)
            elif self.peek() in ("type", "const"):
                while self.peek() != ";" and self.peek_kind() != "EOF":
                    self.pop()
                self.take(";")
            elif self.peek_kind() == "IDENT" and self.peek(1) == "!":
                m_tok = self.pop()
                self.pop()
                self._dispositions.append({
                    "status": "rejected",
                    "kind": "macro_invocation",
                    "location": f"{self.module_name}:L{getattr(m_tok, 'line', 0)}",
                    "detail": f"{m_tok.text}!",
                })
                self._skip_macro_body()
            else:
                self.pop()

    def _parse_fn(self, owner_name: str = "") -> UIRFunc:
        start = self.need("fn") and self.i - 1
        name = self.pop().text
        kinds: list[str] = []
        after = self.i
        if self.peek() in ("<", "<<"):
            at = self.i
            self.skip_angles()
            kinds = type_names(self.tokens[at:self.i]) if not owner_name else []
            self.struct_names |= set(kinds)
            self.generic_names |= set(kinds)
            after = self.i
        self.need("(")
        params: list[UIRParam] = []
        if not self.take(")"):
            while True:
                self._skip_attributes()
                # Handle &self, &mut self, mut self, self
                if self.peek() == "&" and (self.peek(1) == "self" or (self.peek(1) == "mut" and self.peek(2) == "self") or (self.peek_kind(1) == "LIFETIME" and self.peek(2) in ("self", "mut"))):
                    self.pop()
                    if self.peek_kind() == "LIFETIME":
                        self.pop()
                    self.take("mut")
                    self.take("self")
                    params.append(UIRParam("self", t_struct(owner_name) if owner_name else T_ANY))
                elif self.peek() == "self" or (self.peek() == "mut" and self.peek(1) == "self"):
                    self.take("mut")
                    self.pop()
                    params.append(UIRParam("self", t_struct(owner_name) if owner_name else T_ANY))
                else:
                    self.take("mut")
                    if self.peek() in ("(", "&"):
                        while self.peek() not in (":", ")", ",") and self.peek_kind() != "EOF":
                            if self.peek() == "(":
                                self.skip_balanced("(", ")")
                            else:
                                self.pop()
                        pname = f"_arg{len(params)}"
                    else:
                        pname = self.pop().text
                    self.need(":")
                    is_ref = self.peek() == "&" and self.peek(1) == "mut"
                    pty = self.try_parse_type() or T_I64
                    if pty == T_ANY and owner_name:
                        pty = t_struct(owner_name)
                    params.append(UIRParam(pname, pty, is_ref=is_ref))
                if not self.take(","):
                    break
                if self.peek() == ")":
                    break
            self.need(")")
        ret_ty, result = T_VOID, None
        if self.take("->"):
            result = self.result_type(name)
            ret_ty = T_ANY if result else self.try_parse_type() or T_ANY
            if ret_ty == T_ANY and owner_name:
                ret_ty = t_struct(owner_name)
        if self.peek() == "where":
            while self.peek() != "{" and self.peek_kind() != "EOF":
                self.pop()
        if self.take(";"):   # a method that a trait only names
            if result:
                raise ValueError("source uses constructs this engine does not model: a trait whose method returns a Result")
            return UIRFunc(name=name, params=params, return_ty=ret_ty, body=[], abstract=True)
        self._fn_ty = ret_ty if not result and ret_ty.is_numeric else None
        body = self._parse_rust_block(implicit_return=(ret_ty != T_VOID))
        self._fn_ty = None
        fn = UIRFunc(name=name, params=params, return_ty=ret_ty, body=body)
        functions, bound = takes_functions(self.tokens, start, self.i) if not owner_name else ({}, set())
        kinds = [k for k in kinds if k not in bound]
        if kinds or functions:   # rust_library.py makes one for each of the types that it is called with
            self.struct_names -= self.generic_names
            text = marked(self.tokens, after, self.i, functions, self.between)
            self.generics[name] = (kinds, f"fn {name}{text}\n", params, self.parts_of, {k: functions[p.name][2:] for k, p in enumerate(params) if p.name in functions})
        if result:
            self.result_fns[id(fn)] = result
        return fn

    def cast_to(self, value: UIRExpr, ty: UIRType) -> UIRExpr:
        made = super().cast_to(value, ty)
        if ty == T_LETTER:
            made.is_char = True
        return made

    def parse_primary(self) -> UIRExpr:
        if (v := self.made_variant()) is not None:
            return v
        if self.peek() == "f64" and self.peek(1) == "::" and self.peek(2) in _FLOATS:
            self.pop(); self.pop()
            return Lit(T_F64, _FLOATS[self.pop().text])
        far = 2 if self.peek() in ("std", "core") and self.peek(1) == "::" else 0
        if self.peek(far) == "f64" and self.peek(far + 1) == "::" and self.peek(far + 2) == "consts" and self.peek(far + 4) in _CONSTS:
            for _ in range(far + 4):
                self.pop()
            return Lit(T_F64, _CONSTS[self.pop().text])
        if self.peek() == "consts" and self.peek(1) == "::" and self.peek(2) in _CONSTS and "f64" in self._texts:
            self.pop(), self.pop()
            return Lit(T_F64, _CONSTS[self.pop().text])
        return super().parse_primary()

    def parse_while(self) -> list[UIRStmt]:
        if self.peek(1) == "let":
            self.need("while")
            return self.while_let()
        return super().parse_while()

    def parse_if(self) -> list[UIRStmt]:
        if self.peek(1) == "let":
            self.need("if")
            return self.if_let()
        return super().parse_if()

    def parse_block(self) -> list[UIRStmt]:
        return self._parse_rust_block()

    def _parse_rust_if_expr(self) -> UIRExpr:
        self.need("if")
        cond = self.parse_expr()
        then_body = self._parse_rust_block(implicit_return=True)
        else_expr: UIRExpr = self.unparsed("if without a plain else value")
        if self.peek() == "else":
            self.pop()
            if self.peek() == "if":
                else_expr = self._parse_rust_if_expr()
            else:
                else_body = self._parse_rust_block(implicit_return=True)
                if len(else_body) == 1 and isinstance(else_body[0], (Return, ExprStmt)):
                    e = else_body[0].value if isinstance(else_body[0], Return) else else_body[0].expr
                    if e is not None:
                        else_expr = e
        if len(then_body) == 1 and isinstance(then_body[0], (Return, ExprStmt)):
            te = then_body[0].value if isinstance(then_body[0], Return) else then_body[0].expr
            if te is not None:
                return Ternary(cond, te, else_expr)
        return self.unparsed("if used as a value")

    def _parse_print(self) -> Print:
        m = self.pop().text
        self.pop()  # !
        args = self.parse_arg_list()
        self.take("?")
        self.take(";")
        return Print(args=_format_parts(args), sep="", newline=m.endswith("ln"), stderr=m.startswith("e"))

    def _parse_panic(self) -> list[UIRStmt]:
        """``panic!`` and the assertions stop the program. What they say goes to the error stream, so only its fixed text is kept."""
        name = self.pop().text
        self.pop()  # !
        args = self.parse_arg_list()
        self.take(";")
        pre = self._drain_pending()
        compared = {"assert_eq": "!=", "assert_ne": "=="}.get(name.removeprefix("debug_"))
        used = 2 if compared else 1 if "assert" in name else 0
        said = args[used] if len(args) > used else None
        stop = Throw("RuntimeError", Lit(T_STR, said.value if isinstance(said, Lit) and isinstance(said.value, str) else name))
        if len(args) < used:
            return [ExprStmt(self.unparsed(f"{name}!"))]
        if compared:
            return [*pre, If(Binary(compared, args[0], args[1], T_BOOL), [stop], [])]
        return [*pre, If(Unary("!", args[0], T_BOOL), [stop], [])] if used else [*pre, stop]

    def _parse_rust_block(self, implicit_return: bool = False) -> list[UIRStmt]:
        self.need("{")
        stmts: list[UIRStmt] = []
        outside, self._pending_stmts = self._pending_stmts, []
        mark = 0

        def settle() -> int:
            """What a statement needs done first stands before it."""
            if self._chained:
                self._in_order(stmts_after := stmts[mark:])
                stmts[mark:] = stmts_after
                self._chained = False
            stmts[mark:mark] = self._drain_pending()
            return len(stmts)

        last = -1
        while not self.take("}") and self.peek_kind() != "EOF":
            if self.i == last:   # nothing here takes this token
                raise ValueError(f"rust line {self.cur().line}:{self.cur().col}: unexpected {self.cur().text!r}")
            last = self.i
            mark = settle()
            self._skip_attributes()
            if self.peek() == "}":
                self.pop(); break
            tok = self.peek()
            if self.peek_kind() == "LIFETIME" or tok == "loop":
                stmts.extend(self.labelled())
                continue
            if tok == "{":
                stmts.extend(block(self._parse_rust_block(implicit_return=implicit_return)))
                self.take(";")
            elif tok == "macro_rules" and self.peek(1) == "!":
                self.pop(); self.pop()
                if self.peek_kind() == "IDENT":
                    self.pop()
                self._skip_macro_body()
            elif tok in ("println", "print", "eprintln", "eprint") and self.peek(1) == "!":
                stmts.append(self._parse_print())
            elif tok in _PANICS and self.peek(1) == "!" and self.peek(2) == "(":
                stmts.extend(self._parse_panic())
            elif self.peek_kind() == "IDENT" and self.peek(1) == "!" and tok not in ("format", "vec", "if", "while", "return", "match") and not (self._writer and tok in ("write", "writeln")):
                m_tok = self.pop()
                self.pop()
                self._dispositions.append({
                    "status": "rejected",
                    "kind": "macro_invocation",
                    "location": f"{self.module_name}:L{getattr(m_tok, 'line', 0)}",
                    "detail": f"{m_tok.text}!",
                })
                self._skip_macro_body()
            elif tok == "unsafe" and self.peek(1) == "{":
                self.pop()
                stmts.extend(block(self._parse_rust_block(implicit_return=implicit_return)))
                self.take(";")
            elif tok == "let":
                stmts.extend(self._parse_let())
            elif tok == "for":
                stmts.extend(self._parse_rust_for())
            elif tok == "match":
                stmts.extend(self.rich_match(implicit_return) if self.rich() else [self._parse_match(implicit_return=implicit_return)])
            elif tok in ("fn", "struct", "enum", "impl", "trait", "type", "const", "static", "use"):
                if tok in ("struct", "enum", "impl", "trait", "fn"):
                    self._skip_item()
                else:
                    while self.peek() != ";" and self.peek_kind() != "EOF":
                        self.pop()
                    self.take(";")
            elif tok in ("if", "while", "return", "break", "continue"):
                stmts.extend(self.parse_stmt())
                if tok == "if" and implicit_return and self.peek() == "}":
                    self._return_results(stmts)
            else:
                saved, waiting = self.i, len(self._pending_stmts)
                lhs = self.parse_unary()
                if self.take("="):
                    val = self.parse_expr()
                    self.take(";")
                    stmts.append(Assign(lhs, val))
                elif self.peek() in ("+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="):
                    op = self.pop().text[:-1]
                    val = self.parse_expr()
                    self.take(";")
                    stmts.extend(self.add_or_insert(lhs, op, val) or [AugAssign(lhs, op, val)])
                else:
                    self.i = saved
                    del self._pending_stmts[waiting:]   # it is read again, and must not run twice
                    e = self.parse_expr()
                    has_semi = self.take(";")
                    pre = self._drain_pending()
                    if pre:
                        stmts.extend(pre)
                    if not has_semi and self.peek() == "}" and implicit_return:
                        stmts.append(implied(e))
                    else:
                        stmts.append(ExprStmt(e))
        settle()
        self._pending_stmts = outside
        return stmts

    def _return_results(self, body: list[UIRStmt]) -> None:
        """The last value of each branch of a final ``if`` is what the function returns."""
        last = body[-1] if body else None
        if isinstance(last, ExprStmt):
            body[-1] = implied(last.expr)
        elif isinstance(last, If) and last.else_body:
            self._return_results(last.then_body)
            self._return_results(last.else_body)

    def _parse_let(self) -> list[UIRStmt]:
        self.need("let")
        if self.peek() == "(" and (taken := self.let_tuple()) is not None:
            return taken
        if self.peek() in ("(", "{") or (self.peek_kind() == "IDENT" and self.peek(1) in ("(", "{")):
            if self.peek_kind() == "IDENT":
                self.pop()
            open_ch = self.pop().text
            close_ch = ")" if open_ch == "(" else "}"
            pnames: list[str] = []
            depth = 1
            while depth > 0 and self.peek_kind() != "EOF":
                if self.peek() == open_ch:
                    depth += 1; self.pop()
                elif self.peek() == close_ch:
                    depth -= 1; self.pop()
                elif self.peek_kind() == "IDENT" and self.peek() not in ("mut", "ref") and self.peek(1) not in (":", "::", "("):
                    nm = self.pop().text
                    if nm != "_":
                        pnames.append(nm)
                else:
                    self.pop()
            ty = T_ANY
            if self.take(":"):
                ty = self.try_parse_type() or T_ANY
            init = self.parse_expr() if self.take("=") else None
            if self.peek() == "else":
                self.pop()
                if self.peek() == "{":
                    self.skip_balanced("{", "}")
                init = self.unparsed("let with else")
            self.take(";")
            pre = self._drain_pending()
            if pnames:
                init = self.unparsed("let with a pattern")
            out: list[UIRStmt] = [*pre] + [Decl(pn, T_ANY, Lit(T_ANY, None)) for pn in pnames]
            if init is not None:
                out.append(ExprStmt(init))
            return out
        self.take("mut")
        self.take("ref")
        name = self.pop().text
        ty = T_ANY
        if self.take(":"):
            ty = self.try_parse_type() or T_ANY
        init = None
        if self.take("="):
            if self.peek() == "match":
                return self.value_of(name, ty)
            if self.peek() == "loop" or (self.peek_kind() == "LIFETIME" and self.peek(2) == "loop"):
                return self.loop_value(name, ty)
            start, self._let_ty, self._let_all = self.i, ty if ty.is_numeric else None, ty
            init = self.parse_expr()
            self._let_ty = self._let_all = None
            if self.tokens[start].text == "if" and any(isinstance(n, Intrinsic) and n.name.startswith("unparsed:") for n in walk(init)):
                self.i = start
                self._drain_pending()
                return self.value_of(name, ty)
        if self.peek() == "else":
            self.pop()
            if self.peek() == "{":
                self.skip_balanced("{", "}")
            init = self.unparsed("let with else")
        self.take(";")
        pre = self._drain_pending()
        made = Decl(name, ty if ty != T_ANY else (init.ty if init and T_ANY not in init.ty.params else T_ANY if init else T_I64), init)
        made.fixed = getattr(init, "fixed", False)   # an array, which is copied
        return [*pre, made]

    def _parse_rust_for(self) -> list[UIRStmt]:
        self.need("for")
        self.take("mut")
        self.take("&")
        unpack_names: list[str] = []
        if self.peek() == "(":
            self.pop()
            depth = 1
            while depth > 0 and self.peek_kind() != "EOF":
                if self.peek() == "(":
                    depth += 1; self.pop()
                elif self.peek() == ")":
                    depth -= 1; self.pop()
                elif self.peek_kind() == "IDENT" and self.peek() not in ("mut", "ref"):
                    unpack_names.append(self.pop().text)
                else:
                    self.pop()
            vname = f"_um_rf_{len(unpack_names)}"
        else:
            vname = self.pop().text
        self.need("in")
        prev_ns = self._no_struct_lit
        self._no_struct_lit = True
        stepped = self._parse_adapted_range()
        if stepped is not None:
            self._no_struct_lit = prev_ns
            first, last, step, inclusive = stepped
            return [ForRange(vname, _counted(first, last), first, last, step, self._parse_rust_block(), inclusive=inclusive)]
        start = self.parse_expr(4)
        if self.peek() in ("..", "..="):
            inc = self.pop().text == "..="
            stop = self.parse_expr(4)
            self._no_struct_lit = prev_ns
            body = self._parse_rust_block()
            return [ForRange(vname, _counted(start, stop), start, stop, None, body, inclusive=inc)]
        self._no_struct_lit = prev_ns
        if self.peek() == "{":
            body = self._parse_rust_block()
        else:
            start = self.unparsed("what this loop goes over")
            while self.peek() != "{" and self.peek_kind() != "EOF":
                self.pop()
            body = self._parse_rust_block()
        if unpack_names:
            unpack_names = [n if n != "_" else f"_um_idle_{i}" for i, n in enumerate(unpack_names)]
            if len(unpack_names) == 2 and isinstance(start, MethodCall) and start.method == "enumerate" and not start.args:
                return [ForEach(unpack_names[1], T_ANY, start.receiver, body, index_var=unpack_names[0])]
            if isinstance(start, ListLit) and start.items and all(isinstance(t, TupleLit) and len(t.items) == len(unpack_names) for t in start.items):   # one list for each name
                columns, at = [self._fresh("column") for _ in unpack_names], self._fresh("at")
                return [*(Decl(c, T_ANY, ListLit(T_ANY, [t.items[k] for t in start.items])) for k, c in enumerate(columns)),
                        ForRange(at, T_I64, Lit(T_I64, 0), Lit(T_I64, len(start.items)), None, [*(Decl(n, T_ANY, Index(Var(c), Var(at, T_I64))) for n, c in zip(unpack_names, columns)), *body])]
            return [self._pairs_loop(unpack_names, start, body)]
        return [ForEach(vname, T_ANY, start, body)]

    def _parse_adapted_range(self):
        """``(a..b).step_by(n)`` and ``(a..b).rev()`` as (first, last, step, inclusive)."""
        saved = self.i
        if self.take("("):
            first = self.parse_expr(4)
            if self.peek() in ("..", "..="):
                inclusive = self.pop().text == "..="
                last = self.parse_expr(4)
                if self.take(")") and self.take("."):
                    adapter = self.pop().text
                    args = self.parse_arg_list() if self.peek() == "(" else None
                    if self.peek() == "{" and adapter == "step_by" and args is not None and len(args) == 1:
                        return first, last, args[0], inclusive
                    if self.peek() == "{" and adapter == "rev" and args == []:
                        top = last if inclusive else Binary("-", last, Lit(last.ty if last.ty.is_int else T_I64, 1), last.ty)
                        return top, first, Lit(T_I64, -1), True
        self.i = saved
        return None

    def _parse_match(self, implicit_return: bool = False) -> Switch:
        self.need("match")
        prev_ns = self._no_struct_lit
        self._no_struct_lit = True
        scrut = self.parse_expr()
        self._no_struct_lit = prev_ns
        self.need("{")
        cases: list[SwitchCase] = []
        while not self.take("}") and self.peek_kind() != "EOF":
            vals: list[UIRExpr] = []
            is_def = False
            self.take("|")
            if self.peek() == "_" and self.peek(1) in ("=>", "if"):
                self.pop()
                is_def = True
            else:
                saved_m, waiting = self.i, len(self._pending_stmts)
                try:
                    while True:
                        vals.append(self.parse_expr())
                        if not self.take("|"):
                            break
                        if self.peek() in ("=>", "if"):
                            break
                except ValueError:
                    self.i = saved_m
                    del self._pending_stmts[waiting:]
                    vals = [self.unparsed("match pattern")]
                todo, vals = vals, []
                while todo:   # 2 | 3 is either of the two here
                    v = todo.pop(0)
                    if isinstance(v, Binary) and v.op == "|":
                        todo[:0] = [v.left, v.right]
                    else:
                        vals.append(v)
                if not all(isinstance(v, (Lit, FieldAccess, StaticCall)) or (isinstance(v, Unary) and isinstance(v.operand, Lit)) or (isinstance(v, Var) and v.name.isupper()) for v in vals):
                    vals = [self.unparsed("match pattern")]
            if self.peek() != "=>":
                is_def, vals = False, [self.unparsed("match pattern or condition")]
            while self.peek() != "=>" and self.peek_kind() != "EOF":
                self.pop()
            self.need("=>")
            if self.peek() == "{":
                body = self._parse_rust_block(implicit_return=implicit_return)
            elif self.peek() in ("println", "print", "eprintln", "eprint") and self.peek(1) == "!" and not implicit_return:
                body = [self._parse_print()]
            else:
                body = self.one_statement(implicit_return)
            self.take(",")
            cases.append(SwitchCase([] if is_def else vals, body))
        return Switch(scrut, cases)

    def map_static_call(self, owner: str, method: str, args: list[UIRExpr]) -> UIRExpr:
        if method == "new" and not args and owner in _NEW and owner not in self.struct_names:
            return _NEW[owner]()
        if owner == "Default" and method == "default" and not args and self._let_all is not None and self._let_all.kind == "struct" and self._let_all.name in self.struct_names and self.peek() == ";":
            owner = self._let_all.name
        if method == "from" and owner in ("HashMap", "BTreeMap") and len(args) == 1 and isinstance(args[0], ListLit) and all(isinstance(t, TupleLit) and len(t.items) == 2 for t in args[0].items):
            made = _empty_map(SORTED if owner == "BTreeMap" else "")
            made.pairs = [tuple(t.items) for t in args[0].items]
            return made
        if method == "with_capacity" and len(args) == 1 and owner in _NEW and owner not in self.struct_names:
            return _NEW[owner]()
        if owner == "BinaryHeap" and method in ("new", "with_capacity") and len(args) < 2:
            made = ListLit(T_ANY, [])
            made.ty, made.heap = ends(T_ANY, HEAP), True
            return made
        if owner == "BinaryHeap" and method == "from" and len(args) == 1:
            return MethodCall(args[0], "into heap", [])
        if owner == "char" and method == "from" and len(args) == 1:
            return Cast(args[0], T_LETTER)
        if owner == "char" and method == "from_digit" and len(args) == 2:
            return MethodCall(args[0], "from digit", [args[1]])
        if method == "from" and len(args) == 1 and owner in ("Vec", "VecDeque") and isinstance(args[0], ListLit):
            return args[0]
        if method == "from" and len(args) == 1 and owner in ("HashSet", "BTreeSet") and isinstance(args[0], ListLit):
            made = MethodCall(MethodCall(args[0], "into_iter", []), "collect", [])
            made.fish = replace(t_dict(T_ANY, T_BOOL), bits=SET, name=SORTED if owner == "BTreeSet" else "")
            return made
        if owner == "Box" and method == "new" and len(args) == 1:
            return args[0]
        if owner == "String" and method == "from" and len(args) == 1:
            return args[0]
        return super().map_static_call(owner, method, args)

    def part_of(self, of: UIRExpr, start: UIRExpr | None, stop: UIRExpr | None, closed: bool) -> UIRExpr:
        """A part that is only read. One that is changed is a place in the whole, not a copy."""
        k, depth = self.i - 1, 0
        while True:   # back over the brackets, and then over the name before them
            depth += (self.tokens[k].kind == "OP") * ((self.tokens[k].text == "]") - (self.tokens[k].text == "["))
            if not depth:
                break
            k -= 1
        while k > 0 and (self.tokens[k - 1].kind == "IDENT" or self.tokens[k - 1].text == ".") and self.tokens[k - 1].text != "mut":
            k -= 1
        if self.peek() == "." and self.peek(1) in ("sort", "sort_unstable", "reverse", "sort_by_key") and (done := self._part_in_place(of, start, stop, closed)) is not None:
            return done
        if self.tokens[k - 1].text == "mut" or (self.peek() == "." and re.match(r"sort|reverse|swap|fill|rotate|copy_|clone_from|select_|\w+_mut$", self.peek(1))):
            return self.unparsed("a part of a list that is changed")
        first = Lit(T_I64, 0) if start is None else Cast(start, T_I64)
        if stop is None:
            return MethodCall(of, "in part", [first])
        last = Cast(stop, T_I64)
        return MethodCall(of, "in part", [first, Binary("+", last, Lit(T_I64, 1), T_I64) if closed else last])

    def _part_in_place(self, of: UIRExpr, start: UIRExpr | None, stop: UIRExpr | None, closed: bool) -> UIRExpr | None:
        """``v[a..b].sort();``: the part is copied, changed, and put back."""
        if not (isinstance(of, Var) or (isinstance(of, FieldAccess) and isinstance(of.receiver, Var))):
            return None
        saved, before = self.i, len(self._pending_stmts)
        items, first, at = self._fresh("some"), self._fresh("first"), self._fresh("at")
        last = [] if stop is None else [Binary("+", Cast(stop, T_I64), Lit(T_I64, 1), T_I64) if closed else Cast(stop, T_I64)]
        self._pending_stmts += [Decl(first, T_I64, Lit(T_I64, 0) if start is None else Cast(start, T_I64)),
                                Decl(items, T_ANY, MethodCall(deepcopy(of), "in part", [Var(first, T_I64), *last]))]
        self.pop()
        method = self.pop().text
        made = self.map_member_call(Var(items), "sort" if method == "sort_unstable" else method, self.parse_arg_list())
        if self.peek() != ";":
            self.i = saved
            del self._pending_stmts[before:]
            return None
        self._pending_stmts += [ExprStmt(made), ForRange(at, T_I64, Lit(T_I64, 0), Cast(MethodCall(Var(items), "len", []), T_I64), None, [
            Assign(Index(deepcopy(of), Binary("+", Var(first, T_I64), Var(at, T_I64), T_I64)), Index(Var(items), Var(at, T_I64)))])]
        return Lit(T_I64, 0)   # the statement itself has nothing left to do

    def _parsed_as(self) -> UIRType | None:
        """The type of the variable, for ``let n: i64 = text.parse().map_err(...)?;``"""
        k, words = self.i, self.words()
        while words[k] == "?" or (words[k] == "." and words[k + 1] in ("map_err", "unwrap", "expect", "unwrap_or") and words[k + 2] == "("):
            if words[k] == "?":
                k += 1
                continue
            k, depth = k + 3, 1
            while depth and k < len(words):
                depth += (words[k] in ("(", "[", "{")) - (words[k] in (")", "]", "}"))
                k += 1
        return self._let_ty if k > self.i and words[k] == ";" else None

    def map_member_call(self, recv: UIRExpr, method: str, args: list[UIRExpr]) -> UIRExpr:
        fish, self._fish = self._fish, None
        if method == "parse" and fish is None and self._let_ty is not None:
            fish = self._parsed_as()
        if method == "map_err" and len(args) == 1 and self.peek() == "?" and (told := getattr(args[0], "closure", None)) and len(told[0]) == 1 and isinstance(told[0][0], str):
            self.pop()
            made = Intrinsic("rust_try", [recv, told[1]])
            if any(isinstance(n, Var) and n.name == told[0][0] for n in walk(told[1])):
                made.error = told[0][0]
            return made
        if method in ("unwrap", "expect") and isinstance(recv, MethodCall) and recv.method == "get_mut" and len(recv.args) == 1 and "get_mut" not in self._own_fns:   # the place, which must be there
            place = Index(recv.receiver, recv.args[0])
            place.must = True
            return place
        if method == "split_at" and len(args) == 1 and (made := self.split_at(recv, args[0])) is not None:
            return made
        if method == "Reverse" and len(args) == 1:   # std::cmp::Reverse(x)
            return Call("Reverse", args)
        if method == "from_digit" and len(args) == 2 and isinstance(recv, FieldAccess) and recv.field_name == "char":   # std::char::from_digit(d, 10)
            return MethodCall(args[0], "from digit", [args[1]])
        if method == "from_utf8" and len(args) == 1 and ((isinstance(recv, FieldAccess) and recv.field_name == "str" and isinstance(recv.receiver, Var) and recv.receiver.name in ("std", "core"))
                                                         or (isinstance(recv, Var) and recv.name in ("str", "String"))):
            return Call("_um_rust_from_utf8", args)
        if method in ("unwrap", "expect") and isinstance(recv, Call) and recv.callee == "_um_rust_from_utf8":
            return Call("_um_rust_text", recv.args, T_STR)
        if (made := self.chain_call(recv, method, args, fish)) is not None:
            return made
        if fish is not None and method in ("collect", "sum", "product", "into"):
            made = MethodCall(recv, method, args)
            made.fish = fish
            return made
        if method == "wrapping_add" and len(args) == 1:
            return Intrinsic("wrap_add32" if recv.ty in (T_U32, T_I32) else "wrap_add64", [recv, args[0]])
        if method == "wrapping_sub" and len(args) == 1:
            return Intrinsic("wrap_sub32" if recv.ty in (T_U32, T_I32) else "wrap_sub64", [recv, args[0]])
        if method == "wrapping_mul" and len(args) == 1:
            return Intrinsic("wrap_mul32" if recv.ty in (T_U32, T_I32) else "wrap_mul64", [recv, args[0]])
        if method == "rotate_left" and len(args) == 1 and recv.ty.is_int:
            return Intrinsic("rotl32" if recv.ty in (T_U32, T_I32) else "rotl64", [recv, args[0]])
        if method == "rotate_right" and len(args) == 1 and recv.ty.is_int:
            return Intrinsic("rotr32" if recv.ty in (T_U32, T_I32) else "rotr64", [recv, args[0]])
        if method == "leading_zeros" and not args:
            return Intrinsic("clz32" if recv.ty in (T_U32, T_I32) else "clz64", [recv], T_I64)
        if method == "trailing_zeros" and not args:
            return Intrinsic("ctz32" if recv.ty in (T_U32, T_I32) else "ctz64", [recv], T_I64)
        if method in _OF_FLOATS and len(args) == _OF_FLOATS[method] and method not in self._own_fns and recv.ty == T_ANY:   # only f64 has these
            return Cast(MethodCall(recv, method, args), T_F64)
        if method == "powi" and len(args) == 1:
            return MethodCall(recv, "powi", args, T_F64)
        if method == "count_ones" and not args:
            return Intrinsic("popcount32" if recv.ty in (T_U32, T_I32) else "popcount64", [recv], T_I64)
        if method == "swap_bytes" and not args:
            return Intrinsic("bswap32" if recv.ty in (T_U32, T_I32) else "bswap64", [recv])
        if method == "abs" and not args: return Intrinsic("abs", [recv], recv.ty)
        if method == "min" and len(args) == 1: return Intrinsic("min", [recv, args[0]], recv.ty)
        if method == "max" and len(args) == 1: return Intrinsic("max", [recv, args[0]], recv.ty)
        if method == "clamp" and len(args) == 2: return Intrinsic("clamp", [recv, args[0], args[1]], recv.ty)
        if method == "as_bytes" and not args:
            return Intrinsic("str_to_bytes", [recv], T_BYTES)
        if method in ("collect", "to_vec") and not args and isinstance(recv, MethodCall) and recv.method == "bytes" and not recv.args:
            return Intrinsic("str_to_bytes", [recv.receiver], T_BYTES)
        if method == "unwrap_or" and len(args) == 1 and isinstance(recv, MethodCall) and recv.method == "get" and len(recv.args) == 1 and self._container(recv.receiver, "get"):
            return MethodCall(recv.receiver, "get_or", [recv.args[0], args[0]])
        if method in ("is_ascii_digit", "is_ascii_alphabetic", "is_ascii_alphanumeric") and not args:
            return Intrinsic({"digit": "char_is_digit", "alphabetic": "char_is_alpha", "alphanumeric": "char_is_alnum"}[method[9:]], [recv], T_BOOL)
        if method == "parse" and not args and fish is not None and fish.kind in ("i32", "i64", "u8", "u16", "u32", "u64", "bool", "f64"):
            return Call(f"_um_rust_parse_{fish.kind}", [recv])
        if method == "to_string" and not args:
            return Cast(recv, T_STR)
        return MethodCall(recv, method, args)


_NEW = {"Vec": lambda: ListLit(T_ANY, []), "VecDeque": lambda: ListLit(T_ANY, []), "HashMap": lambda: DictLit(T_ANY, T_ANY, []), "BTreeMap": lambda: _empty_map(SORTED), "String": lambda: Lit(T_STR, ""),
        "HashSet": lambda: _empty_set(),   # noqa: PLW0108 - defined further down
         "BTreeSet": lambda: _empty_set(SORTED)}


def _counted(start: UIRExpr, stop: UIRExpr) -> UIRType:
    """What a loop over ``0..6u64`` counts in: the type may be written at either end."""
    if start.ty.is_int and not (isinstance(start, Lit) and start.ty == T_I64):
        return start.ty
    if stop.ty.is_int and not (isinstance(stop, Lit) and stop.ty == T_I64):
        return stop.ty
    return T_I64 if start.ty.is_int and stop.ty.is_int else T_ANY


def _empty_set(name: str = "") -> DictLit:
    made = DictLit(T_ANY, T_BOOL, [])
    made.ty = replace(made.ty, bits=SET, name=name)
    return made


def _empty_map(name: str = "") -> DictLit:
    made = DictLit(T_ANY, T_ANY, [])
    made.ty = replace(made.ty, name=name)
    return made


def parse_rust_to_uir(source: str, module_name: str = "module", names: set[str] | None = None) -> UIRModule:
    """``names``: records that are declared elsewhere."""
    reader = RustFrontend(source, module_name)
    reader.struct_names |= names or set()
    return reader.parse()
