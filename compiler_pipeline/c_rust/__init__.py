"""Translate C functions and their C test driver to a safe, standalone Cargo project."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.native_tools import msvc_rust_env
from repository_engine.trusted_tools import run
from universal_migrator.io import json_bytes, write_new_directory
from universal_migrator.uir.artifacts import check_path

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
    for name in names:
        if path := shutil.which(name):
            return path
    raise CRustError("missing tool: " + " or ".join(names))


def _compile(command, root, *, env=None):
    result = run(command, cwd=root, env=env, timeout=120)
    if result.returncode:
        message = (result.stderr or result.stdout).decode(errors="replace")
        raise CRustError(f"{Path(command[0]).stem} compilation failed:\n{message[:4000]}")


def _rust(root, outputs):
    rustc = _tool("rustc")
    env = msvc_rust_env()
    base = [rustc, "--edition=2021", "-C", "overflow-checks=yes", "-F", "unsafe-code"]
    binary = root / ("translated.exe" if os.name == "nt" else "translated")
    if "src/main.rs" in outputs:
        _compile([*base, "src/main.rs", "-o", str(binary)], root, env=env)
    else:
        _compile([*base, "--crate-type=rlib", "--crate-name=migrated", "src/lib.rs", "-o", "libmigrated.rlib"], root, env=env)
        if "tests/original.rs" in outputs:
            _compile([*base, "tests/original.rs", "--extern", "migrated=libmigrated.rlib", "-o", str(binary)], root, env=env)
        if "ffi/src/lib.rs" in outputs:
            libname = "migrated_ffi.lib" if os.name == "nt" else "libmigrated_ffi.a"
            _compile([rustc, "--edition=2021", "-C", "overflow-checks=yes", "--crate-type=staticlib",
                      "--crate-name=migrated_ffi", "ffi/src/lib.rs",
                      "--extern", "migrated=libmigrated.rlib", "-o", libname], root, env=env)
    return binary


def _observe(executable, cwd):
    proc = run([str(executable)], cwd=cwd, timeout=20, max_output=4 * 1024 * 1024)
    return proc.returncode, proc.stdout.replace(b"\r\n", b"\n"), proc.stderr.replace(b"\r\n", b"\n")


def _compare(root, files, drivers, binary):
    original = root / ("original.exe" if os.name == "nt" else "original")
    compiler = _tool("gcc", "clang")
    includes = [f"-I{d}" for d in sorted({p.parent for p in files})]
    _compile([compiler, "-std=c11", "-fsigned-char", "-Werror=implicit-function-declaration",
              *includes, *map(str, files + drivers), "-o", str(original)], root)
    # Use fresh working directories. Neither program sees the other's output files.
    results = []
    for index, program in enumerate((original, binary)):
        work = root / f"run-{index}"
        work.mkdir()
        results.append(_observe(program, work))
    (rc, stdout, stderr), actual = results
    if actual != results[0]:
        fields = [name for name, a, b in zip(("exit", "stdout", "stderr"), results[0], actual) if a != b]
        raise CRustError("C and Rust differ in " + ", ".join(fields))
    if rc:
        raise CRustError(f"both programs exited with status {rc}, expected success")
    return {"status": "tested-only", "compiler": Path(compiler).stem, "exit": rc,
            "stdout_sha256": hashlib.sha256(stdout).hexdigest(), "stderr_sha256": hashlib.sha256(stderr).hexdigest()}


def migrate(sources, destination, *, tests=(), compare=False, trusted=False, build=True, c_abi=False, frontend="auto", compile_commands=None):
    """Publish a fresh crate only after the requested compilation and comparison gates."""
    if isinstance(sources, (str, Path)):
        sources = [sources]
    if isinstance(tests, (str, Path)):
        tests = [tests]
    if compare and not build:
        raise CRustError("comparison requires a build")
    execute = compare or (tests and build)
    if execute and not trusted:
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
        outputs, report, files, drivers = translate(sources, tests, c_abi=c_abi, frontend=frontend, compile_commands=compile_commands)
        if compare and report["kind"] != "binary" and not drivers:
            raise CRustError("a library needs a C test driver with --tests")
        outputs["Cargo.toml"] = _MANIFEST + (_TEST if drivers else "")
        report["status"] = "generated"
        for info in report["functions"].values():
            info["verification"] = "unverified"
        if build:
            with TemporaryDirectory(prefix="umig-c-rust-") as directory:
                root = Path(directory)
                for name, text in outputs.items():
                    (root / name).parent.mkdir(parents=True, exist_ok=True)
                    (root / name).write_bytes(text.encode())
                binary = _rust(root, outputs)
                report["status"] = "compiled"
                if execute:
                    report["comparison"] = _compare(root, files, drivers, binary)
                    report["status"] = "tested-only"
                    for info in report["functions"].values():
                        info["verification"] = "tested-only"
        artifacts = {name: text.encode() for name, text in outputs.items()}
        report["files"] = {name: hashlib.sha256(data).hexdigest() for name, data in artifacts.items()}
        artifacts["report.json"] = json_bytes(report)
        destination.parent.mkdir(parents=True, exist_ok=True)
        write_new_directory(destination, artifacts)
        return report
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as exc:
        raise CRustError(str(exc)) from exc
