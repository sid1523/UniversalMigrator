"""Translate C functions and their C test driver to a safe, standalone Cargo project."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
from itertools import zip_longest
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.native_tools import msvc_rust_env
from compiler_pipeline.routes.conformance import find_tool, observe
from compiler_pipeline.routes.includes import project_headers, project_include_dirs
from repository_engine.trusted_tools import run
from universal_migrator.cache import INCREMENTAL_CACHE, hash_source_files
from universal_migrator.io import json_bytes, write_new_directory
from universal_migrator.uir.artifacts import check_path

HOST_LONG = 4 if os.name == "nt" else 8  # bytes of a C long here
_MANIFEST = """[package]
name = "migrated"
version = "0.1.0"
edition = "2021"

[profile.release]
overflow-checks = true
"""
_TEST = """
[[test]]
name = "original"
path = "tests/original.rs"
harness = false
"""


class CRustError(ValueError):
    """A source, build or comparison could not be accepted."""


def _tool(*names):
    if path := find_tool(*names):
        return path
    raise CRustError("missing tool: " + " or ".join(names))


def _compile(command, root, *, env=None):
    result = run(command, cwd=root, env=env, timeout=120)
    if result.returncode:
        message = (result.stderr or result.stdout).decode(errors="replace")
        error = CRustError(f"{Path(command[0]).stem} compilation failed:\n{message[:4000]}")
        error.message = message
        raise error


def _rust(root, outputs, *flags):
    rustc = _tool("rustc")
    env = msvc_rust_env()
    base = [rustc, "--edition=2021", "-C", "overflow-checks=yes", "-C", "debuginfo=0", "-F", "unsafe-code", *flags]
    binary = root / ("translated.exe" if os.name == "nt" else "translated")
    if "src/main.rs" in outputs:
        _compile([*base, "src/main.rs", "-o", str(binary)], root, env=env)
    else:
        _compile([*base, "--crate-type=rlib", "--crate-name=migrated", "src/lib.rs", "-o", "libmigrated.rlib"], root, env=env)
        if "tests/original.rs" in outputs:
            _compile([*base, "tests/original.rs", "--extern", "migrated=libmigrated.rlib", "-o", str(binary)], root, env=env)
        if "ffi/src/lib.rs" in outputs:
            libname = "migrated_ffi.lib" if os.name == "nt" else "libmigrated_ffi.a"
            _compile([rustc, "--edition=2021", "-C", "overflow-checks=yes", "-C", "debuginfo=0", "--crate-type=staticlib",
                      "--crate-name=migrated_ffi", "ffi/src/lib.rs",
                      "--extern", "migrated=libmigrated.rlib", "-o", libname], root, env=env)
    return binary


def _compile_c(root, files, drivers, flags=()):
    original = root / ("original.exe" if os.name == "nt" else "original")
    compiler = _tool("gcc", "clang")
    includes = [f"-I{d}" for d in [*sorted({p.parent for p in files}), *project_include_dirs(files)]]
    includes += [f"-fmacro-prefix-map={d}{os.sep}=" for d in sorted({p.parent for p in files + drivers})]     # __FILE__ is a name
    _compile([compiler, "-std=c11", "-D_GNU_SOURCE", "-D_USE_MATH_DEFINES", "-fsigned-char", "-ffp-contract=off", "-Werror=implicit-function-declaration",
              *includes, *flags, *map(str, files + drivers), *([] if os.name == "nt" else ["-lm"]), "-o", str(original)], root)
    return original, compiler


def _compare(root, files, drivers, binary, flags=(), *, original=None, compiler=None):
    if original is None or compiler is None:
        original, compiler = _compile_c(root, files, drivers, flags)
    # Use fresh working directories. Neither program sees the other's output files.
    work_0 = root / "run-0"
    work_1 = root / "run-1"
    work_0.mkdir()
    work_1.mkdir()
    with ThreadPoolExecutor(max_workers=2) as pool:
        orig_fut = pool.submit(observe, [str(original)], work_0)
        rust_fut = pool.submit(observe, [str(binary)], work_1)
        expected = orig_fut.result()
        actual = rust_fut.result()
    rc, stdout, stderr = expected
    if actual != expected:
        fields = [name for name, a, b in zip(("exit", "stdout", "stderr"), expected, actual) if a != b]
        where = ""
        if "stdout" in fields:
            lines = zip_longest(expected[1].splitlines(), actual[1].splitlines())
            where = next((f"; line {n} of stdout: {a!r} became {b!r}"[:400] for n, (a, b) in enumerate(lines, 1) if a != b), "")
        raise CRustError("C and Rust differ in " + ", ".join(fields) + where)
    if not 0 <= rc < 0xC0000000:   # killed by a signal, or by an exception of Windows
        raise CRustError(f"both programs crashed with status {rc}")
    return {"status": "tested-only", "compiler": Path(compiler).stem, "exit": rc,
            "stdout_sha256": hashlib.sha256(stdout).hexdigest(), "stderr_sha256": hashlib.sha256(stderr).hexdigest()}


def migrate(
    sources,
    destination,
    *,
    tests=(),
    compare=False,
    trusted=False,
    build=True,
    c_abi=False,
    frontend="auto",
    compile_commands=None,
    memory="typed",
    verify_abi_layout=False,
    analysis=False,
    long_bytes=None,
):
    """Publish a fresh crate only after the requested compilation and comparison gates."""
    if isinstance(sources, (str, Path)):
        sources = [sources]
    if isinstance(tests, (str, Path)):
        tests = [tests]
    if compare and not build:
        raise CRustError("comparison requires a build")
    execute = compare or (tests and build)
    if execute and long_bytes is not None and long_bytes != HOST_LONG:
        raise CRustError(f"a C long has {HOST_LONG} bytes here, so C with {long_bytes} cannot be run for comparison")
    if (execute or verify_abi_layout) and not trusted:
        raise CRustError("running C and Rust requires --trusted for trusted inputs")
    destination = check_path(Path(destination))
    if destination.exists():
        raise CRustError(f"output must be a new directory: {destination}")
    try:
        from .project import translate
    except ModuleNotFoundError as error:
        if error.name == "pycparser":
            raise CRustError("install the C parser with python -m pip install '.[c-rust]'") from error
        raise
    try:
        cache_key: str | None = None
        if not execute and not analysis and not verify_abi_layout and not tests and not compile_commands:
            src_paths = [Path(s) for s in sources]
            resolved_src = [
                p for s in src_paths for p in ([s] if s.is_file() else sorted(s.rglob("*.c")) + sorted(s.rglob("*.h")))
            ]
            if resolved_src:
                cache_key = INCREMENTAL_CACHE.key_for(
                    "c-rust",
                    f"m={memory}:abi={c_abi}:fe={frontend}:lb={long_bytes}",
                    {"build": bool(build), "memory": memory, "c_abi": bool(c_abi), "frontend": frontend, "long_bytes": long_bytes},
                    hash_source_files([*resolved_src, *project_headers(resolved_src)]),
                )
                hit = INCREMENTAL_CACHE.get_artifacts(cache_key)
                if hit is not None:
                    cached_files, cached_report = hit
                    artifacts = dict(cached_files)
                    artifacts["report.json"] = json_bytes(cached_report)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    write_new_directory(destination, artifacts)
                    return cached_report
        outputs, report, files, drivers = translate(sources, tests, c_abi=c_abi, frontend=frontend, compile_commands=compile_commands, memory=memory, long_bytes=long_bytes)
        if compare and report["kind"] != "binary" and not drivers:
            raise CRustError("a library needs a C test driver with --tests")
        outputs["Cargo.toml"] = _MANIFEST + (_TEST if drivers else "")
        report["status"] = "generated"
        for info in report["functions"].values():
            info["verification"] = "unverified"
        if analysis:
            from .analysis_bridge import analyze_c_sources
            report["static_analysis"] = analyze_c_sources(files, frontend=frontend, trusted=trusted)
        if build:
            with TemporaryDirectory(prefix="umig-c-rust-") as directory:
                root = Path(directory)
                for name, text in outputs.items():
                    (root / name).parent.mkdir(parents=True, exist_ok=True)
                    (root / name).write_bytes(text.encode())
                rust_flags = ["-O"] if memory == "flat" and execute else []
                if execute:
                    flags = {}
                    if compile_commands is not None:
                        from .clang_frontend import load_compile_commands
                        commands = load_compile_commands(Path(compile_commands))
                        flags = dict.fromkeys(f for p in files + drivers for f in commands.get(p.resolve(), ()))
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        rust_fut = pool.submit(_rust, root, outputs, *rust_flags)
                        c_fut = pool.submit(_compile_c, root, files, drivers, flags)
                        binary = rust_fut.result()
                        original, compiler = c_fut.result()
                    report["rustc_e0381_retries"] = 0
                    report["status"] = "compiled"
                    report["comparison"] = _compare(root, files, drivers, binary, flags, original=original, compiler=compiler)
                    report["status"] = "tested-only"
                    for info in report["functions"].values():
                        info["verification"] = "tested-only"
                else:
                    binary = _rust(root, outputs, *rust_flags)
                    report["rustc_e0381_retries"] = 0
                    report["status"] = "compiled"
        if verify_abi_layout:
            from .abi_layout import verify_c_rust_abi_layout
            if c_abi and "include/migrated.h" in outputs and "ffi/src/lib.rs" in outputs:
                report["abi_layout"] = verify_c_rust_abi_layout(
                    c_header=outputs["include/migrated.h"],
                    rust_ffi=outputs["ffi/src/lib.rs"],
                    trusted=trusted,
                    fail_on_mismatch=True,
                )
            else:
                report["abi_layout"] = verify_c_rust_abi_layout(
                    c_sources=files,
                    trusted=trusted,
                    fail_on_mismatch=True,
                )
        artifacts = {name: text.encode() for name, text in outputs.items()}
        report["files"] = {name: hashlib.sha256(data).hexdigest() for name, data in artifacts.items()}
        artifacts["report.json"] = json_bytes(report)
        destination.parent.mkdir(parents=True, exist_ok=True)
        write_new_directory(destination, artifacts)
        if cache_key is not None:
            cached_art = {k: v for k, v in artifacts.items() if k != "report.json"}
            INCREMENTAL_CACHE.put_artifacts(cache_key, cached_art, report)
        return report
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as exc:
        if isinstance(exc, CRustError):
            raise
        raise CRustError(str(exc)) from exc
