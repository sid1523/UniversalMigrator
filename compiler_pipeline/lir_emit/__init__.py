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


def _check_target_constraints(structured, target: str) -> None:
    from universal_migrator.uir.contracts import validate_lowering
    from universal_migrator.uir.nodes import TryCatch
    from universal_migrator.uir.typecheck import _iter_stmts

    if target in ("c", "rust"):
        bodies = [structured.main_body, *(f.body for f in structured.functions)]
        for struct in structured.structs:
            bodies.extend(m.body for m in [*struct.methods, *struct.static_methods])
        if any(isinstance(st, TryCatch) for body in bodies for st in _iter_stmts(body)):
            raise ValueError(f"unsupported exception handling for {target}")
    validate_lowering(structured, target)


def emit_lir(lir_mod: dict[str, Any], target: str, *, include_main: bool = True) -> str:
    """Validate a umig-lir-v1 module and emit target source code directly from LIR."""
    if target not in EMITTERS:
        raise ValueError(f"Unsupported target language: {target}")
    validate_lir_module(lir_mod)
    structured = lir_to_structured(lir_mod)
    if target != "python":   # Python's names belong to the whole function
        shared = {c.name for c in structured.constants}
        checked = structured.source_lang in ("java", "csharp", "rust", "javascript", "typescript")
        for fn in [*structured.functions, *(m for s in structured.structs for m in [*s.methods, *s.static_methods])]:
            scope_declarations(fn.body, shared | {p.name for p in fn.params}, target, checked)
        scope_declarations(structured.main_body, shared, target, checked)
    _check_target_constraints(structured, target)
    emitter = EMITTERS[target]()
    emitter.prepare(structured, include_main)
    flags = lir_mod.setdefault("module_flags", {})
    flags["resolutions"] = list(structured.resolutions)
    return emitter.emit(structured, include_main=include_main)


__all__ = ["EMITTERS", "emit_lir", "lir_to_structured"]
