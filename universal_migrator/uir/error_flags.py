"""Errors in C and Rust, which have none: a function that fails notes the error and returns, and every caller looks.

Only calls that may fail are followed by a check. An error that the target itself raises, such as a bad index, still stops
the program, whatever handler is around it.
"""
from __future__ import annotations

from typing import Any

from universal_migrator.uir import nodes as N
from universal_migrator.uir.closed import walk
from universal_migrator.uir.steps import _inner, bodies

_FAIL = "source uses constructs this engine does not model: "


def _is() -> N.Intrinsic:
    return N.Intrinsic("error_is", [], N.T_BOOL)


def _do(name: str, *args: Any) -> N.ExprStmt:
    return N.ExprStmt(N.Intrinsic(name, list(args), N.T_VOID))


def _own(st: Any) -> bool:
    return isinstance(st, N.Throw) and (st.exc_type.startswith("um:") or st.exc_type == "rethrow")


class _Flags:
    def __init__(self, mod: N.UIRModule) -> None:
        self.mod, self.count = mod, 0
        self.failing: set[str] = set()   # functions and methods by name, constructors as "new Name"
        named = [*((f.name, f.body) for f in mod.functions),
                 *((f"new {s.name}" if m.is_ctor else m.name, m.body) for s in mod.structs for m in (*s.methods, *s.static_methods))]
        more = True
        while more:
            more = False
            for name, body in named:
                if name not in self.failing and any(_own(n) or self.fails(n) for n in walk(body)):
                    self.failing.add(name)
                    more = True

    def fails(self, e: Any) -> bool:
        return ((isinstance(e, N.Call) and e.callee in self.failing) or (isinstance(e, (N.MethodCall, N.StaticCall)) and e.method in self.failing)
                or (isinstance(e, N.NewStruct) and f"new {e.struct_name}" in self.failing))

    def any(self, part: Any) -> bool:
        return any(self.fails(n) for n in walk(part))

    def name(self, what: str) -> str:
        self.count += 1
        return f"um_{what}{self.count}"

    # -- one function --------------------------------------------------------------------------------------------------------

    def function(self, func: Any, body: list) -> None:
        self.func = func
        body[:] = self.block(body, "stop" if func is None else "return", None)
        if func is not None and func.return_ty.kind != "void" and not func.is_ctor and not isinstance(body[-1] if body else None, (N.Return, N.Throw)):
            body.append(N.Return(N.Intrinsic("zero_value", [], func.return_ty)))   # never reached, but every way out has a value

    def leave(self, mode: str) -> list:
        """What follows a call that may have failed. Nothing for ``wrap``, where the rest of the block stands in an ``if``."""
        if mode == "stop":
            return [N.If(_is(), [_do("error_stop")], [])]
        if mode == "break":
            return [N.If(_is(), [N.Break()], [])]
        if mode == "return":
            ty = self.func.return_ty
            nothing = self.func.is_ctor or ty.kind == "void"
            return [N.If(_is(), [N.Return(None if nothing else N.Intrinsic("zero_value", [], ty))], [])]
        return []

    def held(self, e: Any, out: list) -> N.Var:
        name = self.name("held")
        out.append(N.Decl(name, e.ty, e))
        return N.Var(name, e.ty)

    def flat(self, e: Any, out: list, mode: str) -> Any:
        """``e`` without calls that may fail, which are made before, each with its check, in the order the source makes them."""
        if not self.any(e):
            return e
        if isinstance(e, N.Ternary) or (isinstance(e, N.Binary) and e.op in ("&&", "||") and self.any(e.right)):   # an ``if`` that sets the result
            sure = isinstance(e, N.Ternary)
            test = self.flat(e.cond if sure else e.left, out, mode)
            result = self.held(N.Intrinsic("zero_value", [], e.ty) if sure else test, out)
            branches = []
            for part in (e.then_expr, e.else_expr) if sure else (e.right,):
                made: list = []
                value = self.flat(part, made, mode)
                branches.append(self.wrapped([*made, N.Assign(N.Var(result.name, e.ty), value)]))
            if sure:
                out.append(N.If(test, *branches))
            else:
                out.append(N.If(N.Var(result.name, N.T_BOOL) if e.op == "&&" else N.Unary("!", N.Var(result.name, N.T_BOOL), N.T_BOOL), branches[0], []))
            if mode == "wrap":
                out.append("wrap")
            return result
        parts: list[tuple[Any, Any, Any]] = []
        for key, value in vars(e).items():
            if isinstance(value, N.UIRExpr):
                parts.append((key, None, value))
            elif isinstance(value, list):
                parts += [(key, i, v) for i, v in enumerate(value) if isinstance(v, N.UIRExpr)]
        last = max((i for i, (_, _, v) in enumerate(parts) if self.any(v)), default=-1)
        for i, (key, at, value) in enumerate(parts):
            made = self.flat(value, out, mode)
            if i < last and not isinstance(made, (N.Lit, N.Var)):
                made = self.earlier(e, key, at, made, out)
            if at is None:
                setattr(e, key, made)
            else:
                getattr(e, key)[at] = made
        return self.taken(e, out, mode) if self.fails(e) else e

    def earlier(self, e: Any, key: str, at: int | None, made: Any, out: list) -> Any:
        """A value that the source works out before a call that may fail."""
        if made.ty.kind in ("struct", "list", "dict", "any"):
            raise ValueError(f"{_FAIL}a value that is worked out before a call that may fail")
        return self.held(made, out)

    def taken(self, e: Any, out: list, mode: str) -> Any:
        if e.ty.kind == "void":
            out.append(N.ExprStmt(e))
            self.check(out, mode)
            return N.Lit(N.T_ANY, None)
        made = self.held(e, out)
        self.check(out, mode)
        return made

    def check(self, out: list, mode: str) -> None:
        if mode == "wrap":
            out.append("wrap")   # the block puts all that follows in an ``if``
        else:
            out.extend(self.leave(mode))

    def block(self, stmts: list, mode: str, caught: tuple[str, str] | None) -> list:
        out: list = []
        for st in stmts:
            out += self.statement(st, mode, caught)
            if isinstance(st, (N.Throw, N.Return)):
                break
        return self.wrapped(out)

    def wrapped(self, out: list) -> list:
        if "wrap" not in [x for x in out if isinstance(x, str)]:
            return out
        at = next(i for i, x in enumerate(out) if isinstance(x, str))
        rest = self.wrapped(out[at + 1:])
        return [*out[:at], *([N.If(N.Unary("!", _is(), N.T_BOOL), rest, [])] if rest else [])]

    def statement(self, st: Any, mode: str, caught: tuple[str, str] | None) -> list:
        if isinstance(st, N.TryCatch):
            return self.attempt(st, mode, caught)
        if _own(st):
            out: list = []
            if st.exc_type == "rethrow":
                if caught is None:
                    raise ValueError(f"{_FAIL}an error thrown again outside its handler")
                kind, text = N.Var(caught[0], N.T_STR), N.Var(caught[1], N.T_STR)
            else:
                kind, text = N.Lit(N.T_STR, st.exc_type[3:]), self.flat(st.message, out, mode)
            out.append(_do("error_set", kind, text))
            left = self.leave(mode)
            return [*out, *(left[0].then_body if left else ["wrap"])]
        inner = _inner(st)
        risky = self.any(st) or any(_own(n) or isinstance(n, N.TryCatch) for n in walk(st))
        if not risky:
            return [st]
        out = []
        if isinstance(st, N.ExprStmt) and self.fails(st.expr):
            call = st.expr
            for key, value in vars(call).items():
                if isinstance(value, N.UIRExpr):
                    if self.any(value):
                        setattr(call, key, self.flat(value, out, mode))
                elif isinstance(value, list) and any(self.any(v) for v in value):
                    call.args = self.flat(N.Call("um", value), out, mode).args
            out.append(st)
            self.check(out, mode)
            return out
        if isinstance(st, N.Decl) and st.init is not None and self.fails(st.init) and not any(self.any(v) for v in vars(st.init).values() if isinstance(v, (N.UIRExpr, list))):
            out.append(st)
            self.check(out, mode)
            return out
        if isinstance(st, N.Return) and mode == "return" and st.value is not None and self.fails(st.value) and not any(
                self.any(v) for v in vars(st.value).values() if isinstance(v, (N.UIRExpr, list))):
            return [st]   # the caller looks
        if isinstance(st, N.While) and self.any(st.cond):
            leave = N.If(N.Unary("!", st.cond, N.T_BOOL), [N.Break()], [])
            st.cond, st.body = N.Lit(N.T_BOOL, True), [leave, *st.body]
            inner = [st.body]
        elif isinstance(st, N.DoWhile) and self.any(st.cond):
            raise ValueError(f"{_FAIL}a call that may fail in the test of a do loop")
        order = ("target", "value") if isinstance(st, N.Assign) else tuple(vars(st))
        if isinstance(st, (N.Assign, N.AugAssign)) and self.any(st.target):
            raise ValueError(f"{_FAIL}a call that may fail on the left of an assignment")
        if isinstance(st, N.AugAssign) and self.any(st.value) and not isinstance(st.target, N.Var):
            raise ValueError(f"{_FAIL}a call that may fail while a field or an element is changed")
        for key in order:
            value = getattr(st, key)
            if isinstance(value, N.UIRExpr):
                setattr(st, key, self.flat(value, out, mode))
            elif isinstance(value, list) and value and isinstance(value[0], N.UIRExpr) and any(self.any(v) for v in value):
                setattr(st, key, self.flat(N.Call("um", value), out, mode).args)
        loop = isinstance(st, (N.While, N.DoWhile, N.ForRange, N.ForEach))
        within = {"return": "return", "stop": "stop"}.get(mode, "break" if loop else "wrap" if isinstance(st, N.Switch) else mode)
        for body in inner:
            body[:] = self.block(body, within, caught)
        out.append(st)
        if mode == "wrap" or (mode == "break" and (loop or isinstance(st, N.Switch))):
            if any(self.any(b) or any(isinstance(n, N.Intrinsic) and n.name == "error_set" for n in walk(b)) for b in inner):
                self.check(out, mode)
        return out

    def attempt(self, st: N.TryCatch, mode: str, caught: tuple[str, str] | None) -> list:
        if st.finally_body and any(isinstance(n, (N.Return, N.Break, N.Continue)) for n in walk([st.try_body, st.catch_body])):
            raise ValueError(f"{_FAIL}finally where a jump could pass it by")
        kind, text = self.name("kind"), self.name("text")
        out = self.block(st.try_body, "wrap", caught)
        handler = [N.Decl(kind, N.T_STR, N.Intrinsic("error_kind", [], N.T_STR)), N.Decl(text, N.T_STR, N.Intrinsic("error_text", [], N.T_STR)), _do("error_clear")]
        if st.kind_var:
            handler.append(N.Decl(st.kind_var, N.T_STR, N.Var(kind, N.T_STR)))
        if st.catch_var:
            handler.append(N.Decl(st.catch_var, N.T_STR, N.Var(text, N.T_STR)))
        handler += self.block(st.catch_body, mode, (kind, text))
        out.append(N.If(_is(), handler, []))
        if mode == "wrap":
            out.append("wrap")
        return [*out, *(self.block(st.finally_body, mode, caught) if st.finally_body else [])]


def lower_errors(mod: N.UIRModule, target: str) -> None:
    if target not in ("c", "rust"):
        return
    tries = [n for n in walk([mod.structs, mod.functions, mod.main_body]) if isinstance(n, N.TryCatch)]
    if not tries:
        return
    flags = _Flags(mod)
    for func, body in bodies(mod):
        flags.function(func, body)
    if any(f.default is not None and flags.any(f.default) for s in mod.structs for f in s.fields) or flags.any(mod.constants):
        raise ValueError(f"{_FAIL}a first value that may fail")
