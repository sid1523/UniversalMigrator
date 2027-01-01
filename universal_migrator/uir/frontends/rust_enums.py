"""Rust enums that carry data, ``Result`` with ``?``, and ``Display``, written with records and conditions.

* An enum whose variants carry data, or that has methods, becomes a record: a number for the variant, and a field for each
  piece of data, which is a zero for the other variants.
* ``Result<T, E>`` becomes a record of whether it went well, the value and the error. ``f()?`` returns early when it did not.
* ``fmt`` of ``Display`` returns the text that it would have written.

Whatever is not one of the shapes below is refused, never skipped.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from universal_migrator.uir import nodes as N
from universal_migrator.uir.closed import _rewrite, walk
from universal_migrator.uir.error_flags import _Flags
from universal_migrator.uir.frontends.rust_records import _acts
from universal_migrator.uir.frontends.rust_tuples import part
from universal_migrator.uir.rust_rules import _give, _open, changes, put_place

_FAIL = "source uses constructs this engine does not model: "
TAG = "um_tag"
BACK = "um_back"   # what a Reverse holds
_WRITES = ("write", "writeln")


def implied(value: Any) -> N.Return:
    """The last value of a block, which is what a function returns if the block is its end."""
    made = N.Return(value)
    made.implied = True
    return made


def bound(names: list, body: list) -> list:
    """The names that a pattern gives. One that the body changes stands for the place itself."""
    keep = []
    replaced = {n.target.name for n in walk(body) if isinstance(n, N.Assign) and isinstance(n.target, N.Var)}
    for d in names:
        of = d.init
        while isinstance(of, (N.FieldAccess, N.Index)):
            of = of.receiver
        moved = isinstance(of, N.Var) and of.name in replaced   # while let Some(mut n) = at { at = n.next; .. }
        if changes(body, d.name) and not moved and not getattr(d.init, "once", False):
            put_place(body, d.name, d.init)
        else:
            keep.append(d)
    return [*keep, *body]


class Enums:
    """What the Rust frontend reads of these."""

    def find_enums(self, mod: N.UIRModule) -> None:
        """Read before everything else, since a function may use an enum that stands below it."""
        texts = self.words()
        having = {texts[k + 1] for k in range(len(texts) - 1) if texts[k] in ("impl", "for")}
        self.data_enums: dict[str, dict[str, tuple[int, list]]] = {}
        self.result_fns: dict[int, tuple] = {}
        self._writer, self._impl_name, self._main_result = None, "", None
        start = self.i
        places = [k for k in range(len(texts) - 1) if texts[k] == "enum" and self.tokens[k + 1].kind == "IDENT"]
        names = {k: texts[k + 1] for k in places}
        shown = any(t.kind != "IDENT" and ("?}" in t.text) for t in self.tokens)   # {:?} asks for the names of the variants
        for k in places:
            self.i = k
            depth = 0
            carries = False
            j = k + 2
            while j < len(texts):
                if texts[j] in ("{", "("):
                    depth += 1
                    carries |= depth > 1 and texts[j - 2:j - 1] != ["#"]
                elif texts[j] in ("}", ")"):
                    depth -= 1
                    if not depth:
                        break
                j += 1
            at = max((j for j in range(k) if texts[j] in (";", "}")), default=-1)
            if carries or names[k] in having or (shown and "derive" in texts[at + 1:k] and "Debug" in texts[at + 1:k]):
                self.data_enums[names[k]] = {}
                self.struct_names.add(names[k])
        for k in places:
            if names[k] in self.data_enums:
                self.i = k
                self._read_enum(mod)
        self.i = start

    def _read_enum(self, mod: N.UIRModule) -> None:
        start = self.i
        self.need("enum")
        name = self.pop().text
        if self.peek() != "{":
            raise ValueError(f"{_FAIL}the generic enum {name}")
        self.need("{")
        fields, tag = [N.UIRField(TAG, N.T_I64)], 0
        at = start - 1
        while at >= 0 and self.tokens[at].text not in (";", "}", "{"):
            at -= 1
        before = [t.text for t in self.tokens[at + 1:start]]
        derives, shapes = set(before) if "derive" in before else set(), []
        copies = "Copy" in derives
        while not self.take("}"):
            self._skip_attributes()
            variant, parts, close = self.pop().text, [], ""
            if self.peek() in ("(", "{"):
                close = ")" if self.pop().text == "(" else "}"
                while not self.take(close):
                    self._skip_attributes()
                    self._skip_vis()
                    part = str(len(parts))
                    if close == "}":
                        part = self.pop().text
                        self.need(":")
                    ty = self.try_parse_type()
                    if ty is None or ty == N.T_ANY:
                        raise ValueError(f"{_FAIL}the type of what {name}::{variant} carries")
                    parts.append((part, ty))
                    self.take(",")
            elif self.take("="):
                value = self.parse_expr()
                if isinstance(value, N.Unary) and value.op == "-" and isinstance(value.operand, N.Lit):
                    value = N.Lit(N.T_I64, -value.operand.value)
                if not isinstance(value, N.Lit) or not isinstance(value.value, int):
                    raise ValueError(f"{_FAIL}the number of {name}::{variant}")
                tag = value.value
            self.data_enums[name][variant] = (tag, parts)
            fields += [N.UIRField(f"{variant}_{p}", ty) for p, ty in parts]
            shapes.append((variant, tag, [p for p, _ in parts], close))
            tag += 1
            self.take(",")
        made = N.UIRStruct(name=name, fields=fields)
        made.copies, made.derives, made.variants = copies, derives, shapes
        mod.structs.append(made)

    def _enum_at(self) -> str | None:
        """The enum of a path such as ``Shape::Circle`` that stands here."""
        name = self._impl_name if self.peek() == "Self" else self.peek()
        return name if self.peek_kind() == "IDENT" and self.peek(1) == "::" and self.peek(2) in self.data_enums.get(name, ()) else None

    def made_variant(self) -> N.UIRExpr | None:
        """``Shape::Circle(2.0)``, ``Shape::Rect { w: 1, h }`` or ``Shape::Nothing``."""
        name = self._enum_at()
        if name is None:
            return None
        self.pop(), self.pop()
        variant = self.pop().text
        tag, parts = self.data_enums[name][variant]
        given: dict[str, Any] = {}
        if parts and self.peek() == "(":
            given = {str(i): a for i, a in enumerate(self.parse_arg_list())}
        elif parts and self.take("{"):
            while not self.take("}"):
                part = self.pop().text
                given[part] = self.parse_expr() if self.take(":") else N.Var(part)
                self.take(",")
        if list(given) != [p for p, _ in parts] and any(map(_acts, given.values())):
            return self.unparsed(f"{name}::{variant} with values that are worked out in another order")
        if given.keys() != {p for p, _ in parts}:
            return self.unparsed(f"{name}::{variant} without what it carries")
        args = [N.Lit(N.T_I64, tag)]
        for other, (_, theirs) in self.data_enums[name].items():
            args += [given[p] if other == variant else N.Intrinsic("rust_zero", [], ty) for p, ty in theirs]
        made = N.NewStruct(name, args)
        made.unit = not parts
        return made

    # -- patterns ------------------------------------------------------------------------------------------------------------

    def pattern(self, subject: N.UIRExpr) -> tuple[N.UIRExpr | None, list]:
        """(the condition, or None for one that always holds; the names that it gives to parts)."""
        while self.take("&") or self.take("ref") or self.take("mut"):
            pass
        name = self._enum_at()
        if name is not None:
            self.pop(), self.pop()
            variant = self.pop().text
            tag, parts = self.data_enums[name][variant]
            test = N.Binary("==", N.FieldAccess(deepcopy(subject), TAG), N.Lit(N.T_I64, tag), N.T_BOOL)
            return self._parts(test, {p: N.FieldAccess(deepcopy(subject), f"{variant}_{p}") for p, _ in parts})
        if (self.peek() == "Some" and self.peek(1) == "(") or self.peek() == "None":
            return self.option_pattern(subject)
        if self.peek() in ("Ok", "Err") and self.peek(1) == "(":
            good = self.pop().text == "Ok"
            test: N.UIRExpr = N.FieldAccess(deepcopy(subject), "um_ok")
            test.of_result = subject
            return self._parts(test if good else N.Unary("!", test, N.T_BOOL), {"0": N.FieldAccess(deepcopy(subject), "um_value" if good else "um_error")})
        if self.peek() == "_":
            self.pop()
            return None, []
        while self.peek() in ("std", "core", "cmp") and self.peek(1) == "::":
            self.pop(), self.pop()
        if self.peek() in self.in_order and self.peek(1) == "(":   # Metres(x)
            self.pop(), self.pop()
            whole, names, at = None, [], 0
            while not self.take(")"):
                test, theirs = self.pattern(N.FieldAccess(deepcopy(subject), f"um_{at}"))
                names, at = names + theirs, at + 1
                whole = test if whole is None else whole if test is None else N.Binary("&&", whole, test, N.T_BOOL)
                self.take(",")
            return whole, names
        if self.peek() == "Reverse" and self.peek(1) == "(":
            self.pop(), self.pop()
            whole, names = self.pattern(N.FieldAccess(deepcopy(subject), BACK))
            self.need(")")
            return whole, names
        if self.peek_kind() == "IDENT" and self.peek() in self.struct_names and self.peek() not in self.data_enums and self.peek(1) == "{":   # Point { x, y }
            self.pop(), self.pop()
            whole, names = None, []
            while not self.take("}"):
                if self.take(".."):
                    continue
                while self.take("ref") or self.take("mut"):
                    pass
                field = self.pop().text
                if self.take(":"):
                    test, theirs = self.pattern(N.FieldAccess(deepcopy(subject), field))
                    names += theirs
                    whole = test if whole is None else whole if test is None else N.Binary("&&", whole, test, N.T_BOOL)
                else:
                    names.append(N.Decl(field, N.T_ANY, N.FieldAccess(deepcopy(subject), field)))
                self.take(",")
            return whole, names
        if self.take("("):
            whole, names, at = None, [], 0
            while not self.take(")"):
                test, theirs = self.pattern(part(deepcopy(subject), at))
                names += theirs
                whole = test if whole is None else whole if test is None else N.Binary("&&", whole, test, N.T_BOOL)
                at += 1
                if not self.take(",") and self.peek() != ")":
                    raise ValueError(f"{_FAIL}a pattern of a tuple with other choices inside")
            return whole, names
        if self.peek_kind() in ("INT", "NUM", "STR", "CHAR", "BCHAR") or self.peek() in ("-", "true", "false"):
            value = self.parse_unary()
            if isinstance(value, N.Lit) or (isinstance(value, N.Unary) and isinstance(value.operand, N.Lit)):
                if self.take("..="):
                    return N.Binary("&&", N.Binary(">=", deepcopy(subject), value, N.T_BOOL), N.Binary("<=", deepcopy(subject), self.parse_unary(), N.T_BOOL), N.T_BOOL), []
                return N.Binary("==", deepcopy(subject), value, N.T_BOOL), []
        elif self.peek_kind() == "IDENT" and self.peek(1) in ("=>", "if", ",", ")", "}") and self.peek().islower():
            return None, [N.Decl(self.pop().text, N.T_ANY, deepcopy(subject))]
        raise ValueError(f"{_FAIL}the pattern that starts with {self.peek()}")

    def _parts(self, test: N.UIRExpr, parts: dict[str, N.UIRExpr]) -> tuple[N.UIRExpr, list]:
        """What stands in the brackets of a pattern: ``test`` with the conditions of the parts, and their names."""
        names: list = []

        def inside(part: str) -> None:
            nonlocal test
            more, theirs = self.pattern(parts[part])
            names.extend(theirs)
            if more is not None:
                test = N.Binary("&&", test, more, N.T_BOOL)

        if self.take("("):
            if self.peek() == "(" and self.peek(1) == ")":   # Ok(())
                self.pop(), self.pop()
            else:
                for part in parts:
                    if self.take(".."):
                        break
                    inside(part)
                    self.take(",")
            self.need(")")
        elif parts and self.take("{"):
            while not self.take("}"):
                if self.take(".."):
                    continue
                while self.take("ref") or self.take("mut"):
                    pass
                part = self.pop().text
                if part not in parts:
                    raise ValueError(f"{_FAIL}the field {part} of a pattern")
                if self.take(":"):
                    inside(part)
                else:
                    names.append(N.Decl(part, N.T_ANY, parts[part]))
                self.take(",")
        elif parts:
            raise ValueError(f"{_FAIL}a pattern without its parts")
        return test, names

    def rich(self) -> bool:
        """Whether a pattern of the ``match`` that stands here takes a value apart, or an arm leaves a loop."""
        k, depth, words = self.i, 0, self.words()
        while words[k] != "{":
            k += 1
        begin = True
        while k < len(self.tokens):
            text = words[k]
            if begin and depth == 1:
                at, self.i = self.i, k
                while self.take("|") or self.take("&"):
                    pass
                found = self._enum_at() is not None or (self.peek() in ("Ok", "Err", "Some") and self.peek(1) == "(") or self.peek() in ("None", "(") or (
                    self.peek() in self.in_order and self.peek(1) == "(") or (self.peek_kind() == "IDENT" and self.peek().islower() and self.peek() not in ("_", "true", "false") and self.peek(1) == "=>")
                self.i = at
                if found:
                    return True
            if text == "break":   # it leaves the loop around the match, and would leave only a switch
                return True
            if depth == 1 and text == "if" and words[k - 1] not in ("=>", ","):   # a condition on a pattern
                return True
            was = depth
            depth += text in ("{", "(", "[")
            depth -= text in ("}", ")", "]")
            if not depth and k > self.i and text == "}":
                return False
            if depth == 1 and text == "..=":
                return True
            begin = text in ("|", ",") or (text == "{" and was == 0) or (text == "}" and depth == 1)
            k += 1
        return False

    def _subject(self) -> tuple[list, N.UIRExpr]:
        before, self._no_struct_lit = self._no_struct_lit, True
        subject = self.parse_expr()
        if isinstance(subject, N.MethodCall) and subject.method in ("as_mut", "as_deref_mut") and not subject.args:   # the place itself
            subject = subject.receiver
        self._no_struct_lit = before
        pre = self._drain_pending()
        if (asked := self.lookup(subject)) is not None:
            return [*pre, *asked[0]], asked[1]
        plain = subject
        while isinstance(plain, N.FieldAccess):
            plain = plain.receiver
        if isinstance(plain, N.Var):
            return pre, subject
        if isinstance(subject, N.TupleLit):   # match (a, b)
            held = [N.Decl(self._fresh("matched"), item.ty, item) for item in subject.items]
            return [*pre, *held], N.TupleLit([N.Var(d.name) for d in held])
        name = self._fresh("matched")
        return [*pre, N.Decl(name, N.T_ANY, subject)], N.Var(name)

    def rich_match(self, implicit_return: bool) -> list:
        self.need("match")
        out, subject = self._subject()
        self.need("{")
        arms: list[tuple[Any, list, list]] = []
        while not self.take("}"):
            self.take("|")
            test, names = self.pattern(subject)
            while self.take("|"):
                other, theirs = self.pattern(subject)
                if names or theirs or test is None or other is None:
                    raise ValueError(f"{_FAIL}a pattern of several that gives names")
                test = N.Binary("||", test, other, N.T_BOOL)
            if self.take("if"):
                guard = self.parse_expr()
                if self._pending_stmts:
                    raise ValueError(f"{_FAIL}a condition of a pattern that needs statements")
                if any(getattr(d.init, "once", False) for d in names):
                    raise ValueError(f"{_FAIL}a condition on what a pattern takes away")
                given = {d.name: d.init for d in names}
                guard = _rewrite([guard], lambda e: deepcopy(given[e.name]) if isinstance(e, N.Var) and e.name in given else e)[0]   # noqa: B023
                test = guard if test is None else N.Binary("&&", test, guard, N.T_BOOL)
            self.need("=>")
            if self.peek() == "{":
                body = self._parse_rust_block(implicit_return=implicit_return)
            else:
                body = self.one_statement(implicit_return)
            self.take(",")
            arms.append((test, bound(names, body), names))
        chain: list = []
        for i, (test, body, _) in enumerate(reversed(arms)):
            # Rust has checked that the last one takes what is left.
            chain = body if test is None or i == 0 else [N.If(test, body, chain)]
        checks = [n for test, _, _ in arms if test is not None for n in walk(test) if hasattr(n, "of_result")]
        if checks and arms[-1][0] is not None:
            out.append(N.ExprStmt(N.Intrinsic("rust_result", [deepcopy(subject)], N.T_VOID)))
        return [*out, *chain]

    def value_of(self, name: str, ty: N.UIRType) -> list | None:
        """``let x = match ... ;`` and ``let x = if ... ;`` with more than one expression: each branch sets ``x``."""
        if self.peek() == "match":
            body = self.rich_match(True) if self.rich() else [self._parse_match(implicit_return=True)]
        else:
            body = self.parse_stmt()
            self._return_results(body)
        self.take(";")

        def settle(part: list) -> list:
            from universal_migrator.uir.steps import _inner

            for i, st in enumerate(part):
                if isinstance(st, N.Return) and getattr(st, "implied", False):
                    part[i] = N.Assign(N.Var(name, ty), st.value)
                for inner in _inner(st):
                    settle(inner)
            return part

        if any(name in (getattr(n, "name", None), getattr(n, "var", None), getattr(n, "index_var", None)) for n in walk(body)):   # let x = match y { A(x) => x, .. }
            wanted, name = name, self._fresh("value")
            return [N.Decl(name, ty, None), *settle(body), N.Decl(wanted, ty, N.Var(name))]
        return [N.Decl(name, ty, None), *settle(body)]

    def one_statement(self, implicit_return: bool) -> list:
        """The body of an arm without braces."""
        if self.peek() in ("println", "print", "eprintln", "eprint") and self.peek(1) == "!":
            return [self._parse_print()]
        if self.peek() in ("return", "break", "continue"):
            word = self.pop().text
            if word != "return":
                return self.leaving(N.Break() if word == "break" else N.Continue())
            value = None if self.peek() in (",", "}") else self.parse_expr()
            return [*self._drain_pending(), N.Return(value)]
        if self.peek() == "match" and self.rich():
            return self.rich_match(implicit_return)
        if self.peek() in ("panic", "unreachable", "todo", "unimplemented") and self.peek(1) == "!":
            return self._parse_panic()
        if self.peek() == "(" and self.peek(1) == ")":
            self.pop(), self.pop()
            return []
        saved, waiting = self.i, len(self._pending_stmts)
        target = self.parse_unary()
        if self.peek() in ("=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="):
            op = self.pop().text[:-1]
            value = self.parse_expr()
            return [*self._drain_pending(), N.AugAssign(target, op, value) if op else N.Assign(target, value)]
        self.i = saved
        del self._pending_stmts[waiting:]   # it is read again, and must not run twice
        value = self.parse_expr()
        return [*self._drain_pending(), implied(value) if implicit_return else N.ExprStmt(value)]

    def while_let(self) -> list:
        """``while let PATTERN = VALUE { }``, where ``while`` was read."""
        body = self.if_let()
        if len(body) == 1 and isinstance(body[0], N.If):
            return [N.While(body[0].cond, body[0].then_body)]
        if not (body and isinstance(body[-1], N.If)):
            raise ValueError(f"{_FAIL}while let with a pattern that always fits")
        body[-1].else_body = [N.Break()]
        return [N.While(N.Lit(N.T_BOOL, True), body)]

    def if_let(self) -> list:
        """``if let PATTERN = VALUE { } else { }``, where ``if`` was read."""
        self.need("let")
        start, depth = self.i, 0
        while depth or self.peek() != "=":
            depth += self.peek() in ("(", "{")
            depth -= self.peek() in (")", "}")
            self.pop()
        self.need("=")
        out, subject = self._subject()
        after, self.i = self.i, start
        test, names = self.pattern(subject)
        self.need("=")
        self.i = after
        then = self.parse_stmt_or_block()
        other = self.parse_stmt_or_block() if self.take("else") else []
        if any(hasattr(n, "of_result") for n in walk([test])):
            out.append(N.ExprStmt(N.Intrinsic("rust_result", [deepcopy(subject)], N.T_VOID)))
        then = bound(names, then)
        return [*out, *([N.If(test, then, other)] if test is not None else then)]

    # -- functions -----------------------------------------------------------------------------------------------------------

    def error_type(self, of: str) -> N.UIRType | None:
        """The errors that are known by their message: that of ``parse``, and ``Box<dyn Error>``."""
        texts, k, any_kind = [t.text for t in self.tokens[self.i:self.i + 12]], 0, False
        if texts[:3] == ["Box", "<", "dyn"]:
            k, any_kind = 3, True
        while texts[k + 1] == "::" and texts[k] in ("std", "core", "num", "error", "str", "fmt"):
            k += 2
        if texts[k] != "Error" if any_kind else texts[k] not in ("ParseIntError", "ParseFloatError", "ParseBoolError") or texts[k] in self.struct_names:
            return None
        self.i += k + 1
        if any_kind:
            while self.peek() not in (">", ">>"):   # + Send + Sync
                self.pop()
            self._close()
        self.failing[of] = "any" if any_kind else "parse"
        return N.T_STR

    def result_type(self, of: str = "") -> tuple | None:
        """``Result<T, E>`` after the arrow: (T, or None for ``()``, and E)."""
        if self.peek() != "Result" or self.peek(1) != "<":
            return None
        self.pop(), self.pop()
        if self.peek() == "(" and self.peek(1) == ")":
            self.pop(), self.pop()
            value = None
        else:
            value = self.try_parse_type()
        if not self.take(","):
            raise ValueError(f"{_FAIL}Result without the type of its error")
        error = self.error_type(of) or self.try_parse_type()
        self._close()
        value = N.t_struct(self._impl_name) if value == N.T_ANY and self._impl_name else value
        if error is None or N.T_ANY in (value, error):
            raise ValueError(f"{_FAIL}a type inside Result")
        return value, error

    def settle_display(self, fn: N.UIRFunc, writer: str) -> None:
        """``fn fmt(&self, f)`` returns its text."""
        fn.name, fn.return_ty, fn.params = "to_string", N.T_STR, [p for p in fn.params if p.name != writer]
        nodes = list(walk(fn.body))
        writes = [n for n in nodes if isinstance(n, N.Intrinsic) and n.name == "rust_write"]
        ends = [n.value for n in nodes if isinstance(n, N.Return)]
        if len(writes) == len(ends) and all(any(w is e for w in writes) for e in ends):
            _rewrite(fn.body, lambda e: e.args[0] if isinstance(e, N.Intrinsic) and e.name == "rust_write" else e)
        else:
            _rewrite(fn.body, lambda e: e.args[0] if isinstance(e, N.Intrinsic) and e.name == "rust_try" and isinstance(e.args[0], N.Intrinsic) and e.args[0].name == "rust_write" else e)
            fn.body = [N.Decl("um_out", N.T_STR, N.Lit(N.T_STR, "")), *self._gathered(fn.body)]
        if any((isinstance(n, N.Var) and n.name == writer) or (isinstance(n, N.Intrinsic) and n.name == "rust_write") for n in walk(fn.body)):
            raise ValueError(f"{_FAIL}what fmt does with its Formatter")

    def _gathered(self, body: list) -> list:
        from universal_migrator.uir.steps import _inner

        out: list = []
        for st in body:
            value = st.expr if isinstance(st, N.ExprStmt) else st.value if isinstance(st, N.Return) else None
            if isinstance(value, N.Intrinsic) and value.name == "rust_write":
                out.append(N.AugAssign(N.Var("um_out", N.T_STR), "+", value.args[0]))
            elif isinstance(st, N.Return) and not (isinstance(value, N.Call) and value.callee == "Ok"):
                raise ValueError(f"{_FAIL}what fmt returns")
            elif not isinstance(st, N.Return):
                for inner in _inner(st):
                    inner[:] = self._gathered(inner)
                out.append(st)
            if isinstance(st, N.Return):
                out.append(N.Return(N.Var("um_out", N.T_STR)))
        return out


# -- Result ------------------------------------------------------------------------------------------------------------------


def _code(ty: N.UIRType | None) -> str:
    return "none" if ty is None else ty.name if ty.kind == "struct" else "_".join([ty.kind, *(_code(p) for p in ty.params)])


class Results(_Flags):
    """Takes ``?`` and ``unwrap`` out of the statements, and makes the records."""

    def __init__(self, mod: N.UIRModule, results: dict[int, tuple], in_main: tuple | None) -> None:   # not super(): nothing is thrown here
        self.mod, self.count, self.failing = mod, 0, set()
        self.results, self.in_main, self.made = results, in_main, {}
        self.by_name: dict[str, list] = {}
        for f in mod.functions:
            self.by_name.setdefault(f.name, []).append(f)
        for s in mod.structs:
            for m in (*s.methods, *s.static_methods):
                self.by_name.setdefault(m.name, []).append(m)

    def record(self, kind: tuple) -> str:
        name = f"Result_{_code(kind[0])}_{_code(kind[1])}"
        if name not in self.made:
            self.made[name] = kind
            value = [N.UIRField("um_value", kind[0])] if kind[0] is not None else []
            self.mod.structs.append(N.UIRStruct(name=name, fields=[N.UIRField("um_ok", N.T_BOOL), *value, N.UIRField("um_error", kind[1])]))
        return name

    def of(self, e: Any) -> tuple | None:
        """What a value is a Result of."""
        name = e.callee if isinstance(e, N.Call) else e.method if isinstance(e, (N.MethodCall, N.StaticCall)) else None
        if isinstance(e, N.Call) and name and name.startswith("_um_rust_parse_"):
            kind = name[len("_um_rust_parse_"):]
            ty = {"i32": N.T_I32, "i64": N.T_I64, "u8": N.T_U8, "u16": N.T_U16, "u32": N.T_U32, "u64": N.T_U64, "bool": N.T_BOOL, "f64": N.T_F64}.get(kind)
            if ty is not None:
                return (ty, N.T_STR)
        if name is not None:
            found = {self.results.get(id(f)) for f in self.by_name.get(name, ())}
            return found.pop() if len(found) == 1 else None
        return self.known.get(e.name) if isinstance(e, N.Var) else None

    def fails(self, e: Any) -> bool:
        return ((isinstance(e, N.Intrinsic) and e.name == "rust_try")
                or (isinstance(e, N.MethodCall) and ((e.method == "unwrap" and not e.args) or (e.method == "expect" and len(e.args) == 1)) and self.of(e.receiver) is not None))

    def taken(self, e: Any, out: list, mode: str) -> Any:
        value = e.args[0] if isinstance(e, N.Intrinsic) else e.receiver
        kind = self.of(value)
        if kind is None and isinstance(e, N.Intrinsic) and len(e.args) == 1 and self.own is not None and self.func is not None and isinstance(value, N.MethodCall) and (
                value.method == "ok_or" or (value.method == "ok_or_else" and not getattr(value.args[0], "closure", [1])[0])) and len(value.args) == 1:
            some = N.Var(self.name("option"), N.T_ANY)   # an Option of which None is this error
            wrong = value.args[0].args[0] if value.method == "ok_or_else" else value.args[0]
            if value.method == "ok_or" and not isinstance(wrong, (N.Lit, N.NewStruct, N.Var, N.Cast, N.FieldAccess)):   # it is made before the Option is asked for
                raise ValueError(f"{_FAIL}ok_or with an error that is worked out")
            out.append(N.Decl(some.name, N.T_ANY, value.receiver))
            out.append(N.If(N.Unary("!", N.FieldAccess(some, "um_some", N.T_BOOL), N.T_BOOL), [N.Return(self.wrong(wrong))], []))
            return N.FieldAccess(N.Var(some.name, N.T_ANY), "um_value", N.T_ANY)
        if kind is None and isinstance(e, N.Intrinsic) and len(e.args) == 1 and self.func is not None and self.func.return_ty.name.startswith("Option_"):
            some = N.Var(self.name("option"), N.T_ANY)   # in a function that gives an Option
            out.append(N.Decl(some.name, N.T_ANY, value))
            out.append(N.If(N.Unary("!", N.FieldAccess(some, "um_some", N.T_BOOL), N.T_BOOL), [N.Return(N.Var("None"))], []))
            return N.FieldAccess(N.Var(some.name, N.T_ANY), "um_value", N.T_ANY)
        if kind is None:
            raise ValueError(f"{_FAIL}? on something else than the Result of a function of the program")
        held = N.Var(self.name("result"), N.t_struct(self.record(kind)))
        out.append(N.Decl(held.name, held.ty, value))
        if isinstance(e, N.MethodCall):
            leave: list = [N.Throw("RuntimeError", N.Lit(N.T_STR, "unwrap of an error"))]
        elif self.func is None:
            leave = self.stop()
        elif isinstance(e, N.Intrinsic) and len(e.args) == 2:   # map_err(|_| other)?
            if (used := getattr(e, "error", None)) is not None:
                e.args[1] = _rewrite([e.args[1]], lambda n: N.FieldAccess(deepcopy(held), "um_error", kind[1]) if isinstance(n, N.Var) and n.name == used else n)[0]
            if self.own is None or self.any(e.args[1]) or not (e.args[1].ty == self.own[1] or (isinstance(e.args[1], N.NewStruct) and e.args[1].struct_name == self.own[1].name)):
                raise ValueError(f"{_FAIL}map_err to something else than the error of the function")
            leave = [N.Return(self.wrong(e.args[1]))]
        elif self.own is None or _code(self.own[1]) != _code(kind[1]):
            raise ValueError(f"{_FAIL}? that turns an error into another one")
        else:
            leave = [N.Return(self.wrong(N.FieldAccess(held, "um_error", kind[1])))]
        out.append(N.If(N.Unary("!", N.FieldAccess(held, "um_ok", N.T_BOOL), N.T_BOOL), leave, []))
        return N.Lit(N.T_ANY, None) if kind[0] is None else N.FieldAccess(held, "um_value", kind[0])

    def earlier(self, e: Any, key: str, at: int | None, made: Any, out: list) -> Any:
        if isinstance(made, (N.FieldAccess, N.Index)):   # a place, which a method or a function may change
            called = e.callee if isinstance(e, N.Call) else e.method if isinstance(e, (N.MethodCall, N.StaticCall)) else ""
            if key == "receiver" or (at is not None and any(p.is_ref for f in self.by_name.get(called, ()) for p in [p for p in f.params if p.name != "self"][at:at + 1])):
                return made
        return self.held(made, out)

    def stop(self) -> list:
        return [N.Print([N.Lit(N.T_STR, "Error")], stderr=True), N.ExprStmt(N.Intrinsic("cli_exit", [N.Lit(N.T_I64, 1)], N.T_VOID))]

    def wrong(self, error: Any) -> N.NewStruct:
        value = [N.Intrinsic("rust_zero", [], self.own[0])] if self.own[0] is not None else []
        return N.NewStruct(self.record(self.own), [N.Lit(N.T_BOOL, False), *value, error])

    def returned(self, e: Any) -> Any:
        """``Ok(x)`` and ``Err(x)`` where a function ends."""
        if isinstance(e, N.Ternary):
            e.then_expr, e.else_expr = self.returned(e.then_expr), self.returned(e.else_expr)
            return e
        if isinstance(e, N.Call) and e.callee == "Err" and len(e.args) == 1:
            return self.wrong(e.args[0])
        if isinstance(e, N.Call) and e.callee == "Ok" and len(e.args) == 1:
            return N.NewStruct(self.record(self.own), [N.Lit(N.T_BOOL, True), *(e.args if self.own[0] is not None else []), N.Intrinsic("rust_zero", [], self.own[1])])
        if self.of(e) is None or tuple(map(_code, self.of(e))) != tuple(map(_code, self.own)):
            raise ValueError(f"{_FAIL}a Result that is returned and is neither Ok, Err nor a call that gives the same")
        return e

    def function(self, func: Any, body: list) -> None:
        self.func, self.known = func, {}
        self.own = self.in_main if func is None else self.results.get(id(func))
        for n in walk(body):
            if isinstance(n, N.Decl) and n.init is not None and (kind := self.of(n.init)):
                if self.known.get(n.name, kind) != kind:
                    raise ValueError(f"{_FAIL}two Results of the name {n.name}")
                self.known[n.name] = kind
                n.ty = N.t_struct(self.record(kind))
        if self.own is not None and func is not None:
            func.return_ty = N.t_struct(self.record(self.own))
        self.sure(body)
        _rewrite(body, self.simple)
        for n in walk(body):
            if isinstance(n, N.Return) and n.value is not None and self.own is not None and func is not None:
                n.value = self.returned(n.value)
        body[:] = self.block(body, "return", None)
        if func is None and self.own is not None:
            self.ends(body)

    def sure(self, body: list) -> None:
        """What ``Ok`` and ``Err`` are compared with must be a Result."""
        from universal_migrator.uir.steps import _inner

        for st in list(body):
            if isinstance(st, N.ExprStmt) and isinstance(st.expr, N.Intrinsic) and st.expr.name == "rust_result":
                if self.of(st.expr.args[0]) is None:
                    raise ValueError(f"{_FAIL}Ok or Err of something else than the Result of a function of the program")
                body.remove(st)
            for inner in _inner(st):
                self.sure(inner)

    def ends(self, body: list) -> None:
        """``main`` of a program that returns a Result."""
        from universal_migrator.uir.steps import _inner

        for i in range(len(body) - 1, -1, -1):
            st = body[i]
            if isinstance(st, N.Return) and st.value is not None:
                value = st.value
                if isinstance(value, N.Call) and value.callee == "Ok":
                    body[i:i + 1] = [N.Return()]
                elif isinstance(value, N.Call) and value.callee == "Err":
                    body[i:i + 1] = self.stop()
                else:
                    out: list = []
                    self.taken(N.Intrinsic("rust_try", [value]), out, "return")
                    body[i:i + 1] = [*out, N.Return()]
            for inner in _inner(st):
                self.ends(inner)
        if body and isinstance(body[-1], N.Return) and body[-1].value is None and body is self.mod.main_body:
            body.pop()

    def simple(self, e: Any) -> Any:
        if isinstance(e, N.MethodCall) and e.method in ("is_ok", "is_err") and not e.args and self.of(e.receiver) is not None:
            good = N.FieldAccess(e.receiver, "um_ok", N.T_BOOL)
            return good if e.method == "is_ok" else N.Unary("!", good, N.T_BOOL)
        if isinstance(e, N.Binary) and e.op in ("==", "!=") and (made := next((x for x in (e.right, e.left) if getattr(x, "unit", False)), None)) is not None:
            other = e.left if made is e.right else e.right
            return N.Binary(e.op, N.FieldAccess(other, TAG), deepcopy(made.args[0]), N.T_BOOL)
        return e

    def statement(self, st: Any, mode: str, caught: Any) -> list:
        out: list = []
        if isinstance(st, N.ExprStmt) and self.fails(st.expr):
            self.flat(st.expr, out, mode)
            return out
        if isinstance(st, (N.Decl, N.Return)):
            key = "init" if isinstance(st, N.Decl) else "value"
            value = getattr(st, key)
            if value is not None and self.any(value):
                setattr(st, key, self.flat(value, out, mode))
                return [*out, st]
        return super().statement(st, mode, caught)


def settle_results(mod: N.UIRModule, results: dict[int, tuple], in_main: tuple | None) -> None:
    from universal_migrator.uir.steps import bodies

    fields = {s.name: s.fields for s in mod.structs}
    for n in walk([mod.functions, mod.structs, mod.main_body]):   # Account { history: Vec::new() }
        if isinstance(n, N.NewStruct):
            for f, value in [*zip(fields.get(n.struct_name, ()), n.args), *((f, n.named_args[f.name]) for f in fields.get(n.struct_name, ()) if f.name in n.named_args)]:
                if f.ty.kind in ("list", "dict") and _open(value) and isinstance(value, N.ListLit if f.ty.kind == "list" else N.DictLit):
                    _give(N.Decl("", N.T_ANY, value), f.ty)

    work = Results(mod, results, in_main)
    for func, body in bodies(mod):
        work.function(func, body)
    records = {s.name: s for s in mod.structs}

    def zero(ty: N.UIRType, within: tuple = ()) -> N.UIRExpr:
        if ty.kind == "struct" and ty.name in records and ty.name not in within and not records[ty.name].bases:
            return N.NewStruct(ty.name, [zero(f.ty, (*within, ty.name)) for f in records[ty.name].fields])
        if ty.kind == "struct" and ty.name in within:   # the next node of None, which nothing reads
            return N.Lit(ty, None)
        if ty.kind == "list":
            return N.ListLit(ty.params[0], [])
        if ty.kind == "dict":
            return N.DictLit(*ty.params, [])
        value = {"str": "", "bool": False, "f64": 0.0}.get(ty.kind, 0 if ty.is_int else None)
        if value is None:
            raise ValueError(f"{_FAIL}a first value for {ty.name or ty.kind}")
        return N.Lit(ty, value)

    _rewrite([mod.structs, mod.functions, mod.main_body], lambda e: zero(e.ty) if isinstance(e, N.Intrinsic) and e.name == "rust_zero" else e)
    left = next((n for n in walk([mod.structs, mod.functions, mod.main_body]) if isinstance(n, N.Intrinsic) and n.name.startswith("rust_")), None)
    if left is not None:
        raise ValueError(f"{_FAIL}{left.name} in a place that is not a statement of a function")
