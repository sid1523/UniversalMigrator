"""Compiler-backed C# -> Java 17 migration route using Roslyn SemanticModel.

Compiles and executes the Roslyn translator via cross-platform ``dotnet`` SDK
(``Roslyn/bincore/csc.dll`` on Linux, macOS, and Windows) or Visual Studio's
``csc.exe`` targeting .NET Framework 4.8 on Windows.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.routes.conformance import compare_runs as compare_all
from compiler_pipeline.routes.contract import (
    RouteError,
    build_report,
    new_destination,
    publish_outputs,
    read_translation,
    source_files,
)
from compiler_pipeline.routes.javac_toolchain import (
    find_jdk17,
    javac_binary,
    route_cache_root,
    run_java,
)
from compiler_pipeline.routes.roslyn_toolchain import (
    compile_roslyn_tool,
    dotnet_reference_dlls,
    find_dotnet_roslyn,
    write_runtimeconfig,
)

HERE = Path(__file__).resolve().parent
TRANSLATOR_CS = HERE / "CSharpJavaTranslator.cs"
RUNTIME_JAVA = HERE / "runtime" / "CsRuntime.java"
SCHEMA = "csharp-java-v1"
FRONTEND = "Roslyn CSharpCompilation + SemanticModel"


def _roslyn_toolchain() -> tuple[list[str], Path, list[str], str]:
    """Return ``(compile_prefix, roslyn_dir, run_prefix, tfm)``."""
    return compile_roslyn_tool(
        TRANSLATOR_CS,
        route_cache_root("csharp-java"),
        exe_name="CSharpJavaTranslator.exe",
        cache_tag="umig-csj-v3",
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


def _compile_csharp_baseline(compile_prefix: list[str], tfm: str, cs_files: list[Path], out_dir: Path, timeout: int) -> list[str]:
    if tfm != "net48":
        dn = find_dotnet_roslyn(preferred_tfm=tfm)
        if dn is None:
            raise RouteError(f"no .NET SDK supporting {tfm} found for baseline compilation")
        dotnet_exe, roslyn_dir, resolved_tfm, ref_dir = dn
        dll = out_dir / "original.dll"
        refs = [f"-r:{r}" for r in dotnet_reference_dlls(ref_dir)]
        cmd = [dotnet_exe, str(roslyn_dir / "csc.dll"), "-nologo", "-langversion:latest", "-target:exe", *refs, f"-out:{dll}", *map(str, cs_files)]
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if done.returncode:
            raise RouteError("csc compilation of original C# failed", [(done.stderr or done.stdout)[-4000:]])
        write_runtimeconfig(dll.with_suffix(".runtimeconfig.json"), resolved_tfm)
        return [dotnet_exe, str(dll)]
    exe = out_dir / "original.exe"
    cmd = [*compile_prefix, "-nologo", "-langversion:latest", "-platform:x64", "-r:System.Numerics.dll", f"-out:{exe}", *map(str, cs_files)]
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    if done.returncode:
        raise RouteError("csc compilation of original C# failed", [(done.stderr or done.stdout)[-4000:]])
    return [str(exe)]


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

    dest = new_destination(destination)

    src_files = source_files(sources, frozenset({".cs"}))
    if not src_files:
        raise RouteError("no C# source files found")

    compile_prefix, roslyn_dir, run_prefix, tfm = _roslyn_toolchain()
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
            [*run_prefix, str(cfg)],
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        raw, files = read_translation(gen_dir, proc, route="csharp-java", tool="CSharpJavaTranslator")

        rt_rel = "umig/rt/CsRuntime.java"
        outputs = {rt_rel: RUNTIME_JAVA.read_bytes(), **files}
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
                cs_cmd = _compile_csharp_baseline(compile_prefix, tfm, src_files, work, timeout)
                comparison = compare_all(
                    compare_runs,
                    lambda args, stdin: subprocess.run([*cs_cmd, *args], input=stdin, capture_output=True, timeout=timeout, check=False),
                    lambda args, stdin: run_java(jdk_home, classes, entry_class, args, stdin=stdin, timeout=timeout),
                    label="C# and Java",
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
