"""JavaScript and TypeScript to every other language, with JavaScript's own behaviour.

TypeScript's compiler lowers the sources to ES5 modules; ``lower.cjs`` turns those into a small statement tree, and
``backends.cjs`` prints that as Java, C#, Python, C, C++ or Rust. The standard library is written once, in JavaScript,
and is compiled along with the program; only the values and operators are written by hand for each language. Between
JavaScript and TypeScript the program keeps its text: types are erased, or added until ``tsc`` accepts the result.

Python enters through ``pylower.py``, which writes each module as JavaScript over ``pyrt.js`` (Python's objects, operators
and library). That is the result for JavaScript, and the input of the steps above for every other language. Java enters
the same way through ``java/JavaJs.java``, from javac's attributed tree, over ``jrt.js``.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from compiler_pipeline.routes.conformance import compare_outputs, utf8_env
from compiler_pipeline.routes.contract import RouteError, build_report, new_destination, publish_outputs, read_translation, source_files
from compiler_pipeline.routes.javac_toolchain import route_cache_root
from compiler_pipeline.routes.node_toolchain import find_node_and_typescript

HERE = Path(__file__).resolve().parent
SCHEMA = "dynamic-v1"
FRONTEND = "TypeScript transpileModule (ES5) + umig statement tree + compiled JavaScript library"
TEXT_FRONTEND = "TypeScript ts.createProgram"
JS = frozenset({".js", ".jsx", ".mjs", ".cjs"})
TS = frozenset({".ts", ".tsx", ".mts", ".cts"})
PY = frozenset({".py"})
JAVA = frozenset({".java"})
TARGETS = ("c", "cpp", "csharp", "java", "javascript", "python", "rust", "typescript")


def _run(argv, cwd: Path, timeout: int, **options) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, timeout=timeout, check=False, **options)


def _tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise RouteError(f"{name} is not on PATH")
    return found


def _java() -> str:
    """The ``java`` that belongs to the ``javac`` on PATH."""
    beside = Path(_tool("javac")).resolve().parent / ("java.exe" if os.name == "nt" else "java")
    return str(beside) if beside.is_file() else _tool("java")


def build_output(target: str, out: Path, *, library: bool, timeout: int = 600) -> list[str]:
    """Build the generated program in ``out``; the command that starts it (empty for a library)."""
    here = [p.name for p in sorted(out.iterdir()) if p.is_file()]
    start: list[str] = []
    if target == "java":
        argv = [_tool("javac"), "-nowarn", "-d", "_build", *(n for n in here if n.endswith(".java"))]
        start = [_java(), "-cp", str(out / "_build"), "Main"]
    elif target == "csharp":
        argv = [_tool("dotnet"), "build", "--nologo", "-v", "q", "-o", "_build", "Migrated.csproj"]
        start = [_tool("dotnet"), str(out / "_build" / "Migrated.dll")]
    elif target == "rust":
        argv = [_tool("cargo"), "build", "--offline", "--quiet"]
        start = [str(out / "target" / "debug" / ("migrated.exe" if os.name == "nt" else "migrated"))]
    elif target in ("c", "cpp"):
        compiler, std, ext = ("gcc", "-std=c11", ".c") if target == "c" else ("g++", "-std=c++17", ".cpp")
        exe = out / ("migrated.exe" if os.name == "nt" else "migrated")
        sources = [n for n in here if n.endswith(ext)]
        argv = [_tool(compiler), std, "-O1", *(["-fsyntax-only"] if library else ["-o", exe.name]), *sources, *([] if library else ["-lm", "-lpthread"])]
        start = [str(exe)]
    elif target == "python":
        argv = [sys.executable, "-m", "py_compile", *(n for n in here if n.endswith(".py"))]
        start = [sys.executable, str(out / "main.py")]
    else:
        return []
    done = _run(argv, out, timeout)
    if done.returncode:
        raise RouteError(f"{target} build failed", [(done.stderr or done.stdout).decode("utf-8", "replace")[-4000:]])
    return [] if library else start


def _builtins(node: str) -> frozenset[str]:
    done = _run([node, "-p", "JSON.stringify(require(process.argv[1]).names)", HERE / "pyrt.js"], HERE, 60)
    if done.returncode:
        raise RouteError("the Python runtime does not start", [done.stderr.decode("utf-8", "replace")[-2000:]])
    return frozenset(json.loads(done.stdout))


def _lower_python(files: list[Path], main: Path, into: Path, node: str, library: bool) -> tuple[list[Path], Path, dict[str, str]]:
    """The JavaScript of a Python program in ``into``: every file, the one to start with, and the modules that cannot load."""
    from compiler_pipeline.dynamic import pylower

    try:
        project, out = pylower.lower(files, _builtins(node), library)
    except pylower.Unsupported as e:
        raise RouteError("unsupported Python", str(e).split("; ")) from e
    out["pyrt.js"] = pylower.shake((HERE / "pyrt.js").read_text(encoding="utf-8"), project.imported)
    name = next(n for n, f in project.names.items() if f == main)
    first = project.path(name)
    if not library:
        out["main_.js"] = (
            f'"use strict";\nconst $ = require("./pyrt.js");\n'
            f"$.main({json.dumps(name)}, () => {{ require({json.dumps('./' + first)}); }});\n")
        first = "main_.js"
    for rel, text in out.items():
        path = into / rel
        if not path.resolve().is_relative_to(into.resolve()):
            raise RouteError(f"the module path {rel!r} leaves the output directory")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    return [into / rel for rel in out], into / first, project.broken


def _lower_java(files: list[Path], main: Path, into: Path, library: bool, timeout: int) -> tuple[list[Path], Path, dict[str, str]]:
    """The JavaScript of a Java program in ``into``: every file, the one to start with, and what the class path does not have."""
    from compiler_pipeline.routes.javac_toolchain import DEFAULT_JVM_FLAGS, JAVAC_EXPORTS, compile_helper_jar, find_jdk17, java_binary

    home, _ = find_jdk17()
    jar = compile_helper_jar(home, [HERE / "java" / "JavaJs.java"], route_cache_root("java-dynamic"), jar_name="java-js.jar")
    into.mkdir(parents=True, exist_ok=True)
    request = into.parent / "java.txt"
    request.write_text("".join(f"{k} {v}\n" for k, v in [("out", into), ("main", main), *(("source", f) for f in files)]), encoding="utf-8", newline="\n")
    done = _run([java_binary(home), *DEFAULT_JVM_FLAGS, *JAVAC_EXPORTS, "-cp", jar, "JavaJs", request], into, timeout)
    report = into / "report.json"
    if done.returncode or not report.is_file():
        raise RouteError("the Java front end stopped", [done.stderr.decode("utf-8", "replace")[-4000:]])
    raw = json.loads(report.read_text(encoding="utf-8"))
    report.unlink()
    if raw["errors"]:
        raise RouteError("javac does not accept the sources", raw["errors"])
    names = list(raw["files"])
    if not names:
        raise RouteError("no classes in the Java sources")
    runtime = (HERE / "jrt.js").read_text(encoding="utf-8")
    (into / "jrt.js").write_text(runtime, encoding="utf-8", newline="\n")
    first = names[0]
    if not library:
        if not raw["main"]:
            raise RouteError("no class with a main method", ["translate it as a library"])
        module, name = raw["main"].split(" ")
        first = "main_.js"
        (into / first).write_text(
            f'"use strict";\nrequire("./jrt.js").main(() => require({json.dumps("./" + module)}).{name}(), process.argv.slice(2));\n',
            encoding="utf-8", newline="\n")
        names.append(first)
    return [into / n for n in [*names, "jrt.js"]], into / first, raw["traps"]


def _without_frames(stderr: bytes) -> bytes:
    """Standard error without the file and line of each frame, which name the source files."""
    kept, inside = [], False
    for line in stderr.replace(b"\r\n", b"\n").split(b"\n"):
        inside = line.startswith(b"Traceback (most recent call last):") or (inside and line.startswith(b"  "))
        if not line.startswith((b"\tat ", b"\t... ")) and (not inside or not line.startswith(b"  ")):
            kept.append(line)
    return b"\n".join(kept)


def migrate(
    sources,
    destination,
    *,
    target: str,
    entry=None,
    build: bool = True,
    compare: bool = False,
    trusted: bool = False,
    library: bool = False,
    timeout: int = 300,
) -> dict[str, object]:
    """Translate JavaScript, TypeScript, Python or Java ``sources`` to ``target``; ``compare`` runs both programs."""
    if target not in TARGETS:
        raise RouteError(f"unknown target {target!r}")
    if compare and not trusted:
        raise RouteError("--compare runs the source program; it requires --trusted")
    if compare and library:
        raise RouteError("--compare needs a program to run, not a library")
    dest = new_destination(destination)
    files = source_files(sources, JS | TS | PY | JAVA, skip_dirs=("node_modules",))
    if not files:
        raise RouteError("no JavaScript, TypeScript, Python or Java sources")
    main = Path(entry).resolve() if entry else files[0]
    kinds = {".py": "python", ".java": "java"}
    source = kinds.get(main.suffix.lower()) or ("typescript" if main.suffix.lower() in TS else "javascript")
    files = [f for f in files if f.name not in ("module-info.java", "package-info.java") and not re.search(r"\.d\.[cm]?ts$", f.name)]
    if not files:
        raise RouteError("only type declarations, no code to translate")
    if main not in files and not entry:
        main = files[0]
    files = [f for f in files if kinds.get(f.suffix.lower()) == kinds.get(main.suffix.lower())]
    lowered = source in kinds.values()
    if source == target:
        raise RouteError(f"the sources are already {target}")
    node, ts_js = find_node_and_typescript()
    text = target in ("javascript", "typescript")
    if compare and text and (not lowered or target != "javascript"):
        raise RouteError("--compare is not available when the output is TypeScript, or between JavaScript and TypeScript")
    if compare and source == "typescript":
        raise RouteError("--compare needs a JavaScript entry file")
    with TemporaryDirectory(prefix="umig-dyn-") as tmp:
        work = Path(tmp)
        gen = work / "gen"
        config = work / "config.json"
        original, broken, sources_java = main, {}, files
        if source == "python":
            files, main, broken = _lower_python(files, main, work / "lowered", node, library)
        elif source == "java":
            files, main, broken = _lower_java(files, main, work / "lowered", library, timeout)
        config.write_text(json.dumps({
            "typescript": ts_js, "sources": [str(p) for p in files], "entry": str(main), "target": target, "outDir": str(gen), "library": library,
            "cache": str(route_cache_root("dynamic") / "lowered"),
        }), encoding="utf-8")
        if lowered and target == "javascript":
            raw = {}
            outputs = {p.relative_to(work / "lowered").as_posix(): p.read_bytes() for p in files}
            outputs["package.json"] = b'{"type": "commonjs"}\n'
        else:
            proc = _run([node, "--stack-size=4000", HERE / ("js_ts.cjs" if text else "compile.cjs"), config], work, timeout)
            raw, outputs = read_translation(gen, proc, route=f"{source}-{target}", tool="the JavaScript compiler")
        status, comparison = "generated", None
        if text and compare:
            for rel, content in outputs.items():
                (gen / rel).parent.mkdir(parents=True, exist_ok=True)
                (gen / rel).write_bytes(content)
        if (build and not text) or compare:
            start = [node, "--stack-size=4000", str(gen / "main_.js")] if text else build_output(target, gen, library=library, timeout=timeout)
            status = "generated" if text else "compiled"
            if compare:
                run_source = [sys.executable, original] if source == "python" else [node, original]
                if source == "java":
                    classes = work / "classes"
                    built = _run([_tool("javac"), "-nowarn", "-encoding", "UTF-8", "-d", classes, *sorted(sources_java)], work, timeout)
                    if built.returncode:
                        raise RouteError("javac cannot build the source program", [built.stderr.decode("utf-8", "replace")[-4000:]])
                    named = re.search(r"\.L?c_([\w$]+)\(\)", main.read_text(encoding="utf-8"))
                    package = re.search(r'require\("\./((?:[\w$]+/)*)[\w$]+\.js"\)\.c_', main.read_text(encoding="utf-8"))
                    run_source = [_java(), "-Dfile.encoding=UTF-8", "-cp", classes, package[1].replace("/", ".") + named[1]]
                expected = _run(run_source, original.parent, timeout, env=utf8_env())
                actual = _run(start, original.parent, timeout, env=utf8_env())
                errors = (_without_frames if lowered else bytes)
                comparison = compare_outputs(
                    (expected.returncode, expected.stdout, errors(expected.stderr)), (actual.returncode, actual.stdout, errors(actual.stderr)))
                if not comparison.get("matched"):
                    raise RouteError(f"{source}-{target}: the two programs behave differently", [json.dumps(comparison)[:4000]])
    report = build_report(
        SCHEMA, status=status, source_language=source, target_language=target, frontend=TEXT_FRONTEND if text else FRONTEND,
        files=sorted(outputs), traps={**(raw.get("traps") or {}), **broken}, counts=raw.get("counts"), comparison=comparison,
        extra={"library": library},
    )
    publish_outputs(dest, outputs, report)
    return report
