"""The language pairs without a translator of their own, as a path of registered routes.

C# goes through Java, C++ through C# and Java, Rust through Java, and C through Python (or C++ or Rust). Each step is an
ordinary registered route with its compiler front end, so the languages in between are never guessed at. When one path refuses a
program, the next one is tried, and the report names what each path refused. ``compare`` runs the *original* program
against the final one; a difference is an error and never a reason to try another path.
"""
from __future__ import annotations

from itertools import pairwise
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from compiler_pipeline.cpp_csharp.plain import own_type_parameters, plain
from compiler_pipeline.routes.conformance import compare_outputs, show, utf8_env
from compiler_pipeline.routes.contract import RouteError, build_report, new_destination, publish_outputs, sha256_bytes, sha256_file

SCHEMA = "composed-v1"
TIER = "composed"
# source -> the paths up to the language before the target, in the order they are tried
PATHS: dict[str, tuple[tuple[str, ...], ...]] = {
    "csharp": (("csharp", "java"),),
    "cpp": (("cpp", "csharp"), ("cpp", "csharp", "java")),
    "rust": (("rust", "java"), ("rust", "cpp", "csharp"), ("rust", "cpp", "csharp", "java")),
    "c": (("c", "python"), ("c", "cpp", "csharp"), ("c", "cpp", "csharp", "java"), ("c", "rust", "java")),
}
# pairs that the typed engine (UIR and LIR) prints itself; tried first, because its output keeps the types
ENGINE_TARGETS: dict[str, frozenset[str]] = {
    "c": frozenset({"csharp", "java", "javascript", "typescript"}),
    "cpp": frozenset({"c", "java", "javascript", "python", "rust", "typescript"}),
    "rust": frozenset({"csharp", "javascript", "python", "typescript"}),
}
_SKIPPED = frozenset({"target", "bin", "obj", "__pycache__", "node_modules", "ffi", "_build"})
_REFUSALS = (RouteError, ValueError, RuntimeError, OSError, SyntaxError, subprocess.TimeoutExpired)


def paths_for(source: str, target: str) -> list[tuple[str, ...]]:
    """Every path from ``source`` to ``target`` whose steps are registered routes that are not composed themselves."""
    from compiler_pipeline.routes import get_route

    found = []
    if target in ENGINE_TARGETS.get(source, ()):
        found.append((source, target))
    for prefix in PATHS.get(source, ()):
        path = (*prefix, target)
        steps = [get_route(a, b) for a, b in pairwise(path)]
        if target not in prefix and all(s is not None and s.tier != TIER for s in steps):
            found.append(path)
    return found


def _program_files(folder: Path) -> list[Path]:
    return [p for p in sorted(folder.rglob("*")) if p.is_file() and not _SKIPPED & set(p.relative_to(folder).parts)]


def _translate(path: tuple[str, ...], sources: list[Path], work: Path, *, library: bool, build: bool) -> tuple[Path, list[dict[str, object]]]:
    """Run each step of ``path``; the folder with the last one's output and the steps' reports."""
    from compiler_pipeline.routes import get_route
    from compiler_pipeline.routes.chained import _collect_hop_sources

    if len(path) == 2:
        folder = work / "step1"
        try:
            return folder, [_engine(path[0], path[1], sources, folder, library=library, build=build)]
        except _REFUSALS as refused:
            raise RouteError(f"the typed engine: {refused}", list(getattr(refused, "details", ()) or ())) from refused
    files, reports = sources, []
    folder = work
    for n, (a, b) in enumerate(pairwise(path), 1):
        route = get_route(a, b)
        if route is None:
            raise RouteError(f"no route from {a} to {b}")
        folder = work / f"step{n}"
        last = n == len(path) - 1
        try:
            generic = path[max(0, n - 2):n + 1] == ("cpp", "csharp", "java")
            reports.append(_step(route, files, folder, build=build and last and not generic, library=library))
            if generic:
                java = _collect_hop_sources(folder, b)
                for file in java:
                    file.write_text(own_type_parameters(file.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
                if build or not last:
                    _check_java(java, work)   # the next step takes some programs that javac does not
            if not last:
                files = _collect_hop_sources(folder, b)
                if (a, b, path[n + 1]) == ("cpp", "csharp", "java"):
                    for file in files:
                        file.write_text(plain(file.read_text(encoding="utf-8-sig")), encoding="utf-8", newline="\n")
        except _REFUSALS as refused:
            details = list(getattr(refused, "details", ()) or ())
            raise RouteError(f"step {n} ({a} to {b}): {refused}", details) from refused
    return folder, reports


def _check_java(files: list[Path], work: Path) -> None:
    from compiler_pipeline.dynamic import _tool

    made = subprocess.run([_tool("javac"), "-nowarn", "-proc:none", "-encoding", "UTF-8", "-d", str(work / "checked"), *map(str, files)],
                          capture_output=True, timeout=120, check=False)
    if made.returncode:
        raise RouteError("javac rejects the Java in between", [made.stderr.decode("utf-8", "replace")[-3000:]])


def _engine(source: str, target: str, sources: list[Path], folder: Path, *, library: bool, build: bool) -> dict[str, object]:
    """The front end of a registered route with the typed engine's printer for another language."""
    from compiler_pipeline import c_python, rust_java
    from compiler_pipeline.routes import engine_route

    if source == "cpp":
        route = engine_route.EngineRoute(source="cpp", label="C++", schema=SCHEMA, frontend="g++ check + UIR + umig-lir-v1",
                                         check=engine_route.check_cpp, run_source=engine_route.run_cpp_source, compare_stderr=False)
    else:
        route = {"c": c_python.ROUTE, "rust": rust_java.ROUTE}[source]
    report = engine_route.migrate(route, sources, folder, target=target, build=build, library=library)
    return {**report, "schema": SCHEMA, "tier": "uir-engine"}


def _step(route, files: list[Path], folder: Path, *, build: bool, library: bool) -> dict[str, object]:
    """One registered route. A Java program is started by the class with ``main``, which the route to Python has to be told."""
    from compiler_pipeline import dynamic
    from compiler_pipeline.routes.dispatch import invoke_route

    if route.name == "cpp-csharp" and any(p.name == "umig_rust_rt.hpp" for f in files for p in f.parent.parent.rglob("*.hpp")):
        # Clang's dump of the runtime that the Rust route writes takes gigabytes
        return invoke_route(route, files, folder, build=build, library=library, frontend="builtin")
    if route.source != "java" or library:
        return invoke_route(route, files, folder, build=build, library=library)
    starts = [p for p in files if re.search(r"\bpublic\s+static\s+void\s+main\s*\(", p.read_text(encoding="utf-8"))]
    if len(starts) != 1:
        raise RouteError(f"{len(starts)} Java classes have a main method")
    files = [starts[0], *(p for p in files if p != starts[0])]
    if route.target != "python":
        return invoke_route(route, files, folder, build=build, library=library)
    package = re.search(r"(?m)^\s*package\s+([\w.]+)\s*;", starts[0].read_text(encoding="utf-8"))
    try:
        return invoke_route(route, files, folder, build=build, main=f"{package[1]}.{starts[0].stem}" if package else starts[0].stem)
    except _REFUSALS as refused:
        shutil.rmtree(folder, ignore_errors=True)
        report = dict(dynamic.migrate(files, folder, target="python", build=build))
        report["fallback_from"] = {"route": route.name, "reason": str(refused)[:2000]}
        return report


def _source_command(source: str, sources: list[Path], work: Path) -> list[str]:
    from compiler_pipeline.routes import engine_route

    if source == "csharp":
        from compiler_pipeline import csharp_java

        prefix, _roslyn, _run, tfm = csharp_java._roslyn_toolchain()
        return csharp_java._compile_csharp_baseline(prefix, tfm, sources, work, 180)
    return {"c": engine_route.run_c_source, "cpp": engine_route.run_cpp_source, "rust": engine_route.run_rust_source}[source](sources, work)


def _target_command(target: str, folder: Path, report: dict[str, object], work: Path) -> list[str]:
    from compiler_pipeline import dynamic
    from compiler_pipeline.routes import get_route
    from compiler_pipeline.routes.chained import _build_hop2_runner
    from compiler_pipeline.routes.node_toolchain import find_node_and_typescript

    if target in ("javascript", "typescript"):
        node, ts_js = find_node_and_typescript()
        run = folder
        if target == "typescript":  # what runs is the JavaScript that tsc makes of the output
            run = work / "erased"
            files = [str(p) for p in _program_files(folder) if p.suffix in (".ts", ".mts", ".cts")]
            tsc = Path(ts_js).parent / "tsc.js"
            made = subprocess.run([node, str(tsc), "--outDir", str(run), "--rootDir", str(folder), "--module", "commonjs", "--target", "es2022",
                                   "--skipLibCheck", "--noCheck", *files], capture_output=True, timeout=120, check=False)
            if made.returncode and not run.is_dir():
                raise RouteError("tsc cannot erase the types of the output", [made.stdout.decode("utf-8", "replace")[-3000:]])
        for name in ("main_.cjs", "main_.js", "migrated.mjs", "migrated.js", "main.js", "index.js"):
            if (run / name).is_file():
                return [node, "--stack-size=4000", str(run / name)]
        raise RouteError(f"the {target} output has no file to start")
    if report.get("schema") == dynamic.SCHEMA:
        return dynamic.build_output(target, folder, library=False)
    if target == "java" and report["source_language"] == "csharp":  # the class with main has the name it has in C#
        files = list(folder.rglob("*.java"))
        _check_java(files, work)
        starts = [p for p in files if re.search(r"\bpublic\s+static\s+void\s+main\s*\(", p.read_text(encoding="utf-8"))]
        if len(starts) != 1:
            raise RouteError(f"{len(starts)} Java classes have a main method")
        package = re.search(r"(?m)^\s*package\s+([\w.]+)\s*;", starts[0].read_text(encoding="utf-8"))
        return [dynamic._java(), "-Xss512m", "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8", "-cp", str(work / "checked"), f"{package[1]}.{starts[0].stem}" if package else starts[0].stem]
    route = get_route(str(report["source_language"]), target)
    if route is None:
        raise RouteError(f"no route from {report['source_language']} to {target}")
    return _build_hop2_runner(route, target, folder, work)[1]


def _compare(source: str, target: str, sources: list[Path], folder: Path, report: dict[str, object], work: Path, timeout: int) -> dict[str, object]:
    for name in ("original", "run-source", "run-target", "built"):
        (work / name).mkdir()
    before = _source_command(source, sources, work / "original")
    after = _target_command(target, folder, report, work / "built")
    env = utf8_env()
    env["PYTHONPATH"] = str(folder)
    seen = []
    for command, cwd in ((before, "run-source"), (after, "run-target")):
        done = subprocess.run([str(c) for c in command], cwd=work / cwd, input=b"", capture_output=True, timeout=timeout, check=False, env=env)
        seen.append((done.returncode, done.stdout.replace(b"\r\n", b"\n"), done.stderr.replace(b"\r\n", b"\n")))
    want, got = seen
    # Every step words an uncaught error its own way, so standard error is reported and does not decide.
    verdict = compare_outputs(want, got)
    if want[:2] != got[:2]:
        details = [f"{name}: {source}={show(a)} {target}={show(b)}" for name, a, b in zip(("exit", "stdout"), want, got, strict=False) if a != b]
        raise RouteError(f"{source}-{target}: the two programs behave differently", [*details, got[2].decode("utf-8", "replace")[-1500:]])
    return {
        "matched": True, "runs": 1, "exit": want[0], "stdout_sha256": sha256_bytes(want[1]),
        "stderr_equal": "stderr" not in verdict["differences"],
    }


def migrate(
    sources,
    destination,
    *,
    source: str,
    target: str,
    build: bool = True,
    compare: bool = False,
    trusted: bool = False,
    library: bool = False,
    timeout: int = 60,
) -> dict[str, object]:
    """Translate ``sources`` over the first path that takes them; ``compare`` runs the original and the result."""
    if compare and not trusted:
        raise RouteError("--compare runs the source program; it requires --trusted")
    if compare and library:
        raise RouteError("--compare needs a program to run, not a library")
    files = [Path(p).resolve() for p in ([sources] if isinstance(sources, (str, Path)) else sources)]
    missing = [str(p) for p in files if not p.is_file()]
    if missing or not files:
        raise RouteError("source file not found", missing)
    dest = new_destination(destination)
    refused: list[dict[str, str]] = []
    for path in paths_for(source, target):
        with TemporaryDirectory(prefix="umig-path-", ignore_cleanup_errors=True) as tmp:
            work = Path(tmp)
            try:
                folder, reports = _translate(path, files, work, library=library, build=build and not compare)
            except RouteError as error:
                detail = "; ".join(str(d) for d in (getattr(error, "details", None) or ()))[:600]
                refused.append({"path": " -> ".join(path), "reason": str(error)[:1200] + (f" [{detail}]" if detail else "")})
                continue
            outputs = {p.relative_to(folder).as_posix(): p.read_bytes() for p in _program_files(folder) if p.name != "report.json"}
            comparison = _compare(source, target, files, folder, reports[-1], work, timeout) if compare else None
            traps: dict[str, str] = {}
            for step in reports:
                found = step.get("traps")
                if isinstance(found, dict):
                    traps.update({str(k): str(v) for k, v in found.items()})
            report = build_report(
                SCHEMA, status="tested-only" if compare else "compiled" if build and reports[-1].get("status") == "compiled" else "generated",
                source_language=source, target_language=target, frontend=" -> ".join(path), files=sorted(outputs), traps=traps,
                counts={"steps": len(reports), "source_files": len(files), "output_files": len(outputs)}, comparison=comparison,
                extra={
                    "tier": TIER, "path": list(path), "library": library, "paths_refused": refused,
                    "steps": [{"source": a, "target": b, "schema": r.get("schema"), "tier": r.get("tier"), "dynamic": r.get("schema") == "dynamic-v1"}
                              for a, b, r in zip(path, path[1:], reports, strict=False)],
                    "source_sha256": {p.name: sha256_file(p) for p in files},
                },
            )
            publish_outputs(dest, outputs, report)
            return report
    raise RouteError(
        f"{source}-{target}: every path refused the program" if refused else f"no path from {source} to {target}",
        [f"{r['path']}: {r['reason']}" for r in refused])


__all__ = ["PATHS", "SCHEMA", "TIER", "migrate", "paths_for"]
