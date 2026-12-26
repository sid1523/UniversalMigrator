"""Classes of a program whose names the generated file needs for itself."""
from __future__ import annotations

from dataclasses import replace
from typing import Any

from universal_migrator.uir import nodes as N
from universal_migrator.uir.closed import walk

_TAKEN = {
    "csharp": {"Main", "Program", "List", "Dictionary", "Console", "Math", "Tuple", "Object", "Exception", "Convert", "Array", "Queue", "Stack", "Buffer", "Random", "Environment"},
    "java": {"Main", "List", "ArrayList", "Map", "HashMap", "LinkedHashMap", "Math", "System", "String", "Object", "Integer", "Long", "Double", "Boolean", "Character", "Arrays", "Collections", "StringBuilder", "Exception", "Record"},
    "rust": {"Vec", "String", "Option", "Some", "None", "Box", "Result", "Ok", "Err", "HashMap", "BTreeMap", "Clone", "Default"},
    "typescript": {"Map", "Set", "Array", "Object", "String", "Number", "Boolean", "Error", "Math", "BigInt", "Date", "Symbol", "Event", "Node", "Request", "Response", "File", "Text", "Range", "Image", "Option", "Lock"},
    "javascript": {"Map", "Set", "Array", "Object", "String", "Number", "Boolean", "Error", "Math", "BigInt", "Date", "Symbol"},
}


def rename_types(mod: N.UIRModule, target: str) -> None:
    names = {s.name for s in mod.structs}
    others = names | {f.name for f in mod.functions} | {e.name for e in mod.enums} | {c.name for c in mod.constants}
    new: dict[str, str] = {}
    for name in sorted(names & _TAKEN.get(target, set())):
        made = f"{name}Class"
        while made in others:
            made += "_"
        new[name] = made
        others.add(made)
    if not new:
        return

    def ty(t: N.UIRType) -> N.UIRType:
        params = tuple(ty(p) for p in t.params)
        name = new.get(t.name, t.name) if t.kind == "struct" else t.name
        return t if params == t.params and name == t.name else replace(t, params=params, name=name)

    def value(v: Any) -> Any:
        return ty(v) if isinstance(v, N.UIRType) else [value(x) for x in v] if type(v) is list and any(isinstance(x, N.UIRType) for x in v) else v

    for node in walk([mod.structs, mod.functions, mod.main_body, mod.constants]):
        for key, v in list(vars(node).items()):
            if isinstance(v, (N.UIRType, list)) and (made := value(v)) is not v:
                setattr(node, key, made)
        for key in ("struct_name", "owner", "base"):
            if getattr(node, key, None) in new:
                setattr(node, key, new[getattr(node, key)])
        if isinstance(node, N.UIRStruct):
            old = node.name
            node.name = new.get(old, old)
            if node.name != old:
                for m in node.methods:
                    if m.is_ctor and m.name == old:
                        m.name = node.name
            if getattr(node, "bases", None):
                node.bases = type(node.bases)(new.get(b, b) for b in node.bases)
        elif isinstance(node, N.Var) and node.name in new:
            node.name = new[node.name]
