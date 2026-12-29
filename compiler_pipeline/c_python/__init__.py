"""Compiler-backed C11 -> Python 3 route (`umig c-python`) on the shared engine harness.

Reuses:
- ``compiler_pipeline.routes.engine_route`` (source check, build, compare, report, CLI)
- ``universal_migrator.uir`` C frontend (``c_cpp_fe.py``, ``c_rules.py``, ``pointers.py``)
- ``compiler_pipeline.lir_emit.python_emit`` (fixed-width integer helpers and Python emitter)
- ``compiler_pipeline.c_rust`` (read-only imports of ``Preprocessor``, ``_PRELUDE``,
  ``types``, and ``lower.walk`` for UB and platform checks)

Data model:
- Defaults to ``data_model="host"``, querying ``gcc -dM -E -xc NUL`` for ``__SIZEOF_LONG__``
  (4 bytes / LLP64 on Windows x64, 8 bytes / LP64 on Linux/macOS) and passing it directly
  to ``CCppFrontend(..., long_bytes=...)``.
- Explicit ``data_model="lp64"`` or ``"llp64"`` is also supported; when it disagrees with
  host ``gcc``, uses of platform-dependent ``long`` are refused with a ``file:line`` reason.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from compiler_pipeline.routes import engine_route
from compiler_pipeline.routes.conformance import observe, show
from compiler_pipeline.routes.contract import (
    RouteError,
    build_report,
    publish_outputs,
    sha256_bytes,
)
from universal_migrator.uir.closure import prune_to_exports
from universal_migrator.uir.frontends.c_cpp_fe import CCppFrontend
from universal_migrator.uir.pipeline import (
    OUT_FILE_BY_LANG,
    _finish,
    _reader,
    _select_exports,
    merge_modules,
)

from .checks import (
    VALID_DATA_MODELS,
    build_c_binary,
    check_c_gcc,
    check_source_files,
    format_frontend_label,
    format_refusal,
    host_sizeof_long,
    resolve_long_bytes,
)

_C_UB_TRAP_SHIM = '''
_um_orig_tdiv = _um_tdiv
_um_orig_tmod = _um_tmod
def _um_tdiv(a, b):
    if a == -9223372036854775808 and b == -1:
        raise OverflowError("signed 64-bit INT_MIN / -1 (undefined behaviour)")
    return _um_orig_tdiv(a, b)
def _um_tmod(a, b):
    if a == -9223372036854775808 and b == -1:
        raise OverflowError("signed 64-bit INT_MIN % -1 (undefined behaviour)")
    return _um_orig_tmod(a, b)
'''


def _apply_ub_traps(code: str) -> str:
    anchor = "def _um_tmod(a, b):\n    return a - _um_tdiv(a, b) * b\n"
    if anchor in code:
        return code.replace(anchor, anchor + _C_UB_TRAP_SHIM, 1)
    return code


def _lower_units(
    files: list[Path],
    target: str,
    library: bool,
    exports: list[str],
    *,
    include_dirs: Sequence[Path] = (),
    defines: Mapping[str, str] | None = None,
    data_model: str = "host",
    trap_ub: bool = True,
) -> str:
    long_bytes = resolve_long_bytes(data_model)
    check_source_files(files, include_dirs=include_dirs, defines=defines, long_bytes=long_bytes)
    units = [f for f in files if f.suffix.lower() not in (".h", ".hh", ".hpp", ".hxx")]
    if not units:
        raise ValueError(f"{files[0].name}:1: at least one C implementation file is required")
    inc = list(dict.fromkeys([*(f.parent for f in files), *(Path(d) for d in include_dirs)]))
    defs = dict(defines or {})
    if long_bytes >= 8:
        defs.setdefault("LONG_MIN", "(-9223372036854775807L - 1L)")
        defs.setdefault("LONG_MAX", "9223372036854775807L")
        defs.setdefault("ULONG_MAX", "18446744073709551615UL")
    read = _reader()
    mods = []
    for unit in units:
        try:
            mod = CCppFrontend(
                read(unit),
                "c",
                unit.stem,
                inc,
                defs,
                unit,
                read_include=read,
                long_bytes=long_bytes,
            ).parse()
        except (ValueError, SyntaxError, RuntimeError) as exc:
            # Attribute per-unit parse errors to the actual offending translation unit.
            raise ValueError(format_refusal(str(exc), [unit], include_dirs=inc, defines=defs, long_bytes=long_bytes)) from exc
        mod.source_files.append(unit.as_posix())
        mods.append(mod)
    try:
        merged = mods[0] if len(mods) == 1 else merge_modules(mods, files[0].stem, "c")
        if exports:
            merged = _select_exports(merged, exports) if library else prune_to_exports(merged, exports)
        merged.allow_func_ptrs = True
        code = _finish(merged, target, include_main=not library, optimize=True)
    except (ValueError, SyntaxError, RuntimeError) as exc:
        raise ValueError(format_refusal(str(exc), files, include_dirs=inc, defines=defs, long_bytes=long_bytes)) from exc
    return _apply_ub_traps(code) if trap_ub else code


def _lower(files: list[Path], target: str, library: bool, exports: list[str]) -> str:
    return _lower_units(files, target, library, exports)


ROUTE = engine_route.EngineRoute(
    source="c",
    label="C",
    schema="c-python-v1",
    frontend=format_frontend_label("host"),
    check=check_c_gcc,
    run_source=engine_route.run_c_source,
    lower=_lower,
    compare_stderr=False,
)


def _observe_case(cmd: list[str], cwd: Path, stdin_bytes: bytes) -> tuple[int, bytes, bytes]:
    if not stdin_bytes:
        return observe(cmd, cwd)
    proc = subprocess.run(cmd, cwd=cwd, input=stdin_bytes, capture_output=True, timeout=20, check=False)
    if len(proc.stdout) + len(proc.stderr) > 4 * 1024 * 1024:
        raise RouteError("program output exceeded 4 MiB budget")
    return proc.returncode, proc.stdout.replace(b"\r\n", b"\n"), proc.stderr.replace(b"\r\n", b"\n")


def migrate(
    sources: Sequence[str | Path] | str | Path,
    destination: str | Path,
    *,
    build: bool = True,
    compare: bool = False,
    trusted: bool = False,
    library: bool = False,
    exports: Sequence[str] = (),
    include_dirs: Sequence[str | Path] = (),
    defines: Mapping[str, str] | None = None,
    data_model: str = "host",
    trap_ub: bool = True,
    compare_runs: Sequence[Mapping[str, object]] | None = None,
    compare_stderr: bool = False,
) -> dict[str, object]:
    """Translate C11 source file(s) to standalone Python 3 via UIR + LIR."""
    if data_model.lower() not in VALID_DATA_MODELS:
        raise RouteError(f"unsupported data model: {data_model!r} (expected one of {', '.join(VALID_DATA_MODELS)})")
    # Use the shared harness directly whenever no extended flags are requested.
    if (
        not include_dirs
        and not defines
        and data_model.lower() == "host"
        and trap_ub
        and not compare_runs
        and not compare_stderr
    ):
        return engine_route.migrate(
            ROUTE,
            sources,
            destination,
            target="python",
            build=build,
            compare=compare,
            trusted=trusted,
            library=library,
            exports=exports,
        )

    files = [Path(sources).resolve()] if isinstance(sources, (str, Path)) else [Path(s).resolve() for s in sources]
    if not files:
        raise RouteError("at least one C source file is required")
    for file in files:
        if not file.is_file():
            raise RouteError(f"source file not found: {file}")
    want_compare = compare or bool(compare_runs)
    if want_compare and not trusted:
        raise RouteError("differential execution (--compare) requires --trusted")
    if want_compare and library:
        raise RouteError("--compare needs a program, not a library")

    incs = [Path(d).resolve() for d in include_dirs]
    frontend = format_frontend_label(data_model)

    def report(status: str, **fields) -> dict[str, object]:
        return build_report(
            "c-python-v1",
            status=status,
            source_language="c",
            target_language="python",
            frontend=frontend,
            **fields,
        )

    accepted, message = check_c_gcc(files, include_dirs=incs, defines=defines)
    if not accepted:
        publish_outputs(Path(destination), {}, report("source_error", errors=[message]))
        raise RouteError("C compiler rejected source", [message])
    try:
        code = _lower_units(
            files,
            "python",
            library,
            list(exports),
            include_dirs=incs,
            defines=defines,
            data_model=data_model,
            trap_ub=trap_ub,
        )
    except (ValueError, SyntaxError, RuntimeError) as exc:
        publish_outputs(Path(destination), {}, report("rejected", errors=[str(exc)]))
        raise RouteError(str(exc)) from exc

    main_rel, outputs = engine_route.package_outputs(code, "python", library=library)
    status, comparison = "generated", None
    if build or want_compare:
        with TemporaryDirectory(prefix="umig-c-python-") as tmp:
            work = Path(tmp)
            for rel, content in outputs.items():
                path = work / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            compiler, runner = engine_route.build_target(work, "python", main_rel, library=library)
            status = "compiled"
            if want_compare:
                if runner is None:
                    raise RouteError("cannot run the python output on this machine")
                build_dir = work / "build-source"
                build_dir.mkdir()
                orig_cmd = build_c_binary(files, build_dir, include_dirs=incs, defines=defines)
                cases = list(compare_runs) if compare_runs else [{"args": (), "stdin": b""}]
                names = ("exit", "stdout", "stderr") if compare_stderr else ("exit", "stdout")
                results = []
                for idx, spec in enumerate(cases):
                    args = [str(a) for a in spec.get("args", ())]
                    raw_in = spec.get("stdin", b"")
                    stdin_bytes = raw_in.encode("utf-8") if isinstance(raw_in, str) else bytes(raw_in)
                    c_dir = work / f"cmp-c-{idx}"
                    p_dir = work / f"cmp-py-{idx}"
                    c_dir.mkdir()
                    p_dir.mkdir()
                    want = _observe_case([*orig_cmd, *args], c_dir, stdin_bytes)
                    got = _observe_case([*runner, *args], p_dir, stdin_bytes)
                    diffs = [f"{n}: c={show(a)} python={show(b)}" for n, a, b in zip(names, want, got) if a != b]
                    if diffs:
                        raise RouteError(f"C and python outputs differ (case {idx})", diffs)
                    results.append({
                        "args": args,
                        "exit": want[0],
                        "stdout_sha256": sha256_bytes(want[1]),
                        "stderr_sha256": sha256_bytes(want[2]),
                    })
                comparison = {
                    "matched": True,
                    "compiler": compiler,
                    "exit": results[0]["exit"],
                    "stdout_sha256": results[0]["stdout_sha256"],
                    "stderr_sha256": results[0]["stderr_sha256"],
                    "runs": len(results),
                }
                status = "tested-only"
    result = report(
        status,
        files=sorted(outputs),
        comparison=comparison,
        counts={
            "source_files": len(files),
            "target_lines": len(code.splitlines()),
            "output_file": 1 if OUT_FILE_BY_LANG.get("python") else 0,
        },
    )
    publish_outputs(Path(destination), outputs, result)
    return result


__all__ = [
    "ROUTE",
    "RouteError",
    "VALID_DATA_MODELS",
    "host_sizeof_long",
    "migrate",
    "resolve_long_bytes",
]
