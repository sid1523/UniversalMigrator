"""Opt-in 2-hop chained pivot helper and planner (``source -> pivot -> target``).

Composes two registered compiler-backed routes from ``compiler_pipeline.routes``
using an isolated scratch intermediate directory. Direct routes remain the
default for flagship pairs; callers must explicitly request a pivot language
(or opt into ``--auto-pivot`` on the CLI).

Reports emitted by :func:`migrate_chained` always set:
- ``schema: "chained-v1"``
- ``chained: True``
- ``pivot: <pivot>``
- ``proof: False``
- ``direct_route_available: <bool>`` (honest warning when a direct route exists)
- ``provenance``: SHA-256 digests for source, intermediate pivot, and published outputs
- ``status: "tested-only"`` only when ``compare=True, trusted=True`` runs and
  matches the original source program across every configured run vector.
"""
from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from repository_engine.trusted_tools import run

from . import (
    CompilerRoute,
    TRAP_EXIT_CODE,
    describe_route,
    find_pivot_candidates,
    get_route,
)
from . import engine_route
from .conformance import compare_outputs, observe, show
from .contract import (
    RouteError,
    build_report,
    new_destination,
    publish_outputs,
    sha256_bytes,
    sha256_file,
)

_PIVOT_SUFFIXES: dict[str, tuple[str, ...]] = {
    "c": (".c", ".h"),
    "cpp": (".cpp", ".cc", ".cxx", ".h", ".hh", ".hpp", ".hxx"),
    "java": (".java",),
    "csharp": (".cs",),
    "python": (".py",),
    "rust": (".rs",),
    "javascript": (".mjs", ".js", ".cjs"),
    "typescript": (".ts", ".tsx"),
}

_ENTRY_PRIORITY: dict[str, tuple[str, ...]] = {
    "c": ("migrated.c", "main.c"),
    "cpp": ("migrated.cpp", "main.cpp"),
    "java": ("Main.java", "Program.java"),
    "csharp": ("Program.cs", "Main.cs"),
    "python": ("migrated.py", "main.py"),
    "rust": ("src/main.rs", "src/lib.rs", "main.rs", "lib.rs"),
    "javascript": ("migrated.mjs", "migrated.js", "main.mjs", "index.js"),
    "typescript": ("migrated.ts", "main.ts", "index.ts"),
}

_SKIP_PARTS = frozenset({"target", "bin", "obj", "__pycache__", "node_modules", "ffi", "dist"})


def _normalize_sources(sources: Sequence[str | Path] | str | Path) -> list[Path]:
    raw = [sources] if isinstance(sources, (str, Path)) else list(sources)
    if not raw:
        raise RouteError("at least one source file is required for chained migration")
    resolved: list[Path] = []
    for item in raw:
        path = Path(item).resolve()
        if not path.is_file():
            raise RouteError(f"source file not found: {path}")
        resolved.append(path)
    return resolved


def explain_chained_route(source: str, pivot: str, target: str) -> dict[str, object]:
    """Dry-run plan for ``source -> pivot -> target`` without touching the filesystem."""
    src = source.strip().lower()
    piv = pivot.strip().lower()
    dst = target.strip().lower()
    route1 = get_route(src, piv)
    route2 = get_route(piv, dst)
    info = describe_route(src, dst)
    valid = bool(
        src and piv and dst
        and len({src, piv, dst}) == 3
        and route1 is not None
        and route2 is not None
    )
    reasons: list[str] = []
    if not (src and piv and dst):
        reasons.append("source, pivot, and target languages must be non-empty")
    elif len({src, piv, dst}) < 3:
        reasons.append("source, pivot, and target languages must all be distinct")
    else:
        if route1 is None:
            reasons.append(f"no registered compiler-backed route for hop 1 ({src} -> {piv})")
        if route2 is None:
            reasons.append(f"no registered compiler-backed route for hop 2 ({piv} -> {dst})")
    return {
        "schema": "chained-plan-v1",
        "source": src,
        "pivot": piv,
        "target": dst,
        "valid": valid,
        "reasons": reasons,
        "direct_route_available": bool(info["direct_available"]),
        "direct_route": info["direct"],
        "alternative_pivots": [p for p in info["pivot_candidates"] if p != piv],
        "hops": (
            [
                {"hop": 1, "source": src, "target": piv, "route": route1.name, "command": route1.command, "status": route1.status, "schema": route1.schema},
                {"hop": 2, "source": piv, "target": dst, "route": route2.name, "command": route2.command, "status": route2.status, "schema": route2.schema},
            ]
            if valid and route1 is not None and route2 is not None
            else []
        ),
        "proof": False,
    }


def _collect_hop_sources(hop_dir: Path, language: str, *, allow_headers: bool = True) -> list[Path]:
    suffixes = set(_PIVOT_SUFFIXES.get(language, ()))
    if not allow_headers:
        suffixes -= {".h", ".hh", ".hpp", ".hxx"}
    candidates: list[Path] = []
    for path in sorted(hop_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(hop_dir)
        if any(part in _SKIP_PARTS for part in rel.parts):
            continue
        if path.suffix.lower() in suffixes:
            candidates.append(path)
    if not candidates:
        raise RouteError(f"no {language} source files produced in {hop_dir}")

    preferred = _ENTRY_PRIORITY.get(language, ())

    def sort_key(p: Path) -> tuple[int, int, str]:
        rel_posix = p.relative_to(hop_dir).as_posix()
        name = p.name
        if rel_posix in preferred:
            return (0, preferred.index(rel_posix), rel_posix)
        if name in preferred:
            return (1, preferred.index(name), rel_posix)
        if name.endswith("_rt.py"):
            return (3, 0, rel_posix)
        return (2, 0, rel_posix)

    return sorted(candidates, key=sort_key)


def _find_entry_rel(hop_dir: Path, language: str) -> str:
    sources = _collect_hop_sources(hop_dir, language, allow_headers=False)
    return sources[0].relative_to(hop_dir).as_posix()


def _invoke_route(
    route: CompilerRoute,
    sources: list[Path],
    out_dir: Path,
    *,
    hop_num: int,
    library: bool = False,
) -> dict[str, object]:
    """Execute one registered compiler-backed hop and wrap failures with hop context."""
    try:
        mod = importlib.import_module(route.module)
        name = route.module
        if name == "compiler_pipeline.java_csharp":
            mig = mod.migrate(sources, out_dir)
            raw_rep = getattr(mig, "report", {})
            return {
                "status": "generated",
                "files": list(raw_rep.get("files", [])),
                "traps": dict(raw_rep.get("traps", {})),
            }
        if name == "compiler_pipeline.rust_c":
            return dict(mod.migrate(sources, out_dir, target=route.target, build=True, compare=False, trusted=False))
        if name == "compiler_pipeline.py_target":
            return dict(mod.migrate(sources, out_dir, target=route.target, build=True, compare=False, trusted=False, library=library))
        if name == "compiler_pipeline.python_java":
            return dict(mod.migrate(sources, out_dir, build=True, compare=False, trusted=False, library=library))
        if name == "compiler_pipeline.c_python":
            return dict(mod.migrate(sources, out_dir, build=True, compare=False, trusted=False, library=library))
        if name == "compiler_pipeline.java_python":
            return dict(mod.migrate(sources, out_dir, compare_runs=(), trusted=False))
        if name == "compiler_pipeline.csharp_java":
            return dict(mod.migrate(sources, out_dir, build=True, compare_runs=(), trusted=False))
        if name == "compiler_pipeline.ts_python":
            return dict(mod.migrate(sources, out_dir, compare=False, trusted=False))
        return dict(mod.migrate(sources, out_dir, build=True, compare=False, trusted=False))
    except RouteError as exc:
        raise RouteError(
            f"chained migration failed at hop {hop_num} ({route.source} -> {route.target} via {route.name}): {exc}",
            exc.details,
        ) from exc
    except (ValueError, RuntimeError, OSError, SyntaxError) as exc:
        raise RouteError(
            f"chained migration failed at hop {hop_num} ({route.source} -> {route.target} via {route.name}): {exc}",
        ) from exc


def _run_with_io(
    command: list[str],
    cwd: Path,
    *,
    args: Sequence[str] = (),
    stdin_bytes: bytes = b"",
    env: Mapping[str, str] | None = None,
) -> tuple[int, bytes, bytes]:
    full = [*command, *args]
    if not stdin_bytes and env is None:
        return observe(full, cwd)
    if not stdin_bytes:
        proc = run(
            full,
            cwd=cwd,
            env=dict(env) if env is not None else None,
            timeout=20,
            max_output=4 * 1024 * 1024,
        )
        return (
            proc.returncode,
            proc.stdout.replace(b"\r\n", b"\n"),
            proc.stderr.replace(b"\r\n", b"\n"),
        )
    sp = subprocess.run(
        full,
        cwd=cwd,
        input=stdin_bytes,
        env=dict(env) if env is not None else None,
        capture_output=True,
        timeout=20,
        check=False,
    )
    if len(sp.stdout) + len(sp.stderr) > 4 * 1024 * 1024:
        raise RouteError("program output exceeded 4 MiB budget")
    return (
        sp.returncode,
        sp.stdout.replace(b"\r\n", b"\n"),
        sp.stderr.replace(b"\r\n", b"\n"),
    )


def _prepare_original_runner(source_lang: str, sources: list[Path], work: Path) -> list[str] | None:
    if source_lang == "c":
        return engine_route.run_c_source(sources, work)
    if source_lang == "cpp":
        return engine_route.run_cpp_source(sources, work)
    if source_lang == "rust":
        return engine_route.run_rust_source(sources, work)
    if source_lang == "python":
        return engine_route.run_python_source(sources, work)
    return None


def _build_hop2_runner(route2: CompilerRoute, target_lang: str, hop2_dir: Path, work: Path) -> tuple[str, list[str]]:
    if route2.module == "compiler_pipeline.rust_c":
        from compiler_pipeline import rust_c

        compiler, exe = rust_c._build_native(hop2_dir, target_lang, is_lib=False)
        if exe is None:
            raise RouteError(f"rust_c did not produce an executable for {target_lang!r}")
        return compiler, [str(exe)]
    if route2.module == "compiler_pipeline.java_csharp":
        from compiler_pipeline.routes.roslyn_toolchain import find_csc

        csc_cmd = find_csc()
        if not csc_cmd:
            raise RouteError("missing Roslyn csc for differential verification")
        cs_files = [
            str(p)
            for p in sorted(hop2_dir.rglob("*.cs"))
            if not any(part in _SKIP_PARTS for part in p.relative_to(hop2_dir).parts)
        ]
        if not cs_files:
            raise RouteError(f"no C# source files produced in {hop2_dir}")
        out_exe = work / "migrated_chain.exe"
        proc = run(
            [*csc_cmd, "-nologo", "-langversion:latest", "-target:exe", f"-out:{out_exe}", *cs_files],
            cwd=hop2_dir,
            timeout=120,
        )
        if proc.returncode != 0:
            msg = (proc.stderr or proc.stdout).decode(errors="replace")[:4000]
            raise RouteError("csc failed during chained comparison", [msg])
        return "csc", [str(out_exe)]
    entry_rel = _find_entry_rel(hop2_dir, target_lang)
    if target_lang == "python":
        return "cpython", [sys.executable, str(hop2_dir / entry_rel)]
    compiler, runner = engine_route.build_target(hop2_dir, target_lang, entry_rel, library=False)
    if runner is None:
        raise RouteError(f"cannot execute target {target_lang!r} on this machine for differential verification")
    return compiler, runner


def _compare_chained(
    route2: CompilerRoute,
    source_lang: str,
    target_lang: str,
    sources: list[Path],
    hop2_dir: Path,
    work: Path,
    *,
    compare_runs: Sequence[Mapping[str, object]] | None = None,
) -> dict[str, object]:
    src_build = work / "build-source"
    src_build.mkdir(parents=True, exist_ok=True)
    compiler, runner = _build_hop2_runner(route2, target_lang, hop2_dir, work)
    src_cmd = _prepare_original_runner(source_lang, sources, src_build)
    py_env = None
    if target_lang == "python":
        py_env = dict(os.environ)
        existing_pp = py_env.get("PYTHONPATH", "")
        py_env["PYTHONPATH"] = str(hop2_dir) + (os.pathsep + existing_pp if existing_pp else "")

    cases = list(compare_runs) if compare_runs else [{"args": (), "stdin": b""}]
    results: list[dict[str, object]] = []
    for idx, spec in enumerate(cases):
        args = [str(a) for a in spec.get("args", ())]
        raw_in = spec.get("stdin", b"")
        stdin_bytes = raw_in.encode("utf-8") if isinstance(raw_in, str) else bytes(raw_in)
        src_cwd = work / f"cmp-source-{idx}"
        tgt_cwd = work / f"cmp-target-{idx}"
        src_cwd.mkdir(parents=True, exist_ok=True)
        tgt_cwd.mkdir(parents=True, exist_ok=True)
        if src_cmd is not None:
            want = _run_with_io(src_cmd, src_cwd, args=args, stdin_bytes=stdin_bytes)
        else:
            from compiler_pipeline import oracle

            rc, out, err = oracle.observe_program(sources[0].read_text(encoding="utf-8-sig"), source_lang)
            want = (rc, out.encode("utf-8").replace(b"\r\n", b"\n"), err.encode("utf-8").replace(b"\r\n", b"\n"))
        got = _run_with_io(runner, tgt_cwd, args=args, stdin_bytes=stdin_bytes, env=py_env)

        verdict = compare_outputs(want, got)
        exit_or_stdout_diffs = [d for d in verdict["differences"] if d in ("exit", "stdout")]
        if exit_or_stdout_diffs:
            details = [
                f"{name}: {source_lang}={show(a)} {target_lang}={show(b)}"
                for name, a, b in zip(("exit", "stdout"), want[:2], got[:2])
                if a != b
            ]
            if got[0] == TRAP_EXIT_CODE:
                details.append(f"trapped=true (exit {TRAP_EXIT_CODE})")
            if got[2]:
                details.append(f"target_stderr={got[2].decode('utf-8', 'replace')[:400]!r}")
            raise RouteError(
                f"chained migration ({source_lang} -> {target_lang}) outputs differ (case {idx})",
                details,
            )
        results.append({
            "args": args,
            "exit": want[0],
            "stdout_sha256": sha256_bytes(want[1]),
            "stderr_sha256": sha256_bytes(want[2]),
            "matched": True,
        })

    return {
        "matched": True,
        "compiler": compiler,
        "exit": results[0]["exit"],
        "stdout_sha256": results[0]["stdout_sha256"],
        "stderr_sha256": results[0]["stderr_sha256"],
        "runs": len(results),
        "matched_runs": len(results),
        "cases": results,
    }


def migrate_chained(
    sources: Sequence[str | Path] | str | Path,
    destination: str | Path,
    *,
    source: str,
    pivot: str,
    target: str,
    compare: bool = False,
    trusted: bool = False,
    library: bool = False,
    compare_runs: Sequence[Mapping[str, object]] | None = None,
) -> dict[str, object]:
    """Migrate ``sources`` via an explicit 2-hop pivot ``source -> pivot -> target``.

    Both hops must be registered compiler-backed routes in
    :data:`compiler_pipeline.routes.COMPILER_ROUTES`. Intermediate artifacts stay
    inside a scratch directory and are discarded on completion or failure.
    """
    src = source.strip().lower()
    piv = pivot.strip().lower()
    dst = target.strip().lower()
    if not src or not piv or not dst:
        raise RouteError("source, pivot, and target languages must be non-empty")
    if src == piv:
        raise RouteError(f"invalid chained pivot: source and pivot are both {src!r}")
    if piv == dst:
        raise RouteError(f"invalid chained pivot: pivot and target are both {piv!r}")
    if src == dst:
        raise RouteError(f"invalid chained pivot: source and target are both {src!r}")

    route1 = get_route(src, piv)
    if route1 is None:
        raise RouteError(f"no registered compiler-backed route for hop 1 ({src} -> {piv})")
    route2 = get_route(piv, dst)
    if route2 is None:
        raise RouteError(f"no registered compiler-backed route for hop 2 ({piv} -> {dst})")

    want_compare = compare or bool(compare_runs)
    if want_compare and not trusted:
        raise RouteError("differential verification (--compare) requires --trusted")
    if want_compare and library:
        raise RouteError("--compare needs a program, not a library")

    source_paths = _normalize_sources(sources)
    dest_path = new_destination(destination)
    direct = get_route(src, dst)
    source_digests = {p.name: sha256_file(p) for p in source_paths}

    with TemporaryDirectory(prefix=f"umig-chain-{src}-{piv}-{dst}-") as tmp:
        tmp_root = Path(tmp)
        hop1_dir = tmp_root / "hop1"
        hop2_dir = tmp_root / "hop2"

        hop1_report = _invoke_route(route1, source_paths, hop1_dir, hop_num=1, library=library)
        try:
            pivot_sources = _collect_hop_sources(hop1_dir, piv)
        except RouteError as exc:
            raise RouteError(
                f"chained migration failed between hop 1 ({src} -> {piv}) and hop 2 ({piv} -> {dst}): {exc}",
                exc.details,
            ) from exc
        pivot_digests = {
            p.relative_to(hop1_dir).as_posix(): sha256_file(p)
            for p in pivot_sources
        }

        hop2_report = _invoke_route(route2, pivot_sources, hop2_dir, hop_num=2, library=library)

        comparison = None
        if want_compare:
            comparison = _compare_chained(
                route2,
                src,
                dst,
                source_paths,
                hop2_dir,
                tmp_root,
                compare_runs=compare_runs,
            )
            status = "tested-only"
        else:
            status = "compiled" if hop2_report.get("status") in ("compiled", "tested-only") else "generated"

        outputs: dict[str, bytes] = {}
        output_digests: dict[str, str] = {}
        for path in sorted(hop2_dir.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(hop2_dir).as_posix()
            if rel == "report.json":
                continue
            data = path.read_bytes()
            outputs[rel] = data
            output_digests[rel] = sha256_bytes(data)

    hop_meta = [
        {
            "hop": 1,
            "source": src,
            "target": piv,
            "route": route1.name,
            "command": route1.command,
            "schema": route1.schema,
            "status": hop1_report.get("status", "unknown"),
        },
        {
            "hop": 2,
            "source": piv,
            "target": dst,
            "route": route2.name,
            "command": route2.command,
            "schema": route2.schema,
            "status": hop2_report.get("status", "unknown"),
        },
    ]
    traps: dict[str, str] = {}
    for rep in (hop1_report, hop2_report):
        raw_traps = rep.get("traps")
        if isinstance(raw_traps, dict):
            traps.update({str(k): str(v) for k, v in raw_traps.items()})

    report = build_report(
        "chained-v1",
        status=status,
        source_language=src,
        target_language=dst,
        frontend=f"chained({route1.name} -> {route2.name})",
        files=sorted(outputs),
        traps=traps,
        counts={
            "source_files": len(source_paths),
            "pivot_files": len(pivot_sources),
            "output_files": len(outputs),
            "hops": 2,
        },
        comparison=comparison,
        extra={
            "chained": True,
            "pivot": piv,
            "library": library,
            "direct_route_available": direct is not None,
            "direct_route": direct.command if direct is not None else None,
            "hops": hop_meta,
            "provenance": {
                "source_sha256": source_digests,
                "pivot_sha256": pivot_digests,
                "output_sha256": output_digests,
            },
        },
    )
    publish_outputs(dest_path, outputs, report)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point: ``python -m compiler_pipeline.routes.chained``."""
    parser = argparse.ArgumentParser(
        prog="python -m compiler_pipeline.routes.chained",
        description="Opt-in 2-hop chained migration (source -> pivot -> target).",
    )
    parser.add_argument("sources", nargs="*", type=Path, help="Source file(s), entry first")
    parser.add_argument("--from", dest="source", required=True, help="Source language")
    parser.add_argument("--to", dest="target", required=True, help="Target language")
    pivot_group = parser.add_mutually_exclusive_group(required=True)
    pivot_group.add_argument("--pivot", help="Intermediate pivot language")
    pivot_group.add_argument("--auto-pivot", action="store_true", help="Select the highest-ranked registered pivot")
    parser.add_argument("--out", "-o", type=Path, help="Destination directory (must not already exist)")
    parser.add_argument("--plan", action="store_true", help="Print JSON hop plan without migrating")
    parser.add_argument("--library", action="store_true", help="Migrate as a library where supported")
    parser.add_argument("--compare", action="store_true", help="Run differential verification against original source")
    parser.add_argument("--trusted", action="store_true", help="Authorize executing compiled binaries")
    args = parser.parse_args(argv)

    if args.auto_pivot:
        candidates = find_pivot_candidates(args.source, args.target)
        if not candidates:
            print(f"no valid 2-hop pivot route found for {args.source} -> {args.target}", file=sys.stderr)
            return 1
        pivot = candidates[0]
    else:
        pivot = args.pivot

    if args.plan:
        plan = explain_chained_route(args.source, pivot, args.target)
        print(json.dumps(plan, indent=2, sort_keys=True))
        return 0 if plan["valid"] else 1

    if not args.sources or args.out is None:
        parser.error("sources and --out are required unless --plan is used")

    try:
        report = migrate_chained(
            args.sources,
            args.out,
            source=args.source,
            pivot=pivot,
            target=args.target,
            compare=args.compare,
            trusted=args.trusted,
            library=args.library,
        )
    except RouteError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


__all__ = [
    "explain_chained_route",
    "find_pivot_candidates",
    "main",
    "migrate_chained",
]


if __name__ == "__main__":
    raise SystemExit(main())
