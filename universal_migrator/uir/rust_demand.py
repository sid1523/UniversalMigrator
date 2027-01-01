"""``for (dx, dy) in [(1, 0), (0, 1)] { x + dx }``: a number that is written without a type has the type of what it is used with.

Rust never mixes two whole number types in a sum or a comparison. So where one side is known, the other side is followed back to
the numbers that are written down, through variables, loops, tuples and lists."""
from __future__ import annotations

from typing import Any

import universal_migrator.uir.nodes as N
from universal_migrator.uir.closed import walk
from universal_migrator.uir.steps import _inner

_SAME = {"+", "-", "*", "/", "%", "&", "|", "^", "==", "!=", "<", "<=", ">", ">="}
_THROUGH = {"iter", "iter_mut", "into_iter", "cloned", "copied", "rev", "skip", "take", "step_by", "filter", "to_vec", "clone", "by_ref", "collect"}


def is_letter(ty: N.UIRType) -> bool:
    """A char, which is a number here. Types are equal whatever their bits are."""
    return ty.kind == "i64" and ty.bits == N.T_LETTER.bits


def _literal(e: Any) -> bool:
    if isinstance(e, N.Unary) and e.op == "-":
        e = e.operand
    return isinstance(e, N.Lit) and isinstance(e.value, int) and not isinstance(e.value, bool) and e.ty == N.T_I64 and not is_letter(e.ty) and not getattr(e, "is_char", False)


def open_tuple(e: Any) -> bool:
    """A tuple with a number that has no type of its own."""
    return isinstance(e, N.TupleLit) and any(_literal(i) or open_tuple(i) for i in e.items)


class _Demands:
    def __init__(self, mod: N.UIRModule) -> None:
        self.records = {s.name: [f.ty for f in s.fields] for s in mod.structs}
        self.takes = {f.name: [p.ty for p in f.params] for f in mod.functions}
        self.methods = {(s.name, m.name): [p.ty for p in m.params if p.name != "self"] for s in mod.structs for m in s.methods}
        self.changed = False
        self.busy: set[int] = set()

    def give(self, e: Any, ty: N.UIRType, env: dict, path: tuple = ()) -> None:
        """What is at ``path`` inside ``e`` is a ``ty``. A path is made of "item" and of the places in a tuple."""
        if id(e) in self.busy:
            return
        self.busy.add(id(e))
        try:
            if isinstance(e, N.Unary) and e.op == "-" and not path:
                self.give(e.operand, ty, env)
                if _literal(e.operand) or e.operand.ty == ty:
                    e.ty = ty
            elif not path and _literal(e):
                e.ty, self.changed = ty, self.changed or ty != N.T_I64
            elif isinstance(e, N.TupleLit) and path and isinstance(path[0], int) and path[0] < len(e.items):
                self.give(e.items[path[0]], ty, env, path[1:])
            elif isinstance(e, N.ListLit) and path and path[0] == "item":
                for i in e.items:
                    self.give(i, ty, env, path[1:])
                if e.items and len(path) == 1 and all(i.ty == ty for i in e.items):
                    e.elem_ty, e.ty = ty, N.UIRType("list", (ty,), bits=e.ty.bits)
            elif isinstance(e, N.Var) and e.name in env:
                binder, seen = env[e.name]
                if isinstance(binder, N.ForEach):
                    self.give(binder.iterable, ty, seen, ("item", *path))
                elif isinstance(binder, N.Decl) and binder.init is not None and (binder.ty.kind in ("any", "tuple") or binder.ty.kind == binder.init.ty.kind):
                    before = binder.init.ty
                    self.give(binder.init, ty, seen, path)
                    if binder.init.ty != before:
                        binder.ty = binder.init.ty
                        e.ty = binder.ty
            elif isinstance(e, N.MethodCall) and e.method in _THROUGH and path and path[0] == "item":
                self.give(e.receiver, ty, env, path)
            elif isinstance(e, N.Index) and getattr(e, "tuple_part", False):
                self.give(e.receiver, ty, env, (e.index.value, *path))
            elif isinstance(e, N.Index) and e.receiver.ty.kind != "dict":
                self.give(e.receiver, ty, env, ("item", *path))
                if not path and e.ty.is_int and e.receiver.ty.params == (ty,):
                    e.ty = ty
            elif isinstance(e, N.Binary) and e.op in _SAME and not path and e.ty.kind != "bool":
                self.give(e.left, ty, env)
                self.give(e.right, ty, env)
        finally:
            self.busy.discard(id(e))

    def whole(self, e: Any, ty: N.UIRType, env: dict, path: tuple = ()) -> None:
        """``e`` goes where a ``ty`` is asked for."""
        if ty.is_int and ty != N.T_I64:
            if path or e.ty.kind in ("any", "i64"):
                self.give(e, ty, env, path)
        elif ty.kind == "struct" and ty.name.startswith("Tuple_"):
            for k, kind in enumerate(self.records.get(ty.name, ())):
                self.whole(e, kind, env, (*path, k))
        elif ty.kind == "list" and ty.params:
            binder = env[e.name][0] if not path and isinstance(e, N.Var) and e.name in env else None
            if isinstance(binder, N.Decl) and isinstance(binder.init, N.ListLit) and not binder.init.items and N.T_ANY in (binder.init.elem_ty, *binder.init.ty.params) and "any" not in str(ty):
                binder.init.elem_ty, binder.init.ty = ty.params[0], N.UIRType("list", ty.params, bits=binder.init.ty.bits)   # let mut out = vec![]; f(&mut out)
                binder.ty = e.ty = binder.init.ty
                self.changed = True
            self.whole(e, ty.params[0], env, (*path, "item"))

    def asked(self, e: Any, env: dict) -> None:
        """What a call, a map or a list asks of what is given to it."""
        kinds: Any = ()
        if isinstance(e, N.Call):
            kinds = self.takes.get(e.callee, ())
        elif isinstance(e, N.NewStruct):
            kinds = self.records.get(e.struct_name, ())
        elif isinstance(e, N.MethodCall) and e.receiver.ty.kind == "struct":
            kinds = self.methods.get((e.receiver.ty.name, e.method), ())
        elif isinstance(e, N.MethodCall) and e.receiver.ty.kind == "dict" and e.method in ("insert", "contains_key", "contains", "get", "get_mut", "remove", "get_or"):
            kinds = e.receiver.ty.params[:len(e.args)]
        elif isinstance(e, N.MethodCall) and e.receiver.ty.kind == "list" and e.method in ("push", "push_back", "push_front", "contains") and e.receiver.ty.params:
            kinds = e.receiver.ty.params
        elif isinstance(e, N.Index) and e.receiver.ty.kind == "dict" and e.receiver.ty.params:
            self.whole(e.index, e.receiver.ty.params[0], env)
        if kinds and len(kinds) == len(e.args):
            for a, ty in zip(e.args, kinds, strict=True):
                self.whole(a, ty, env)

    def expression(self, root: Any, env: dict) -> None:
        for e in walk(root):
            self.asked(e, env)
            if isinstance(e, N.Binary) and e.op in _SAME:
                a, b = e.left, e.right
                for known, other in ((a, b), (b, a)):
                    if known.ty.is_int and known.ty != N.T_I64 and not _literal(known) and other.ty.kind in ("any", "i64") and not is_letter(other.ty):
                        self.give(other, known.ty, env)
                        if e.ty.is_int:
                            e.ty = known.ty
            elif isinstance(e, N.Index) and not getattr(e, "tuple_part", False) and e.receiver.ty.kind == "list" and e.index.ty.kind == "any":
                self.give(e.index, N.UIRType("u64"), env)
            elif isinstance(e, N.Cast) and e.expr.ty.kind == "any":
                self.give(e.expr, N.T_I32, env)   # nothing else is known about it, so it is an i32

    def block(self, stmts: list, env: dict) -> None:
        env = dict(env)
        for st in stmts:
            inner = _inner(st)
            held = {id(b) for b in inner}
            for v in vars(st).values() if hasattr(st, "__dict__") else ():
                if isinstance(v, N.UIRExpr) or (isinstance(v, (list, tuple)) and id(v) not in held and not (v and isinstance(v[0], N.UIRStmt))):
                    self.expression(v, env)
            if isinstance(st, N.Assign) and isinstance(st.value, N.UIRExpr) and st.target.ty.is_int and st.target.ty != N.T_I64:
                self.give(st.value, st.target.ty, env)
            if isinstance(st, N.AugAssign) and st.target.ty.is_int and st.target.ty != N.T_I64 and st.op not in ("<<", ">>"):
                self.give(st.value, st.target.ty, env)
            if isinstance(st, N.Decl) and st.init is not None and st.ty.is_int and st.ty != N.T_I64:
                self.give(st.init, st.ty, env)
            for body in inner:
                self.block(body, env | {st.var: (st, env)} if isinstance(st, N.ForEach) else env)
            if isinstance(st, N.Decl):
                env[st.name] = (st, dict(env))


def settle_demands(mod: N.UIRModule) -> bool:
    """Whether a number got its type."""
    found = _Demands(mod)
    for f in [*mod.functions, *(m for s in mod.structs for m in (*s.methods, *s.static_methods))]:
        found.block(f.body, {})
    found.block(mod.main_body, {})
    return found.changed
