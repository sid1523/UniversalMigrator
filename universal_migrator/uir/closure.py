"""Call-graph and symbol reachability pruning (tree-shaking) for UIR modules."""
from __future__ import annotations

from dataclasses import fields
from typing import Any

from universal_migrator.uir.nodes import (
    Call, NewStruct, StaticCall, UIRModule, UIRType, Var,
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


def _collect_refs(node: Any, names: set[str]) -> None:
    if node is None:
        return
    cls = type(node)
    if cls is Var:
        names.add(node.name)
        return
    if cls is Call:
        names.add(node.callee)
    elif cls is StaticCall:
        names.add(node.owner)
        names.add(node.method)
    elif cls is NewStruct:
        names.add(node.struct_name)
    elif cls is UIRType:
        if node.name:
            names.add(node.name)
        for p in node.params:
            _collect_refs(p, names)
        return
    elif cls is list or cls is tuple:
        for item in node:
            _collect_refs(item, names)
        return
    elif cls is dict:
        for k, v in node.items():
            _collect_refs(k, names)
            _collect_refs(v, names)
        return
    fnames = _dc_field_names(node)
    if fnames is not None:
        for fname in fnames:
            _collect_refs(getattr(node, fname), names)


def validate_project_calls(mod: UIRModule) -> None:
    """A linked application must supply each directly called function exactly once."""
    functions = {f.name: f for f in mod.functions}
    if len(functions) != len(mod.functions):
        raise ValueError("duplicate function definition in linked project")
    stack: list[Any] = [mod]
    while stack:
        node = stack.pop()
        if isinstance(node, Call):
            fn = functions.get(node.callee)
            if fn is None:
                raise ValueError(f"unresolved project function: {node.callee}")
            if len(node.args) != len(fn.params):
                raise ValueError(f"argument count for {node.callee}: expected {len(fn.params)}, got {len(node.args)}")
        if isinstance(node, (list, tuple)):
            stack.extend(node)
        elif isinstance(node, dict):
            stack.extend(node.values())
        elif not isinstance(node, UIRType):
            for name in _dc_field_names(node) or ():
                stack.append(getattr(node, name))


def prune_to_exports(mod: UIRModule, exports: list[str] | set[str]) -> UIRModule:
    """Return a new UIRModule containing only declarations reachable from exports.

    Supports both top-level names ('foo', 'MyClass') and scoped methods ('MyClass.method').
    """
    roots = set(exports)
    scoped_methods: dict[str, set[str]] = {}
    for item in list(roots):
        if "." in item:
            cls, meth = item.split(".", 1)
            scoped_methods.setdefault(cls, set()).add(meth)
            roots.add(cls)
    func_map = {f.name: f for f in mod.functions}
    struct_map = {s.name: s for s in mod.structs}
    const_map = {c.name: c for c in mod.constants}
    enum_map = {e.name: e for e in mod.enums}

    # Build filtered struct copies when specific methods were requested
    from universal_migrator.uir.nodes import UIRStruct
    filtered_structs: dict[str, UIRStruct] = {}
    for sname, s in struct_map.items():
        if sname in scoped_methods:
            want = set(scoped_methods[sname])
            all_m = {m.name: m for m in s.methods}
            for m in s.static_methods:
                all_m[m.name] = m
            for req_m in want:
                if req_m not in all_m:
                    raise ValueError(f"missing export: {sname}.{req_m}")
            changed = True
            while changed:
                changed = False
                for mn in list(want):
                    if mn in all_m:
                        mrefs: set[str] = set()
                        _collect_refs(all_m[mn], mrefs)
                        for r in mrefs:
                            if r in all_m and r not in want:
                                want.add(r)
                                changed = True
            need_ctor = any(m.name in want for m in s.methods)
            filtered_structs[sname] = UIRStruct(
                name=s.name,
                fields=list(s.fields),
                methods=[m for m in s.methods if m.name in want or (need_ctor and m.is_ctor)],
                static_methods=[m for m in s.static_methods if m.name in want],
                constants=list(s.constants),
                is_public=s.is_public,
                base=s.base if s.base in struct_map else None,
            )
        else:
            filtered_structs[sname] = s

    all_top = set(func_map) | set(struct_map) | set(const_map) | set(enum_map)
    for item in exports:
        if item == "main":
            continue
        if "." in item:
            cls, _ = item.split(".", 1)
            if cls not in struct_map:
                raise ValueError(f"missing export: {item}")
        elif item not in all_top:
            raise ValueError(f"missing export: {item}")

    needed: set[str] = set()
    queue: list[str] = [r for r in roots if r in all_top]
    if "main" in roots:
        main_refs: set[str] = set()
        _collect_refs(mod.main_body, main_refs)
        for r in main_refs:
            if r in all_top:
                queue.append(r)

    while queue:
        nm = queue.pop()
        if nm in needed:
            continue
        needed.add(nm)
        refs: set[str] = set()
        if nm in func_map:
            _collect_refs(func_map[nm], refs)
        if nm in filtered_structs:
            s_obj = filtered_structs[nm]
            _collect_refs(s_obj, refs)
            if s_obj.base:
                refs.add(s_obj.base)
        if nm in const_map:
            _collect_refs(const_map[nm], refs)
        for r in refs:
            if r not in needed and r in all_top:
                queue.append(r)

    kept_main = list(mod.main_body) if "main" in roots else []
    kept_consts = [c for c in mod.constants if c.name in needed]
    kept_enums = [e for e in mod.enums if e.name in needed]
    kept_structs = [filtered_structs[s.name] for s in mod.structs if s.name in needed]
    kept_funcs = [f for f in mod.functions if f.name in needed]

    dropped_top = all_top - needed
    if dropped_top:
        from universal_migrator.uir.nodes import UIRStruct as _UIRStruct
        call_refs: set[str] = set()

        def _collect_symbol_refs(node: Any) -> None:
            if node is None:
                return
            cls = type(node)
            if cls is Call:
                call_refs.add(node.callee)
            elif cls is StaticCall:
                call_refs.add(node.owner)
            elif cls is NewStruct:
                call_refs.add(node.struct_name)
            elif cls is _UIRStruct:
                if node.base:
                    call_refs.add(node.base)
            elif cls is UIRType:
                if node.name:
                    call_refs.add(node.name)
                for p in node.params:
                    _collect_symbol_refs(p)
                return
            elif cls is list or cls is tuple:
                for item in node:
                    _collect_symbol_refs(item)
                return
            elif cls is dict:
                for k, v in node.items():
                    _collect_symbol_refs(k)
                    _collect_symbol_refs(v)
                return
            fnames = _dc_field_names(node)
            if fnames is not None:
                for fname in fnames:
                    _collect_symbol_refs(getattr(node, fname))

        _collect_symbol_refs([kept_consts, kept_structs, kept_funcs, kept_main])
        dangling = sorted(call_refs & dropped_top)
        if dangling:
            raise ValueError(f"dangling reference(s) after pruning: {', '.join(dangling)}")

    return UIRModule(
        name=mod.name,
        source_lang=mod.source_lang,
        constants=kept_consts,
        enums=kept_enums,
        structs=kept_structs,
        functions=kept_funcs,
        main_body=kept_main,
        uses_cli=mod.uses_cli,
        uses_files=mod.uses_files,
        uses_math=mod.uses_math,
        uses_regex=mod.uses_regex,
        uses_json=mod.uses_json,
        source_files=list(mod.source_files),
    )
