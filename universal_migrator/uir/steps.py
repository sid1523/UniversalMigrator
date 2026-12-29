"""``out[n++] = c`` and ``*p++``: a value that also changes a variable, taken apart into statements."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from universal_migrator.uir import nodes as N
from universal_migrator.uir.closed import _rewrite, walk

_FAIL = "source uses constructs this engine does not model: "
_STEPS = {"post_inc": ("+", True), "post_dec": ("-", True), "pre_inc": ("+", False), "pre_dec": ("-", False)}


def bodies(mod: N.UIRModule) -> list[tuple[Any, list]]:
    return [*((f, f.body) for f in mod.functions), *((m, m.body) for s in mod.structs for m in (*s.methods, *s.static_methods)), (None, mod.main_body)]


def _inner(st: Any) -> list[list]:
    """The blocks inside a statement."""
    found = []
    for v in vars(st).values():
        if isinstance(v, list) and v and isinstance(v[0], N.UIRStmt):
            found.append(v)
        elif isinstance(v, list):
            for case in v:
                found += [b for b in vars(case).values() if isinstance(b, list) and b and isinstance(b[0], N.UIRStmt)] if hasattr(case, "__dict__") and not isinstance(case, N.UIRExpr) else []
                if isinstance(case, tuple):
                    found += [b for b in case if isinstance(b, list) and b and isinstance(b[0], N.UIRStmt)]
    return found


class _Steps:
    def __init__(self, mod: N.UIRModule) -> None:
        self.mod, self.count = mod, 0
        self.lang = mod.source_lang
        self.reads = {"charAt", "length"} - {m.name for s in mod.structs for m in (*s.methods, *s.static_methods)} if self.lang == "java" else set()

    def numbers(self, func: Any, body: list) -> set[str]:
        """The local variables that may be counted up here. Nothing else can see them."""
        kinds: dict[str, set[str]] = {}
        for p in func.params if func else ():
            kinds.setdefault(p.name, set()).add("reference" if p.is_ref else p.ty.kind)
        for n in walk(body):
            if isinstance(n, N.Decl):
                kinds.setdefault(n.name, set()).add(n.ty.kind)
        if func is None:
            for part in (self.mod.functions, self.mod.structs):
                for n in walk(part):
                    if isinstance(n, N.Var):
                        kinds.pop(n.name, None)
        fine = {"i32", "i64", "u8", "u16", "u32", "u64", "any"}
        return {name for name, found in kinds.items() if found <= fine}

    def order(self, node: Any, out: list, sure: bool = True) -> None:
        """Every variable and step below a node, in the order they are worked out, and whether that always happens."""
        if isinstance(node, (list, tuple)):
            for x in node:
                self.order(x, out, sure)
        elif isinstance(node, N.Intrinsic) and node.name in _STEPS and node.args and isinstance(node.args[0], N.Var):
            out.append((node, node.args[0].name, sure))
        elif isinstance(node, N.Var):
            out.append((node, node.name, sure))
        elif isinstance(node, N.Ternary):
            self.order(node.cond, out, sure)
            self.order(node.then_expr, out, False)
            self.order(node.else_expr, out, False)
        elif isinstance(node, N.Binary) and node.op in ("&&", "||"):
            self.order(node.left, out, sure)
            self.order(node.right, out, False)
        elif isinstance(node, N.UIRExpr):
            for v in vars(node).values():
                if isinstance(v, (N.UIRExpr, list, tuple)):
                    self.order(v, out, sure)

    def apart(self, exprs: list, own: set[str], tidy: bool) -> tuple[list, list, dict[int, Any]] | None:
        """The statements before and after one that has these expressions, and what stands where the steps were."""
        seen: list = []
        self.order(exprs, seen)
        steps = [(n, name) for n, name, _ in seen if isinstance(n, N.Intrinsic)]
        if not steps or any(not sure for n, _, sure in seen if isinstance(n, N.Intrinsic)) or not {name for _, name in steps} <= own:
            return None
        before, after, instead = [], [], {}
        for node, name in steps:
            uses = [n for n, other, _ in seen if other == name]
            op, late = _STEPS[node.name]
            last = max(i for i, n in enumerate(uses) if isinstance(n, N.Intrinsic))
            if any(isinstance(n, N.Var) for n in uses[:last]) or (self.lang in ("c", "cpp") and len(uses) > 1):
                return None   # the variable is read before it changes
            step = N.AugAssign(N.Var(name), op, N.Lit(N.T_I64, 1))
            if len(uses) == 1 and tidy:
                (after if late else before).append(step)
                instead[id(node)] = N.Var(name)
                continue
            if late:
                self.count += 1
                was = f"um_was{self.count}"
                before += [N.Decl(was, N.T_ANY, N.Var(name)), step]
            else:
                before.append(step)
                if len(uses) == 1:
                    instead[id(node)] = N.Var(name)
                    continue
                self.count += 1
                was = f"um_was{self.count}"
                before.append(N.Decl(was, N.T_ANY, N.Var(name)))
            instead[id(node)] = N.Var(was)
        return before, after, instead

    def field(self, st: Any, exprs: dict) -> tuple[list, list, dict[int, Any]] | None:
        """``return this.next++;``: a field that is counted up, where nothing else runs that could see it."""
        nodes = [n for v in exprs.values() for n in walk(v)]
        steps = [n for n in nodes if isinstance(n, N.Intrinsic) and n.name in _STEPS]
        first: list = []
        if len(steps) == 2 and isinstance(at := steps[0].args[0], N.Index) and at.index is steps[1] and isinstance(steps[1].args[0], N.Var) and isinstance(at.receiver, N.Var):   # a[i++]++
            step, moved = steps.pop(), steps[1].args[0].name if len(steps) > 1 else at.index.args[0].name
            if sum(isinstance(n, N.Var) and n.name == moved for n in nodes) == 1:
                self.count += 1
                op, late = _STEPS[step.name]
                kept = [N.Decl(f"um_was{self.count}", N.T_ANY, N.Var(moved)), N.AugAssign(N.Var(moved), op, N.Lit(N.T_I64, 1))]
                first, at.index = kept if late else kept[::-1], N.Var(f"um_was{self.count}")
                nodes = [n for v in exprs.values() for n in walk(v)]
        if len(steps) != 1 or not isinstance(st, (N.Return, N.Decl, N.Assign, N.AugAssign, N.ExprStmt, N.Print, N.If)) or (isinstance(st, N.AugAssign) and not isinstance(st.target, N.Var)):
            return None
        step = steps[0]
        place = step.args[0]
        if not (isinstance(place, N.Var) or (isinstance(place, N.FieldAccess) and isinstance(place.receiver, N.Var)) or (isinstance(place, N.Index) and isinstance(place.receiver, N.Var) and isinstance(place.index, (N.Var, N.Lit)))):
            return None
        inside = {id(n) for n in walk(step)}
        seen: list = []
        self.order(list(exprs.values()), seen)
        name = place.name if isinstance(place, N.Var) else place.receiver.name if isinstance(place, N.Index) else place.field_name
        still = {id(n) for n in nodes if isinstance(n, N.MethodCall) and n.method in self.reads}   # text.charAt(at++)
        if (any((id(n) not in still and isinstance(n, (N.Call, N.MethodCall, N.StaticCall, N.NewStruct, N.Ternary))) or (isinstance(n, N.Binary) and n.op in ("&&", "||")) for n in nodes)
                or any(id(n) not in inside and ((isinstance(n, N.FieldAccess) and n.field_name == name) or (isinstance(n, N.Var) and n.name == name)) for n in nodes)):
            return None
        self.count += 1
        was, (op, late) = f"um_was{self.count}", _STEPS[step.name]
        change, keep = N.AugAssign(deepcopy(place), op, N.Lit(N.T_I64, 1)), N.Decl(was, N.T_ANY, deepcopy(place))
        return [*first, *([keep, change] if late else [change, keep])], [], {id(step): N.Var(was)}

    def body(self, stmts: list, own: set[str], guarded: bool = False) -> None:
        out: list = []
        for st in stmts:
            exprs = {k: v for k, v in vars(st).items() if isinstance(v, (N.UIRExpr, list)) and not (isinstance(v, list) and v and not isinstance(v[0], N.UIRExpr))}
            made = None
            if isinstance(st, (N.Decl, N.Assign, N.AugAssign, N.ExprStmt, N.Return, N.Print, N.If, N.While, N.Throw)) and any(
                    isinstance(n, N.Intrinsic) and n.name in _STEPS for v in exprs.values() for n in walk(v)):
                if isinstance(st, N.ExprStmt) and isinstance(st.expr, N.Intrinsic) and st.expr.name in _STEPS and isinstance(st.expr.args[0], (N.Var, N.FieldAccess, N.Index)) and not any(
                        isinstance(n, N.Intrinsic) and n.name in _STEPS for n in walk(st.expr.args)):
                    out.append(N.AugAssign(st.expr.args[0], _STEPS[st.expr.name][0], N.Lit(N.T_I64, 1)))
                    continue
                made = self.apart(list(exprs.values()), own, isinstance(st, (N.Decl, N.Assign, N.ExprStmt, N.Print)) and not guarded)
            made = made or self.field(st, exprs)
            if made:
                before, after, instead = made
                for k in exprs:
                    setattr(st, k, _rewrite(getattr(st, k), lambda e, instead=instead: instead.get(id(e), e)))
                if isinstance(st, N.While):
                    leave = N.If(N.Unary("!", st.cond, N.T_BOOL), [N.Break()], [])
                    st.cond = N.Lit(N.T_BOOL, True)
                    st.body[:0] = [*before, leave]
                    before = []
                out += [*before, st, *after]
            else:
                out.append(st)
            for block in _inner(st):
                self.body(block, own, guarded or isinstance(st, N.TryCatch))
        stmts[:] = out


def settle_chosen(mod: N.UIRModule, target: str) -> None:
    """``grid[r][c] = x ? a : b``: a temporary first. The paths meet after the condition, where the row would be a copy.

    Only the order of two errors could differ, so not where one is caught."""
    from universal_migrator.uir.closed import walk

    if target not in ("c", "cpp", "rust") or any(isinstance(n, N.TryCatch) for n in walk([mod.functions, mod.structs, mod.main_body])):
        return
    quiet = (N.Var, N.Lit, N.FieldAccess, N.Index, N.Binary, N.Unary, N.Ternary, N.Cast)
    count = 0
    for node in list(walk([mod.functions, mod.structs, mod.main_body])):
        for body in [v for v in vars(node).values() if isinstance(v, list)]:
            i = 0
            while i < len(body):
                st = body[i]
                if isinstance(st, N.Assign) and isinstance(st.target, N.Index) and not isinstance(st.target.receiver, N.Var) and isinstance(st.value, N.Ternary):
                    parts = [n for n in walk([st.value, st.target]) if isinstance(n, N.UIRExpr)]
                    reads = ("char_at", "charAt", "length", "len", "size")
                    if all(isinstance(n, quiet) or (isinstance(n, N.MethodCall) and n.method in reads) or (isinstance(n, N.Intrinsic) and n.name in ("str_char_at", "str_len", "list_len")) for n in parts) and st.value.ty != N.T_ANY:
                        count += 1
                        name = f"um_chosen{count}"
                        body[i:i + 1] = [N.Decl(name, st.value.ty, st.value), N.Assign(st.target, N.Var(name, st.value.ty))]
                        i += 1
                i += 1


def settle_steps(mod: N.UIRModule) -> None:
    if mod.source_lang not in ("c", "cpp", "java", "csharp", "javascript", "typescript"):
        return
    steps = _Steps(mod)
    for func, body in bodies(mod):
        steps.body(body, steps.numbers(func, body))


def _whole(e):
    """The name of the text that ``e`` points into: ``t``, ``(uint8_t *)t``, ``t + 2``."""
    while isinstance(e, (N.Cast, N.Binary)):
        if isinstance(e, N.Binary) and e.op not in ("+", "-"):
            return None
        e = e.expr if isinstance(e, N.Cast) else e.left
    return e.name if isinstance(e, N.Var) and not getattr(e, "deref", False) else None


def _refuse_writes_through_a_second_name(func, body) -> None:
    """``char *p = dest; *p++ = c;``: a text here is a value, so what is written through ``p`` would never reach ``dest``."""
    texts = {p.name for p in func.params if p.ty == N.T_STR} if func else set()
    texts |= {n.name for n in walk(body) if isinstance(n, N.Decl) and n.ty == N.T_STR}
    chars = {v.name for v in [*(func.params if func else []), *(n for n in walk(body) if isinstance(n, N.Decl))]
             if v.ty.kind == "list" and v.ty.params and v.ty.params[0].kind in ("i8", "i32", "char", "any")}
    strings = {n.name for n in walk(body) if isinstance(n, N.Decl) and n.ty == N.T_STR}   # char *r = b, where b is an array of char
    source: dict[str, str] = {}
    for _ in range(3):   # q = p = dest
        for n in walk(body):
            name, value = (n.name, n.init) if isinstance(n, N.Decl) else (
                n.target.name, n.value) if isinstance(n, N.Assign) and isinstance(n.target, N.Var) and not getattr(n.target, "deref", False) else (None, None)
            if name in strings and isinstance(value, N.Index) and isinstance(value.receiver, N.Var) and value.receiver.name in chars | texts:
                raise ValueError(f"{_FAIL}the pointer {name}, which starts inside {value.receiver.name}")
            other = _whole(value) if name else None
            if other in chars and name in strings:
                source[name] = other
            if other and other != name and (other in texts or other in source):
                source[name] = other
    for n in walk(body):
        if not isinstance(n, (N.Assign, N.AugAssign)):
            continue
        to = n.target
        if isinstance(to, N.Index):
            to = to.receiver
        elif not getattr(to, "deref", False):
            continue
        while isinstance(to, N.Cast):
            to = to.expr
        if isinstance(to, N.Var) and to.name in source:
            raise ValueError(f"{_FAIL}the pointer {to.name}, which writes into the text {source[to.name]}")


def settle_text_pointers(mod: N.UIRModule) -> None:
    """``for (const char *p = text; *p; p++)``: a pointer that walks a text is the text and a position in it."""
    if mod.source_lang != "c":
        return
    for func, body in bodies(mod):
        _refuse_writes_through_a_second_name(func, body)
        params = {p.name for p in func.params if p.ty == N.T_STR} if func else set()
        decls: dict[str, list] = {}
        for n in walk(body):
            if isinstance(n, N.Decl):
                decls.setdefault(n.name, []).append(n)
        texts = params - decls.keys() | {name for name, ds in decls.items() if all(d.ty == N.T_STR and d.init is not None for d in ds) and name not in params}
        read = {n.name for n in walk(body) if isinstance(n, N.Var) and getattr(n, "deref", False)} | {
            n.args[0].name for n in walk(body) if isinstance(n, N.Intrinsic) and n.name in ("c_char_next", "c_char_peek") and isinstance(n.args[0], N.Var)}
        moved = {n.target.name for n in walk(body) if isinstance(n, N.AugAssign) and isinstance(n.target, N.Var)} | {
            n.args[0].name for n in walk(body) if isinstance(n, N.Intrinsic) and n.name in (*_STEPS, "c_char_next") and n.args and isinstance(n.args[0], N.Var)}
        for name in sorted(texts & (read | moved)):
            place = f"um_at_{name}"
            walks = name in moved
            if any(isinstance(n, N.Assign) and isinstance(n.target, N.Var) and n.target.name == name for n in walk(body)):
                if walks:
                    raise ValueError(f"{_FAIL}the pointer {name}, which walks one text and then another")
            at = (lambda place=place: N.Var(place)) if walks else (lambda: N.Lit(N.T_I64, 0))
            kept: set[int] = set()

            def text(name=name, kept=kept) -> N.Var:
                made = N.Var(name, N.T_STR)
                kept.add(id(made))
                made.kept = True
                return made

            def change(e, name=name, place=place, at=at, walks=walks, text=text):
                if isinstance(e, N.Intrinsic) and e.name in ("c_char_next", "c_char_peek") and isinstance(e.args[0], N.Var) and e.args[0].name == name:
                    return N.Index(text(), N.Intrinsic("post_inc", [N.Var(place)]) if e.name == "c_char_next" else at())
                if isinstance(e, N.Var) and e.name == name and getattr(e, "deref", False):
                    return N.Index(text(), at())
                if isinstance(e, N.Intrinsic) and e.name in _STEPS and isinstance(e.args[0], N.Var) and e.args[0].name == name:
                    raise ValueError(f"{_FAIL}the pointer {name}, which moves inside an expression")
                if walks and isinstance(e, N.Index) and isinstance(e.receiver, N.Var) and e.receiver.name == name and not getattr(e.receiver, "kept", False):
                    return N.Index(text(), N.Binary("+", at(), e.index))
                return e

            for st in _all(body):   # p++; as a statement
                if isinstance(st, N.ExprStmt) and isinstance(st.expr, N.Intrinsic) and st.expr.name in _STEPS and isinstance(st.expr.args[0], N.Var) and st.expr.args[0].name == name:
                    st.expr.args[0] = N.Var(place)
                elif isinstance(st, N.AugAssign) and isinstance(st.target, N.Var) and st.target.name == name:
                    if st.op.rstrip("=") not in ("+", "-"):
                        raise ValueError(f"{_FAIL}the pointer {name}")
                    st.target = N.Var(place)
            _rewrite(body, change)
            if walks:
                def whole(e, name=name, at=at, text=text):
                    if isinstance(e, N.Var) and e.name == name and not getattr(e, "kept", False):
                        return N.Slice(text(), at(), None, None, N.T_STR)
                    if isinstance(e, N.Binary) and any(isinstance(x, N.Slice) and isinstance(x.receiver, N.Var) and x.receiver.name == name for x in (e.left, e.right)):
                        raise ValueError(f"{_FAIL}the pointer {name}, which is compared or subtracted")
                    return e

                _rewrite(body, whole)
                if name in params:
                    body.insert(0, N.Decl(place, N.T_I64, N.Lit(N.T_I64, 0)))
                else:
                    for block in _blocks(body):
                        for i in range(len(block) - 1, -1, -1):
                            if isinstance(block[i], N.Decl) and block[i].name == name:
                                block.insert(i + 1, N.Decl(place, N.T_I64, N.Lit(N.T_I64, 0)))


def _blocks(body: list):
    yield body
    for st in list(body):
        for block in _inner(st):
            yield from _blocks(block)


def _all(body: list):
    for block in _blocks(body):
        yield from list(block)
