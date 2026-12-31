"""Compatibility facade delegating all target emission to compiler_pipeline.lir_emit."""
from __future__ import annotations

from compiler_pipeline.lir import contract_for_language, from_uir, lower_lir_for_target
from compiler_pipeline.lir_emit import EMITTERS, emit_lir
from universal_migrator.uir.nodes import UIRModule
from universal_migrator.uir.typecheck import infer_types


def emit_target(mod: UIRModule, target: str, *, include_main: bool = True, _infer: bool = True) -> str:
    """Lower a UIRModule into umig-lir-v1 and emit target source code directly from LIR."""
    if target not in EMITTERS:
        raise ValueError(f"Unsupported target language: {target}")
    if _infer:
        infer_types(mod)
    from compiler_pipeline.lir_emit import _check_target_constraints
    from universal_migrator.uir.sharing import settle_sharing
    settle_sharing(mod, target)
    _check_target_constraints(mod, target)
    src_lir = from_uir(mod, source_contract=contract_for_language(mod.source_lang))
    tgt_lir = lower_lir_for_target(src_lir, contract_for_language(target))
    code = emit_lir(tgt_lir, target, include_main=include_main)
    mod.resolutions[:] = tgt_lir.get("module_flags", {}).get("resolutions", mod.resolutions)
    return code


__all__ = ["EMITTERS", "emit_lir", "emit_target"]
