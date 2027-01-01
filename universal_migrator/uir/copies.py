"""Copies of lists, maps and records, written out for targets that would share them."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from universal_migrator.uir import nodes as N

KINDS = frozenset({"struct", "list", "dict"})
_PLAIN = frozenset({"i32", "i64", "u8", "u16", "u32", "u64", "f64", "bool", "str"})


def _code(ty: N.UIRType) -> str:
    return ty.name if ty.kind == "struct" else "_".join([ty.kind, *map(_code, ty.params)])


class Copier:
    """Makes the expression that copies a value, and the functions that it calls."""

    def __init__(self, mod: N.UIRModule, target: str) -> None:
        self.mod, self.target = mod, target
        self.records = {s.name: s for s in mod.structs}
        self.made: dict[str, N.UIRFunc | None] = {f.name: f for f in mod.functions if f.name.startswith("um_copy_")}

    def shared(self, ty: N.UIRType, within: tuple = ()) -> bool:
        """Whether two names for one value see the same thing. A record of C is copied, but what a list of it points to is not."""
        if self.target != "c" or ty.kind not in KINDS:
            return ty.kind in KINDS
        return ty.kind != "struct" or (ty.name not in within and ty.name in self.records and any(self.shared(f.ty, (*within, ty.name)) for f in self.records[ty.name].fields))

    def of(self, e: Any, ty: N.UIRType | None = None) -> Any:
        """A copy of ``e`` down to the last list, or None if it cannot be written."""
        ty = ty or e.ty
        if ty.kind == "bytes":
            return N.Intrinsic("bytes_copy", [e], ty)
        if not self.shared(ty):
            return e if ty.kind in _PLAIN or ty.kind == "struct" else None
        if ty.kind == "list" and ty.params and ty.params[0].kind != "any" and (ty.params[0].kind in _PLAIN or not self.shared(ty.params[0])):
            return N.Intrinsic("list_copy", [e], ty)
        name = f"um_copy_{_code(ty)}"
        if name not in self.made:
            self.made[name] = None   # a record that holds itself has no end
            if self.mod.source_lang == "rust":   # a record that holds itself ends where there is a None, a leaf or an empty list
                self.made[name] = N.UIRFunc(name, [N.UIRParam("of", ty)], ty, [])
            body = self._body(ty)
            if body is None:
                self.made[name] = None
                return None
            made = self.made[name] = self.made[name] or N.UIRFunc(name, [N.UIRParam("of", ty)], ty, [])
            made.body = body
            self.mod.functions.insert(0, made)
        return N.Call(name, [e], ty) if self.made[name] is not None else None

    def _body(self, ty: N.UIRType) -> list | None:
        of, out = N.Var("of", ty), N.Var("um_out", ty)
        if ty.kind == "struct":
            s = self.records.get(ty.name)
            if s is None or s.bases or s.base or any(m.is_ctor for m in s.methods):
                return None
            plain = [N.FieldAccess(deepcopy(of), f.name, f.ty) for f in s.fields]
            if self.mod.source_lang == "rust" and s.name.startswith("Option_") and self.shared(s.fields[1].ty):
                value = self.of(plain[1])
                return value and [N.If(N.Unary("!", plain[0], N.T_BOOL), [N.Return(N.NewStruct(s.name, deepcopy(plain)))], []), N.Return(N.NewStruct(s.name, [N.Lit(N.T_BOOL, True), value]))]
            if getattr(s, "variants", None) is not None:   # only the parts of the variant that it is
                out_: list = []
                for variant, tag, names, _ in s.variants:
                    own = {f"{variant}_{p}" for p in names}
                    parts = [self.of(deepcopy(p)) if f.name in own else deepcopy(p) for f, p in zip(s.fields, plain, strict=True)]
                    if None in parts:
                        return None
                    out_.append(N.If(N.Binary("==", deepcopy(plain[0]), N.Lit(plain[0].ty, tag), N.T_BOOL), [N.Return(N.NewStruct(s.name, parts))], []))
                return [*out_, N.Return(of)]
            parts = [self.of(p) for p in plain]
            return None if None in parts else [N.Return(N.NewStruct(s.name, parts))]
        if ty.kind == "list" and ty.params:
            item = self.of(N.Var("um_item", ty.params[0]))
            return item and [N.Decl("um_out", ty, N.ListLit(ty.params[0], [])),
                             N.ForEach("um_item", ty.params[0], of, [N.ExprStmt(N.Intrinsic("list_push", [out, item], N.T_VOID))]), N.Return(out)]
        if ty.kind == "dict" and len(ty.params) == 2:
            key, value = ty.params
            item = self.of(N.Index(deepcopy(of), N.Var("um_key", key), value))
            return item and [N.Decl("um_out", ty, N.DictLit(key, value, [])),
                             N.ForEach("um_key", key, N.Intrinsic("dict_keys", [of], N.t_list(key)), [N.Assign(N.Index(out, N.Var("um_key", key), value), item)]), N.Return(out)]
        return None


def settle_clones(mod: N.UIRModule, target: str) -> None:
    """Rust's ``clone`` of a list, map or record goes down to the last list."""
    if mod.source_lang != "rust":
        return
    from universal_migrator.uir.closed import _rewrite

    copier = Copier(mod, target)
    own = {s.name for s in mod.structs if any(m.name == "clone" for m in s.methods)}

    def change(e: Any) -> Any:
        if isinstance(e, N.MethodCall) and e.method == "clone" and not e.args and e.receiver.ty.kind in KINDS and e.receiver.ty.name not in own:
            return copier.of(e.receiver) or e
        return e

    for part in (mod.structs, list(mod.functions), mod.main_body):
        _rewrite(part, change)
