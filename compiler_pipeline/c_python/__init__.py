"""Compiler-backed C11 -> Python 3 route (`umig c-python`) on the shared engine harness.

Reuses:
- ``compiler_pipeline.routes.engine_route`` (source check, build, compare, report, CLI)
- ``universal_migrator.uir`` C frontend (``c_cpp_fe.py``, ``c_rules.py``, ``pointers.py``)
- ``compiler_pipeline.lir_emit.python_emit`` (fixed-width integer helpers and Python emitter)
- ``compiler_pipeline.c_rust`` (read-only imports of ``Preprocessor``, ``_PRELUDE``,
  ``types``, and ``lower.walk`` for UB and platform checks)

Data model assumption:
- ``ASSUMED_LONG_BYTES = 8`` (LP64, matching ``universal_migrator/uir/frontends/c_cpp_fe.py``).
- On LLP64 hosts where ``gcc`` reports ``sizeof(long) == 4`` (e.g. Windows x64),
  uses of platform-dependent ``long`` (non-``long long``) are refused with a
  ``file:line`` reason rather than silently widening to 64 bits.
"""
from __future__ import annotations

from pathlib import Path

from compiler_pipeline.routes import engine_route
from compiler_pipeline.routes.contract import RouteError
from universal_migrator.uir.closure import prune_to_exports
from universal_migrator.uir.frontends import parse_to_uir
from universal_migrator.uir.pipeline import _finish, _reader, _select_exports, merge_modules

from .checks import (
    ASSUMED_LONG_BYTES,
    check_c_gcc,
    check_source_files,
    format_frontend_label,
    format_refusal,
    host_sizeof_long,
)


def _lower(files: list[Path], target: str, library: bool, exports: list[str]) -> str:
    # Run pair-specific UB and LP64/LLP64 checks with real file:line diagnostics first.
    check_source_files(files)
    units = [f for f in files if f.suffix.lower() not in (".h", ".hh", ".hpp", ".hxx")]
    inc = list(dict.fromkeys(f.parent for f in files))
    read = _reader()
    try:
        if len(units) == 1 and not exports:
            mod = parse_to_uir(
                read(units[0]),
                "c",
                module_name=units[0].stem,
                include_dirs=inc,
                current_file=units[0],
                read_include=read,
            )
        else:
            mods = []
            for unit in units:
                m = parse_to_uir(
                    read(unit),
                    "c",
                    module_name=unit.stem,
                    include_dirs=inc,
                    current_file=unit,
                    read_include=read,
                )
                m.source_files.append(unit.as_posix())
                mods.append(m)
            mod = merge_modules(mods, files[0].stem, "c")
            if exports:
                mod = _select_exports(mod, exports) if library else prune_to_exports(mod, exports)
        mod.allow_func_ptrs = True
        return _finish(mod, target, include_main=not library, optimize=True)
    except (ValueError, SyntaxError, RuntimeError) as exc:
        raise ValueError(format_refusal(str(exc), files)) from exc


ROUTE = engine_route.EngineRoute(
    source="c",
    label="C",
    schema="c-python-v1",
    frontend=format_frontend_label(),
    check=check_c_gcc,
    run_source=engine_route.run_c_source,
    lower=_lower,
    compare_stderr=False,
)


def migrate(sources, destination, **options) -> dict[str, object]:
    """Translate C11 source file(s) to standalone Python 3 via UIR + LIR."""
    return engine_route.migrate(ROUTE, sources, destination, target="python", **options)


__all__ = [
    "ASSUMED_LONG_BYTES",
    "ROUTE",
    "RouteError",
    "host_sizeof_long",
    "migrate",
]
