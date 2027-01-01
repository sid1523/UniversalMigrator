"""Loops over the entries of a map of Java, C#, C++ or Rust, and the order in which a map gives its keys."""
from __future__ import annotations

from dataclasses import fields
from typing import NoReturn

from universal_migrator.uir import nodes as N
from universal_migrator.uir.closed import (
    _KEY_ORDER,
    _TARGET_KEY_ORDER,
    _any_order,
    _rewrite,
    walk,
)

_ENTRIES = {"entrySet", "iter", "into_iter", "entries"}
_KEYS = {"keySet", "keys", "Keys", "into_keys"}
_VALUES = {"values", "Values", "into_values"}
_PART = {"getKey": "key", "getValue": "value", "Key": "key", "Value": "value", "first": "key", "second": "value"}
_LANGS = ("java", "csharp", "cpp", "rust")


def key_order(lang: str, words: set[str]) -> str:
    """The order of every map in a program that uses these words: ``sorted``, ``insertion``, or ``unknown``. Empty for the usual one of its language."""
    if lang == "java":
        if words & {"HashMap", "ConcurrentHashMap", "EnumMap", "Collectors"} or {"Map", "of"} <= words or {"Map", "copyOf"} <= words:
            return "unknown"
        return "unknown" if {"TreeMap", "LinkedHashMap"} <= words else "sorted" if "TreeMap" in words else "insertion" if "LinkedHashMap" in words else ""
    if lang == "csharp":
        return "sorted" if "SortedDictionary" in words and not words & {"Dictionary", "ToDictionary", "ConcurrentDictionary"} else ""
    if lang == "cpp":
        return "unknown" if words & {"unordered_map", "greater", "multimap"} else ""
    return "unknown" if words & {"HashMap", "HashSet"} else ""


def _place(e) -> bool:
    return isinstance(e, N.Var) or (isinstance(e, N.FieldAccess) and _place(e.receiver))


def _refuse(what: str) -> NoReturn:
    raise ValueError(f"source uses constructs this engine does not model: {what}")


def _bodies(node):
    """Every list of statements below a node."""
    for n in list(walk(node)):
        for f in fields(n):
            value = getattr(n, f.name)
            if isinstance(value, list) and value and isinstance(value[0], N.UIRStmt):
                yield value


def lower_map_loops(mod: N.UIRModule) -> None:
    """``for (Map.Entry<K, V> e : m.entrySet())`` goes over the keys of ``m``, and the value is looked up. Runs before the types are known."""
    if mod.source_lang not in _LANGS:
        return
    own = {x.name for s in mod.structs for x in (*s.fields, *s.methods, *s.static_methods)}
    changing = _changing(mod)
    count = 0

    def loop(st) -> list | None:
        nonlocal count
        if getattr(st, "changes", False):   # iter_mut: rust_library.py settles it
            return None
        of, kind = st.iterable, ""
        name = of.method if isinstance(of, N.MethodCall) and not of.args else of.field_name if isinstance(of, N.FieldAccess) else ""
        if name and name not in own and isinstance(of, N.MethodCall) == (name not in ("Keys", "Values")):
            kind = "keys" if name in _KEYS else "values" if name in _VALUES else ""
        uses = [n for n in walk(st.body) if isinstance(n, (N.MethodCall, N.FieldAccess)) and isinstance(n.receiver, N.Var) and n.receiver.name == st.var
                and (n.method if isinstance(n, N.MethodCall) else n.field_name) in _PART and not (_PART.keys() & own)]
        if not kind and uses and st.var_ty == N.T_ANY:
            if len(uses) != sum(isinstance(n, N.Var) and n.name == st.var for n in walk(st.body)):
                _refuse("a whole entry of a map")
            kind = "entries"
        if not kind or st.index_var is not None:
            return None
        if kind != "entries" or name in _ENTRIES:
            of = of.receiver
        count += 1
        before = []
        if not _place(of):
            before.append(N.Decl(f"_um_map_{count}", N.T_ANY, of))
            of = N.Var(before[0].name, N.T_ANY)
        if any(_changes(n, changing) for n in walk(st.body)):
            _refuse("a loop over a map that may change one")
        key = st.var if kind == "keys" else f"_um_key_{count}"

        def looked_up():
            if mod.source_lang == "cpp":   # [] would add the key
                return N.MethodCall(_again(of), "at", [N.Var(key, N.T_ANY)], N.T_ANY)
            return N.Index(_again(of), N.Var(key, N.T_ANY), N.T_ANY)

        if kind == "values":
            st.body.insert(0, N.Decl(st.var, st.var_ty, looked_up()))
        elif kind == "entries":
            found = {id(n) for n in uses}
            _rewrite(st.body, lambda e: e if id(e) not in found else N.Var(key, N.T_ANY)
                     if _PART[e.method if isinstance(e, N.MethodCall) else e.field_name] == "key" else looked_up())
        if kind != "keys":
            st.var_ty = N.T_ANY
        st.var, st.iterable, st.over_map = key, _again(of), True
        return [*before, st]

    for part in (mod.functions, mod.structs, [N.UIRFunc("", [], N.T_VOID, mod.main_body)]):
        for body in list(_bodies(part)):
            made = []
            for st in body:
                made += (loop(st) if isinstance(st, N.ForEach) else None) or [st]
            body[:] = made


def _again(e):
    return N.Var(e.name, e.ty) if isinstance(e, N.Var) else N.FieldAccess(_again(e.receiver), e.field_name, e.ty)


_WRITES = {"put", "putIfAbsent", "putAll", "remove", "clear", "merge", "compute", "computeIfAbsent", "computeIfPresent", "Add", "TryAdd", "Remove", "Clear", "erase", "insert", "emplace", "insert_or_assign",
           "try_emplace", "entry", "swap", "retain", "extend", "get_mut", "pop_first", "pop_last", "setValue"}


def _written(node) -> bool:
    return ((isinstance(node, N.MethodCall) and node.method in _WRITES) or (isinstance(node, (N.Assign, N.AugAssign)) and isinstance(node.target, N.Index))
            or (isinstance(node, N.Intrinsic) and node.name in ("dict_set", "dict_del")))


def _changing(mod: N.UIRModule) -> set[str]:
    """The functions and methods that may put something into a map or list, or take something out."""
    funcs = [*mod.functions, *(m for s in mod.structs for m in (*s.methods, *s.static_methods))]
    calls: dict[str, set[str]] = {}
    found = set()
    for f in funcs:
        nodes = list(walk(f.body))
        calls.setdefault(f.name, set()).update(_called(n) for n in nodes)
        if any(_written(n) for n in nodes):
            found.add(f.name)
    while more := {f for f, names in calls.items() if f not in found and names & found}:
        found |= more
    return found


def _called(node) -> str:
    return node.callee if isinstance(node, N.Call) else node.method if isinstance(node, (N.MethodCall, N.StaticCall)) else node.struct_name if isinstance(node, N.NewStruct) else ""


def _changes(node, changing: set[str]) -> bool:
    return _written(node) or _called(node) in changing


def check_map_loops(mod: N.UIRModule) -> None:
    """The loops above were told apart by how they use an entry. Now the types say whether each goes over a map."""
    for node in walk([mod.functions, mod.structs, mod.main_body]):
        if isinstance(node, N.ForEach) and node.over_map and node.iterable.ty.kind != "dict":
            _refuse("a loop over pairs that are not in a map")
        if getattr(node, "is_word", False) and node.target.ty != N.T_STR:
            _refuse("reading something else than words from a stream")


def in_key_order(mod: N.UIRModule, target: str) -> None:
    """A loop over a sorted map, for a target whose maps keep another order, goes over its sorted keys."""
    order = mod.key_order or _KEY_ORDER.get(mod.source_lang)
    if order != "sorted" or _TARGET_KEY_ORDER.get(target) == "sorted":
        return

    def keys(of):
        kind = of.ty.params[0] if len(of.ty.params) == 2 else N.T_ANY
        if kind.kind not in ("str", "i32", "i64") or kind.bits:
            _refuse(f"the order of a map's keys, which {target} does not keep as {mod.source_lang} does")
        return N.Call(f"_um_sorted_{kind.kind}", [N.Intrinsic("dict_keys", [of], N.t_list(kind))], N.t_list(kind))

    for body in [mod.main_body, *(f.body for f in mod.functions), *(m.body for s in mod.structs for m in (*s.methods, *s.static_methods))]:
        for st in list(walk(body)):
            if isinstance(st, N.ForEach) and st.iterable.ty.kind == "dict" and (target == "c" or not _any_order(st, st.body, body)):
                st.iterable = keys(st.iterable)
