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
from compiler_pipeline.lir_emit.structure import lir_to_structured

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
        for value in values:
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
    _check_target_constraints(structured, target)
    emitter = EMITTERS[target]()
    emitter.prepare(structured, include_main)
    flags = lir_mod.setdefault("module_flags", {})
    flags["resolutions"] = list(structured.resolutions)
    return emitter.emit(structured, include_main=include_main)


__all__ = ["EMITTERS", "emit_lir", "lir_to_structured"]
