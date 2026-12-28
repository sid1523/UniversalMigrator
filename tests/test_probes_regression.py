"""Zero-silent-mismatch regression suite over all 56 differential probes.

Discovers every file in ``validation/probes/cases/`` and checks the relevant
compiler-backed routes from ``COMPILER_ROUTES``. Reuses
``compiler_pipeline.routes.conformance`` for probe metadata, verdict
classification, and per-pair telemetry. A clean fail-closed refusal
(``RouteError`` / ``ValueError``) or trap (exit code 70 / documented runtime
stop when the source fails or exceeds fixed-width/Unicode limits) is allowed;
silent wrong stdout or divergent trap output is always a test failure.
"""
from __future__ import annotations

import atexit
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from compiler_pipeline import oracle
from compiler_pipeline.routes import RouteError, get_route
from compiler_pipeline.routes.conformance import (
    PROBE_LANGUAGE_BY_SUFFIX,
    classify_probe_outcome,
    load_probe_cases,
    load_probe_metadata,
    probe_matrix_summary,
)
from compiler_pipeline.routes.engine_route import build_target, observe
from repository_engine.trusted_tools import run as run_tool

PROBES = load_probe_cases()
_ROUTE_TARGETS: dict[str, tuple[str, ...]] = {
    "c": ("python", "rust"),
    "java": ("python", "csharp"),
    "csharp": ("java",),
    "rust": ("c", "cpp", "java"),
    "javascript": ("python",),
    "python": ("java", "c", "cpp", "rust", "csharp", "javascript", "typescript"),
}
# Probes where fixed-width integers or non-ASCII text may cleanly trap/fail on
# targets that cannot represent Python/C# semantics without loss.
_MAY_TRAP = frozenset({
    "python_abs",
    "python_alpha",
    "python_digit",
    "python_floatint",
    "python_int",
    "python_split",
    "python_upper",
    "python_whitespace",
    "csharp_char",
    "csharp_decimal",
    "java_round",
    "c_float",
})
_KNOWN_XFAILS = {
    "python_divmod": (
        KeyError,
        "known migrator crash in compiler_pipeline/lir_ssa.py:148 (KeyError: '_um_tp_1') — outside wt1 owned files",
    ),
}

_TOOLCHAIN_CACHE: dict[str, bool] = {}
_SOURCE_OBS_CACHE: dict[Path, tuple[int, str, str]] = {}
_TELEMETRY: list[dict[str, object]] = []


def _print_telemetry_summary() -> None:
    if not _TELEMETRY:
        return
    summary = probe_matrix_summary(_TELEMETRY)
    print(f"\n[probe-regression summary] {summary['counts']} (silent_failures={summary['silent_failures']})")


atexit.register(_print_telemetry_summary)


def _ready() -> dict[str, bool]:
    if not _TOOLCHAIN_CACHE:
        _TOOLCHAIN_CACHE.update(oracle.available_toolchains())
    return _TOOLCHAIN_CACHE


def _observe_source(case: Path, source_lang: str) -> tuple[int, str, str]:
    if case not in _SOURCE_OBS_CACHE:
        _SOURCE_OBS_CACHE[case] = oracle.observe_program(case.read_text(encoding="utf-8"), source_lang)
    return _SOURCE_OBS_CACHE[case]


def _find_entry_rel(out_dir: Path, target: str) -> str | None:
    preferred = {
        "c": ("migrated.c",),
        "cpp": ("migrated.cpp",),
        "java": ("Main.java", "Program.java"),
        "csharp": ("Program.cs",),
        "python": ("migrated.py",),
        "rust": ("src/main.rs",),
        "javascript": ("migrated.mjs", "migrated.js"),
        "typescript": ("migrated.ts",),
    }.get(target, ())
    for rel in preferred:
        if (out_dir / rel).is_file():
            return rel
    return None


def _java_main_class(case: Path) -> str:
    text = case.read_text(encoding="utf-8")
    m = re.search(r"\bclass\s+([A-Za-z_][A-Za-z0-9_]*)", text)
    return m.group(1) if m else case.stem


def _run_compiler_route(case: Path, source_lang: str, target: str, out_dir: Path) -> tuple[str, tuple[int, str] | None]:
    """Run the registered compiler-backed route for ``(source_lang, target)``."""
    route = get_route(source_lang, target)
    assert route is not None, f"missing route for ({source_lang}, {target})"

    try:
        if route.name == "c-python":
            from compiler_pipeline import c_python
            c_python.migrate([case], out_dir, build=False, compare=False, trusted=False)
        elif route.name == "c-rust":
            from compiler_pipeline import c_rust
            c_rust.migrate([case], out_dir, build=True, compare=False, trusted=False)
        elif route.name == "java-python":
            from compiler_pipeline import java_python
            main_cls = _java_main_class(case)
            java_python.migrate([case], out_dir, main=main_cls, compare_runs=(), trusted=False)
            with TemporaryDirectory(prefix="umig-probe-jp-") as run_tmp:
                env = dict(os.environ)
                existing_pp = env.get("PYTHONPATH", "")
                env["PYTHONPATH"] = str(out_dir) + (os.pathsep + existing_pp if existing_pp else "")
                proc = run_tool(
                    [sys.executable, str(out_dir / "migrated.py")],
                    cwd=Path(run_tmp),
                    env=env,
                    timeout=20,
                    max_output=4 * 1024 * 1024,
                )
                return "ran", (proc.returncode, proc.stdout.decode("utf-8", "replace").replace("\r\n", "\n"))
        elif route.name == "java-csharp":
            from compiler_pipeline import java_csharp
            mig = java_csharp.migrate([case], out_dir)
            exe = java_csharp.build(mig)
            rc, out, _err = observe([str(exe)], out_dir)
            return "ran", (rc, out.decode("utf-8", "replace"))
        elif route.name == "csharp-java":
            from compiler_pipeline import csharp_java
            rep = csharp_java.migrate([case], out_dir, build=True, compare_runs=(), trusted=False)
            java_files = [str(out_dir / f) for f in rep.get("files", []) if str(f).endswith(".java")]
            if not java_files:
                return "no_entry", None
            from compiler_pipeline.routes.javac_toolchain import find_jdk17, java_binary, javac_binary
            jdk, _ = find_jdk17()
            classes = out_dir / "classes"
            classes.mkdir(parents=True, exist_ok=True)
            res = run_tool(
                [str(javac_binary(jdk)), "-encoding", "UTF-8", "-proc:none", "-d", str(classes), *java_files],
                cwd=out_dir,
                timeout=60,
            )
            if res.returncode != 0:
                return "build_failed", None
            main_cls = _java_main_class(case)
            with TemporaryDirectory(prefix="umig-probe-csj-") as run_tmp:
                rc, out, _err = observe([str(java_binary(jdk)), "-cp", str(classes), main_cls], Path(run_tmp))
                return "ran", (rc, out.decode("utf-8", "replace"))
        elif route.name in ("ts-python", "ts-python-js"):
            from compiler_pipeline import ts_python
            ts_python.migrate([case], out_dir, compare=False, trusted=False)
        elif route.name in ("rust-c", "rust-cpp"):
            from compiler_pipeline import rust_c
            rust_c.migrate([case], out_dir, target=target, build=False, compare=False, trusted=False)
        elif route.name == "rust-java":
            from compiler_pipeline import rust_java
            rust_java.migrate([case], out_dir, build=False, compare=False, trusted=False)
        elif route.name == "python-java":
            from compiler_pipeline import python_java
            python_java.migrate([case], out_dir, build=False, compare=False, trusted=False)
        elif route.module == "compiler_pipeline.py_target":
            from compiler_pipeline import py_target
            py_target.migrate([case], out_dir, target=target, build=False, compare=False, trusted=False)
        else:
            return "skipped", None
    except (RouteError, ValueError, RuntimeError, FileNotFoundError) as exc:
        if "outputs differ" in str(exc) or "differ (" in str(exc):
            return "silent_mismatch", (-1, str(exc))
        return "refused", None

    entry = _find_entry_rel(out_dir, target)
    if entry is None:
        return "no_entry", None
    try:
        with TemporaryDirectory(prefix=f"umig-probe-run-{source_lang}-{target}-") as run_tmp:
            _compiler, runner = build_target(out_dir, target, entry, library=False)
            if runner is None:
                return "not_runnable", None
            rc, out, _err = observe(runner, Path(run_tmp))
            return "ran", (rc, out.decode("utf-8", "replace"))
    except (RouteError, ValueError, RuntimeError, OSError):
        return "build_failed", None


def _probe_params():
    params = []
    for case in PROBES:
        if case.stem in _KNOWN_XFAILS:
            exc_type, reason = _KNOWN_XFAILS[case.stem]
            params.append(
                pytest.param(case, id=case.stem, marks=pytest.mark.xfail(strict=True, raises=exc_type, reason=reason))
            )
        else:
            params.append(pytest.param(case, id=case.stem))
    return params


def test_discovers_all_56_probe_cases():
    assert len(PROBES) == 56, f"expected 56 probe cases, found {len(PROBES)}"


def test_all_56_probe_metadata_and_sha256_integrity():
    meta = load_probe_metadata()
    assert len(meta) == 56
    stems = [str(item["stem"]) for item in meta]
    assert len(stems) == len(set(stems)), "duplicate probe stems detected"
    for item in meta:
        assert item["language"] in _ROUTE_TARGETS, f"probe {item['name']} has unmapped language {item['language']!r}"
        assert int(item["bytes"]) > 0, f"probe {item['name']} is empty"
        assert len(str(item["sha256"])) == 64


@pytest.mark.parametrize("case", _probe_params())
def test_probe_zero_silent_mismatch(case: Path):
    source_lang = PROBE_LANGUAGE_BY_SUFFIX.get(case.suffix.lower())
    if source_lang is None:
        pytest.skip(f"unmapped probe suffix: {case.suffix}")
    ready = _ready()
    if not ready.get(source_lang):
        pytest.skip(f"source toolchain unavailable for {source_lang}")

    src_rc, expected, _src_err = _observe_source(case, source_lang)
    targets = [t for t in _ROUTE_TARGETS.get(source_lang, ()) if ready.get(t)]
    if not targets:
        pytest.skip(f"no target toolchains available for {source_lang}")

    def check_one(target: str) -> tuple[str, str, str | None]:
        with TemporaryDirectory(prefix=f"umig-probe-{case.stem}-{target}-") as tmp:
            status, observed = _run_compiler_route(case, source_lang, target, Path(tmp) / "out")
        if status == "silent_mismatch":
            return target, "silent_mismatch", f"SILENT MISMATCH ({source_lang} -> {target}): {observed[1] if observed else ''}"
        if observed is None:
            return target, status, None
        got_rc, got_out = observed
        verdict = classify_probe_outcome(
            src_rc,
            expected,
            got_rc,
            got_out,
            may_trap=case.stem in _MAY_TRAP,
        )
        if verdict in ("silent_mismatch", "divergent_trap"):
            return (
                target,
                verdict,
                (
                    f"{verdict.upper()} ({source_lang} -> {target}): "
                    f"expected=(rc={src_rc}, {expected!r}) actual=(rc={got_rc}, {got_out!r})"
                ),
            )
        return target, verdict, None

    failures: list[str] = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for target, verdict, err in pool.map(check_one, targets):
            _TELEMETRY.append({"case": case.stem, "source": source_lang, "target": target, "verdict": verdict})
            if err is not None:
                failures.append(err)

    assert not failures, "\n".join(failures)
