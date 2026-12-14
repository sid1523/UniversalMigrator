"""Bind direct calls in same-package static utility classes and local Rust modules."""
from __future__ import annotations

from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import Callable

from universal_migrator.uir import nodes as ir
from universal_migrator.uir.frontends import parse_to_uir
from universal_migrator.uir.frontends.brace_tokens import tokenize


def _declarations(text: str, lang: str, path: Path) -> tuple[str, str, set[str]]:
    tokens = tokenize(text, lang=lang)
    classes = []
    package = ""
    modules = set()
    for i, tok in enumerate(tokens[:-1]):
        if tok.kind != "IDENT":
            continue
        if lang == "rust":
            if tok.text == "mod":
                if tokens[i+1].kind != "IDENT" or tokens[i+2].text != ";":
                    raise ValueError(f"{path}:{tok.line}: expected an external Rust module")
                modules.add(tokens[i+1].text)
            if tok.text == "use" and tokens[i+1].text != "std":
                raise ValueError(f"{path}:{tok.line}: use qualified module::function calls")
        elif tok.text == "class" and tokens[i+1].kind == "IDENT":
            classes.append(tokens[i+1].text)
        elif tok.text == ("namespace" if lang == "csharp" else "package"):
            j = i + 1
            while j < len(tokens) and tokens[j].text not in ("{", ";"):
                j += 1
            package = "".join(t.text for t in tokens[i+1:j])
    if lang != "rust" and len(classes) != 1:
        raise ValueError(f"{path}: project mode requires one static utility class per file")
    return package, classes[0] if classes else path.stem, modules


def link_static(entry: Path, lang: str, read: Callable[[Path], str]) -> ir.UIRModule:
    """Flatten an entry's calls, preserving local recursion and qualifying helper names."""
    linked = ir.UIRModule(entry.stem, lang)
    loaded: dict[Path, dict[str, str]] = {}
    package = None
    allocated: set[str] = set()

    def load(path: Path, owner: str | None = None, depth: int = 0) -> dict[str, str]:
        nonlocal package
        if path in loaded:
            return loaded[path]
        if depth >= 128:
            raise ValueError("static module depth exceeds 128")
        text = read(path)
        namespace, class_name, modules = _declarations(text, lang, path)
        if package is None:
            package = namespace
        if package != namespace or (lang != "rust" and owner and owner != class_name):
            raise ValueError(f"{path}: unexpected package or class name")
        mod = parse_to_uir(text, lang, module_name=path.stem, current_file=path)
        if path != entry and mod.main_body:
            raise ValueError(f"{path}: multiple executable entry points")
        if mod.enums or any(s.fields or s.methods or s.base for s in mod.structs):
            raise ValueError(f"{path}: project mode only supports static functions and constants")
        names = {}
        for item in [*mod.functions, *mod.constants]:
            if item.name in names:
                raise ValueError(f"{path}: ambiguous overloaded symbol {item.name}")
            candidate = item.name if path == entry else f"um_m{len(loaded)}_{item.name}"
            while candidate in allocated:
                candidate += "_"
            allocated.add(candidate)
            names[item.name] = candidate
            item.name = candidate
            item.is_public = path == entry
        loaded[path] = names
        local_symbols = set()

        def resolve(module: str, member: str) -> str:
            if module == class_name or (lang == "rust" and module == "self"):
                available = names
            else:
                if not module.isidentifier():
                    raise ValueError(f"{path}: invalid module name {module}")
                if lang == "rust":
                    if module not in modules:
                        raise ValueError(f"{path}: missing mod {module}")
                    folder = path.parent if path == entry or path.name == "mod.rs" else path.with_suffix("")
                    options = [folder / (module + ".rs"), folder / module / "mod.rs"]
                else:
                    options = [path.with_name(module + path.suffix)]
                matches = [p for p in options if p.is_file()]
                if len(matches) != 1:
                    raise ValueError(f"{path}: missing or ambiguous module {module}")
                available = load(matches[0], module, depth + 1)
            if member not in available:
                raise ValueError(f"{path}: missing symbol {module}.{member}")
            return available[member]

        def rewrite(node):
            if isinstance(node, list):
                return [rewrite(n) for n in node]
            if isinstance(node, tuple):
                return tuple(rewrite(n) for n in node)
            if isinstance(node, ir.StaticCall):
                return ir.Call(resolve(node.owner, node.method), rewrite(node.args))
            if isinstance(node, (ir.MethodCall, ir.FieldAccess)) and isinstance(node.receiver, ir.Var):
                owner = node.receiver.name
                if owner not in local_symbols and owner not in names:
                    if isinstance(node, ir.MethodCall):
                        return ir.Call(resolve(owner, node.method), rewrite(node.args))
                    return ir.Var(resolve(owner, node.field_name))
            if isinstance(node, ir.Call):
                if node.callee not in names:
                    raise ValueError(f"{path}: unresolved call {node.callee}")
                node.callee = names[node.callee]
            elif isinstance(node, ir.Var) and node.name not in local_symbols:
                node.name = names.get(node.name, node.name)
            if is_dataclass(node) and not isinstance(node, ir.UIRType):
                for field in fields(node):
                    value = getattr(node, field.name)
                    if isinstance(value, (list, tuple, ir.UIRExpr, ir.UIRStmt)):
                        setattr(node, field.name, rewrite(value))
            return node

        def bind(body, params):
            from universal_migrator.uir.typecheck import _iter_stmts
            local_symbols.clear()
            local_symbols.update(p.name for p in params)
            for stmt in _iter_stmts(body):
                if isinstance(stmt, ir.Decl):
                    local_symbols.add(stmt.name)
                elif isinstance(stmt, (ir.ForRange, ir.ForEach)):
                    local_symbols.add(stmt.var)
            return rewrite(body)

        for constant in mod.constants:
            constant.value = rewrite(constant.value)
        for fn in mod.functions:
            fn.body = bind(fn.body, fn.params)
        linked.main_body.extend(bind(mod.main_body, []))
        linked.functions.extend(mod.functions)
        linked.constants.extend(mod.constants)
        linked.source_files.append(path.as_posix())
        linked.uses_cli |= mod.uses_cli
        linked.uses_files |= mod.uses_files
        linked.uses_math |= mod.uses_math
        return names

    load(entry)
    return linked
