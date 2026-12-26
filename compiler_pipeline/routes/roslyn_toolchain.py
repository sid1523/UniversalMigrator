"""Shared Roslyn ``csc.exe`` discovery and helper compilation for compiler-backed routes."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

from .contract import RouteError
from .javac_toolchain import publish_cache

ROSLYN_REFS: tuple[str, ...] = (
    "Microsoft.CodeAnalysis.dll",
    "Microsoft.CodeAnalysis.CSharp.dll",
    "System.Collections.Immutable.dll",
    "System.Reflection.Metadata.dll",
    "System.Memory.dll",
    "System.Buffers.dll",
    "System.Runtime.CompilerServices.Unsafe.dll",
    "System.Threading.Tasks.Extensions.dll",
)


def find_csc() -> list[str] | None:
    """Locate a Roslyn ``csc.exe`` compiler targeting .NET Framework (or ``UMIG_CSC``)."""
    configured = os.environ.get("UMIG_CSC")
    if configured:
        return [configured]
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base:
            for found in sorted(
                Path(base).glob("Microsoft Visual Studio/*/*/MSBuild/Current/Bin/Roslyn/csc.exe"),
                reverse=True,
            ):
                return [str(found)]
    return None


def find_roslyn_dir(*, require_analysis_dlls: bool = True) -> tuple[str, Path]:
    """Return ``(csc_exe, roslyn_dir)``, validating Roslyn analysis DLLs when required."""
    csc_cmd = find_csc()
    if not csc_cmd:
        raise RouteError("Roslyn csc.exe is required (install Visual Studio Build Tools or set UMIG_CSC)")
    csc_exe = csc_cmd[0]
    roslyn_dir = Path(csc_exe).resolve().parent
    if require_analysis_dlls:
        missing = [
            name for name in ("Microsoft.CodeAnalysis.dll", "Microsoft.CodeAnalysis.CSharp.dll")
            if not (roslyn_dir / name).is_file()
        ]
        if missing:
            raise RouteError(f"Roslyn assemblies missing in {roslyn_dir}: {', '.join(missing)}")
    return csc_exe, roslyn_dir


def compile_roslyn_exe(
    source_cs: Path,
    cache_dir: Path,
    *,
    exe_name: str | None = None,
    cache_tag: str = "umig-roslyn-v1",
    timeout: int = 120,
) -> tuple[str, Path, Path]:
    """Compile a Roslyn helper executable once into a content-addressed cache directory."""
    csc_exe, roslyn_dir = find_roslyn_dir(require_analysis_dlls=True)
    src_path = Path(source_cs).resolve()
    name = exe_name or f"{src_path.stem}.exe"
    digest = hashlib.sha256(
        cache_tag.encode("utf-8") + b" " + str(roslyn_dir).encode("utf-8") + src_path.read_bytes()
    ).hexdigest()[:16]
    target_dir = Path(cache_dir) / f"tool-{digest}"

    def _build(work: Path) -> None:
        exe = work / name
        refs = [f"/r:{roslyn_dir / ref}" for ref in ROSLYN_REFS if (roslyn_dir / ref).is_file()]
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
            str(src_path),
        ]
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if done.returncode:
            raise RouteError(f"{src_path.name} failed to compile", [(done.stderr or done.stdout)[-4000:]])
        for dll in roslyn_dir.glob("*.dll"):
            shutil.copyfile(dll, work / dll.name)
        cfg_file = roslyn_dir / "csc.exe.config"
        if cfg_file.is_file():
            shutil.copyfile(cfg_file, work / f"{name}.config")

    built = publish_cache(_build, target_dir)
    return csc_exe, roslyn_dir, built / name


__all__ = ["ROSLYN_REFS", "compile_roslyn_exe", "find_csc", "find_roslyn_dir"]
