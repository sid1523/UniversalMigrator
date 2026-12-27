"""Compiler-backed C# -> Java 17 migration route using Roslyn SemanticModel.

Compiles and executes the Roslyn translator directly via Visual Studio's
``csc.exe`` + ``Microsoft.CodeAnalysis.CSharp.dll`` — no ``dotnet`` CLI needed.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.routes.conformance import compare_outputs
from compiler_pipeline.routes.contract import RouteError, build_report, publish_outputs
from compiler_pipeline.routes.javac_toolchain import (
    find_jdk17,
    javac_binary,
    route_cache_root,
    run_java,
)
from compiler_pipeline.routes.roslyn_toolchain import compile_roslyn_exe
from universal_migrator.uir.artifacts import check_path

HERE = Path(__file__).resolve().parent
TRANSLATOR_CS = HERE / "CSharpJavaTranslator.cs"
RUNTIME_JAVA = HERE / "runtime" / "CsRuntime.java"
SCHEMA = "csharp-java-v1"
FRONTEND = "Roslyn CSharpCompilation + SemanticModel"


def _cs_files(paths) -> list[Path]:
    found: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if not p.exists():
            raise RouteError(f"no such file or directory: {p}")
        found.extend([p] if p.is_file() else sorted(p.rglob("*.cs")))
    return [p.resolve() for p in dict.fromkeys(found)]


def _roslyn_toolchain() -> tuple[str, Path, Path]:
    """Return ``(csc_exe, roslyn_dir, cached_translator_exe)``."""
    return compile_roslyn_exe(
        TRANSLATOR_CS,
        route_cache_root("csharp-java"),
        exe_name="CSharpJavaTranslator.exe",
        cache_tag="umig-csj-v2",
    )


def _compile_java_outputs(jdk_home: Path, java_dir: Path, java_files: list[str], timeout: int) -> Path:
    classes = java_dir / "classes"
    classes.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(javac_binary(jdk_home)),
        "-encoding", "UTF-8",
        "-proc:none",
        "-d", str(classes),
        *[str(java_dir / f) for f in java_files],
    ]
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    if done.returncode:
        raise RouteError("javac compilation of generated Java failed", [(done.stderr or done.stdout)[-4000:]])
    return classes


def _compile_csharp_baseline(csc_exe: str, cs_files: list[Path], out_dir: Path, timeout: int) -> Path:
    exe = out_dir / "original.exe"
    cmd = [csc_exe, "-nologo", "-langversion:latest", "-platform:x64", "-r:System.Numerics.dll", f"-out:{exe}", *map(str, cs_files)]
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    if done.returncode:
        raise RouteError("csc compilation of original C# failed", [(done.stderr or done.stdout)[-4000:]])
    return exe


def migrate(
    sources,
    destination,
    *,
    main: str | None = None,
    build: bool = True,
    compare_runs=(),
    trusted: bool = False,
    timeout: int = 180,
) -> dict[str, object]:
    """Translate C# sources to Java 17 using Roslyn's SemanticModel."""
    if isinstance(sources, (str, Path)):
        sources = [sources]
    if compare_runs and not trusted:
        raise RouteError("running original C# and generated Java requires --trusted for trusted inputs")

    dest = check_path(Path(destination))
    if dest.exists():
        raise RouteError(f"output must be a new directory: {dest}")

    src_files = _cs_files(sources)
    if not src_files:
        raise RouteError("no C# source files found")

    csc_exe, roslyn_dir, translator_exe = _roslyn_toolchain()
    jdk_home, _ = find_jdk17() if (build or compare_runs) else (None, "")

    with TemporaryDirectory(prefix="umig-csj-") as tmp:
        work = Path(tmp)
        gen_dir = work / "gen"
        gen_dir.mkdir()
        cfg = work / "args.txt"
        lines = [f"out {gen_dir}"]
        if main:
            lines.append(f"main {main}")
        for p in src_files:
            lines.append(f"source {p}")
        cfg.write_text("\n".join(lines) + "\n", encoding="utf-8")

        env = os.environ.copy()
        env["UMIG_ROSLYN_DIR"] = str(roslyn_dir)
        proc = subprocess.run(
            [str(translator_exe), str(cfg)],
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        rep_file = gen_dir / "report.json"
        if not rep_file.is_file():
            raise RouteError(
                "CSharpJavaTranslator exited without writing report.json",
                [(proc.stderr or proc.stdout)[-4000:]],
            )
        raw = json.loads(rep_file.read_text(encoding="utf-8-sig"))
        if raw.get("status") != "translated":
            raise RouteError(
                f"csharp-java {raw.get('status', 'rejected')}",
                raw.get("errors") or [(proc.stderr or proc.stdout)[-2000:]],
            )

        rt_rel = "umig/rt/CsRuntime.java"
        outputs: dict[str, bytes] = {rt_rel: RUNTIME_JAVA.read_bytes()}
        for rel in raw.get("files", []):
            outputs[rel] = (gen_dir / rel).read_bytes()
        rt_dst = gen_dir / rt_rel
        rt_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(RUNTIME_JAVA, rt_dst)
        java_files = sorted(k for k in outputs if k.endswith(".java"))

        status = "generated"
        comparison = None
        if build or compare_runs:
            classes = _compile_java_outputs(jdk_home, gen_dir, java_files, timeout)
            status = "compiled"
            if compare_runs:
                entry_class = raw.get("entry_class")
                if not entry_class:
                    raise RouteError("--compare requires a C# entry point (Main)")
                cs_exe = _compile_csharp_baseline(csc_exe, src_files, work, timeout)
                cases = []
                for spec in compare_runs:
                    args = spec.get("args", ()) if isinstance(spec, dict) else list(spec)
                    stdin = spec.get("stdin", b"") if isinstance(spec, dict) else b""
                    orig = subprocess.run([str(cs_exe), *args], input=stdin, capture_output=True, timeout=timeout, check=False)
                    jvm = run_java(jdk_home, classes, entry_class, args, stdin=stdin, timeout=timeout)
                    cmp_res = compare_outputs(
                        (orig.returncode, orig.stdout, orig.stderr),
                        (jvm.returncode, jvm.stdout, jvm.stderr),
                    )
                    cases.append({"args": list(args), **cmp_res})
                matched = sum(1 for c in cases if c["matched"])
                comparison = {"runs": len(cases), "matched": matched, "cases": cases}
                if matched != len(cases):
                    first = next(c for c in cases if not c["matched"])
                    raise RouteError(
                        f"C# and Java differ ({matched}/{len(cases)} matched)",
                        [f"diffs={first['differences']} expected={first['expected']} actual={first['actual']}"],
                    )
                status = "tested-only"

        report = build_report(
            SCHEMA,
            status=status,
            source_language="csharp",
            target_language="java",
            frontend=FRONTEND,
            files=sorted(outputs.keys()),
            traps=raw.get("traps", {}),
            errors=raw.get("errors", []),
            counts=raw.get("counts", {}),
            comparison=comparison,
            extra={"entry_class": raw.get("entry_class")},
        )
        publish_outputs(dest, outputs, report)
        return report
