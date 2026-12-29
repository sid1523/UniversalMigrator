"""Unified migration front door (`umig migrate`).

Dispatches by default to registered compiler-backed routes in
``compiler_pipeline.routes.COMPILER_ROUTES``, supports opt-in 2-hop chained
pivots via ``--chained`` / ``--pivot`` / ``--auto-pivot``, and permits explicit
fallback to the frozen UIR engine only when ``--fallback uir`` is passed.
"""
from __future__ import annotations

import argparse
from collections.abc import Sequence
import importlib
import json
from pathlib import Path
import sys

from . import (
    CompilerRoute,
    FROZEN_LANGUAGES,
    describe_route,
    find_pivot_candidates,
    get_route,
)
from . import chained as chained_mod
from .contract import (
    RouteError,
    new_destination,
    publish_outputs,
    sha256_bytes,
    source_files,
)

_LANG_SUFFIXES: dict[str, frozenset[str]] = {
    "c": frozenset({".c", ".h"}),
    "cpp": frozenset({".cpp", ".cc", ".cxx", ".h", ".hh", ".hpp", ".hxx"}),
    "java": frozenset({".java"}),
    "csharp": frozenset({".cs"}),
    "python": frozenset({".py"}),
    "rust": frozenset({".rs"}),
    "javascript": frozenset({".js", ".mjs", ".cjs"}),
    "typescript": frozenset({".ts", ".tsx", ".mts"}),
}


def plan_migration(
    source: str,
    target: str,
    *,
    chained: bool = False,
    pivot: str | None = None,
    auto_pivot: bool = False,
    fallback: str | None = None,
) -> dict[str, object]:
    """Return a structured dry-run plan for ``source -> target`` without touching disk."""
    src = source.strip().lower()
    dst = target.strip().lower()
    want_chained = chained or bool(pivot) or auto_pivot

    if src not in FROZEN_LANGUAGES:
        return {
            "schema": "migrate-plan-v1",
            "mode": "invalid",
            "valid": False,
            "source": src,
            "target": dst,
            "tier": None,
            "reasons": [f"unsupported source language: {src!r}"],
            "proof": False,
        }
    if dst not in FROZEN_LANGUAGES:
        return {
            "schema": "migrate-plan-v1",
            "mode": "invalid",
            "valid": False,
            "source": src,
            "target": dst,
            "tier": None,
            "reasons": [f"unsupported target language: {dst!r}"],
            "proof": False,
        }
    if src == dst:
        return {
            "schema": "migrate-plan-v1",
            "mode": "invalid",
            "valid": False,
            "source": src,
            "target": dst,
            "tier": None,
            "reasons": [f"source and target languages must differ (both {src!r})"],
            "proof": False,
        }
    if want_chained and fallback:
        return {
            "schema": "migrate-plan-v1",
            "mode": "invalid",
            "valid": False,
            "source": src,
            "target": dst,
            "tier": None,
            "reasons": ["cannot combine --chained/--pivot/--auto-pivot with --fallback"],
            "proof": False,
        }
    if pivot and auto_pivot:
        return {
            "schema": "migrate-plan-v1",
            "mode": "invalid",
            "valid": False,
            "source": src,
            "target": dst,
            "tier": None,
            "reasons": ["cannot combine --pivot and --auto-pivot"],
            "proof": False,
        }

    pivots = find_pivot_candidates(src, dst)
    if want_chained:
        chosen_pivot = pivot.strip().lower() if pivot else (pivots[0] if pivots else "")
        if not chosen_pivot:
            return {
                "schema": "migrate-plan-v1",
                "mode": "chained",
                "valid": False,
                "source": src,
                "target": dst,
                "tier": "chained",
                "pivot_candidates": pivots,
                "reasons": [f"no valid 2-hop pivot route found for {src} -> {dst}"],
                "proof": False,
            }
        chain_plan = chained_mod.explain_chained_route(src, chosen_pivot, dst)
        return {
            **chain_plan,
            "mode": "chained",
            "tier": "chained",
        }

    info = describe_route(src, dst)
    direct = get_route(src, dst)
    if direct is not None:
        return {
            "schema": "migrate-plan-v1",
            "mode": "direct",
            "valid": True,
            "source": src,
            "target": dst,
            "tier": direct.tier,
            "route": info["direct"],
            "pivot_candidates": pivots,
            "reasons": [],
            "proof": False,
        }

    if fallback == "uir":
        return {
            "schema": "migrate-plan-v1",
            "mode": "uir-fallback",
            "valid": True,
            "source": src,
            "target": dst,
            "tier": "uir-fallback",
            "route": None,
            "pivot_candidates": pivots,
            "reasons": [],
            "proof": False,
        }

    hint_parts: list[str] = []
    if pivots:
        hint_parts.append(f"pass --chained --auto-pivot (candidates: {', '.join(pivots)})")
    hint_parts.append("pass --fallback uir to explicitly use the experimental UIR engine")
    return {
        "schema": "migrate-plan-v1",
        "mode": "unavailable",
        "valid": False,
        "source": src,
        "target": dst,
        "tier": None,
        "route": None,
        "pivot_candidates": pivots,
        "reasons": [f"no direct compiler-backed route for {src} -> {dst}; " + " or ".join(hint_parts)],
        "proof": False,
    }


def _dispatch_direct(
    route: CompilerRoute,
    sources: list[Path],
    out_dir: Path,
    *,
    build: bool,
    compare: bool,
    trusted: bool,
    library: bool,
) -> dict[str, object]:
    if compare and not trusted:
        raise RouteError("differential verification (--compare) requires --trusted")
    mod = importlib.import_module(route.module)
    name = route.module

    if name == "compiler_pipeline.java_csharp":
        mig = mod.migrate(sources, out_dir)
        status = "generated"
        binary: str | None = None
        if build:
            binary = str(mod.build(mig, library=library))
            status = "compiled"
        raw_rep = getattr(mig, "report", {})
        return {
            "schema": route.schema,
            "status": status,
            "source_language": route.source,
            "target_language": route.target,
            "frontend": route.frontend,
            "tier": route.tier,
            "files": list(raw_rep.get("files", [])),
            "traps": dict(raw_rep.get("traps", {})),
            "errors": [],
            "binary": binary,
            "proof": False,
        }

    if name == "compiler_pipeline.c_rust":
        rep = dict(mod.migrate(sources, out_dir, build=build, compare=compare, trusted=trusted))
    elif name == "compiler_pipeline.rust_c":
        rep = dict(mod.migrate(sources, out_dir, target=route.target, build=build, compare=compare, trusted=trusted))
    elif name == "compiler_pipeline.py_target":
        rep = dict(mod.migrate(sources, out_dir, target=route.target, build=build, compare=compare, trusted=trusted, library=library))
    elif name == "compiler_pipeline.java_python":
        compare_runs = [{"args": [], "stdin": b""}] if compare else ()
        rep = dict(mod.migrate(sources, out_dir, compare_runs=compare_runs, trusted=trusted))
    elif name == "compiler_pipeline.csharp_java":
        compare_runs = [{"args": [], "stdin": b""}] if compare else ()
        rep = dict(mod.migrate(sources, out_dir, build=build, compare_runs=compare_runs, trusted=trusted))
    elif name == "compiler_pipeline.ts_python":
        rep = dict(mod.migrate(sources, out_dir, compare=compare, trusted=trusted))
    elif name in (
        "compiler_pipeline.c_python",
        "compiler_pipeline.python_java",
        "compiler_pipeline.rust_java",
        "compiler_pipeline.cpp_csharp",
        "compiler_pipeline.routes.c_cpp",
    ):
        rep = dict(mod.migrate(sources, out_dir, build=build, compare=compare, trusted=trusted, library=library))
    else:
        rep = dict(mod.migrate(sources, out_dir, build=build, compare=compare, trusted=trusted))

    rep.setdefault("tier", route.tier)
    return rep


def _dispatch_uir_fallback(
    sources: list[Path],
    out_dir: Path,
    *,
    source: str,
    target: str,
    build: bool,
    compare: bool,
    trusted: bool,
    library: bool,
) -> dict[str, object]:
    if compare:
        if not trusted:
            raise RouteError("differential verification (--compare) requires --trusted")
        raise RouteError("--compare is not supported with --fallback uir; use a compiler-backed or --chained route")

    from universal_migrator.uir.check import check_target
    from universal_migrator.uir.frontends import parse_to_uir
    from universal_migrator.uir.pipeline import (
        OUT_FILE_BY_LANG,
        _finish,
        merge_modules,
        migrate_source,
    )

    dest = new_destination(out_dir)
    include_main = not library
    try:
        if len(sources) == 1:
            src_path = sources[0]
            code = migrate_source(
                src_path.read_text(encoding="utf-8-sig"),
                source,
                target,
                module_name=src_path.stem,
                current_file=src_path,
                include_main=include_main,
                use_cache=False,
            )
        else:
            mods = [
                parse_to_uir(
                    p.read_text(encoding="utf-8-sig"),
                    source,
                    module_name=p.stem,
                    current_file=p,
                )
                for p in sources
            ]
            merged = merge_modules(mods, sources[0].stem, source)
            code = _finish(merged, target, include_main=include_main, optimize=True)
        if build:
            check_target(code, target, library=library)
    except (ValueError, RuntimeError, OSError, SyntaxError) as exc:
        raise RouteError(f"UIR fallback migration ({source} -> {target}) failed: {exc}") from exc

    out_name = OUT_FILE_BY_LANG[target]
    code_bytes = code.encode("utf-8")
    report: dict[str, object] = {
        "schema": "uir-report-v1",
        "tier": "uir-fallback",
        "status": "compiled" if build else "generated",
        "fidelity": "unverified",
        "experimental": True,
        "source_language": source,
        "target_language": target,
        "source_files": [str(p) for p in sources],
        "output_file": out_name,
        "output_digest": sha256_bytes(code_bytes),
        "proof": False,
    }
    publish_outputs(dest, {out_name: code_bytes}, report)
    return report


def run_migration(
    sources: Sequence[str | Path] | str | Path,
    out_dir: str | Path,
    *,
    source: str,
    target: str,
    chained: bool = False,
    pivot: str | None = None,
    auto_pivot: bool = False,
    fallback: str | None = None,
    build: bool = True,
    compare: bool = False,
    trusted: bool = False,
    library: bool = False,
) -> dict[str, object]:
    """Execute a migration through the unified front door."""
    plan = plan_migration(
        source,
        target,
        chained=chained,
        pivot=pivot,
        auto_pivot=auto_pivot,
        fallback=fallback,
    )
    if not plan["valid"]:
        reasons = [str(r) for r in plan.get("reasons", [])]
        raise RouteError(reasons[0] if reasons else f"cannot migrate {source} -> {target}", reasons[1:])

    src = str(plan["source"])
    dst = str(plan["target"])
    raw = [sources] if isinstance(sources, (str, Path)) else list(sources)
    if not raw:
        raise RouteError("at least one source file or directory is required")

    mode = str(plan["mode"])
    if mode == "chained":
        chosen_pivot = str(plan["pivot"])
        rep = dict(
            chained_mod.migrate_chained(
                raw,
                out_dir,
                source=src,
                pivot=chosen_pivot,
                target=dst,
                compare=compare,
                trusted=trusted,
                library=library,
            )
        )
        rep.setdefault("tier", "chained")
        return rep

    suffixes = _LANG_SUFFIXES.get(src, frozenset())
    resolved = source_files(raw, suffixes) if suffixes else [Path(p).resolve() for p in raw]
    if not resolved:
        raise RouteError(f"no {src} source files found in inputs")

    if mode == "direct":
        route = get_route(src, dst)
        assert route is not None
        return _dispatch_direct(
            route,
            resolved,
            Path(out_dir),
            build=build,
            compare=compare,
            trusted=trusted,
            library=library,
        )

    if mode == "uir-fallback":
        return _dispatch_uir_fallback(
            resolved,
            Path(out_dir),
            source=src,
            target=dst,
            build=build,
            compare=compare,
            trusted=trusted,
            library=library,
        )

    raise RouteError(f"unsupported migration mode: {mode!r}")


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for ``umig migrate``."""
    parser = argparse.ArgumentParser(
        prog="umig migrate",
        description=(
            "Unified source-to-source migration front door.\n"
            "Dispatches to registered compiler-backed routes by default; use --chained\n"
            "for opt-in 2-hop pivots or --fallback uir for explicit experimental UIR fallback."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("sources", nargs="*", type=Path, help="Source file(s) or directory")
    parser.add_argument("--from", dest="source", required=True, choices=FROZEN_LANGUAGES, help="Source language")
    parser.add_argument("--to", dest="target", required=True, choices=FROZEN_LANGUAGES, help="Target language")
    parser.add_argument("-o", "--out", type=Path, help="Destination directory (must not already exist)")
    parser.add_argument("--chained", action="store_true", help="Use opt-in 2-hop chained pivot migration")
    parser.add_argument("--pivot", choices=FROZEN_LANGUAGES, help="Explicit intermediate pivot language (implies --chained)")
    parser.add_argument("--auto-pivot", action="store_true", help="Select the highest-ranked 2-hop pivot (implies --chained)")
    parser.add_argument(
        "--fallback",
        choices=("uir",),
        help="Explicit fallback engine when no direct compiler-backed route exists",
    )
    parser.add_argument("--no-build", action="store_true", help="Skip target build/syntax check where supported")
    parser.add_argument("--compare", action="store_true", help="Run differential verification against original source")
    parser.add_argument("--trusted", action="store_true", help="Authorize executing compiled binaries for --compare")
    parser.add_argument("--library", action="store_true", help="Emit a library target without main() where supported")
    parser.add_argument("--dry-run", "--plan", dest="plan", action="store_true", help="Print JSON routing plan without migrating")
    args = parser.parse_args(argv)

    if args.plan:
        plan = plan_migration(
            args.source,
            args.target,
            chained=args.chained,
            pivot=args.pivot,
            auto_pivot=args.auto_pivot,
            fallback=args.fallback,
        )
        print(json.dumps(plan, indent=2, sort_keys=True))
        return 0 if plan["valid"] else 1

    if not args.sources or args.out is None:
        parser.error("sources and --out are required unless --plan/--dry-run is used")

    try:
        report = run_migration(
            args.sources,
            args.out,
            source=args.source,
            target=args.target,
            chained=args.chained,
            pivot=args.pivot,
            auto_pivot=args.auto_pivot,
            fallback=args.fallback,
            build=not args.no_build,
            compare=args.compare,
            trusted=args.trusted,
            library=args.library,
        )
    except (RouteError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


__all__ = ["RouteError", "main", "plan_migration", "run_migration"]


if __name__ == "__main__":
    raise SystemExit(main())
