"""The one place that knows how each compiler-backed route wants to be called."""
from __future__ import annotations

from collections.abc import Sequence
import importlib
from pathlib import Path

from . import CompilerRoute
from .includes import project_include_dirs

_BY_RUNS = frozenset({"compiler_pipeline.java_python", "compiler_pipeline.csharp_java"})  # take the runs to compare
_NO_BUILD = frozenset({"compiler_pipeline.java_python", "compiler_pipeline.ts_python"})  # Python output has no build
_BY_TARGET = frozenset({"compiler_pipeline.rust_c", "compiler_pipeline.py_target"})
_INCLUDE_DIRS = frozenset({
    "compiler_pipeline.c_python",
    "compiler_pipeline.cpp_csharp",
    "compiler_pipeline.routes.c_cpp",
})
_LIBRARY = frozenset({
    "compiler_pipeline.py_target",
    "compiler_pipeline.c_python",
    "compiler_pipeline.python_java",
    "compiler_pipeline.rust_java",
    "compiler_pipeline.cpp_csharp",
    "compiler_pipeline.routes.c_cpp",
})


def invoke_route(
    route: CompilerRoute,
    sources: Sequence[Path],
    out_dir: Path,
    *,
    build: bool = True,
    compare: bool = False,
    trusted: bool = False,
    library: bool = False,
    **options: object,
) -> dict[str, object]:
    """Run one registered route and return its report. ``options`` go to the route unchanged."""
    module = importlib.import_module(route.module)
    if route.module == "compiler_pipeline.java_csharp":
        migration = module.migrate(sources, out_dir, **options)
        binary = str(module.build(migration, library=library)) if build else None
        return {
            "schema": route.schema,
            "status": "compiled" if build else "generated",
            "source_language": route.source,
            "target_language": route.target,
            "frontend": route.frontend,
            "tier": route.tier,
            "files": list(migration.report.get("files", [])),
            "traps": dict(migration.report.get("traps", {})),
            "errors": [],
            "binary": binary,
            "proof": False,
        }
    if route.module in _BY_RUNS:
        options.setdefault("compare_runs", [{"args": [], "stdin": b""}] if compare else ())
    else:
        options["compare"] = compare
    if route.module not in _NO_BUILD:
        options["build"] = build
    if route.module in _BY_TARGET:
        options["target"] = route.target
    if route.module in _LIBRARY:
        options["library"] = library
    found: list[Path] = []
    if route.module in _INCLUDE_DIRS:
        given = list(options.get("include_dirs") or ())  # type: ignore[call-overload]
        found = project_include_dirs(sources, given)
        if found:
            options["include_dirs"] = [*given, *found]
    report = dict(module.migrate(sources, out_dir, trusted=trusted, **options))
    report.setdefault("tier", route.tier)
    if found:
        report["include_dirs_found"] = [str(d) for d in found]
    return report
