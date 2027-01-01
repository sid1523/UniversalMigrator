"""Tuples and records as keys of a Rust map or set.

Rust compares such keys by what is in them. An object of Java, C#, JavaScript or Python is equal only to itself, so the map
holds a text that is made from the parts of the key, and the key is made again from that text where the keys are read."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import is_dataclass, replace

import universal_migrator.uir.nodes as N
from universal_migrator.uir.closed import _rewrite, walk
from universal_migrator.uir.rust_demand import is_letter

_FAIL = "source uses constructs this engine does not model: "
_PARTS = """
fn _um_key_parts(s: &str) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    let mut part: String = String::new();
    for c in s.chars() { if c as i64 == 59 { out.push(part.clone()); part = String::new(); } else { part.push(c); } }
    return out;
}
fn _um_key_text(s: &str) -> String {
    let mut out: String = String::new();
    for c in s.chars() { out.push_str(&(c as i64).to_string()); out.push_str(","); }
    return out;
}
fn _um_key_untext(s: &str) -> String {
    let mut out: String = String::new();
    let mut n: i64 = 0;
    for c in s.chars() { if c as i64 == 44 { out.push_str(&um_chr(n)); n = 0; } else { n = n * 10 + (c as i64 - 48); } }
    return out;
}
fn _um_key_number(s: &str) -> i64 {
    let mut n: i64 = 0;
    let mut minus: bool = false;
    for c in s.chars() { if c as i64 == 45 { minus = true; } else if minus { n = n * 10 - (c as i64 - 48); } else { n = n * 10 + (c as i64 - 48); } }
    return n;
}
"""


class _Keys:
    def __init__(self, mod: N.UIRModule) -> None:
        self.records = {s.name: s for s in mod.structs}
        self.made: dict[str, str] = {}
        self.stubs: dict[str, str] = {}

    def fields(self, ty: N.UIRType) -> list:
        record = self.records.get(ty.name)
        if record is None or getattr(record, "bases", None):
            raise ValueError(f"{_FAIL}a {ty.name or ty.kind} as the key of a map")
        if ty.name not in self.stubs:
            self.stubs[ty.name] = f"struct {ty.name} {{ " + ", ".join(f"{f.name}: {self.text(f.ty)}" for f in record.fields) + " }\n"
        return record.fields

    def text(self, ty: N.UIRType) -> str:
        if ty.kind == "struct":
            self.fields(ty)
            return ty.name
        if ty.is_int or ty.kind == "bool":
            return "char" if is_letter(ty) else ty.kind
        if ty.kind == "str":
            return "String"
        raise ValueError(f"{_FAIL}a key of a map with a {ty.name or ty.kind} in it")

    def of(self, ty: N.UIRType) -> str:
        """The name of the functions for this key, which are made when they are first asked for."""
        if ty.name in self.made:
            return ty.name
        self.made[ty.name] = ""
        there, back, at = "", "", 0
        for f in self.fields(ty):
            kind = f.ty.kind
            if kind == "struct":
                self.of(f.ty)
                width = self.width(f.ty)
                there += f"    out.push_str(&_um_key_{f.ty.name}(&a.{f.name}));\n"
                back += f"        {f.name}: _um_unkey_{f.ty.name}(p, at + {at}),\n"
                at += width
                continue
            part = f"p[at + {at}]"
            if kind == "str":
                there += f"    out.push_str(&_um_key_text(&a.{f.name}));\n"
                back += f"        {f.name}: _um_key_untext(&{part}),\n"
            elif kind == "bool":
                there += f"    if a.{f.name} {{ out.push_str(\"1\"); }} else {{ out.push_str(\"0\"); }}\n"
                back += f"        {f.name}: _um_key_number(&{part}) == 1,\n"
            else:
                there += f"    out.push_str(&(a.{f.name}{' as i64' if kind in ('u8', 'u16') or is_letter(f.ty) else ''}).to_string());\n"
                back += f"        {f.name}: _um_key_number(&{part}){'' if kind == 'i64' else ' as ' + kind},\n"
            there += "    out.push_str(\";\");\n"
            at += 1
        name = ty.name
        self.made[name] = (
            f"fn _um_key_{name}(a: &{name}) -> String {{\n    let mut out: String = String::new();\n{there}    return out;\n}}\n"
            f"fn _um_unkey_{name}(p: &Vec<String>, at: usize) -> {name} {{\n    return {name} {{\n{back}    }};\n}}\n"
            f"fn _um_unkeys_{name}(keys: &Vec<String>) -> Vec<{name}> {{\n    let mut out: Vec<{name}> = Vec::new();\n    let mut i: usize = 0;\n"
            f"    while i < keys.len() {{ let p: Vec<String> = _um_key_parts(&keys[i]); out.push(_um_unkey_{name}(&p, 0)); i += 1; }}\n    return out;\n}}\n")
        return name

    def width(self, ty: N.UIRType) -> int:
        return sum(self.width(f.ty) if f.ty.kind == "struct" else 1 for f in self.fields(ty))


def _held(ty: N.UIRType) -> bool:
    return ty.kind == "dict" and len(ty.params) == 2 and ty.params[0].kind == "struct"


def _with_texts(ty: N.UIRType) -> N.UIRType:
    params = tuple(map(_with_texts, ty.params))
    return replace(ty, params=(N.T_STR, *params[1:]) if _held(ty) else params) if params != ty.params or _held(ty) else ty


def _over_keys(loop: N.ForEach) -> None:
    """A loop over the pairs of a map as one over its keys. Rust lets nobody change the map meanwhile."""
    of, (key, value) = loop.iterable, loop.iterable.ty.params
    pair = [n for n in walk(loop.body) if isinstance(n, N.Var) and n.name == loop.var]
    parts = [n for n in walk(loop.body) if isinstance(n, N.MethodCall) and n.method in ("getKey", "getValue") and isinstance(n.receiver, N.Var) and n.receiver.name == loop.var]
    if not isinstance(of, (N.Var, N.FieldAccess)) or (parts and len(pair) != len(parts)):
        raise ValueError(f"{_FAIL}a loop over a map whose keys are records")
    ids = {id(n) for n in parts}

    def change(e):
        if id(e) not in ids:
            return e
        k = N.Var(loop.var, key)
        return k if e.method == "getKey" else N.Index(deepcopy(of), k, value)

    _rewrite(loop.body, change)
    loop.iterable, loop.var_ty, loop.over_map = N.Intrinsic("dict_keys", [of], N.t_list(key)), key, False


def settle_keys_of_rust(mod: N.UIRModule) -> None:
    """After the types are inferred and the everyday methods are settled."""
    from universal_migrator.uir.frontends.rust_fe import parse_rust_to_uir
    from universal_migrator.uir.rust_library import letters_of
    from universal_migrator.uir.typecheck import infer_types

    parts = [mod.constants, mod.structs, mod.functions, mod.main_body]
    everything = [n for part in parts for n in walk(part)]
    if not any(isinstance(v, N.UIRType) and _with_texts(v) is not v for n in everything if hasattr(n, "__dict__") for v in vars(n).values()):
        return
    keys = _Keys(mod)

    def key(e, ty):
        return N.Call(f"_um_key_{keys.of(ty)}", [e], N.T_STR)

    def change(e):
        if isinstance(e, N.Index) and _held(e.receiver.ty):
            e.index = key(e.index, e.receiver.ty.params[0])
        elif isinstance(e, N.MethodCall) and _held(e.receiver.ty):
            if e.method not in ("contains_key", "insert", "remove", "get", "get_or", "len", "is_empty", "clear"):
                raise ValueError(f"{_FAIL}method {e.method} of a map whose keys are records")
            if e.args:
                e.args[0] = key(e.args[0], e.receiver.ty.params[0])
        elif isinstance(e, N.Intrinsic) and e.args and _held(e.args[0].ty):
            if e.name == "dict_keys":
                kind = e.args[0].ty.params[0]
                e.ty = N.t_list(N.T_STR)
                return N.Call(f"_um_unkeys_{keys.of(kind)}", [e], N.t_list(kind))
            if e.name.startswith("dict_") and len(e.args) > 1:
                e.args[1] = key(e.args[1], e.args[0].ty.params[0])
        elif isinstance(e, N.DictLit) and _held(e.ty):
            e.pairs = [(key(k, e.ty.params[0]), v) for k, v in e.pairs]
        return e

    for n in everything:
        if isinstance(n, N.ForEach) and _held(n.iterable.ty):
            _over_keys(n)
    for part in parts:
        _rewrite(part, change)
        for n in walk(part):
            if is_dataclass(n) and not isinstance(n, N.UIRType):
                for name, v in list(vars(n).items()):
                    if isinstance(v, N.UIRType) and (new := _with_texts(v)) is not v:
                        setattr(n, name, new)
    if keys.made:
        made = parse_rust_to_uir("".join(keys.stubs.values()) + _PARTS + "".join(keys.made.values()))
        infer_types(made)
        letters_of(made)
        _rewrite(made.functions, lambda e: N.Intrinsic("chr", e.args, N.T_STR) if isinstance(e, N.Call) and e.callee == "um_chr" else e)
        infer_types(made)
        mod.functions[:0] = made.functions
    infer_types(mod)
