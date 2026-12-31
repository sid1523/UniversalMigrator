"""Call-graph and symbol reachability pruning (tree-shaking) for UIR modules."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import fields, replace
from typing import Any

from universal_migrator.uir.nodes import (
    Call,
    Decl,
    ForEach,
    ForRange,
    MethodCall,
    NewStruct,
    StaticCall,
    TryCatch,
    UIRModule,
    UIRStruct,
    UIRType,
    Var,
)

_DC_FIELDS: dict[type, tuple[str, ...]] = {}


def _dc_field_names(node: Any) -> tuple[str, ...] | None:
    cls = type(node)
    names = _DC_FIELDS.get(cls)
    if names is not None:
        return names
    if hasattr(cls, "__dataclass_fields__"):
        names = tuple(f.name for f in fields(cls))
        _DC_FIELDS[cls] = names
        return names
    return None


def walk_ir(root: Any, *, types: bool = False):
    """Traverse nested declarations and expressions without using the Python stack."""
    stack = [root]
    while stack:
        node = stack.pop()
        cls = type(node)
        if cls is list or cls is tuple:
            stack.extend(reversed(node))
        elif cls is dict:
            stack.extend(reversed(node.values()))
        elif cls is UIRType:
            if types:
                yield node
                stack.extend(node.params)
        elif names := _dc_field_names(node):
            yield node
            for name in reversed(names):
                stack.append(getattr(node, name))


def rewrite_children(node, rewrite):
    """Map a binding rewrite over the child nodes, preserving container shapes."""
    if isinstance(node, list):
        return [rewrite(item) for item in node]
    if isinstance(node, tuple):
        return tuple(rewrite(item) for item in node)
    if isinstance(node, dict):
        return {key: rewrite(item) for key, item in node.items()}
    if not isinstance(node, UIRType) and (names := _dc_field_names(node)):
        for name in names:
            value = getattr(node, name)
            if isinstance(value, (list, tuple, dict)) or (not isinstance(value, UIRType) and _dc_field_names(value)):
                setattr(node, name, rewrite(value))
    return node


def local_names(body, params) -> set[str]:
    """Conservatively reserve every local, including loop and exception bindings."""
    names = {p.name for p in params}
    for node in walk_ir(body):
        if isinstance(node, Decl):
            names.add(node.name)
        elif isinstance(node, (ForRange, ForEach)):
            names.add(node.var)
            if isinstance(node, ForEach) and node.index_var:
                names.add(node.index_var)
        elif isinstance(node, TryCatch) and node.catch_var:
            names |= {node.catch_var, node.kind_var or node.catch_var}
    return names


def symbol_refs(root: Any, *, members=None) -> set[str]:
    """Collect dependencies, including nested types and named constructor arguments."""
    refs = set()
    for node in walk_ir(root, types=True):
        cls = type(node)
        if cls is Var or cls is UIRType:
            if node.name:
                refs.add(node.name)
        elif cls is Call:
            refs.add(node.callee)
            if members:
                members(None, node.callee)
        elif cls is StaticCall:
            refs.add(node.owner)
            if members:
                members(node.owner, node.method)
        elif cls is MethodCall and members:
            receiver = node.receiver
            if isinstance(receiver, Var) and receiver.name in ("self", "this"):
                members(None, node.method)
            else:
                members(receiver.ty.name, node.method)
        elif cls is NewStruct:
            refs.add(node.struct_name)
            if members:
                members(node.struct_name, None)
        elif cls is UIRStruct and node.base:
            refs.add(node.base)
    return refs


def validate_project_calls(mod: UIRModule) -> None:
    """A linked application must supply each directly called function exactly once."""
    functions = {f.name: f for f in mod.functions}
    if len(functions) != len(mod.functions):
        raise ValueError("duplicate function definition in linked project")
    for node in walk_ir(mod):
        if isinstance(node, Call):
            fn = functions.get(node.callee)
            if fn is None:
                raise ValueError(f"unresolved project function: {node.callee}")
            if len(node.args) != len(fn.params):
                raise ValueError(f"argument count for {node.callee}: expected {len(fn.params)}, got {len(node.args)}")


def prune_to_exports(mod: UIRModule, exports: list[str] | set[str]) -> UIRModule:
    """Return a new UIRModule containing only declarations reachable from exports.

    Supports both top-level names ('foo', 'MyClass') and scoped methods ('MyClass.method').
    """
    roots = set(exports)
    structs = {s.name: s for s in mod.structs}
    declarations = defaultdict(list)
    for decl in (*mod.functions, *mod.constants, *mod.enums, *mod.structs):
        declarations[decl.name].append(decl)

    # A whole-class export takes precedence over individual method requests.
    scoped = {}
    for item in sorted(exports):
        owner, dot, method = item.partition(".")
        if not dot:
            if item != "main" and item not in declarations:
                raise ValueError(f"missing export: {item}")
            continue
        if owner not in structs:
            raise ValueError(f"missing export: {item}")
        scoped.setdefault(owner, set()).add(method)

    work = []
    wanted = defaultdict(set)
    methods = defaultdict(list)
    constructors = defaultdict(set)
    instance_methods = defaultdict(set)
    for name, requested in scoped.items():
        s = structs[name]
        for fn in s.methods:
            instance_methods[fn.name].add(name)
        for fn in (*s.methods, *s.static_methods):
            methods[name, fn.name].append(fn)
            if fn.is_ctor:
                constructors[name].add(fn.name)
        for method in sorted(requested):
            if (name, method) not in methods:
                raise ValueError(f"missing export: {name}.{method}")
    partial = scoped.keys() - roots

    def retain(owner, method):
        # Before type inference, a dynamic receiver may belong to any scoped class.
        if owner == "":
            for candidate in instance_methods.get(method, ()):
                retain(candidate, method)
            return
        if owner not in partial:
            return
        if method is None:
            for ctor in constructors[owner]:
                retain(owner, ctor)
        elif method not in wanted[owner] and (owner, method) in methods:
            wanted[owner].add(method)
            for fn in methods[owner, method]:
                work.append((owner, fn))
                if owner in instance_methods.get(method, ()) and not fn.is_ctor:
                    retain(owner, None)

    needed = set()

    def enqueue(name):
        if name in needed or name not in declarations:
            return
        needed.add(name)
        for decl in declarations[name]:
            if isinstance(decl, UIRStruct) and name in partial:
                decl = replace(decl, methods=[], static_methods=[])
            work.append((name, decl))

    for root in roots | scoped.keys():
        enqueue(root)
    for name in partial:
        for method in scoped[name]:
            retain(name, method)
    if "main" in roots:
        work.append((None, mod.main_body))

    # Each reachable declaration is scanned once, even for recursive methods.
    while work:
        owner, decl = work.pop()

        def member(receiver, method, *, owner=owner):
            retain(owner if receiver is None else receiver, method)

        for ref in symbol_refs(decl, members=member if partial else None):
            enqueue(ref)

    def select(s):
        if s.name not in partial:
            return s
        keep = wanted[s.name]
        return replace(s, fields=list(s.fields), constants=list(s.constants),
                       methods=[m for m in s.methods if m.name in keep],
                       static_methods=[m for m in s.static_methods if m.name in keep])

    return replace(mod,
                   functions=[f for f in mod.functions if f.name in needed],
                   constants=[c for c in mod.constants if c.name in needed],
                   enums=[e for e in mod.enums if e.name in needed],
                   structs=[select(s) for s in mod.structs if s.name in needed],
                   main_body=list(mod.main_body) if "main" in roots else [],
                   source_files=list(mod.source_files), resolutions=list(mod.resolutions))
