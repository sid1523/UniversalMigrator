"""Compiler and runtime probes for trusted differential test programs."""
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

from repository_engine.trusted_tools import run


def _sibling_java(javac_path: str | None) -> str | None:
    if not javac_path:
        return shutil.which("java")
    jp = Path(javac_path)
    sib = jp.with_name("java.exe" if jp.suffix.lower() == ".exe" else "java")
    return str(sib) if sib.is_file() else shutil.which("java")


def _framework_csc() -> list[str] | None:
    from compiler_pipeline.java_csharp import csc
    return csc() if os.name == "nt" else None


def available_toolchains() -> dict[str, bool]:
    """Report which language toolchains are usable in the current environment."""
    node = shutil.which("node")
    tsc = None
    try:
        from universal_migrator.uir.frontends.ecma import typescript_path
        tsc = typescript_path().with_name("tsc.js")
    except Exception:
        tsc = None
    javac = shutil.which("javac")
    return {
        "python": True,
        "c": bool(shutil.which("gcc")),
        "cpp": bool(shutil.which("g++")),
        "java": bool(javac and _sibling_java(javac)),
        "rust": bool(shutil.which("rustc")),
        "csharp": bool(shutil.which("dotnet") or _framework_csc()),
        "javascript": bool(node),
        "typescript": bool(node and tsc),
    }


def _commands(root, lang):
    """Return the source file, optional build command, build limit and run command."""
    exe = "prog.exe" if os.name == "nt" else "prog"
    binary = str(root / exe)
    if lang == "python":
        return "prog.py", None, 0, [sys.executable, "-I", "-X", "utf8", "prog.py"]
    if lang in ("c", "cpp"):
        cpp = lang == "cpp"
        src = "prog.cpp" if cpp else "prog.c"
        compiler = shutil.which("g++" if cpp else "gcc")
        if not compiler:
            raise RuntimeError(f"missing compiler for {lang}")
        build = [compiler, "-std=c++17" if cpp else "-std=c11", src, "-o", exe]
        if not cpp:
            build.append("-lm")
        return src, build, 45, [binary]
    if lang == "java":
        javac = shutil.which("javac")
        java = _sibling_java(javac)
        if not javac or not java:
            raise RuntimeError("missing javac/java")
        return ("Main.java", [javac, "-proc:none", "-encoding", "UTF-8", "-cp", ".", "Main.java"], 45,
                [java, "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8", "-cp", ".", "Main"])
    if lang == "rust":
        return "main.rs", ["rustc", "--edition=2021", "main.rs", "-o", exe], 60, [binary]
    if lang == "csharp":
        if csc := _framework_csc():
            return "prog.cs", [*csc, "-nologo", "-langversion:latest", f"-out:{exe}", "prog.cs"], 60, [binary]
        from universal_migrator.bridges.dotnet import PROJECT_FILE, PROJECT_TEXT
        (root / PROJECT_FILE).write_text(PROJECT_TEXT, encoding="utf-8")
        return ("Program.cs", ["dotnet", "build", PROJECT_FILE, "--nologo", "-o", "out", "-p:NuGetAudit=false"],
                90, ["dotnet", "out/UniversalMigrator.dll"])
    if lang in ("javascript", "typescript"):
        node = shutil.which("node")
        if not node:
            raise RuntimeError("missing node")
        if lang == "javascript":
            return "app.mjs", None, 0, [node, "app.mjs"]
        from universal_migrator.uir.frontends.ecma import typescript_path
        tsc = typescript_path().with_name("tsc.js")
        build = [node, str(tsc), "--strict", "--target", "es2020", "--typeRoots", "./empty", "--skipLibCheck", "--module", "commonjs", "app.ts"]
        return "app.ts", build, 45, [node, "app.js"]
    raise ValueError(f"unsupported language: {lang!r}")


def observe_program(code: str, lang: str, *, timeout: int = 15) -> tuple[int, str, str]:
    """Build and run trusted code with bounded capture in a disposable working directory."""
    with TemporaryDirectory() as directory:
        root = Path(directory)
        src, build, limit, command = _commands(root, lang)
        (root / src).write_text(code, encoding="utf-8-sig" if lang == "csharp" else "utf-8")
        env = {k: v for k, v in os.environ.items() if k.upper() not in
               {"NODE_OPTIONS", "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS", "JDK_JAVA_OPTIONS", "JDK_JAVAC_OPTIONS"}}
        if lang == "rust":
            from compiler_pipeline.native_tools import msvc_rust_env
            if rust_env := msvc_rust_env():
                env = {k: v for k, v in rust_env.items() if k.upper() not in
                       {"NODE_OPTIONS", "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS", "JDK_JAVA_OPTIONS", "JDK_JAVAC_OPTIONS"}}
        if build:
            built = run(build, cwd=root, env=env, timeout=limit)
            if built.returncode:
                raise RuntimeError((built.stdout[:4800] + built.stderr[:4800]).decode(errors="replace")[:1200])
        proc = run(command, cwd=root, env=env, timeout=timeout)

    def text(data):
        return data.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")

    return proc.returncode, text(proc.stdout), text(proc.stderr)
