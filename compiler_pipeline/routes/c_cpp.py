"""Compiler-backed C11 to C++17/20 compatibility route (`umig c-cpp`).

Promotes ``compiler_pipeline.native.cxx_port`` into a first-class route under
the shared ``compiler_pipeline.routes.contract`` model (`c-cpp-v1`, atomic
publication, honest ``proof: False`` reports, and optional differential
comparison).
"""
from __future__ import annotations

import argparse
from collections.abc import Sequence
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from compiler_pipeline.native.cxx_port import (
    CxxPortError,
    UnitOptions,
    render_cxx_units,
)

from .conformance import clang_target, compare_outputs, observe, show
from .contract import (
    RouteError,
    build_report,
    new_destination,
    publish_outputs,
    sha256_bytes,
    source_files,
)

_C_SUFFIXES = frozenset({".c", ".h"})
_MAIN_RE = re.compile(r"\bint\s+main\s*\(|\bmain\s*\(")


def _normalize_inputs(sources: Sequence[str | Path] | str | Path) -> list[Path]:
    raw = [sources] if isinstance(sources, (str, Path)) else list(sources)
    if not raw:
        raise RouteError("at least one C source file or directory is required")
    found = source_files(raw, _C_SUFFIXES)
    c_units = [p for p in found if p.suffix.lower() == ".c"]
    if not c_units:
        raise RouteError("no C translation units (.c) found in inputs")
    return c_units


def _resolve_root_and_includes(
    c_units: list[Path],
    include_dirs: Sequence[str | Path],
) -> tuple[Path, tuple[str, ...]]:
    inc_paths: list[Path] = []
    for inc in include_dirs:
        p = Path(inc)
        if not p.is_absolute():
            # Allow include dirs specified either relative to CWD or to the first unit's directory.
            candidate_cwd = p.resolve()
            candidate_src = (c_units[0].parent / p).resolve()
            p = candidate_src if candidate_src.is_dir() else candidate_cwd
        else:
            p = p.resolve()
        if not p.is_dir():
            raise RouteError(f"include directory not found: {inc}")
        inc_paths.append(p)

    all_dirs = [u.parent for u in c_units] + inc_paths
    try:
        common = Path(os.path.commonpath([str(d) for d in all_dirs])).resolve()
    except ValueError as exc:
        raise RouteError("C source files and include directories must share a common root") from exc

    rel_includes: list[str] = []
    for p in inc_paths:
        rel = p.relative_to(common).as_posix()
        rel_includes.append("." if not rel else rel)
    return common, tuple(dict.fromkeys(rel_includes))


def _find_cxx_compiler() -> str | None:
    return shutil.which("clang++") or shutil.which("g++")


def _find_c_compiler() -> str | None:
    return shutil.which("clang") or shutil.which("gcc")


def _target(compiler: str) -> tuple[str, ...]:
    return clang_target("g++", "gcc") if Path(compiler).stem.lower().startswith("clang") else ()


def _build_cpp_outputs(
    outputs: dict[str, bytes],
    work: Path,
    *,
    standard: int,
    is_library: bool,
) -> tuple[str, Path | None]:
    compiler = _find_cxx_compiler()
    if not compiler:
        raise RouteError("no C++ compiler (clang++ or g++) available on PATH to verify build")

    cpp_paths: list[Path] = []
    for rel, data in sorted(outputs.items()):
        target = work / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        if target.suffix.lower() == ".cpp":
            cpp_paths.append(target)

    if is_library:
        for cpp_file in cpp_paths:
            obj = cpp_file.with_suffix(".o")
            proc = subprocess.run(
                [compiler, *_target(compiler), f"-std=c++{standard}", "-c", str(cpp_file), "-o", str(obj)],
                cwd=work,
                capture_output=True,
                text=True,
                timeout=60,
            )
            if proc.returncode != 0:
                msg = (proc.stderr or proc.stdout).strip()[:2000]
                raise RouteError(f"{Path(compiler).stem} failed to compile {cpp_file.name}", [msg])
        return Path(compiler).stem, None

    exe = work / ("migrated_cpp.exe" if sys.platform == "win32" else "migrated_cpp")
    proc = subprocess.run(
        [compiler, *_target(compiler), f"-std=c++{standard}", *(str(p) for p in cpp_paths), "-o", str(exe)],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout).strip()[:2000]
        raise RouteError(f"{Path(compiler).stem} failed to link migrated C++ program", [msg])
    return Path(compiler).stem, exe


def _build_c_original(
    c_units: list[Path],
    root: Path,
    rel_includes: tuple[str, ...],
    defines: Sequence[str],
    work: Path,
) -> tuple[str, Path]:
    compiler = _find_c_compiler()
    if not compiler:
        raise RouteError("no C compiler (clang or gcc) available on PATH for differential comparison")
    exe = work / ("original_c.exe" if sys.platform == "win32" else "original_c")
    cmd = [compiler, *_target(compiler), "-std=c11"]
    for inc in rel_includes:
        cmd.extend(["-I", str((root / inc).resolve())])
    for dfn in defines:
        cmd.append(f"-D{dfn}")
    cmd.extend(str(p) for p in c_units)
    if sys.platform != "win32":
        cmd.append("-lm")   # part of the C library on Windows only
    cmd.extend(["-o", str(exe)])
    proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout).strip()[:2000]
        raise RouteError(f"{Path(compiler).stem} failed to compile original C source", [msg])
    return Path(compiler).stem, exe


def migrate(
    sources: Sequence[str | Path] | str | Path,
    out_dir: str | Path,
    *,
    build: bool = True,
    compare: bool = False,
    trusted: bool = False,
    standard: int = 17,
    include_dirs: Sequence[str | Path] = (),
    defines: Sequence[str] = (),
    library: bool = False,
) -> dict[str, object]:
    """Migrate C11 translation unit(s) to Clang-checked C++17/20 and publish atomically."""
    if standard not in (17, 20):
        raise RouteError(f"unsupported C++ standard {standard!r}; expected 17 or 20")
    if compare and not trusted:
        raise RouteError("differential verification (--compare) requires --trusted")
    if compare and library:
        raise RouteError("--compare needs a program, not a library")

    c_units = _normalize_inputs(sources)
    dest_path = new_destination(out_dir)
    root, rel_includes = _resolve_root_and_includes(c_units, include_dirs)

    unit_opts = UnitOptions(
        include_dirs=rel_includes,
        defines=tuple(defines),
        standard="c11",
    )
    unit_map = {unit.relative_to(root).as_posix(): unit_opts for unit in c_units}

    try:
        artifacts, cxx_report = render_cxx_units(root, unit_map, cxx_standard=standard)
    except (CxxPortError, ValueError, OSError) as exc:
        msg = str(exc)
        if "requires clang and clang++ on PATH" in msg:
            raise RouteError(
                "c-cpp route requires clang and clang++ on PATH",
                [msg],
            ) from exc
        raise RouteError(f"c-cpp porting failed: {msg}") from exc

    has_main = any(
        _MAIN_RE.search(data.decode("utf-8", errors="replace"))
        for data in artifacts.values()
    )
    is_library = library or not has_main
    if compare and is_library:
        raise RouteError("--compare requires a C program defining main()")

    status = "generated"
    build_compiler: str | None = None
    comparison: dict[str, object] | None = None

    if build or compare:
        with TemporaryDirectory(prefix="umig-c-cpp-build-") as tmp:
            work = Path(tmp)
            build_compiler, cpp_exe = _build_cpp_outputs(
                artifacts,
                work,
                standard=standard,
                is_library=is_library,
            )
            status = "compiled"
            if compare:
                assert cpp_exe is not None
                c_compiler, c_exe = _build_c_original(
                    c_units,
                    root,
                    rel_includes,
                    defines,
                    work,
                )
                src_cwd = work / "run-c"
                tgt_cwd = work / "run-cpp"
                src_cwd.mkdir()
                tgt_cwd.mkdir()
                want = observe([str(c_exe)], src_cwd)
                got = observe([str(cpp_exe)], tgt_cwd)
                verdict = compare_outputs(want, got)
                if not verdict["matched"]:
                    details = [
                        f"{name}: c={show(a)} cpp={show(b)}"
                        for name, a, b in zip(("exit", "stdout", "stderr"), want, got)
                        if a != b
                    ]
                    raise RouteError("c-cpp differential verification outputs differ", details)
                comparison = {
                    "matched": True,
                    "source_compiler": c_compiler,
                    "target_compiler": build_compiler,
                    "exit": want[0],
                    "stdout_sha256": sha256_bytes(want[1]),
                    "stderr_sha256": sha256_bytes(want[2]),
                }
                status = "tested-only"

    report = build_report(
        "c-cpp-v1",
        status=status,
        source_language="c",
        target_language="cpp",
        frontend=f"clang JSON AST + clang++ C++{standard} compatibility lowering",
        files=sorted(artifacts),
        traps={},
        errors=[],
        counts={
            "source_files": len(c_units),
            "output_files": len(artifacts),
            "renamed_identifiers": len(cxx_report.get("renamed_identifiers", {})),
            "macro_projected_units": len(cxx_report.get("macro_projected_units", [])),
        },
        comparison=comparison,
        extra={
            "tier": "direct-compiler",
            "cxx_standard": standard,
            "library": is_library,
            "compiler": build_compiler,
            "renamed_identifiers": dict(cxx_report.get("renamed_identifiers", {})),
            "macro_projected_units": list(cxx_report.get("macro_projected_units", [])),
            "inputs_sha256": dict(cxx_report.get("inputs", {})),
            "outputs_sha256": dict(cxx_report.get("outputs", {})),
        },
    )
    publish_outputs(dest_path, artifacts, report)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for ``umig c-cpp``."""
    parser = argparse.ArgumentParser(
        prog="umig c-cpp",
        description="Port C11 translation unit(s) to Clang-checked C++17/20.",
    )
    parser.add_argument("sources", nargs="*", type=Path, help="C source file(s) or directory")
    parser.add_argument("--out", "-o", type=Path, help="Output directory (must not already exist)")
    parser.add_argument(
        "--standard",
        type=int,
        choices=(17, 20),
        default=17,
        help="Target C++ standard (17 or 20; default: 17)",
    )
    parser.add_argument(
        "-I", "--include-dir",
        dest="include_dirs",
        action="append",
        default=[],
        help="Additional project include directory",
    )
    parser.add_argument(
        "-D", "--define",
        dest="defines",
        action="append",
        default=[],
        help="Preprocessor definition (NAME or NAME=VALUE)",
    )
    parser.add_argument("--no-build", action="store_true", help="Skip target C++ compilation check")
    parser.add_argument("--compare", action="store_true", help="Compare original C and migrated C++ outputs")
    parser.add_argument("--trusted", action="store_true", help="Authorize executing compiled binaries for --compare")
    parser.add_argument("--library", action="store_true", help="Compile as library object(s) without linking main()")
    args = parser.parse_args(argv)
    if not args.sources or args.out is None:
        parser.error("sources and --out are required")
    try:
        report = migrate(
            args.sources,
            args.out,
            build=not args.no_build,
            compare=args.compare,
            trusted=args.trusted,
            standard=args.standard,
            include_dirs=args.include_dirs,
            defines=args.defines,
            library=args.library,
        )
    except (RouteError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


__all__ = ["RouteError", "main", "migrate"]


if __name__ == "__main__":
    raise SystemExit(main())
