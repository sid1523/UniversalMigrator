"""Compiler-backed Python 3 -> all 7 targets (`umig py-migrate`).

Dispatches ``rust``, ``cpp``, ``javascript``, and ``typescript`` to the direct
whole-program type-inference route (``compiler_pipeline.py_direct``,
``tier="direct-compiler"``) by default. Pass ``fallback="uir"`` (or
``--fallback uir``) for multi-file Python linking or opt-in UIR fallback.
Targets ``c``, ``csharp``, and ``java`` stay on the shared UIR + LIR engine.
"""
from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline import py_direct
from compiler_pipeline.routes import engine_route
from compiler_pipeline.routes.contract import RouteError
from universal_migrator.uir.pipeline import _finish, _reader, migrate_source
from universal_migrator.uir.python_project import link_python

from .desugar import desugar_python

TARGETS: tuple[str, ...] = ("c", "cpp", "java", "rust", "csharp", "javascript", "typescript")
DIRECT_TARGETS: tuple[str, ...] = py_direct.TARGETS


def _import_root(files: list[Path]) -> Path:
    """The directory that absolute imports of ``files`` start from: the one above their outermost packages."""
    tops = set()
    for file in files:
        top = file.parent
        while (top / "__init__.py").is_file():
            top = top.parent
        tops.add(top)
    return tops.pop() if len(tops) == 1 else Path(os.path.commonpath([str(t) for t in tops]))


def _lower(files: list[Path], target: str, library: bool, exports: list[str]) -> str:
    if len(files) == 1:
        text = desugar_python(files[0].read_text(encoding="utf-8-sig"), target=target)
        return migrate_source(text, "python", target, module_name=files[0].stem, include_main=not library, use_cache=False)
    base = _import_root(files)
    with TemporaryDirectory(prefix="umig-py-link-") as tmp:
        root = Path(tmp).resolve()
        copies = [root / file.relative_to(base) for file in files]
        for file, copy in zip(files, copies):
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_text(desugar_python(file.read_text(encoding="utf-8-sig"), target=target), encoding="utf-8")
        # A program is its entry and what that imports; a library is every file that was given.
        module = link_python(root, copies[0], _reader(), exports or None, also=copies[1:] if library and not exports else ())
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


def migrate(sources, destination, *, target: str, fallback: str = "none", **options) -> dict[str, object]:
    """Translate Python 3 source file(s) to any of the 7 target languages."""
    if target not in TARGETS:
        raise RouteError(f"unsupported target language: {target!r} (expected one of {', '.join(TARGETS)})")
    if fallback not in ("none", "uir"):
        raise RouteError(f"unsupported fallback mode: {fallback!r} (expected 'none' or 'uir')")
    src_list = list(sources)
    if target in DIRECT_TARGETS and len(src_list) == 1 and fallback != "uir":
        try:
            return py_direct.migrate(src_list, destination, target=target, **options)
        except RouteError:
            raise
    if target in DIRECT_TARGETS and fallback == "uir":
        return engine_route.migrate(ROUTE, src_list, destination, target=target, **options)
    if target in DIRECT_TARGETS and len(src_list) > 1:
        return engine_route.migrate(ROUTE, src_list, destination, target=target, **options)
    return engine_route.migrate(ROUTE, src_list, destination, target=target, **options)


__all__ = ["DIRECT_TARGETS", "ROUTE", "TARGETS", "RouteError", "desugar_python", "migrate"]
