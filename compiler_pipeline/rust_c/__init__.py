"""Compiler-backed Rust 2021 -> C11 (`umig rust-c`) and C++17 (`umig rust-cpp`) migration route.

Validates input Rust with ``rustc --edition=2021 --emit=metadata``, parses safe
Rust 2021 (failing closed on ``unsafe``, ``async``/``await``, ``macro_rules!``,
``extern``, ``asm!``, ``dyn Trait``), emits standalone C11 or C++17 with a
compact header-only runtime preserving exact bit-width and overflow semantics,
and optionally executes live differential checks against ``rustc``.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NoReturn

from compiler_pipeline.native_tools import msvc_rust_env
from compiler_pipeline.routes.conformance import find_tool, observe
from compiler_pipeline.routes.contract import (
    RouteError,
    build_report,
    publish_outputs,
    sha256_bytes,
)
from repository_engine.trusted_tools import run

from .emit_c import CEmitter
from .emit_cpp import CppEmitter
from .parser import RustParseError
from .types import load_program

_RT_DIR = Path(__file__).resolve().parent / "runtime"
_RT_C = _RT_DIR / "umig_rust_rt.h"
_RT_CPP = _RT_DIR / "umig_rust_rt.hpp"

_CMAKE_C = """cmake_minimum_required(VERSION 3.16)
project(umig_rust_c LANGUAGES C)
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
{target_line}
target_include_directories(migrated PRIVATE include)
target_link_libraries(migrated PRIVATE m)
"""

_CMAKE_CPP = """cmake_minimum_required(VERSION 3.16)
project(umig_rust_cpp LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
{target_line}
target_include_directories(migrated PRIVATE include)
"""


# What gcc only warns about, but which would run wrongly.
_STRICT = ("-Werror=incompatible-pointer-types", "-Werror=int-conversion", "-Werror=implicit-function-declaration")


def _check_rust_source(entry: Path, *, is_lib: bool) -> tuple[bool, str]:
    rustc = find_tool("rustc")
    if rustc is None:
        return True, ""
    with TemporaryDirectory(prefix="umig-rustc-meta-") as tmp:
        cmd = [rustc, "--edition=2021", "--emit=metadata", "-o", str(Path(tmp) / "check.rmeta")]
        if is_lib:
            cmd.append("--crate-type=lib")
        cmd.append(str(entry))
        proc = run(cmd, cwd=entry.parent, env=msvc_rust_env(), timeout=60)
        if proc.returncode != 0:
            msg = (proc.stderr or proc.stdout).decode(errors="replace")
            return False, msg[:4000]
    return True, ""


def _build_native(root: Path, target: str, *, is_lib: bool) -> tuple[str, Path | None]:
    if target == "c":
        cc = find_tool("gcc", "clang")
        if cc is None:
            raise RouteError("missing C compiler (gcc or clang)")
        src = root / "src" / "migrated.c"
        inc = root / "include"
        if is_lib:
            obj = root / "migrated.o"
            cmd = [cc, "-std=c11", "-O0", *_STRICT, "-c", f"-I{inc}", str(src), "-o", str(obj)]
            res = run(cmd, cwd=root, timeout=120)
            if res.returncode != 0:
                raise RouteError(f"{Path(cc).stem} compilation failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
            return Path(cc).stem, obj
        exe = root / ("migrated.exe" if os.name == "nt" else "migrated")
        cmd = [cc, "-std=c11", "-O0", *_STRICT, f"-I{inc}", str(src), "-lm", "-o", str(exe)]
        res = run(cmd, cwd=root, timeout=120)
        if res.returncode != 0:
            raise RouteError(f"{Path(cc).stem} compilation failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
        return Path(cc).stem, exe
    cxx = find_tool("g++", "clang++")
    if cxx is None:
        raise RouteError("missing C++ compiler (g++ or clang++)")
    src = root / "src" / "migrated.cpp"
    inc = root / "include"
    if is_lib:
        obj = root / "migrated.o"
        cmd = [cxx, "-std=c++17", "-O0", "-c", f"-I{inc}", str(src), "-o", str(obj)]
        res = run(cmd, cwd=root, timeout=120)
        if res.returncode != 0:
            raise RouteError(f"{Path(cxx).stem} compilation failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
        return Path(cxx).stem, obj
    exe = root / ("migrated.exe" if os.name == "nt" else "migrated")
    cmd = [cxx, "-std=c++17", "-O0", f"-I{inc}", str(src), "-o", str(exe)]
    res = run(cmd, cwd=root, timeout=120)
    if res.returncode != 0:
        raise RouteError(f"{Path(cxx).stem} compilation failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
    return Path(cxx).stem, exe


def _compile_rustc_baseline(root: Path, entry: Path) -> tuple[bool, Path | None, str]:
    rustc = find_tool("rustc")
    if rustc is None:
        raise RouteError("missing rustc for differential comparison")
    rs_exe = root / ("original_rs.exe" if os.name == "nt" else "original_rs")
    res = run(
        [rustc, "--edition=2021", "-C", "overflow-checks=yes", "-C", "debuginfo=0", str(entry), "-o", str(rs_exe)],
        cwd=entry.parent,
        env=msvc_rust_env(),
        timeout=120,
    )
    if res.returncode != 0:
        return False, None, (res.stderr or res.stdout).decode(errors="replace")[:4000]
    return True, rs_exe, ""


def _compare_with_rustc(
    root: Path,
    entry: Path,
    target_exe: Path,
    compiler: str,
    *,
    rs_exe: Path | None = None,
) -> dict[str, object]:
    if rs_exe is None:
        ok_rs, rs_exe, rs_err = _compile_rustc_baseline(root, entry)
        if not ok_rs or rs_exe is None:
            raise RouteError("rustc build failed during comparison", [rs_err])
    wdir_0 = root / "cmp-0"
    wdir_1 = root / "cmp-1"
    wdir_0.mkdir()
    wdir_1.mkdir()
    with ThreadPoolExecutor(max_workers=2) as pool:
        rs_fut = pool.submit(observe, [str(rs_exe)], wdir_0)
        tg_fut = pool.submit(observe, [str(target_exe)], wdir_1)
        rc_rs, out_rs, err_rs = rs_fut.result()
        rc_tg, out_tg, err_tg = tg_fut.result()
    matched = (rc_rs, out_rs, err_rs) == (rc_tg, out_tg, err_tg)
    if not matched:
        diffs = []
        if rc_rs != rc_tg:
            diffs.append(f"exit: rust={rc_rs} target={rc_tg}")
        if out_rs != out_tg:
            diffs.append(f"stdout: rust={out_rs.decode(errors='replace')!r} target={out_tg.decode(errors='replace')!r}")
        if err_rs != err_tg:
            diffs.append(f"stderr: rust={err_rs.decode(errors='replace')!r} target={err_tg.decode(errors='replace')!r}")
        raise RouteError("Rust and target outputs differ", diffs)
    return {
        "matched": True,
        "compiler": compiler,
        "exit": rc_rs,
        "stdout_sha256": sha256_bytes(out_rs),
        "stderr_sha256": sha256_bytes(err_rs),
    }


def _emit_outputs(
    prog,
    target: str,
    *,
    is_lib: bool,
    elide_proved_checks: bool,
) -> tuple[dict[str, str | bytes], CEmitter | CppEmitter]:
    if target == "c":
        emitter: CEmitter | CppEmitter = CEmitter(prog, elide_proved_checks=elide_proved_checks)
        hdr, src = emitter.emit()
        cmake_target = "add_library(migrated STATIC src/migrated.c)" if is_lib else "add_executable(migrated src/migrated.c)"
        outputs: dict[str, str | bytes] = {
            "include/migrated.h": hdr,
            "src/migrated.c": src,
            "include/umig_rust_rt.h": _RT_C.read_text(encoding="utf-8"),
            "CMakeLists.txt": _CMAKE_C.format(target_line=cmake_target),
        }
        return outputs, emitter
    emitter = CppEmitter(prog, elide_proved_checks=elide_proved_checks)
    hdr, src = emitter.emit()
    cmake_target = "add_library(migrated STATIC src/migrated.cpp)" if is_lib else "add_executable(migrated src/migrated.cpp)"
    outputs = {
        "include/migrated.hpp": hdr,
        "src/migrated.cpp": src,
        "include/umig_rust_rt.hpp": _RT_CPP.read_text(encoding="utf-8"),
        "CMakeLists.txt": _CMAKE_CPP.format(target_line=cmake_target),
    }
    return outputs, emitter


def _publish_source_error(
    destination: str | Path,
    schema: str,
    target: str,
    frontend: str,
    rs_err: str,
) -> NoReturn:
    report = build_report(
        schema,
        status="source_error",
        source_language="rust",
        target_language=target,
        frontend=frontend,
        errors=[rs_err],
    )
    publish_outputs(Path(destination), {}, report)
    raise RouteError("rustc rejected source", [rs_err])


def migrate(
    sources: list[str | Path] | str | Path,
    destination: str | Path,
    *,
    target: str = "c",
    build: bool = True,
    compare: bool = False,
    trusted: bool = False,
    elide_proved_checks: bool = False,
    frontend: str = "auto",
) -> dict[str, object]:
    """Translate Rust 2021 source file(s) to standalone C11 or C++17."""
    if target not in ("c", "cpp"):
        raise RouteError(f"unsupported target language: {target!r} (expected 'c' or 'cpp')")
    if frontend not in ("auto", "rustc-syn", "builtin"):
        raise RouteError(f"unsupported frontend: {frontend!r} (expected 'auto', 'rustc-syn', or 'builtin')")
    if isinstance(sources, (str, Path)):
        src_list = [Path(sources).resolve()]
    else:
        src_list = [Path(s).resolve() for s in sources]
    if not src_list:
        raise RouteError("at least one Rust source file is required")
    for s in src_list:
        if not s.is_file():
            raise RouteError(f"source file not found: {s}")
    if compare and not trusted:
        raise RouteError("differential execution (--compare) requires --trusted")

    schema = "rust-c-v1" if target == "c" else "rust-cpp-v1"
    entry = src_list[0]
    active_frontend = "rustc --edition=2021 metadata + umig Rust 2021 AST"

    syn_meta: dict[str, object] | None = None
    if frontend in ("auto", "rustc-syn"):
        from .syn_frontend import ensure_tool_binary, parse_rust_with_syn
        if ensure_tool_binary() is not None:
            try:
                _, syn_meta = parse_rust_with_syn(entry.read_text(encoding="utf-8-sig"), filename=entry.name)
                active_frontend = "rustc + syn 2 AST + umig Rust 2021 lowering"
            except RustParseError as exc:
                if frontend == "rustc-syn" or "unsupported Rust construct" in str(exc):
                    report = build_report(
                        schema,
                        status="rejected",
                        source_language="rust",
                        target_language=target,
                        frontend=active_frontend,
                        errors=[str(exc)],
                    )
                    publish_outputs(Path(destination), {}, report)
                    raise RouteError(str(exc)) from exc
        elif frontend == "rustc-syn":
            raise RouteError("rustc-syn frontend requested but umig-rust-ast-tool binary is unavailable")

    # Quick parse check for main() presence before invoking rustc crate-type heuristic
    try:
        prog = load_program(src_list)
    except RustParseError as exc:
        report = build_report(
            schema,
            status="rejected",
            source_language="rust",
            target_language=target,
            frontend=active_frontend,
            errors=[str(exc)],
        )
        publish_outputs(Path(destination), {}, report)
        raise RouteError(str(exc)) from exc

    is_lib = not prog.has_main()
    status = "generated"
    comparison: dict[str, object] | None = None

    if not (build or compare):
        ok_rs, rs_err = _check_rust_source(entry, is_lib=is_lib)
        if not ok_rs:
            _publish_source_error(destination, schema, target, active_frontend, rs_err)
        outputs, emitter = _emit_outputs(
            prog, target, is_lib=is_lib, elide_proved_checks=elide_proved_checks
        )
    else:
        frontend = active_frontend
        try:
            outputs, emitter = _emit_outputs(
                prog, target, is_lib=is_lib, elide_proved_checks=elide_proved_checks
            )
        except Exception:
            ok_rs, rs_err = _check_rust_source(entry, is_lib=is_lib)
            if not ok_rs:
                _publish_source_error(destination, schema, target, frontend, rs_err)
            raise

        with TemporaryDirectory(prefix=f"umig-rust-{target}-") as tmp:
            work = Path(tmp)
            for rel, content in outputs.items():
                p = work / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content if isinstance(content, str) else content.decode("utf-8"), encoding="utf-8")

            if compare and not is_lib:
                compiler = ""
                artifact: Path | None = None
                with ThreadPoolExecutor(max_workers=2) as pool:
                    rs_fut = pool.submit(_compile_rustc_baseline, work, entry)
                    native_fut = pool.submit(_build_native, work, target, is_lib=False)
                    ok_rs, rs_exe, rs_err = rs_fut.result()
                    if ok_rs:
                        compiler, artifact = native_fut.result()
                if not ok_rs:
                    _publish_source_error(destination, schema, target, frontend, rs_err)
                status = "compiled"
                if artifact is None or rs_exe is None:
                    raise RouteError("cannot run --compare on a library crate without fn main()")
                comparison = _compare_with_rustc(work, entry, artifact, compiler, rs_exe=rs_exe)
                status = "tested-only"
            else:
                compiler = ""
                artifact = None
                with ThreadPoolExecutor(max_workers=2) as pool:
                    rs_fut = pool.submit(_check_rust_source, entry, is_lib=is_lib)
                    native_fut = pool.submit(_build_native, work, target, is_lib=is_lib)
                    ok_rs, rs_err = rs_fut.result()
                    if ok_rs:
                        compiler, artifact = native_fut.result()
                if not ok_rs:
                    _publish_source_error(destination, schema, target, frontend, rs_err)
                status = "compiled"
                if compare:
                    if is_lib or artifact is None:
                        raise RouteError("cannot run --compare on a library crate without fn main()")
                    comparison = _compare_with_rustc(work, entry, artifact, compiler)
                    status = "tested-only"

    report = build_report(
        schema,
        status=status,
        source_language="rust",
        target_language=target,
        frontend=frontend,
        files=sorted(outputs.keys()),
        traps=prog.traps,
        counts={
            "source_files": len(prog.source_files),
            "structs": len(prog.structs),
            "enums": len(prog.enums),
            "functions": len([k for k in prog.functions if "::" not in k]),
            "methods": len(prog.methods),
            "traps": len(prog.traps),
            "elided_overflow_checks": emitter.elided_overflow_checks,
        },
        comparison=comparison,
    )
    publish_outputs(Path(destination), outputs, report)
    return report


__all__ = ["RustParseError", "RouteError", "migrate"]
