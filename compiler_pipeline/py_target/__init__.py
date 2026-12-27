"""Compiler-backed Python 3 -> all 7 targets (`umig py-migrate`) built over UIR + LIR.

Reuses ``universal_migrator.uir`` (frontend, Python library helpers, multi-file
linker) and ``compiler_pipeline.lir_emit`` (all 7 emitters), adding:
- CPython ``ast.parse`` / ``compile`` source validation gate (``source_error``)
- Modern Python AST desugaring (``match``/``case``, walrus ``:=``, ``set``,
  ``try``/``finally``, nested ``def``/local ``lambda``, ``Enum.value``, tuple
  returns on C/Java/C#, and pure-Python stdlib helpers)
- Standalone project scaffolding + real compiler build gates
- Optional live differential verification against CPython (``tested-only``)
"""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.routes import engine_route
from compiler_pipeline.routes.contract import RouteError
from universal_migrator.uir.pipeline import _finish, _reader, migrate_source
from universal_migrator.uir.python_project import link_python

from .desugar import desugar_python

TARGETS: tuple[str, ...] = ("c", "cpp", "java", "rust", "csharp", "javascript", "typescript")


def _lower(files: list[Path], target: str, library: bool, exports: list[str]) -> str:
    if len(files) == 1:
        text = desugar_python(files[0].read_text(encoding="utf-8-sig"), target=target)
        return migrate_source(text, "python", target, module_name=files[0].stem, include_main=not library, use_cache=False)
    with TemporaryDirectory(prefix="umig-py-link-") as tmp:
        root = Path(tmp)
        for file in files:
            (root / file.name).write_text(desugar_python(file.read_text(encoding="utf-8-sig"), target=target), encoding="utf-8")
        module = link_python(root, root / files[0].name, _reader(), exports or None)
        return _finish(module, target, include_main=not library, optimize=True, linked=True)


ROUTE = engine_route.EngineRoute(
    source="python",
    label="Python",
    schema="py-target-v1",
    frontend="CPython ast + py_target desugar + UIR + umig-lir-v1",
    check=engine_route.check_python,
    run_source=engine_route.run_python_source,
    lower=_lower,
    compare_stderr=True,
)


def migrate(sources, destination, *, target: str, **options) -> dict[str, object]:
    """Translate Python 3 source file(s) to any of the 7 target languages via UIR + LIR."""
    if target not in TARGETS:
        raise RouteError(f"unsupported target language: {target!r} (expected one of {', '.join(TARGETS)})")
    return engine_route.migrate(ROUTE, sources, destination, target=target, **options)


__all__ = ["ROUTE", "TARGETS", "RouteError", "desugar_python", "migrate"]
