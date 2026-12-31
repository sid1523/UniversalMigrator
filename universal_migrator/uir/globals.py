"""Variables outside every function, for C, C++ and Rust.

A number that nothing changes stays a constant. Any other global that a function uses becomes a variable of the program, and each
function that uses it, or calls one that does, gets it by reference. So every target needs only references, which ``references`` settles.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from universal_migrator.uir import nodes as N
from universal_migrator.uir.closed import SCALARS, walk
from universal_migrator.uir.steps import _STEPS, bodies

_FAIL = "source uses constructs this engine does not model: "
_LANGS = ("c", "cpp", "rust")
_ORDINARY = {"add", "clear", "erase", "find", "get", "insert", "len", "pop", "push", "remove", "size", "sort"}   # a list or a map has these too


def _root(e: Any) -> str | None:
    while isinstance(e, (N.Index, N.FieldAccess)):
        e = e.receiver
    return e.name if isinstance(e, N.Var) else None


def _changed(mod: N.UIRModule) -> set[str]:
    """The names that something writes, or may write through a reference."""
    takes = {f.name for f, _ in bodies(mod) if f and any(p.is_ref for p in f.params)}
    found: set[str | None] = set()
    for _, body in bodies(mod):
        for n in walk(body):
            if isinstance(n, (N.Assign, N.AugAssign)):
                found.add(_root(n.target))
            elif isinstance(n, N.Intrinsic) and n.name in _STEPS and n.args:
                found.add(_root(n.args[0]))
            elif isinstance(n, N.MethodCall):
                found.add(_root(n.receiver))
            elif isinstance(n, N.Var) and (getattr(n, "address", False) or getattr(n, "borrowed", None) == "mut"):
                found.add(n.name)
            if isinstance(n, (N.Call, N.MethodCall, N.StaticCall)) and (n.callee if isinstance(n, N.Call) else n.method) in takes:
                found |= {_root(a) for a in n.args}
    return {n for n in found if n}


def _own(func: N.UIRFunc, body: list, names: set[str]) -> set[str]:
    """The globals whose names this function gives to variables of its own."""
    own = {p.name for p in func.params} & names
    top = {n.name for n in body if isinstance(n, N.Decl)}
    declared = {n.name for n in walk(body) if isinstance(n, N.Decl)} | {n.var for n in walk(body) if isinstance(n, (N.ForRange, N.ForEach))} | {
        n.val_var for n in walk(body) if getattr(n, "val_var", None)}
    for name in declared & names - own:
        first = next(n for n in walk(body) if (isinstance(n, (N.Decl, N.Var)) and n.name == name) or (isinstance(n, (N.ForRange, N.ForEach)) and n.var == name))
        if name not in top or not isinstance(first, N.Decl):
            raise ValueError(f"{_FAIL}{func.name}: {name} is a global variable and also one inside")
        own.add(name)
    return own


def settle_globals(mod: N.UIRModule, target: str) -> None:
    if mod.source_lang not in _LANGS or not mod.constants or not mod.main_body:
        return
    changed = _changed(mod)
    lifted = {c.name for c in mod.constants if c.value is None or c.ty.kind not in SCALARS | {"str", "any"} or c.name in changed
              or (target == "rust" != mod.source_lang and c.name != c.name.upper())}   # a small name would hide the variables of every helper
    more = True
    while more:   # what is worked out from one of these comes after it
        late = {c.name for c in mod.constants if c.name not in lifted and any(isinstance(n, N.Var) and n.name in lifted for n in walk(c.value))}
        lifted |= late
        more = bool(late)
    if not lifted:
        return
    moved = [c for c in mod.constants if c.name in lifted]
    if any(isinstance(n, (N.Call, N.MethodCall)) for c in moved if c.value is not None for n in walk(c.value)) and mod.source_lang == "cpp":
        raise ValueError(f"{_FAIL}a global variable whose first value a function works out")
    order = [c.name for c in moved]
    types = {c.name: c.ty for c in moved}
    top = {n.name for n in walk(mod.main_body) if isinstance(n, N.Decl)} | {n.var for n in walk(mod.main_body) if isinstance(n, (N.ForRange, N.ForEach))}
    if top & lifted:
        raise ValueError(f"{_FAIL}main: {sorted(top & lifted)[0]} is a global variable and also one inside")

    work = [(f, body) for f, body in bodies(mod) if f is not None]
    free = {f.name for f in mod.functions}
    needs = {}
    for f, body in work:
        own = _own(f, body, lifted)
        needs[id(f)] = {n.name for n in walk(body) if isinstance(n, N.Var)} & lifted - own
        if own:
            needs[id(f), "own"] = own
    named: dict[tuple[bool, str], list[N.UIRFunc]] = {}
    for f, _ in work:
        named.setdefault((f in mod.functions, f.name), []).append(f)

    def callees(node: Any) -> list[N.UIRFunc]:
        if isinstance(node, N.Call):
            return named.get((True, node.callee), []) if node.callee in free else named.get((False, node.callee), [])
        return named.get((False, node.method), []) if isinstance(node, (N.MethodCall, N.StaticCall)) else []

    more = True
    while more:
        more = False
        for f, body in work:
            for n in walk(body):
                extra = {name for g in callees(n) for name in needs[id(g)]} - needs[id(f)]
                if extra:
                    needs[id(f)] |= extra
                    more = True
    for f, body in work:
        if not needs[id(f)]:
            continue
        if needs[id(f)] & needs.get((id(f), "own"), set()):
            raise ValueError(f"{_FAIL}{f.name}: {sorted(needs[id(f)] & needs[id(f), 'own'])[0]} is a global variable and also one inside")
        if f not in mod.functions and (f.is_ctor or f.name in _ORDINARY or len(named[False, f.name]) > 1):
            raise ValueError(f"{_FAIL}the method {f.name} uses a global variable")
        if any(isinstance(n, N.Var) and n.name == f.name for _, b in bodies(mod) for n in walk(b)):
            raise ValueError(f"{_FAIL}{f.name}, which uses a global variable, as a value")
    for _, body in bodies(mod):
        for n in list(walk(body)):
            for g in callees(n)[:1]:
                want = [name for name in order if name in needs[id(g)]]
                if want and len(n.args) != len([p for p in g.params if p.name not in ("self", "this")]):
                    raise ValueError(f"{_FAIL}{g.name} uses a global variable and has arguments that can be left out")
                for name in want:
                    given = N.Var(name, types[name])
                    given.handed = True
                    n.args.append(given)
    for f, _ in work:
        f.params += [N.UIRParam(name, types[name], None, is_ref=True) for name in order if name in needs[id(f)]]
    mod.constants[:] = [c for c in mod.constants if c.name not in lifted]
    start = [N.Decl(c.name, c.ty, deepcopy(c.value)) for c in moved]
    for d in start:   # C and C++ set these to zero
        if d.init is None and (d.ty.is_numeric or d.ty == N.T_BOOL):
            d.init = N.Lit(d.ty, False if d.ty == N.T_BOOL else 0.0 if d.ty.kind == "f64" else 0)
        elif d.init is None and d.ty == N.T_STR and mod.source_lang == "c":
            raise ValueError(f"{_FAIL}{d.name}, a global text without a first value")
    mod.main_body[:0] = start
