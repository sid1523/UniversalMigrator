"""Direct target emitters consuming canonical umig-lir-v1 modules (all 8 languages)."""
from __future__ import annotations

from typing import Any

from compiler_pipeline.lir import validate_lir_module
from compiler_pipeline.lir_emit.c_emit import CEmitter
from compiler_pipeline.lir_emit.cpp_emit import CppEmitter
from compiler_pipeline.lir_emit.csharp_emit import CSharpEmitter
from compiler_pipeline.lir_emit.ecma_emit import JavaScriptEmitter, TypeScriptEmitter
from compiler_pipeline.lir_emit.java_emit import JavaEmitter
from compiler_pipeline.lir_emit.python_emit import PythonEmitter
from compiler_pipeline.lir_emit.rust_emit import RustEmitter
from compiler_pipeline.lir_emit.structure import lir_to_structured, scope_declarations

EMITTERS = {
    "python": PythonEmitter,
    "c": CEmitter,
    "cpp": CppEmitter,
    "java": JavaEmitter,
    "rust": RustEmitter,
    "csharp": CSharpEmitter,
    "javascript": JavaScriptEmitter,
    "typescript": TypeScriptEmitter,
}


def _handed_over(structured) -> set[int]:
    """The uses of a temporary that gives up a new list or map, which nothing else can then change."""
    from universal_migrator.uir.closed import walk
    from universal_migrator.uir.nodes import Assign, Call, Decl, DictLit, ListLit, Return, Var

    held: dict[str, dict[str, list]] = {}
    for func in structured.functions:
        names = held.setdefault(func.name, {})
        for node in walk(func.body):
            if isinstance(node, Decl) and node.init is not None:
                names.setdefault(node.name, []).append(node.init)
            elif isinstance(node, Assign) and isinstance(node.target, Var):
                names.setdefault(node.target.name, []).append(node.value)
        for param in func.params:
            names.setdefault(param.name, []).append(None)
        names[""] = [node.value for node in walk(func.body) if isinstance(node, Return)]

    def fresh(func: str, value, seen: frozenset) -> bool:
        if isinstance(value, (ListLit, DictLit)):
            return True
        if isinstance(value, Call):
            func, name = value.callee, ""
        elif isinstance(value, Var):
            name = value.name
        else:
            return False
        values = held.get(func, {}).get(name)
        return bool(values) and (func, name) not in seen and all(fresh(func, v, seen | {(func, name)}) for v in values)

    found: set[int] = set()
    for body in [structured.main_body, *(f.body for f in structured.functions)]:
        nodes = list(walk(body))
        made = {n.name for n in nodes if isinstance(n, Decl) and n.name.startswith("_ssa_") and isinstance(n.init, Call) and fresh("", n.init, frozenset())}
        uses: dict[str, list] = {}
        for node in nodes:
            if isinstance(node, Var) and node.name in made:
                uses.setdefault(node.name, []).append(node)
        found.update(id(at[0]) for at in uses.values() if len(at) == 1)
    return found


def _check_target_constraints(structured, target: str) -> None:
    from universal_migrator.uir.contracts import validate_lowering
    from universal_migrator.uir.nodes import Assign, Decl, TryCatch, Var
    from universal_migrator.uir.typecheck import _iter_stmts

    if target in ("c", "cpp", "rust"):
        values = [c.value for c in structured.constants]
        bodies = [structured.main_body, *(f.body for f in structured.functions)]
        for struct in structured.structs:
            bodies.extend(m.body for m in [*struct.methods, *struct.static_methods])
        for body in bodies:
            for st in _iter_stmts(body):
                if isinstance(st, TryCatch) and target in ("c", "rust"):
                    raise ValueError(f"unsupported exception handling for {target}")
                if isinstance(st, Decl):
                    values.append(st.init)
                elif isinstance(st, Assign) and isinstance(st.target, Var):
                    values.append(st.value)
        moved = _handed_over(structured)
        for value in values:
            if id(value) in moved:
                continue
            if (structured.source_lang in ("python", "javascript", "typescript")
                    and isinstance(value, Var) and value.ty.kind in ("list", "dict", "struct")):
                raise ValueError(f"unsupported mutable alias of {value.name} for {target}")
    validate_lowering(structured, target)


def emit_lir(lir_mod: dict[str, Any], target: str, *, include_main: bool = True) -> str:
    """Validate a umig-lir-v1 module and emit target source code directly from LIR."""
    if target not in EMITTERS:
        raise ValueError(f"Unsupported target language: {target}")
    validate_lir_module(lir_mod)
    structured = lir_to_structured(lir_mod)
    if target != "python":   # Python's names belong to the whole function
        shared = {c.name for c in structured.constants}
        for fn in [*structured.functions, *(m for s in structured.structs for m in [*s.methods, *s.static_methods])]:
            scope_declarations(fn.body, shared | {p.name for p in fn.params}, target)
        scope_declarations(structured.main_body, shared, target)
    _check_target_constraints(structured, target)
    emitter = EMITTERS[target]()
    emitter.prepare(structured, include_main)
    flags = lir_mod.setdefault("module_flags", {})
    flags["resolutions"] = list(structured.resolutions)
    return emitter.emit(structured, include_main=include_main)


__all__ = ["EMITTERS", "emit_lir", "lir_to_structured"]
