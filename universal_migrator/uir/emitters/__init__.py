"""Target emitters for Universal IR."""
from __future__ import annotations

from universal_migrator.uir.emitters.c_emit import CEmitter
from universal_migrator.uir.emitters.cpp_emit import CppEmitter
from universal_migrator.uir.emitters.csharp_emit import CSharpEmitter
from universal_migrator.uir.emitters.ecma_emit import JavaScriptEmitter, TypeScriptEmitter
from universal_migrator.uir.emitters.java_emit import JavaEmitter
from universal_migrator.uir.emitters.python_emit import PythonEmitter
from universal_migrator.uir.emitters.rust_emit import RustEmitter
from universal_migrator.uir.nodes import Assign, Decl, TryCatch, UIRModule, Var
from universal_migrator.uir.typecheck import _iter_stmts, infer_types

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


def emit_target(mod: UIRModule, target: str, *, include_main: bool = True, _infer: bool = True) -> str:
    if target not in EMITTERS:
        raise ValueError(f"Unsupported target language: {target}")
    if _infer:
        infer_types(mod)
    if target in ("c", "cpp", "rust"):
        # These targets currently copy or reconstruct containers. Emitting an
        # alias as a copy silently loses mutations through the second binding.
        values = [c.value for c in mod.constants]
        bodies = [mod.main_body, *(f.body for f in mod.functions)]
        for struct in mod.structs:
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
            if (mod.source_lang in ("python", "javascript", "typescript")
                    and isinstance(value, Var) and value.ty.kind in ("list", "dict", "struct")):
                raise ValueError(f"unsupported mutable alias of {value.name} for {target}")
    from universal_migrator.uir.contracts import validate_lowering
    validate_lowering(mod, target)
    emitter = EMITTERS[target]()
    emitter.prepare(mod, include_main)
    return emitter.emit(mod, include_main=include_main)


__all__ = ["EMITTERS", "emit_target"]
