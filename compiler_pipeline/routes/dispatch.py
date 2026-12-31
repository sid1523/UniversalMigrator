"""The one place that knows how each compiler-backed route wants to be called."""
from __future__ import annotations

from collections.abc import Sequence
import importlib
import shutil
from pathlib import Path

from . import CompilerRoute
from .contract import RouteError
from .includes import project_include_dirs

_BY_RUNS = frozenset({"compiler_pipeline.java_python", "compiler_pipeline.csharp_java"})  # take the runs to compare
_NO_BUILD = frozenset({"compiler_pipeline.java_python", "compiler_pipeline.ts_python"})  # Python output has no build
# When one of these refuses a program, the dynamic engine translates it with the source language's own behaviour.
_DYNAMIC_FALLBACK = frozenset({
    "compiler_pipeline.java_csharp",
    "compiler_pipeline.java_python",
    "compiler_pipeline.py_target",
    "compiler_pipeline.python_java",
    "compiler_pipeline.ts_python",
})
_BY_TARGET = frozenset({"compiler_pipeline.rust_c", "compiler_pipeline.py_target", "compiler_pipeline.dynamic", "compiler_pipeline.composed"})
_INCLUDE_DIRS = frozenset({
    "compiler_pipeline.c_python",
    "compiler_pipeline.cpp_csharp",
    "compiler_pipeline.routes.c_cpp",
})
_LIBRARY = frozenset({
    "compiler_pipeline.composed",
    "compiler_pipeline.dynamic",
    "compiler_pipeline.py_target",
    "compiler_pipeline.c_python",
    "compiler_pipeline.python_java",
    "compiler_pipeline.rust_java",
    "compiler_pipeline.cpp_csharp",
    "compiler_pipeline.routes.c_cpp",
})


def _dynamic(route: CompilerRoute, sources: Sequence[Path], out_dir: Path, fresh: bool, refused: Exception, **options: object) -> dict[str, object]:
    """The program that a typed route refused, from the engine that keeps the source language's values at run time."""
    dynamic = importlib.import_module("compiler_pipeline.dynamic")
    if fresh and Path(out_dir).is_dir():
        shutil.rmtree(out_dir)  # the report of the refusal
    try:
        report = dict(dynamic.migrate(sources, out_dir, target=route.target, **options))
    except RouteError as also:
        raise RouteError(str(refused), [f"the dynamic engine: {also}"]) from refused
    report["fallback_from"] = {"route": route.name, "reason": str(refused)[:2000]}
    report["tier"] = "dynamic"
    return report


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
        fresh = not Path(out_dir).exists()
        try:
            migration = module.migrate(sources, out_dir, **options)
        except module.JavaCSharpError as refused:
            if compare or {k for k, v in options.items() if v} - {"entry"}:
                raise
            return _dynamic(route, sources, out_dir, fresh, refused, library=library, build=build, entry=options.get("entry"))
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
    if route.module == "compiler_pipeline.composed":
        options["source"] = route.source
    if route.module in _LIBRARY:
        options["library"] = library
    found: list[Path] = []
    if route.module in _INCLUDE_DIRS:
        given = list(options.get("include_dirs") or ())  # type: ignore[call-overload]
        found = project_include_dirs(sources, given)
        if found:
            options["include_dirs"] = [*given, *found]
    fresh = not Path(out_dir).exists()
    try:
        report = dict(module.migrate(sources, out_dir, trusted=trusted, **options))
    except (RouteError, SyntaxError) as refused:
        if route.module not in _DYNAMIC_FALLBACK or compare or {k for k, v in options.items() if v} - {"build", "compare", "entry", "library", "target"}:
            raise
        report = _dynamic(route, sources, out_dir, fresh, refused, library=library, build=build, entry=options.get("entry"))
    report.setdefault("tier", route.tier)
    if found:
        report["include_dirs_found"] = [str(d) for d in found]
    return report
