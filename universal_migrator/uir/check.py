"""Optional target compiler checks, without running the generated application."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from repository_engine.trusted_tools import run as run_bounded


def _tool(*names: str) -> str:
    for name in names:
        if path := shutil.which(name):
            return path
    raise ValueError("target check requires " + " or ".join(names))


def check_target(code: str, target: str, *, library: bool = False) -> dict[str, str]:
    """Run a bounded compiler front end. This check never asserts equivalence."""
    if target == "python":
        compile(code, "<generated>", "exec", dont_inherit=True)
        return {"status": "passed", "tool": f"Python {sys.version.split()[0]}", "scope": "bytecode compilation"}
    with TemporaryDirectory(prefix="umig-check-") as tmp:
        work = Path(tmp)
        try:
            if target == "csharp":
                src = work / "Program.cs"
                src.write_bytes(code.encode())
                if shutil.which("dotnet"):
                    from compiler_pipeline.managed_frontend import csharp_ast
                    result = csharp_ast(src, trusted=True, timeout=45, executable=not library)
                    if result["status"] != "CSHARP_TYPED_AST":
                        raise ValueError("C# check failed: " + str(result.get("reason") or result.get("diagnostics")))
                    return {"status": "passed", "tool": "Roslyn", "scope": "type check"}
                from compiler_pipeline.routes.roslyn_toolchain import find_csc
                csc_cmd = find_csc()
                if not csc_cmd:
                    raise ValueError("C# check requires dotnet (.NET 10 SDK) or Roslyn csc.exe (UMIG_CSC)")
                out_bin = work / ("Program.dll" if library else "Program.exe")
                proc = run_bounded(
                    [*csc_cmd, "-nologo", "-langversion:latest", "-target:library" if library else "-target:exe", f"-out:{out_bin}", str(src)],
                    cwd=work, timeout=45, max_output=4 * 1024 * 1024,
                )
                if proc.returncode:
                    diagnostics = (proc.stderr + proc.stdout)[:4096].decode("utf-8", "replace").strip()
                    raise ValueError(f"csharp compiler check failed: {diagnostics}")
                return {"status": "passed", "tool": "Roslyn csc", "scope": "compiler front end"}
            if target == "c":
                cmd = [_tool("gcc", "clang"), "-std=c11", "-fsyntax-only", "-Werror=implicit-function-declaration", "app.c"]
            elif target == "cpp":
                cmd = [_tool("g++", "clang++"), "-std=c++17", "-fsyntax-only", "app.cpp"]
            elif target == "rust":
                cmd = [_tool("rustc"), "--edition=2021", "--emit=metadata", "--crate-type",
                       "lib" if library else "bin", "app.rs"]
            elif target == "java":
                cmd = [_tool("javac"), "-J-XX:+UseSerialGC", "-J-XX:TieredStopAtLevel=1", "-proc:none", "-encoding", "UTF-8", "--release", "17", "Main.java"]
            elif target == "javascript":
                cmd = [_tool("node"), "--check", "app.mjs"]
            elif target == "typescript":
                from universal_migrator.uir.frontends.ecma import typescript_path
                cmd = [_tool("node"), str(typescript_path().with_name("tsc.js")), "--strict", "--noEmit",
                       "--target", "es2020", "--typeRoots", "./empty", "--skipLibCheck", "app.ts"]
            else:
                raise ValueError(f"unknown target for compiler check: {target}")
            (work / cmd[-1]).write_bytes(code.encode())
            excluded = {"NODE_OPTIONS", "CLASSPATH", "JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS", "_JAVA_OPTIONS"}
            proc = run_bounded(
                cmd, cwd=work, timeout=45, max_output=4 * 1024 * 1024,
                env={k: v for k, v in os.environ.items() if k.upper() not in excluded},
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError(f"{target} compiler check timed out") from exc
        if proc.returncode:
            diagnostics = (proc.stderr + proc.stdout)[:4096].decode("utf-8", "replace").strip()
            raise ValueError(f"{target} compiler check failed: {diagnostics}")
        return {"status": "passed", "tool": "tsc" if target == "typescript" else Path(cmd[0]).name,
                "scope": "syntax" if target == "javascript" else "compiler front end"}
