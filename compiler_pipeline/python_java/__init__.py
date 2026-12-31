"""Compiler-backed Python 3 -> Java 17 route (`umig python-java`).

Thin route over ``compiler_pipeline.routes.engine_route`` reusing
``compiler_pipeline.py_target`` (AST desugaring and UIR+LIR lowering) and
``compiler_pipeline.lir_emit.java_emit.JavaEmitter`` so ``umig python-java`` and
``umig py-migrate --to java`` share one implementation.
"""
from __future__ import annotations

from functools import partial
from pathlib import Path

from compiler_pipeline.py_target import ROUTE as _PY_ROUTE
from compiler_pipeline.routes import engine_route
from compiler_pipeline.routes.contract import RouteError

from .diagnostics import annotate_refusal


def _lower(files: list[Path], target: str, library: bool, exports: list[str]) -> str:
    try:
        assert _PY_ROUTE.lower is not None
        return _PY_ROUTE.lower(files, target, library, exports)
    except (ValueError, SyntaxError, RuntimeError) as exc:
        raise ValueError(annotate_refusal(str(exc), files)) from exc


ROUTE = engine_route.EngineRoute(
    source="python",
    label="Python",
    schema="python-java-v1",
    frontend=_PY_ROUTE.frontend,
    check=_PY_ROUTE.check,
    run_source=_PY_ROUTE.run_source,
    lower=_lower,
    compare_stderr=_PY_ROUTE.compare_stderr,
)

migrate = partial(engine_route.migrate, ROUTE, target="java")

__all__ = ["ROUTE", "RouteError", "migrate"]
