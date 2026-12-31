"""Shared harness for dedicated routes built on the Universal IR engine (UIR + LIR).

A route describes only what is specific to its source language or pair in an
:class:`EngineRoute`; :func:`migrate` does the rest in a fixed order:

1. the real source compiler accepts the input (``source_error`` otherwise)
2. an optional ``prepare`` pre-pass rewrites the source text
3. the engine lowers it and emits the target (``rejected`` with the reason otherwise)
4. the target compiler builds the packaged output (``compiled``)
5. with ``compare``, both programs run and must agree (``tested-only``)
6. outputs and ``report.json`` are published atomically

Minimal route::

    ROUTE = EngineRoute(source="c", label="C", schema="c-python-v1",
                        frontend="gcc -fsyntax-only + UIR + umig-lir-v1",
                        check=check_c, run_source=run_c_source)
    migrate = partial(engine_route.migrate, ROUTE, target="python")
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import shutil
import sys
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.native_tools import msvc_rust_env
from compiler_pipeline.routes.conformance import find_tool, observe, show
from compiler_pipeline.routes.contract import (
    RouteError,
    build_report,
    publish_outputs,
    sha256_bytes,
)
from compiler_pipeline.routes.javac_toolchain import (
    JAVAC_JVM_FLAGS,
    find_jdk17,
    java_binary,
    javac_binary,
)
from compiler_pipeline.routes.node_toolchain import find_node, find_typescript
from compiler_pipeline.routes.roslyn_toolchain import (
    dotnet_reference_dlls,
    find_dotnet_roslyn,
    find_framework_csc,
    run_managed_cmd,
    write_runtimeconfig,
)
from compiler_pipeline.routes.stdlib_bridge import (
    AdapterRuleSet,
    AdapterValidationError,
)
from repository_engine.trusted_tools import run
from universal_migrator.uir.check import check_target
from universal_migrator.uir.pipeline import (
    OUT_FILE_BY_LANG,
    migrate_files,
    migrate_source,
)

_CMAKE_C = """cmake_minimum_required(VERSION 3.16)
project(umig_migrated LANGUAGES C)
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
{target_line}
target_link_libraries(migrated PRIVATE m)
"""
_CMAKE_CPP = """cmake_minimum_required(VERSION 3.16)
project(umig_migrated LANGUAGES CXX)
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
            "types": [],
        },
        "include": ["migrated.ts"],
    },
    indent=2,
) + "\n"


Check = Callable[[list[Path]], tuple[bool, str]]
SourceRunner = Callable[[list[Path], Path], list[str]]

_ACTIVE_ADAPTERS: ContextVar[AdapterRuleSet | None] = ContextVar("umig_engine_route_adapters", default=None)


def current_adapters() -> AdapterRuleSet | None:
    """Return the active user ``AdapterRuleSet`` during an ``engine_route.migrate`` call, if any."""
    return _ACTIVE_ADAPTERS.get()


def _resolve_adapters(adapters: AdapterRuleSet | Path | str | None) -> AdapterRuleSet | None:
    if adapters is None:
        return None
    if isinstance(adapters, AdapterRuleSet):
        return adapters
    try:
        return AdapterRuleSet.from_file(adapters)
    except (AdapterValidationError, OSError) as exc:
        raise RouteError(f"invalid adapter rules file: {exc}") from exc


@dataclass(frozen=True)
class EngineRoute:
    """What one dedicated route adds to the shared engine."""

    source: str
    label: str
    schema: str
    frontend: str
    check: Check
    """Ask the real source compiler; returns ``(accepted, message)``."""
    run_source: SourceRunner
    """Build the original in a scratch directory and return the command that runs it."""
    prepare: Callable[[str, str], str] | None = None
    """``(source_text, target) -> source_text``; raise ``ValueError`` to refuse."""
    lower: Callable[[list[Path], str, bool, list[str]], str] | None = None
    """``(sources, target, library, exports) -> target code``; replaces the default lowering."""
    compare_stderr: bool = False
    """Error text normally belongs to each language; Python programs compare it as well."""
    apply_adapters: Callable[[str, str, AdapterRuleSet], str] | None = None
    """Optional ``(code, target, adapter_set) -> code`` hook invoked after lowering when ``--adapters`` is supplied."""


def package_outputs(code: str, target: str, *, library: bool) -> tuple[str, dict[str, str]]:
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
    if target == "python":
        return "migrated.py", {"migrated.py": code}
    raise RouteError(f"unsupported target language: {target!r}")


def check_python(src_list: list[Path]) -> tuple[bool, str]:
    for s in src_list:
        try:
            text = s.read_text(encoding="utf-8-sig")
            tree = ast.parse(text, filename=str(s))
            compile(tree, str(s), "exec", dont_inherit=True)
        except SyntaxError as exc:
            return False, f"{s}:{exc.lineno}:{exc.offset}: {exc.msg}"
    return True, ""


def _decode(proc) -> str:
    return (proc.stderr or proc.stdout).decode(errors="replace")[:4000]


def _tool(*names: str) -> str:
    if found := find_tool(*names):
        return found
    raise RouteError(f"missing compiler: {' or '.join(names)}")


def _native(files: list[Path], cpp: bool) -> tuple[list[str], list[str]]:
    """Compiler command prefix and translation units (headers are only include directories)."""
    command = [_tool("g++", "clang++"), "-std=c++17"] if cpp else [_tool("gcc", "clang"), "-std=c11", "-D_GNU_SOURCE"]
    for parent in dict.fromkeys(f.parent for f in files):
        command.append(f"-I{parent}")
    units = [str(f) for f in files if f.suffix.lower() not in (".h", ".hh", ".hpp", ".hxx")]
    if not units:
        raise RouteError("at least one implementation file is required")
    return command, units


def _check_native(files: list[Path], cpp: bool) -> tuple[bool, str]:
    command, units = _native(files, cpp)
    proc = run([*command, "-fsyntax-only", "-Werror=implicit-function-declaration", *units] if not cpp
               else [*command, "-fsyntax-only", *units], cwd=files[0].parent, timeout=120)
    return proc.returncode == 0, "" if proc.returncode == 0 else _decode(proc)


def check_c(files: list[Path]) -> tuple[bool, str]:
    return _check_native(files, False)


def check_cpp(files: list[Path]) -> tuple[bool, str]:
    return _check_native(files, True)


def _run_native(files: list[Path], work: Path, cpp: bool) -> list[str]:
    command, units = _native(files, cpp)
    exe = work / ("original.exe" if os.name == "nt" else "original")
    proc = run([*command, "-O1", *units, *([] if cpp else ["-lm"]), "-o", str(exe)], cwd=work, timeout=120)
    if proc.returncode:
        raise RouteError("original program does not build", [_decode(proc)])
    return [str(exe)]


def run_c_source(files: list[Path], work: Path) -> list[str]:
    return _run_native(files, work, False)


def run_cpp_source(files: list[Path], work: Path) -> list[str]:
    return _run_native(files, work, True)


def check_rust(files: list[Path]) -> tuple[bool, str]:
    """The first file is the crate root; rustc finds its modules itself."""
    root = files[0]
    kind = "lib" if root.name == "lib.rs" or "fn main" not in root.read_text(encoding="utf-8-sig") else "bin"
    with TemporaryDirectory(prefix="umig-rust-check-") as tmp:
        proc = run([_tool("rustc"), "--edition=2021", "--emit=metadata", f"--crate-type={kind}", "--crate-name=source",
                    str(root), "-o", str(Path(tmp) / "source.rmeta")], cwd=tmp, env=msvc_rust_env(), timeout=120)
    return proc.returncode == 0, "" if proc.returncode == 0 else _decode(proc)


def run_rust_source(files: list[Path], work: Path) -> list[str]:
    exe = work / ("original.exe" if os.name == "nt" else "original")
    proc = run([_tool("rustc"), "--edition=2021", "-C", "overflow-checks=yes", "-C", "debuginfo=0", "--crate-name=source", str(files[0]),
                "-o", str(exe)], cwd=work, env=msvc_rust_env(), timeout=120)
    if proc.returncode:
        raise RouteError("original program does not build", [_decode(proc)])
    return [str(exe)]


def run_python_source(files: list[Path], work: Path) -> list[str]:
    return [sys.executable, str(files[0])]


def build_target(work: Path, target: str, main_rel: str, *, library: bool) -> tuple[str, list[str] | None]:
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
        res = run([rustc, "--edition=2021", "-C", "debuginfo=0", str(src), "-o", str(exe)], cwd=work, env=msvc_rust_env(), timeout=120)
        if res.returncode:
            raise RouteError("rustc failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
        return "rustc", [str(exe)]
    if target == "java":
        jdk, _ = find_jdk17()
        res = run([str(javac_binary(jdk)), *JAVAC_JVM_FLAGS, "-proc:none", "-encoding", "UTF-8", "--release", "17", str(src)], cwd=work, timeout=120)
        if res.returncode:
            raise RouteError("javac failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
        return "javac17", None if library else [str(java_binary(jdk)), "-cp", str(work), "Main"]
    if target == "csharp":
        dn = None if os.environ.get("UMIG_CSC") else find_dotnet_roslyn()
        if dn is not None:
            dotnet_exe, roslyn_dir, tfm, ref_dir = dn
            out_bin = work / "Program.dll"
            refs = [f"-r:{dll}" for dll in dotnet_reference_dlls(ref_dir)]
            res = run(
                [
                    dotnet_exe,
                    str(roslyn_dir / "csc.dll"),
                    "-nologo",
                    "-langversion:latest",
                    "-target:library" if library else "-target:exe",
                    *refs,
                    f"-out:{out_bin}",
                    str(src),
                ],
                cwd=work,
                timeout=120,
            )
            if res.returncode:
                raise RouteError("csc failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
            if not library:
                write_runtimeconfig(out_bin.with_suffix(".runtimeconfig.json"), tfm)
            return "csc", None if library else run_managed_cmd(out_bin, dotnet_exe=dotnet_exe)
        csc_cmd = find_framework_csc()
        if not csc_cmd:
            chk = check_target(src.read_text(encoding="utf-8"), "csharp", library=library)
            return chk["tool"], None
        out_bin = work / ("Program.dll" if library else "Program.exe")
        res = run(
            [
                *csc_cmd,
                "-nologo",
                "-noconfig",
                "-langversion:latest",
                "-r:System.dll",
                "-r:System.Core.dll",
                "-target:library" if library else "-target:exe",
                f"-out:{out_bin}",
                str(src),
            ],
            cwd=work,
            timeout=120,
        )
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
        res = run([node, tsc, "--strict", "--target", "es2022", "--module", "esnext", "--typeRoots", "./empty", "--skipLibCheck", "--outDir", str(work / "dist"), str(src)], cwd=work, timeout=60)
        if res.returncode:
            raise RouteError("tsc failed", [(res.stderr or res.stdout).decode(errors="replace")[:4000]])
        js_out = work / "dist" / "migrated.js"
        mjs_out = work / "dist" / "migrated.mjs"
        if js_out.is_file():
            js_out.rename(mjs_out)
        return "tsc", None if library else [node, str(mjs_out)]
    if target == "python":
        try:
            compile(src.read_text(encoding="utf-8"), src.name, "exec", dont_inherit=True)
        except SyntaxError as exc:
            raise RouteError("CPython rejected the generated code", [str(exc)]) from exc
        return "cpython", None if library else [sys.executable, str(src)]
    raise RouteError(f"unsupported target language: {target!r}")


def lower_with_engine(route: EngineRoute, files: list[Path], target: str, library: bool, exports: list[str]) -> str:
    """Default lowering: one file through ``migrate_source``, several through ``migrate_files``."""
    if len(files) == 1 and not exports:
        text = files[0].read_text(encoding="utf-8-sig")
        if route.prepare:
            text = route.prepare(text, target)
        native = route.source in ("c", "cpp")
        return migrate_source(text, route.source, target, module_name=files[0].stem, include_main=not library,
                              include_dirs=[files[0].parent] if native else None,
                              current_file=files[0] if native else None, use_cache=False)
    with TemporaryDirectory(prefix="umig-engine-") as tmp:
        base = Path(os.path.commonpath([f.parent for f in files]))
        copies = []
        for f in files:
            text = f.read_text(encoding="utf-8-sig")
            copy = Path(tmp) / f.relative_to(base)
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_text(route.prepare(text, target) if route.prepare else text, encoding="utf-8")
            copies.append(copy)
        units = [c for c in copies if c.suffix.lower() not in (".h", ".hh", ".hpp", ".hxx")]
        return migrate_files(units, route.source, target, module_name=files[0].stem, include_main=not library,
                             exports=exports or None)[1]


def _compare(route: EngineRoute, files: list[Path], runner: list[str], compiler: str, target: str, work: Path, *, source_cmd: list[str] | None = None) -> dict[str, object]:
    original, migrated, build = work / "cmp-source", work / "cmp-target", work / "build-source"
    for directory in (original, migrated, build):
        directory.mkdir(exist_ok=True)
    if source_cmd is None:
        source_cmd = route.run_source(files, build)
    with ThreadPoolExecutor(max_workers=2) as pool:
        want_fut = pool.submit(observe, source_cmd, original)
        got_fut = pool.submit(observe, runner, migrated)
        want = want_fut.result()
        got = got_fut.result()
    names = ("exit", "stdout", "stderr") if route.compare_stderr else ("exit", "stdout")
    diffs = [f"{name}: {route.source}={show(a)} {target}={show(b)}" for name, a, b in zip(names, want, got) if a != b]
    if diffs:
        raise RouteError(f"{route.label} and {target} outputs differ", diffs)
    return {"matched": True, "compiler": compiler, "exit": want[0],
            "stdout_sha256": sha256_bytes(want[1]), "stderr_sha256": sha256_bytes(want[2])}


def migrate(
    route: EngineRoute,
    sources: Sequence[str | Path] | str | Path,
    destination: str | Path,
    *,
    target: str,
    build: bool = True,
    compare: bool = False,
    trusted: bool = False,
    library: bool = False,
    exports: Sequence[str] = (),
    adapters: AdapterRuleSet | Path | str | None = None,
) -> dict[str, object]:
    """Translate ``sources`` (entry file first) and publish the result with its report."""
    files = [Path(sources).resolve()] if isinstance(sources, (str, Path)) else [Path(s).resolve() for s in sources]
    if not files:
        raise RouteError(f"at least one {route.label} source file is required")
    for file in files:
        if not file.is_file():
            raise RouteError(f"source file not found: {file}")
    if compare and not trusted:
        raise RouteError("differential execution (--compare) requires --trusted")
    if compare and library:
        raise RouteError("--compare needs a program, not a library")

    adapter_set = _resolve_adapters(adapters)
    adapter_extra = {"adapters": adapter_set.metadata(route.source, target)} if adapter_set is not None else None

    def report(status: str, **fields) -> dict[str, object]:
        return build_report(
            route.schema,
            status=status,
            source_language=route.source,
            target_language=target,
            frontend=route.frontend,
            extra=adapter_extra,
            **fields,
        )

    accepted, message = route.check(files)
    if not accepted:
        publish_outputs(Path(destination), {}, report("source_error", errors=[message]))
        raise RouteError(f"{route.label} compiler rejected source", [message])
    token = _ACTIVE_ADAPTERS.set(adapter_set)
    try:
        code = (route.lower(files, target, library, list(exports)) if route.lower
                else lower_with_engine(route, files, target, library, list(exports)))
        if adapter_set is not None and route.apply_adapters is not None:
            code = route.apply_adapters(code, target, adapter_set)
    except (ValueError, SyntaxError, RuntimeError) as exc:
        publish_outputs(Path(destination), {}, report("rejected", errors=[str(exc)]))
        raise RouteError(str(exc)) from exc
    finally:
        _ACTIVE_ADAPTERS.reset(token)

    main_rel, outputs = package_outputs(code, target, library=library)
    status, comparison = "generated", None
    if build or compare:
        with TemporaryDirectory(prefix=f"umig-{route.source}-{target}-") as tmp:
            work = Path(tmp)
            for rel, content in outputs.items():
                path = work / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            if compare:
                build_src = work / "build-source"
                build_src.mkdir()
                with ThreadPoolExecutor(max_workers=2) as pool:
                    target_fut = pool.submit(build_target, work, target, main_rel, library=library)
                    source_fut = pool.submit(route.run_source, files, build_src)
                    compiler, runner = target_fut.result()
                    source_cmd = source_fut.result()
                status = "compiled"
                if runner is None:
                    raise RouteError(f"cannot run the {target} output on this machine")
                comparison = _compare(route, files, runner, compiler, target, work, source_cmd=source_cmd)
                status = "tested-only"
            else:
                compiler, runner = build_target(work, target, main_rel, library=library)
                status = "compiled"
    result = report(
        status, files=sorted(outputs), comparison=comparison,
        counts={"source_files": len(files), "target_lines": len(code.splitlines()),
                "output_file": 1 if OUT_FILE_BY_LANG.get(target) else 0})
    publish_outputs(Path(destination), outputs, result)
    return result


def run_cli(
    route: EngineRoute,
    argv: Sequence[str] | None,
    *,
    prog: str,
    description: str | None,
    targets: Sequence[str],
    generate: Callable[[int], str] | None = None,
    suffix: str = "",
) -> int:
    """Command line of a route. With one target there is no ``--to``; ``generate(seed)`` enables ``--random``."""
    parser = argparse.ArgumentParser(prog=prog, description=description)
    parser.add_argument("sources", nargs="*", type=Path, help=f"{route.label} source file(s), entry first")
    if len(targets) > 1:
        parser.add_argument("--to", dest="target", required=True, choices=targets, help="Target language")
    parser.add_argument("--out", "-o", type=Path, help="Output directory (must not already exist)")
    parser.add_argument("--no-build", action="store_true", help="Skip target compiler/check gate")
    parser.add_argument("--compare", action="store_true", help=f"Run and compare with the original {route.label} program")
    parser.add_argument("--trusted", action="store_true", help="Authorize executing compiled binaries")
    parser.add_argument("--library", action="store_true", help="Emit library target without main()")
    parser.add_argument("--export", action="append", default=[], help="Exported symbol(s) in library mode")
    parser.add_argument("--adapters", type=Path, default=None, help="JSON adapter rules file overriding stdlib mappings")
    if generate:
        parser.add_argument("--random", metavar="FIRST:LAST", help="Run seeded random differential suite")
    args = parser.parse_args(argv)
    target = args.target if len(targets) > 1 else targets[0]
    if generate and args.random:
        if not args.trusted:
            print("--random executes generated binaries and requires --trusted", file=sys.stderr)
            return 2
        try:
            low, high = map(int, args.random.split(":", 1))
        except ValueError:
            print(f"invalid --random range: {args.random!r} (expected FIRST:LAST)", file=sys.stderr)
            return 2
        for seed in range(low, high):
            with TemporaryDirectory(prefix=f"umig-rand-{seed}-") as tmp:
                source = Path(tmp) / f"rand_{seed}{suffix}"
                source.write_text(generate(seed), encoding="utf-8")
                try:
                    migrate(route, [source], Path(tmp) / "out", target=target, compare=True, trusted=True,
                            adapters=args.adapters)
                except RouteError as exc:
                    print(f"seed {seed} FAILED: {exc}", file=sys.stderr)
                    return 1
        print(json.dumps({"target": target, "range": args.random, "passed": max(0, high - low), "status": "tested-only"}))
        return 0
    if not args.sources or args.out is None:
        parser.error("sources and --out are required" + (" unless --random is used" if generate else ""))
    try:
        result = migrate(route, args.sources, args.out, target=target, build=not args.no_build, compare=args.compare,
                         trusted=args.trusted, library=args.library, exports=args.export, adapters=args.adapters)
    except RouteError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0
