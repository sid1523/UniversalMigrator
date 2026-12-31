"""Static, entry-driven Python linking. No importing or execution of project code."""
from __future__ import annotations

import ast
import builtins
from pathlib import Path
from typing import Callable, Sequence

from universal_migrator.uir.binding import nearby_names
from universal_migrator.uir.frontends.comprehensions import expand
from universal_migrator.uir.frontends.python_fe import PythonFrontend
from universal_migrator.uir.nodes import UIRModule


class _Bindings(ast.NodeTransformer):
    """Rewrite module globals, respecting function-local shadowing."""

    def __init__(self, names: dict[str, str], modules: dict[str, dict[str, str]], path: Path, frontend: PythonFrontend):
        self.names = names
        self.modules = modules
        self.path = path
        self.frontend = frontend
        self.locals: set[str] = set()

    def visit_Name(self, node: ast.Name):
        if node.id not in self.locals:
            if node.id in self.modules:
                raise ValueError(f"{self.path}:{node.lineno}: module used as a value: {node.id}")
            target = self.names.get(node.id, node.id)
            if "." in target:
                module, member = target.split(".", 1)
                return ast.copy_location(ast.Attribute(ast.Name(module, ast.Load()), member, ast.Load()), node)
            node.id = target
        return node

    def visit_Call(self, node: ast.Call):
        # Preserve the original lexical scope for unresolved direct calls.
        fn = node.func
        if (isinstance(fn, ast.Name) and fn.id not in self.locals and fn.id not in self.names
                and fn.id not in vars(builtins)):
            self.frontend.call_scopes[node] = (self.names, self.locals, str(self.path))
        elif isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
            prefix = fn.value.id
            if prefix in self.modules and prefix not in self.locals and fn.attr not in self.modules[prefix]:
                self.frontend.call_scopes[node] = (self.modules[prefix], set(), f"{self.path} ({prefix})")
                node.args = [self.visit(arg) for arg in node.args]
                node.keywords = [self.visit(kw) for kw in node.keywords]
                return node
        return self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute):
        parts = [node.attr]
        value = node.value
        while isinstance(value, ast.Attribute):
            parts.append(value.attr)
            value = value.value
        if isinstance(value, ast.Name) and value.id not in self.locals:
            prefix = ".".join((value.id, *reversed(parts[1:])))
            if prefix in self.modules:
                mapped = self.modules[prefix].get(node.attr)
                if not mapped or not isinstance(node.ctx, ast.Load):
                    raise ValueError(f"{self.path}:{node.lineno}: unresolved module member {prefix}.{node.attr}")
                return ast.copy_location(ast.Name(mapped, ast.Load()), node)
        return self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef):
        if not self.locals:
            node.name = self.names.get(node.name, node.name)
        self.visit(node.args)
        if node.returns:
            node.returns = self.visit(node.returns)
        previous = self.locals
        self.locals = {a.arg for a in ast.walk(node.args) if isinstance(a, ast.arg)}
        for stmt in node.body:
            self.locals.update(n.id for n in ast.walk(stmt) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store))
        node.body = [self.visit(stmt) for stmt in node.body]
        self.locals = previous
        return node

    def visit_ClassDef(self, node: ast.ClassDef):
        node.name = self.names.get(node.name, node.name)
        node.bases = [self.visit(b) for b in node.bases]
        # Method and field names belong to the class, not the module.
        self.locals = {"__class__"} | {n.name for n in node.body if isinstance(n, ast.FunctionDef)}
        self.locals.update(t.id for item in node.body if isinstance(item, (ast.AnnAssign, ast.Assign))
                           for t in ast.iter_child_nodes(item) if isinstance(t, ast.Name) and isinstance(t.ctx, ast.Store))
        node.body = [self.visit(stmt) for stmt in node.body]
        self.locals = set()
        return node


def _library_slice(tree: ast.Module, exports: list[str]) -> list[ast.stmt]:
    """Select top-level definitions before lowering any unused CLI or optional imports.

    This is an explicit library extraction, so top-level execution is excluded. Keep
    conservative references (including annotations and defaults) for each definition.
    """
    definitions: dict[str, list[ast.stmt]] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            definitions.setdefault(node.name, []).append(node)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name):
                    definitions.setdefault(target.id, []).append(node)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                definitions.setdefault(alias.asname or alias.name.split(".")[0], []).append(node)
    needed = {item.split(".")[0] for item in exports}
    missing = needed.difference(definitions)
    if missing:
        raise ValueError(f"missing export: {', '.join(sorted(missing))}")
    selected: set[ast.stmt] = set()
    while needed:
        key = needed.pop()
        for node in definitions.get(key, ()):
            if node not in selected:
                selected.add(node)
                for ref in ast.walk(node):
                    if isinstance(ref, ast.Name) and isinstance(ref.ctx, ast.Load):
                        needed.add(ref.id)
                    elif isinstance(ref, ast.Call) and isinstance(ref.func, ast.Name) and ref.func.id not in vars(builtins):
                        # Keep candidates until parameter and type evidence is available.
                        needed.update(nearby_names(ref.func.id, definitions))
    return [node for node in tree.body if node in selected]


def link_python(root: Path, entry: Path, read: Callable[[Path], str], exports: list[str] | None = None, *, console=False,
                also: Sequence[Path] = ()) -> UIRModule:
    """Load an acyclic package closure in dependency order, retaining source locations.

    ``also`` names further modules of a library whose definitions belong to the output even if ``entry`` does not import them.
    """
    complete: dict[Path, dict[str, str]] = {}
    visiting: list[Path] = []
    public = frozenset(also)
    linked: list[ast.stmt] = []
    names_in_use: set[str] = set()
    deferred: list[tuple[Path, list[ast.stmt], dict[str, str], dict[str, dict[str, str]]]] = []

    def locate(base: Path) -> Path | None:
        module, package = base.with_suffix(".py"), base / "__init__.py"
        if module.is_file() and package.is_file():
            raise ValueError(f"ambiguous module and package: {base}")
        return package if package.is_file() else module if module.is_file() else None

    def load(path: Path) -> dict[str, str]:
        if path in complete:
            return complete[path]
        if path in visiting:
            raise ValueError("cyclic import: " + " -> ".join(p.relative_to(root).as_posix() for p in [*visiting, path]))
        if len(visiting) >= 128:
            raise ValueError("import depth exceeds 128")
        visiting.append(path)
        rel = path.relative_to(root)
        tree = expand(ast.parse(read(path), filename=str(rel)))
        if path == entry and exports:
            tree.body = _library_slice(tree, exports)
        used_elsewhere = set(names_in_use)
        names_in_use.update(n.id for n in ast.walk(tree) if isinstance(n, ast.Name))
        names_in_use.update(n.arg for n in ast.walk(tree) if isinstance(n, ast.arg))
        names: dict[str, str] = {}
        modules: dict[str, dict[str, str]] = {}
        body: list[ast.stmt] = []
        for parent in reversed(rel.parents):
            init = root / parent / "__init__.py"
            if parent.parts and init.is_file() and init not in visiting:
                load(init)
        for node in tree.body:
            if isinstance(node, ast.If) and PythonFrontend._is_main_guard(node):
                body.extend(node.body if path == entry and not console else node.orelse)
                continue
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                body.append(node)
                continue
            for item in node.names:
                if item.name == "*":
                    raise ValueError(f"{rel}:{node.lineno}: wildcard import is unsupported")
                alias = item.asname or item.name
                is_from = isinstance(node, ast.ImportFrom)
                package = (node.module or "") if is_from else item.name
                level = node.level if is_from else 0
                if level > len(rel.parts) - 1:
                    raise ValueError(f"{rel}:{node.lineno}: relative import beyond project root")
                base = path.parents[level - 1] if level else root
                base = base.joinpath(*package.split(".")) if package else base
                dependency = locate(base) if package else None
                if not dependency and not level and package in ("__future__", "math", "typing", "sys"):
                    # Global import aliases would leak across merged modules. Resolve them here.
                    if package in ("math", "sys"):
                        names[alias] = package if not is_from else package + "." + item.name
                    continue
                if not dependency and not level and is_from and package == "dataclasses" and item.name in ("dataclass", "field"):
                    names[alias] = item.name
                    continue
                if is_from:
                    bindings = load(dependency) if dependency and dependency not in visiting else {}
                    if item.name in bindings:
                        names[alias] = bindings[item.name]
                        continue
                    if base.is_dir() and (child := locate(base / item.name)):
                        modules[alias] = load(child)
                        continue
                elif dependency:
                    modules[alias] = load(dependency)
                    continue
                raise ValueError(f"{rel}:{node.lineno}: unresolved import {ast.unparse(node)}")

        for stmt in body:
            for n in ast.walk(stmt):
                if isinstance(n, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal)):
                    raise ValueError(f"{rel}:{n.lineno}: unsupported nested {type(n).__name__}")
            if isinstance(stmt, (ast.FunctionDef, ast.ClassDef)):
                key = stmt.name
            elif isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                key = stmt.targets[0].id
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                key = stmt.target.id
            else:
                if (path != entry or console) and not (isinstance(stmt, ast.Pass) or (
                    isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str)
                )):
                    raise ValueError(f"{rel}:{stmt.lineno}: unsupported import-time statement {type(stmt).__name__}")
                continue
            if key in names or key in modules:
                if path == entry and isinstance(stmt, (ast.Assign, ast.AnnAssign)) and names.get(key) == key:
                    continue
                raise ValueError(f"{rel}:{stmt.lineno}: duplicate binding {key}")
            if path == entry or path in public and key not in used_elsewhere and not any(key in done.values() for done in complete.values()):
                names[key] = key
            else:
                candidate = f"um_m{len(complete)}_{key}"
                while candidate in names_in_use:
                    candidate += "_"
                names_in_use.add(candidate)
                names[key] = candidate
        visiting.pop()
        complete[path] = names
        deferred.append((rel, body, names, modules))
        return names

    load(entry)
    for path in also:
        load(path)
    frontend = PythonFrontend("", entry.stem)
    frontend.linked = True
    for rel, body, names, modules in deferred:
        rewrite = _Bindings(names, modules, rel, frontend)
        linked.extend(rewrite.visit(stmt) for stmt in body)
    frontend.imported_aliases["math"] = "math"
    frontend.tree = ast.Module(body=linked, type_ignores=[])
    result = frontend.parse()
    for decl in [*result.functions, *result.constants, *result.structs]:
        if not any(decl.name in complete[path].values() for path in (entry, *also)):
            decl.is_public = False
    result.source_files = [path.as_posix() for path in complete]
    return result
