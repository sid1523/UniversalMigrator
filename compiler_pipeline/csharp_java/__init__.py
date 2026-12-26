"""Compiler-backed C# -> Java 17 migration route using Roslyn SemanticModel.

Compiles and executes the Roslyn translator directly via Visual Studio's
``csc.exe`` + ``Microsoft.CodeAnalysis.CSharp.dll`` — no ``dotnet`` CLI needed.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from compiler_pipeline.java_csharp import csc
from compiler_pipeline.routes.conformance import compare_outputs
from compiler_pipeline.routes.contract import RouteError, build_report, publish_outputs
from compiler_pipeline.routes.javac_toolchain import (
    find_jdk17,
    javac_binary,
    publish_cache,
    route_cache_root,
    run_java,
)
from universal_migrator.uir.artifacts import check_path

HERE = Path(__file__).resolve().parent
TRANSLATOR_CS = HERE / "CSharpJavaTranslator.cs"
RUNTIME_JAVA = HERE / "runtime" / "CsRuntime.java"
SCHEMA = "csharp-java-v1"
FRONTEND = "Roslyn CSharpCompilation + SemanticModel"

_ROSLYN_REFS = (
    "Microsoft.CodeAnalysis.dll",
    "Microsoft.CodeAnalysis.CSharp.dll",
    "System.Collections.Immutable.dll",
    "System.Reflection.Metadata.dll",
    "System.Memory.dll",
    "System.Buffers.dll",
    "System.Runtime.CompilerServices.Unsafe.dll",
    "System.Threading.Tasks.Extensions.dll",
)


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
    csc_cmd = csc()
    if not csc_cmd:
        raise RouteError("Roslyn csc.exe is required (install Visual Studio Build Tools or set UMIG_CSC)")
    csc_exe = csc_cmd[0]
    roslyn_dir = Path(csc_exe).resolve().parent
    missing = [name for name in ("Microsoft.CodeAnalysis.dll", "Microsoft.CodeAnalysis.CSharp.dll") if not (roslyn_dir / name).is_file()]
    if missing:
        raise RouteError(f"Roslyn assemblies missing in {roslyn_dir}: {', '.join(missing)}")

    digest = hashlib.sha256(b"umig-csj-v1 " + str(roslyn_dir).encode("utf-8") + TRANSLATOR_CS.read_bytes()).hexdigest()[:16]
    target_dir = route_cache_root("csharp-java") / f"tool-{digest}"

    def _build(work: Path) -> None:
        exe = work / "CSharpJavaTranslator.exe"
        refs = [f"/r:{roslyn_dir / name}" for name in _ROSLYN_REFS if (roslyn_dir / name).is_file()]
        fx_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319"
        for fx_ref in ("netstandard.dll", "System.Runtime.dll"):
            candidate = fx_dir / fx_ref
            if candidate.is_file():
                refs.append(f"/r:{candidate}")
        cmd = [
            csc_exe,
            "-nologo",
            "-langversion:latest",
            "-optimize+",
            *refs,
            f"-out:{exe}",
            str(TRANSLATOR_CS),
        ]
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
        if done.returncode:
            raise RouteError("CSharpJavaTranslator.cs failed to compile", [(done.stderr or done.stdout)[-4000:]])
        # Copy Roslyn DLLs next to exe so .NET Framework resolves them cleanly without GAC.
        for dll in roslyn_dir.glob("*.dll"):
            shutil.copyfile(dll, work / dll.name)
        cfg_file = roslyn_dir / "csc.exe.config"
        if cfg_file.is_file():
            shutil.copyfile(cfg_file, work / "CSharpJavaTranslator.exe.config")

    built = publish_cache(_build, target_dir)
    return csc_exe, roslyn_dir, built / "CSharpJavaTranslator.exe"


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

        outputs: dict[str, bytes] = {"CsRuntime.java": RUNTIME_JAVA.read_bytes()}
        for rel in raw.get("files", []):
            outputs[rel] = (gen_dir / rel).read_bytes()
        shutil.copyfile(RUNTIME_JAVA, gen_dir / "CsRuntime.java")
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
