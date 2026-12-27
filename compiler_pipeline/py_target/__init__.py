"""Compiler-backed Python 3 -> all 7 targets (`umig py-migrate`) built over UIR + LIR.

Reuses ``universal_migrator.uir`` (frontend, Python library helpers, multi-file
linker) and ``compiler_pipeline.lir_emit`` (all 7 emitters), adding:
- CPython ``ast.parse`` / ``compile`` source validation gate (``source_error``)
- Modern Python AST desugaring (``match``/``case``, walrus ``:=``, ``set``,
  ``try``/``finally``, nested ``def``/local ``lambda``, ``Enum.value``, tuple
  returns on C/Java/C#, and pure-Python stdlib helpers)
- Standalone project scaffolding + real compiler build gates
- Optional live differential verification against CPython (``tested-only``)
"""
from __future__ import annotations

import ast
import json
import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.native_tools import msvc_rust_env
from compiler_pipeline.routes.contract import (
    RouteError,
    build_report,
    publish_outputs,
    sha256_bytes,
)
from compiler_pipeline.routes.javac_toolchain import find_jdk17
from compiler_pipeline.routes.node_toolchain import find_node, find_typescript
from compiler_pipeline.routes.roslyn_toolchain import find_csc
from repository_engine.trusted_tools import run
from universal_migrator.uir.check import check_target
from universal_migrator.uir.pipeline import OUT_FILE_BY_LANG, migrate_source
from universal_migrator.uir.python_project import link_python

from .desugar import desugar_python

TARGETS: tuple[str, ...] = ("c", "cpp", "java", "rust", "csharp", "javascript", "typescript")

_CMAKE_C = """cmake_minimum_required(VERSION 3.16)
project(umig_py_c LANGUAGES C)
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
{target_line}
target_link_libraries(migrated PRIVATE m)
"""
_CMAKE_CPP = """cmake_minimum_required(VERSION 3.16)
project(umig_py_cpp LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
{target_line}
"""
_CARGO_TOML = """[package]
name = "migrated"
version = "0.1.0"
edition = "2021"
"""
_CSPROJ = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>{out_type}</OutputType>
    <TargetFramework>net8.0</TargetFramework>
    <ImplicitUsings>disable</ImplicitUsings>
    <Nullable>disable</Nullable>
  </PropertyGroup>
</Project>
"""
_TSCONFIG = json.dumps(
    {
        "compilerOptions": {
            "target": "ES2022",
            "module": "ESNext",
            "moduleResolution": "bundler",
            "strict": True,
            "skipLibCheck": True,
        },
        "include": ["migrated.ts"],
    },
    indent=2,
) + "\n"


def _package_outputs(code: str, target: str, *, library: bool) -> tuple[str, dict[str, str]]:
    if target == "c":
        tl = "add_library(migrated STATIC migrated.c)" if library else "add_executable(migrated migrated.c)"
        return "migrated.c", {"migrated.c": code, "CMakeLists.txt": _CMAKE_C.format(target_line=tl)}
    if target == "cpp":
        tl = "add_library(migrated STATIC migrated.cpp)" if library else "add_executable(migrated migrated.cpp)"
        return "migrated.cpp", {"migrated.cpp": code, "CMakeLists.txt": _CMAKE_CPP.format(target_line=tl)}
    if target == "java":
        return "Main.java", {"Main.java": code}
    if target == "rust":
        rel = "src/lib.rs" if library else "src/main.rs"
        return rel, {rel: code, "Cargo.toml": _CARGO_TOML}
    if target == "csharp":
        out_type = "Library" if library else "Exe"
        return "Program.cs", {"Program.cs": code, "Migrated.csproj": _CSPROJ.format(out_type=out_type)}
    if target == "javascript":
        pkg = json.dumps({"name": "migrated", "type": "module", "main": "migrated.mjs"}, indent=2) + "\n"
        return "migrated.mjs", {"migrated.mjs": code, "package.json": pkg}
    if target == "typescript":
        pkg = json.dumps({"name": "migrated", "type": "module", "main": "migrated.ts"}, indent=2) + "\n"
        return "migrated.ts", {"migrated.ts": code, "package.json": pkg, "tsconfig.json": _TSCONFIG}
    raise RouteError(f"unsupported target language: {target!r}")


def _validate_python_sources(src_list: list[Path]) -> tuple[bool, str]:
    for s in src_list:
        try:
            text = s.read_text(encoding="utf-8-sig")
            tree = ast.parse(text, filename=str(s))
            compile(tree, str(s), "exec", dont_inherit=True)
        except SyntaxError as exc:
            return False, f"{s}:{exc.lineno}:{exc.offset}: {exc.msg}"
    return True, ""


def _build_and_get_runner(work: Path, target: str, main_rel: str, *, library: bool) -> tuple[str, list[str] | None]:
    src = work / main_rel
    if target == "c":
        cc = shutil.which("gcc") or shutil.which("clang")
        if not cc:
            raise RouteError("missing C compiler (gcc or clang)")
        if library:
            res = run([cc, "-std=c11", "-O1", "-c", str(src), "-o", str(work / "migrated.o")], cwd=work, timeout=120)
            if res.returncode:
                raise RouteError(f"{Path(cc).stem} failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
            return Path(cc).stem, None
        exe = work / ("migrated.exe" if os.name == "nt" else "migrated")
        res = run([cc, "-std=c11", "-O1", str(src), "-lm", "-o", str(exe)], cwd=work, timeout=120)
        if res.returncode:
            raise RouteError(f"{Path(cc).stem} failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
        return Path(cc).stem, [str(exe)]
    if target == "cpp":
        cxx = shutil.which("g++") or shutil.which("clang++")
        if not cxx:
            raise RouteError("missing C++ compiler (g++ or clang++)")
        if library:
            res = run([cxx, "-std=c++17", "-O1", "-c", str(src), "-o", str(work / "migrated.o")], cwd=work, timeout=120)
            if res.returncode:
                raise RouteError(f"{Path(cxx).stem} failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
            return Path(cxx).stem, None
        exe = work / ("migrated.exe" if os.name == "nt" else "migrated")
        res = run([cxx, "-std=c++17", "-O1", str(src), "-o", str(exe)], cwd=work, timeout=120)
        if res.returncode:
            raise RouteError(f"{Path(cxx).stem} failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
        return Path(cxx).stem, [str(exe)]
    if target == "rust":
        rustc = shutil.which("rustc")
        if not rustc:
            raise RouteError("missing rustc")
        if library:
            res = run([rustc, "--edition=2021", "--crate-type=lib", str(src), "-o", str(work / "libmigrated.rlib")], cwd=work, env=msvc_rust_env(), timeout=120)
            if res.returncode:
                raise RouteError("rustc failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
            return "rustc", None
        exe = work / ("migrated.exe" if os.name == "nt" else "migrated")
        res = run([rustc, "--edition=2021", str(src), "-o", str(exe)], cwd=work, env=msvc_rust_env(), timeout=120)
        if res.returncode:
            raise RouteError("rustc failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
        return "rustc", [str(exe)]
    if target == "java":
        javac, java = find_jdk17()
        res = run([javac, "-proc:none", "-encoding", "UTF-8", "--release", "17", str(src)], cwd=work, timeout=120)
        if res.returncode:
            raise RouteError("javac failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
        return "javac17", None if library else [java, "-cp", str(work), "Main"]
    if target == "csharp":
        csc_cmd = find_csc()
        if not csc_cmd:
            chk = check_target(src.read_text(encoding="utf-8"), "csharp", library=library)
            return chk["tool"], None
        out_bin = work / ("Program.dll" if library else "Program.exe")
        res = run([*csc_cmd, "-nologo", "-langversion:latest", "-target:library" if library else "-target:exe", f"-out:{out_bin}", str(src)], cwd=work, timeout=120)
        if res.returncode:
            raise RouteError("csc failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
        return "csc", None if library else [str(out_bin)]
    if target == "javascript":
        node = find_node()
        res = run([node, "--check", str(src)], cwd=work, timeout=60)
        if res.returncode:
            raise RouteError("node --check failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
        return "node", None if library else [node, str(src)]
    if target == "typescript":
        node = find_node()
        ts_path = find_typescript()
        tsc = str(ts_path.with_name("tsc.js"))
        res = run([node, tsc, "--strict", "--target", "es2022", "--module", "esnext", "--skipLibCheck", "--outDir", str(work / "dist"), str(src)], cwd=work, timeout=60)
        if res.returncode:
            raise RouteError("tsc failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
        js_out = work / "dist" / "migrated.js"
        mjs_out = work / "dist" / "migrated.mjs"
        if js_out.is_file():
            js_out.rename(mjs_out)
        return "tsc", None if library else [node, str(mjs_out)]
    raise RouteError(f"unsupported target language: {target!r}")


def _observe(cmd: list[str], cwd: Path) -> tuple[int, bytes, bytes]:
    proc = run(cmd, cwd=cwd, timeout=20, max_output=4 * 1024 * 1024)
    return proc.returncode, proc.stdout.replace(b"\r\n", b"\n"), proc.stderr.replace(b"\r\n", b"\n")


def migrate(
    sources: list[str | Path] | str | Path,
    destination: str | Path,
    *,
    target: str,
    build: bool = True,
    compare: bool = False,
    trusted: bool = False,
    library: bool = False,
    exports: tuple[str, ...] | list[str] = (),
) -> dict[str, object]:
    """Translate Python 3 source file(s) to any of the 7 target languages via UIR + LIR."""
    if target not in TARGETS:
        raise RouteError(f"unsupported target language: {target!r} (expected one of {', '.join(TARGETS)})")
    src_list = [Path(sources).resolve()] if isinstance(sources, (str, Path)) else [Path(s).resolve() for s in sources]
    if not src_list:
        raise RouteError("at least one Python source file is required")
    for s in src_list:
        if not s.is_file():
            raise RouteError(f"source file not found: {s}")
    if compare and not trusted:
        raise RouteError("differential execution (--compare) requires --trusted")

    frontend = "CPython ast + py_target desugar + UIR + umig-lir-v1"
    entry = src_list[0]
    ok_py, py_err = _validate_python_sources(src_list)
    if not ok_py:
        report = build_report(
            "py-target-v1",
            status="source_error",
            source_language="python",
            target_language=target,
            frontend=frontend,
            errors=[py_err],
        )
        publish_outputs(Path(destination), {}, report)
        raise RouteError("CPython rejected source", [py_err])

    try:
        if len(src_list) == 1:
            desugared = desugar_python(entry.read_text(encoding="utf-8-sig"), target=target)
            code = migrate_source(
                desugared,
                "python",
                target,
                module_name=entry.stem,
                include_main=not library,
                optimize=True,
                use_cache=False,
            )
        else:
            with TemporaryDirectory(prefix="umig-py-link-") as tmp_link:
                snap = Path(tmp_link)
                for s in src_list:
                    rel_name = s.name
                    (snap / rel_name).write_text(desugar_python(s.read_text(encoding="utf-8-sig"), target=target), encoding="utf-8")
                mod, _ = link_python(snap, snap / entry.name, exports=list(exports) or None)
                from universal_migrator.uir.pipeline import _finish
                code = _finish(mod, target, include_main=not library, optimize=True, linked=True)
    except (ValueError, SyntaxError, RuntimeError) as exc:
        report = build_report(
            "py-target-v1",
            status="rejected",
            source_language="python",
            target_language=target,
            frontend=frontend,
            errors=[str(exc)],
        )
        publish_outputs(Path(destination), {}, report)
        raise RouteError(str(exc)) from exc

    main_rel, outputs = _package_outputs(code, target, library=library)
    status = "generated"
    comparison: dict[str, object] | None = None
    if build or compare:
        with TemporaryDirectory(prefix=f"umig-py-{target}-") as tmp:
            work = Path(tmp)
            for rel, content in outputs.items():
                p = work / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
            compiler, runner = _build_and_get_runner(work, target, main_rel, library=library)
            status = "compiled"
            if compare:
                if library or runner is None:
                    raise RouteError(f"cannot run --compare on target={target!r} (library={library})")
                py_work = work / "cmp-py"
                tg_work = work / "cmp-tg"
                py_work.mkdir()
                tg_work.mkdir()
                rc_py, out_py, err_py = _observe([sys.executable, str(entry)], py_work)
                rc_tg, out_tg, err_tg = _observe(runner, tg_work)
                if (rc_py, out_py, err_py) != (rc_tg, out_tg, err_tg):
                    diffs = []
                    if rc_py != rc_tg:
                        diffs.append(f"exit: python={rc_py} {target}={rc_tg}")
                    if out_py != out_tg:
                        diffs.append(f"stdout: python={out_py.decode(errors='replace')!r} {target}={out_tg.decode(errors='replace')!r}")
                    if err_py != err_tg:
                        diffs.append(f"stderr: python={err_py.decode(errors='replace')!r} {target}={err_tg.decode(errors='replace')!r}")
                    raise RouteError(f"Python and {target} outputs differ", diffs)
                comparison = {
                    "matched": True,
                    "compiler": compiler,
                    "exit": rc_py,
                    "stdout_sha256": sha256_bytes(out_py),
                    "stderr_sha256": sha256_bytes(err_py),
                }
                status = "tested-only"

    report = build_report(
        "py-target-v1",
        status=status,
        source_language="python",
        target_language=target,
        frontend=frontend,
        files=sorted(outputs.keys()),
        counts={
            "source_files": len(src_list),
            "target_lines": len(code.splitlines()),
            "output_file": 1 if OUT_FILE_BY_LANG.get(target) else 0,
        },
        comparison=comparison,
    )
    publish_outputs(Path(destination), outputs, report)
    return report


__all__ = ["TARGETS", "RouteError", "desugar_python", "migrate"]
