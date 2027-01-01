"""Compiler and runtime probes for trusted differential test programs.

UTF-8 and Windows console contract:
- Every subprocess invoked here runs with ``PYTHONUTF8=1`` and
  ``PYTHONIOENCODING=utf-8`` (plus ``-X utf8`` for Python and
  ``-J-Dfile.encoding=UTF-8`` / ``-Dfile.encoding=UTF-8`` /
  ``-Dstdout.encoding=UTF-8`` / ``-Dstderr.encoding=UTF-8`` for ``javac``/``java``).
- Temporary source files are always written as UTF-8 (``utf-8-sig`` for C# so
  older ``csc.exe`` recognizes Unicode source reliably), and captured stdout /
  stderr bytes are decoded with ``encoding="utf-8", errors="replace"`` with CRLF
  and CR normalized to LF.
- Migrated Python modules run on Windows default to the active ANSI code page
  (e.g. ``cp1252``) unless UTF-8 mode is active. Harnesses must invoke migrated
  Python with ``PYTHONUTF8=1`` / ``-X utf8`` (or standalone entrypoints should
  reconfigure ``sys.stdout`` and ``sys.stderr`` with
  ``encoding="utf-8", errors="replace"``) to avoid ``UnicodeEncodeError`` or
  mojibake on Windows consoles.
"""
import os
import re
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.routes.javac_toolchain import JAVAC_JVM_FLAGS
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


_JAVA_PUBLIC_TYPE = re.compile(r"\bpublic\s+(?:(?:final|abstract|strictfp)\s+)*(?:class|record|enum)\s+([A-Za-z_][A-Za-z0-9_]*)\b")


def _commands(root, lang, *, code: str = ""):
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
        m = _JAVA_PUBLIC_TYPE.search(code) if code else None
        cls_name = m.group(1) if m else "Main"
        java_file = f"{cls_name}.java"
        return (java_file, [javac, *JAVAC_JVM_FLAGS, "-J-Dfile.encoding=UTF-8", "-proc:none", "-encoding", "UTF-8", "-cp", ".", java_file], 45,
                [java, "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8", "-Dstderr.encoding=UTF-8", "-cp", ".", cls_name])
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
    with TemporaryDirectory(ignore_cleanup_errors=True) as directory:   # Windows may still hold the program; that would hide why it failed
        root = Path(directory)
        src, build, limit, command = _commands(root, lang, code=code)
        (root / src).write_text(code, encoding="utf-8-sig" if lang == "csharp" else "utf-8")
        env = _clean_env(lang)
        if build:
            built = run(build, cwd=root, env=env, timeout=limit)
            if built.returncode:
                raise RuntimeError(_decode_text(built.stdout[:4800] + built.stderr[:4800])[:1200])
        proc = run(command, cwd=root, env=env, timeout=timeout)

    return proc.returncode, _decode_text(proc.stdout), _decode_text(proc.stderr)


def _clean_env(lang: str) -> dict[str, str]:
    strip_keys = {"NODE_OPTIONS", "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS", "JDK_JAVA_OPTIONS", "JDK_JAVAC_OPTIONS"}
    base = os.environ
    if lang == "rust":
        from compiler_pipeline.native_tools import msvc_rust_env
        if rust_env := msvc_rust_env():
            base = rust_env
    env = {k: v for k, v in base.items() if k.upper() not in strip_keys}
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _decode_text(data: bytes | str) -> str:
    if isinstance(data, bytes):
        return data.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
    return data.replace("\r\n", "\n").replace("\r", "\n")


def _dir_commands(root: Path, lang: str, entry: str | None) -> tuple[list[str] | None, int, list[str]]:
    """Return (optional build cmd, build timeout, run cmd) for a multi-file route output directory."""
    exe = "prog.exe" if os.name == "nt" else "prog"
    binary = str(root / exe)
    if lang == "python":
        target = entry or ("migrated.py" if (root / "migrated.py").is_file() else "main.py")
        py_files = sorted(str(p.relative_to(root)) for p in root.rglob("*.py"))
        for rel in py_files:
            # Verify syntax of every emitted Python module before running.
            compile((root / rel).read_text(encoding="utf-8"), rel, "exec")
        return None, 0, [sys.executable, "-E", "-s", "-X", "utf8", target]
    if lang in ("c", "cpp"):
        cpp = lang == "cpp"
        compiler = shutil.which("g++" if cpp else "gcc")
        if not compiler:
            raise RuntimeError(f"missing compiler for {lang}")
        if entry:
            src_files = [entry]
        elif (root / "src" / ("migrated.cpp" if cpp else "migrated.c")).is_file():
            src_files = [f"src/{'migrated.cpp' if cpp else 'migrated.c'}"]
        elif (root / ("migrated.cpp" if cpp else "migrated.c")).is_file():
            src_files = ["migrated.cpp" if cpp else "migrated.c"]
        else:
            ext = "*.cpp" if cpp else "*.c"
            src_files = sorted(str(p.relative_to(root)) for p in root.rglob(ext))
        inc_flags = ["-Iinclude"] if (root / "include").is_dir() else []
        build = [compiler, "-std=c++17" if cpp else "-std=c11", "-O1", *inc_flags, *src_files, "-o", exe]
        if not cpp:
            build.append("-lm")
        return build, 60, [binary]
    if lang == "java":
        javac = shutil.which("javac")
        java = _sibling_java(javac)
        if not javac or not java:
            raise RuntimeError("missing javac/java")
        java_files = sorted(str(p.relative_to(root)) for p in root.rglob("*.java"))
        if not java_files:
            raise RuntimeError("no Java files emitted")
        classes = root / "classes"
        classes.mkdir(parents=True, exist_ok=True)
        main_cls = entry or "Main"
        build = [javac, *JAVAC_JVM_FLAGS, "-J-Dfile.encoding=UTF-8", "-proc:none", "-encoding", "UTF-8", "-d", str(classes), *java_files]
        run_cmd = [java, "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8", "-Dstderr.encoding=UTF-8", "-cp", str(classes), main_cls]
        return build, 60, run_cmd
    if lang == "rust":
        if not shutil.which("rustc"):
            raise RuntimeError("missing rustc")
        if entry:
            src = entry
        elif (root / "src" / "main.rs").is_file():
            src = "src/main.rs"
        elif (root / "migrated.rs").is_file():
            src = "migrated.rs"
        else:
            rs_files = sorted(str(p.relative_to(root)) for p in root.rglob("*.rs"))
            if not rs_files:
                raise RuntimeError("no Rust files emitted")
            src = rs_files[0]
        return ["rustc", "--edition=2021", "-C", "overflow-checks=yes", src, "-o", exe], 90, [binary]
    if lang == "csharp":
        cs_files = sorted(str(p.relative_to(root)) for p in root.rglob("*.cs"))
        if not cs_files:
            raise RuntimeError("no C# files emitted")
        if csc := _framework_csc():
            return [*csc, "-nologo", "-langversion:latest", "-platform:x64", f"-out:{exe}", *cs_files], 60, [binary]
        if shutil.which("dotnet"):
            proj = sorted(root.glob("*.csproj"))
            proj_name = proj[0].name if proj else None
            if not proj_name:
                from universal_migrator.bridges.dotnet import PROJECT_FILE, PROJECT_TEXT
                (root / PROJECT_FILE).write_text(PROJECT_TEXT, encoding="utf-8")
                proj_name = PROJECT_FILE
            return (["dotnet", "build", proj_name, "--nologo", "-o", "out", "-p:NuGetAudit=false"],
                    90, ["dotnet", "out/UniversalMigrator.dll"])
        raise RuntimeError("missing C# compiler (csc or dotnet)")
    if lang in ("javascript", "typescript"):
        node = shutil.which("node")
        if not node:
            raise RuntimeError("missing node")
        if lang == "javascript":
            target = entry or ("migrated.mjs" if (root / "migrated.mjs").is_file() else "app.mjs")
            return None, 0, [node, target]
        from universal_migrator.uir.frontends.ecma import typescript_path
        tsc = typescript_path().with_name("tsc.js")
        target = entry or ("migrated.ts" if (root / "migrated.ts").is_file() else "app.ts")
        js_out = str(Path(target).with_suffix(".js"))
        build = [node, str(tsc), "--strict", "--target", "es2020", "--typeRoots", "./empty",
                 "--skipLibCheck", "--module", "commonjs", target]
        return build, 45, [node, js_out]
    raise ValueError(f"unsupported language: {lang!r}")


def observe_directory(
    out_dir: Path,
    lang: str,
    *,
    entry: str | None = None,
    timeout: int = 15,
) -> tuple[str, int, str, str]:
    """Compile (if needed) and run a multi-file route output directory.

    Returns ``(stage, exit_code, stdout, stderr)`` where ``stage`` is one of
    ``"ok"``, ``"build_failed"``, or ``"timeout"``.
    """
    import subprocess

    root = Path(out_dir)
    env = _clean_env(lang)
    try:
        build, limit, command = _dir_commands(root, lang, entry)
    except SyntaxError as exc:
        return "build_failed", -1, "", f"SyntaxError: {exc}"
    except Exception as exc:
        return "build_failed", -1, "", str(exc)[:1200]
    if build:
        try:
            built = run(build, cwd=root, env=env, timeout=limit)
        except subprocess.TimeoutExpired:
            return "timeout", -1, "", "build timed out"
        if built.returncode:
            err = _decode_text(built.stdout[:4800] + built.stderr[:4800])[:1200]
            return "build_failed", built.returncode, "", err
    try:
        proc = run(command, cwd=root, env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "timeout", -1, "", "runtime timed out"
    return "ok", proc.returncode, _decode_text(proc.stdout), _decode_text(proc.stderr)
