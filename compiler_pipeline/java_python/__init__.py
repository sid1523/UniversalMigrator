"""Compiler-backed Java 17 -> Python 3.12+ migration route."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from compiler_pipeline.routes.conformance import compare_outputs
from compiler_pipeline.routes.contract import RouteError, build_report, publish_outputs
from compiler_pipeline.routes.javac_toolchain import (
    DEFAULT_JVM_FLAGS,
    JAVAC_EXPORTS,
    compile_helper_jar,
    find_jdk17,
    javac_binary,
    route_cache_root,
    run_java,
)
from universal_migrator.uir.artifacts import check_path

HERE = Path(__file__).resolve().parent
RUNTIME_PY = HERE / "runtime" / "java_rt.py"
SCHEMA = "java-python-v1"
FRONTEND = "javac 17 attributed AST"


def _java_files(paths) -> list[Path]:
    found: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if not p.exists():
            raise RouteError(f"no such file or directory: {p}")
        found.extend([p] if p.is_file() else sorted(p.rglob("*.java")))
    return [p.resolve() for p in dict.fromkeys(found) if p.name not in ("module-info.java", "package-info.java")]


def _translator_jar(jdk_home: Path) -> Path:
    sources = sorted(HERE.glob("*.java"))
    if not sources:
        raise RouteError("JavaPythonTranslator.java is missing")
    return compile_helper_jar(
        jdk_home,
        sources,
        route_cache_root("java-python"),
        jar_name="java-python-translator.jar",
    )


def _compile_jvm(jdk_home: Path, sources: list[Path], libraries: list[Path], classpath: list[str], out_dir: Path, timeout: int) -> Path:
    classes = out_dir / "jvm-classes"
    classes.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(javac_binary(jdk_home)),
        "-encoding", "UTF-8",
        "-proc:none",
        "-d", str(classes),
    ]
    if classpath:
        cmd += ["-cp", ":".join(classpath) if sys.platform != "win32" else ";".join(classpath)]
    cmd += [str(p) for p in [*sources, *libraries]]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    if proc.returncode:
        raise RouteError("javac compilation of original Java failed", [(proc.stderr or proc.stdout)[-4000:]])
    return classes


def migrate(
    sources,
    destination,
    *,
    main: str | None = None,
    libraries=(),
    classpath=(),
    compare_runs=(),
    trusted: bool = False,
    timeout: int = 180,
) -> dict[str, object]:
    """Translate Java sources to Python 3.12+ using ``javac 17``'s attributed AST."""
    if isinstance(sources, (str, Path)):
        sources = [sources]
    if compare_runs and not trusted:
        raise RouteError("running JVM and generated Python requires --trusted for trusted inputs")
    if compare_runs and not main:
        raise RouteError("--compare requires --main")

    dest = check_path(Path(destination))
    if dest.exists():
        raise RouteError(f"output must be a new directory: {dest}")

    src_files = _java_files(sources)
    lib_files = _java_files(libraries)
    if not src_files:
        raise RouteError("no Java source files found")

    jdk_home, _ = find_jdk17()
    jar = _translator_jar(jdk_home)
    sep = ";" if sys.platform == "win32" else ":"
    cp_str = sep.join(str(c) for c in classpath)

    with TemporaryDirectory(prefix="umig-jp-") as tmp:
        work = Path(tmp)
        gen_dir = work / "gen"
        gen_dir.mkdir()
        cfg = work / "args.txt"
        lines = [f"out {gen_dir}"]
        if main:
            lines.append(f"main {main}")
        if cp_str:
            lines.append(f"classpath {cp_str}")
        for p in src_files:
            lines.append(f"source {p}")
        for p in lib_files:
            lines.append(f"library {p}")
        cfg.write_text("\n".join(lines) + "\n", encoding="utf-8")

        proc = run_java(
            jdk_home,
            jar,
            "JavaPythonTranslator",
            [str(cfg)],
            timeout=timeout,
            extra_jvm_flags=(*DEFAULT_JVM_FLAGS, *JAVAC_EXPORTS),
        )
        rep_file = gen_dir / "report.json"
        if not rep_file.is_file():
            raise RouteError(
                "JavaPythonTranslator exited without writing report.json",
                [(proc.stderr or proc.stdout).decode("utf-8", "replace")[-4000:]],
            )
        raw = json.loads(rep_file.read_text(encoding="utf-8"))
        if raw.get("status") != "translated":
            raise RouteError(
                f"java-python {raw.get('status', 'rejected')}",
                raw.get("errors") or [(proc.stderr or proc.stdout).decode("utf-8", "replace")[-2000:]],
            )

        outputs: dict[str, bytes] = {"java_rt.py": RUNTIME_PY.read_bytes()}
        for rel in raw.get("files", []):
            outputs[rel] = (gen_dir / rel).read_bytes()

        # Bytecode compile check for all emitted Python files.
        for rel, data in outputs.items():
            if rel.endswith(".py"):
                compile(data.decode("utf-8"), rel, "exec")

        status = "compiled"
        comparison = None
        if compare_runs:
            shutil.copyfile(RUNTIME_PY, gen_dir / "java_rt.py")
            classes = _compile_jvm(jdk_home, src_files, lib_files, list(classpath), work, timeout)
            full_cp = str(classes) + (sep + cp_str if cp_str else "")
            cases = []
            for spec in compare_runs:
                args = spec.get("args", ()) if isinstance(spec, dict) else list(spec)
                stdin = spec.get("stdin", b"") if isinstance(spec, dict) else b""
                jvm = run_java(jdk_home, full_cp, main, args, stdin=stdin, timeout=timeout)
                py_proc = subprocess.run(
                    [sys.executable, str(gen_dir / "migrated.py"), *args],
                    input=stdin,
                    capture_output=True,
                    timeout=timeout,
                    check=False,
                )
                cmp_res = compare_outputs(
                    (jvm.returncode, jvm.stdout, jvm.stderr),
                    (py_proc.returncode, py_proc.stdout, py_proc.stderr),
                )
                cases.append({"args": list(args), **cmp_res})
            matched = sum(1 for c in cases if c["matched"])
            comparison = {"runs": len(cases), "matched": matched, "cases": cases}
            if matched != len(cases):
                first = next(c for c in cases if not c["matched"])
                raise RouteError(
                    f"JVM and Python differ ({matched}/{len(cases)} matched)",
                    [f"diffs={first['differences']} expected={first['expected']} actual={first['actual']}"],
                )
            status = "tested-only"

        report = build_report(
            SCHEMA,
            status=status,
            source_language="java",
            target_language="python",
            frontend=FRONTEND,
            files=sorted(outputs.keys()),
            traps=raw.get("traps", {}),
            errors=raw.get("errors", []),
            counts=raw.get("counts", {}),
            comparison=comparison,
        )
        publish_outputs(dest, outputs, report)
        return report
