"""Shared Roslyn discovery and helper compilation for compiler-backed routes.

Supports both cross-platform .NET SDKs (``dotnet`` + ``Roslyn/bincore/csc.dll``
on Linux, macOS, and Windows) and Visual Studio ``csc.exe`` targeting .NET
Framework 4.8 on Windows.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

from .contract import RouteError
from .javac_toolchain import publish_cache

SUPPORTED_TFMS: tuple[str, ...] = ("auto", "net8.0", "net10.0", "net48")
_CROSS_PLATFORM_TFM_RE = re.compile(r"^net(\d+)\.0$")
_SDK_LINE_RE = re.compile(r"^(\d+\.\d+\.\d+(?:[-+][^\s]+)?)\s+\[(.+)\]\s*$")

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

# Native binaries that appear alongside managed DLLs inside shared/Microsoft.NETCore.App.
_NATIVE_DLL_PREFIXES = (
    "coreclr",
    "clrjit",
    "clrgc",
    "clretwrc",
    "hostpolicy",
    "hostfxr",
    "libcoreclr",
    "libclrjit",
    "libclrgc",
    "libhostpolicy",
    "libhostfxr",
    "libmscordaccore",
    "libmscordbi",
    "mscordaccore",
    "mscordbi",
    "mscorrc",
    "dbgshim",
    "System.Globalization.Native",
    "System.IO.Compression.Native",
    "System.Native",
    "System.Net.Http.Native",
    "System.Net.Security.Native",
    "System.Security.Cryptography.Native",
    "Microsoft.DiaSymReader.Native",
)


def _version_key(ver: str) -> tuple[int, int, int, int, str]:
    core, _, pre = ver.split("+", 1)[0].partition("-")
    parts = [int(p) if p.isdigit() else 0 for p in core.split(".")]
    while len(parts) < 3:
        parts.append(0)
    # Stable releases sort ahead of prereleases with the same core version.
    return (parts[0], parts[1], parts[2], 0 if pre else 1, ver)


@lru_cache(maxsize=16)
def _find_dotnet_cached(
    configured: str | None,
    which_dotnet: str | None,
    path_env: str,
    prog_files: str,
    prog_files_x86: str,
    home_str: str,
) -> str | None:
    del path_env
    if configured:
        return configured if Path(configured).is_file() else None
    if which_dotnet:
        return which_dotnet
    home = Path(home_str)
    if sys.platform == "win32":
        candidates = [
            Path(prog_files or r"C:\Program Files") / "dotnet" / "dotnet.exe",
            home / ".dotnet" / "dotnet.exe",
            Path(prog_files_x86 or r"C:\Program Files (x86)") / "dotnet" / "dotnet.exe",
        ]
    else:
        candidates = [
            Path("/usr/local/share/dotnet/dotnet"),
            Path("/usr/share/dotnet/dotnet"),
            Path("/opt/dotnet/dotnet"),
            home / ".dotnet" / "dotnet",
        ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def find_dotnet() -> str | None:
    """Locate a ``dotnet`` host executable (or ``UMIG_DOTNET``)."""
    configured = os.environ.get("UMIG_DOTNET")
    if configured:
        return configured if Path(configured).is_file() else None
    which_dotnet = shutil.which("dotnet")
    return _find_dotnet_cached(
        configured,
        which_dotnet,
        os.environ.get("PATH", ""),
        os.environ.get("ProgramFiles", ""),
        os.environ.get("ProgramFiles(x86)", ""),
        str(Path.home()),
    )


@lru_cache(maxsize=32)
def _list_dotnet_sdks_cached(
    dotnet_exe: str,
    stat_key: tuple[int, int] | None,
) -> tuple[tuple[str, Path], ...]:
    del stat_key
    try:
        done = subprocess.run(
            [dotnet_exe, "--list-sdks"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except OSError:
        return ()
    if done.returncode != 0:
        return ()
    sdks: list[tuple[str, Path]] = []
    for line in done.stdout.splitlines():
        m = _SDK_LINE_RE.match(line.strip())
        if m:
            sdks.append((m.group(1), Path(m.group(2))))
    sdks.sort(key=lambda item: _version_key(item[0]), reverse=True)
    return tuple(sdks)


def list_dotnet_sdks(dotnet_exe: str | None = None) -> list[tuple[str, Path]]:
    """Return installed .NET SDKs as ``(version, sdk_parent_dir)``, newest first."""
    dotnet_exe = dotnet_exe or find_dotnet()
    if not dotnet_exe:
        return []
    try:
        st = Path(dotnet_exe).stat()
        stat_key: tuple[int, int] | None = (st.st_mtime_ns, st.st_size)
    except OSError:
        stat_key = None
    return list(_list_dotnet_sdks_cached(dotnet_exe, stat_key))


def _dotnet_root(dotnet_exe: str, sdk_parent: Path) -> Path:
    parent = sdk_parent.resolve().parent
    if (parent / "packs").is_dir() or (parent / "shared").is_dir():
        return parent
    return Path(dotnet_exe).resolve().parent


def _find_ref_dir(dotnet_root: Path, tfm: str) -> Path | None:
    """Locate managed reference assemblies for ``tfm`` under ``dotnet_root``."""
    major = tfm.removeprefix("net").split(".")[0]
    ref_pack = dotnet_root / "packs" / "Microsoft.NETCore.App.Ref"
    if ref_pack.is_dir():
        exact: list[tuple[tuple[int, int, int, int, str], Path]] = []
        for child in ref_pack.iterdir():
            if not child.is_dir():
                continue
            ver_major = child.name.split(".", 1)[0]
            if ver_major == major:
                candidate = child / "ref" / tfm
                if candidate.is_dir():
                    exact.append((_version_key(child.name), candidate))
        if exact:
            exact.sort(key=lambda item: item[0], reverse=True)
            return exact[0][1]
    shared = dotnet_root / "shared" / "Microsoft.NETCore.App"
    if shared.is_dir():
        matching: list[tuple[tuple[int, int, int, int, str], Path]] = []
        for child in shared.iterdir():
            if child.is_dir() and child.name.split(".", 1)[0] == major:
                matching.append((_version_key(child.name), child))
        if matching:
            matching.sort(key=lambda item: item[0], reverse=True)
            return matching[0][1]
    return None


def _sdk_tfm_candidates(sdks: list[tuple[str, Path]]) -> list[str]:
    supported_majors = {
        int(m.group(1))
        for item in SUPPORTED_TFMS
        if (m := _CROSS_PLATFORM_TFM_RE.match(item))
    }
    majors: list[int] = []
    for ver, _ in sdks:
        raw_major = ver.split(".", 1)[0]
        if raw_major.isdigit():
            major = int(raw_major)
            if major in supported_majors and major not in majors:
                majors.append(major)
    majors.sort(reverse=True)
    return [f"net{m}.0" for m in majors]


def highest_dotnet_tfm(sdks: list[tuple[str, Path]] | None = None, dotnet_exe: str | None = None) -> str | None:
    """Return the highest installed cross-platform .NET TFM in ``SUPPORTED_TFMS``."""
    dotnet_exe = dotnet_exe or find_dotnet()
    if not dotnet_exe:
        return None
    sdks = sdks if sdks is not None else list_dotnet_sdks(dotnet_exe)
    candidates = _sdk_tfm_candidates(sdks)
    for tfm in candidates:
        for ver, sdk_parent in sdks:
            roslyn_dir = sdk_parent / ver / "Roslyn" / "bincore"
            if (roslyn_dir / "csc.dll").is_file() and _find_ref_dir(_dotnet_root(dotnet_exe, sdk_parent), tfm):
                return tfm
    # Prefer net10.0 / net8.0 even if ref pack is discovered under the first SDK with csc.dll.
    if candidates:
        for ver, sdk_parent in sdks:
            if (sdk_parent / ver / "Roslyn" / "bincore" / "csc.dll").is_file():
                return candidates[0]
    return None


@lru_cache(maxsize=32)
def _find_dotnet_roslyn_cached(
    dotnet_exe: str,
    sdks: tuple[tuple[str, Path], ...],
    preferred_tfm: str | None,
) -> tuple[str, Path, str, Path] | None:
    tfms = [preferred_tfm] if preferred_tfm and preferred_tfm != "auto" else _sdk_tfm_candidates(list(sdks))
    for tfm in tfms:
        if not tfm or not _CROSS_PLATFORM_TFM_RE.match(tfm):
            continue
        for ver, sdk_parent in sdks:
            roslyn_dir = sdk_parent / ver / "Roslyn" / "bincore"
            if not (roslyn_dir / "csc.dll").is_file():
                continue
            ref_dir = _find_ref_dir(_dotnet_root(dotnet_exe, sdk_parent), tfm)
            if ref_dir is not None:
                return dotnet_exe, roslyn_dir, tfm, ref_dir
    return None


def find_dotnet_roslyn(
    dotnet_exe: str | None = None,
    *,
    preferred_tfm: str | None = None,
) -> tuple[str, Path, str, Path] | None:
    """Return ``(dotnet_exe, roslyn_bincore_dir, tfm, ref_dir)`` for a .NET SDK, or ``None``."""
    dotnet_exe = dotnet_exe or find_dotnet()
    if not dotnet_exe:
        return None
    sdks = tuple(list_dotnet_sdks(dotnet_exe))
    if not sdks:
        return None
    return _find_dotnet_roslyn_cached(dotnet_exe, sdks, preferred_tfm)


@lru_cache(maxsize=16)
def _find_framework_csc_cached(
    configured: str | None,
    prog_files: str,
    prog_files_x86: str,
) -> tuple[str, ...] | None:
    if configured:
        return (configured,)
    for base in (prog_files, prog_files_x86):
        if base:
            for found in sorted(
                Path(base).glob("Microsoft Visual Studio/*/*/MSBuild/Current/Bin/Roslyn/csc.exe"),
                reverse=True,
            ):
                return (str(found),)
    return None


def find_framework_csc() -> list[str] | None:
    """Locate a Windows Visual Studio Roslyn ``csc.exe`` targeting .NET Framework (or ``UMIG_CSC``)."""
    configured = os.environ.get("UMIG_CSC")
    if configured:
        return [configured]
    res = _find_framework_csc_cached(
        configured,
        os.environ.get("ProgramFiles", ""),
        os.environ.get("ProgramFiles(x86)", ""),
    )
    return list(res) if res is not None else None


@lru_cache(maxsize=16)
def _find_csc_cached(
    fw: tuple[str, ...] | None,
    dn: tuple[str, Path, str, Path] | None,
    umig_csc: str,
    umig_dotnet: str,
    path_env: str,
) -> tuple[str, ...] | None:
    del umig_csc, umig_dotnet, path_env
    if fw:
        return fw
    if dn:
        dotnet_exe, roslyn_dir, _, _ = dn
        return (dotnet_exe, str(roslyn_dir / "csc.dll"))
    return None


def find_csc() -> list[str] | None:
    """Locate a Roslyn compiler command: Windows ``csc.exe`` if present, else ``dotnet csc.dll``."""
    fw = find_framework_csc()
    fw_key = tuple(fw) if fw else None
    dn = None if fw_key else find_dotnet_roslyn()
    res = _find_csc_cached(
        fw_key,
        dn,
        os.environ.get("UMIG_CSC", ""),
        os.environ.get("UMIG_DOTNET", ""),
        os.environ.get("PATH", ""),
    )
    return list(res) if res is not None else None


def resolve_tfm(requested: str = "auto") -> str:
    """Resolve ``auto|net8.0|net10.0|net48`` to a concrete target framework moniker."""
    if requested not in SUPPORTED_TFMS:
        raise RouteError(f"unsupported --tfm {requested!r}; expected one of {', '.join(SUPPORTED_TFMS)}")
    if requested != "auto":
        return requested
    dn = find_dotnet_roslyn()
    if dn is not None:
        return dn[2]
    if find_framework_csc() is not None:
        return "net48"
    raise RouteError(
        "no .NET SDK or Visual Studio Roslyn csc.exe found "
        "(install .NET 8/10 SDK, or on Windows install VS Build Tools / set UMIG_CSC)"
    )


@lru_cache(maxsize=32)
def _dotnet_reference_dlls_cached(
    ref_dir_str: str,
    dir_mtime_ns: int | None,
) -> tuple[Path, ...]:
    del dir_mtime_ns
    ref_dir = Path(ref_dir_str)
    is_ref_pack = "Microsoft.NETCore.App.Ref" in ref_dir.parts
    dlls: list[Path] = []
    for dll in sorted(ref_dir.glob("*.dll")):
        if not is_ref_pack and any(dll.name.startswith(prefix) for prefix in _NATIVE_DLL_PREFIXES):
            continue
        dlls.append(dll)
    return tuple(dlls)


def dotnet_reference_dlls(ref_dir: Path) -> list[Path]:
    """Return managed reference DLLs from a ``packs/.../ref/<tfm>`` or ``shared/...`` directory."""
    resolved = Path(ref_dir)
    try:
        mtime_ns: int | None = resolved.stat().st_mtime_ns
    except OSError:
        mtime_ns = None
    return list(_dotnet_reference_dlls_cached(str(resolved), mtime_ns))


def write_runtimeconfig(path: Path, tfm: str, *, runtime_version: str | None = None) -> Path:
    """Write a minimal ``.runtimeconfig.json`` so ``dotnet <app>.dll`` can run offline."""
    m = _CROSS_PLATFORM_TFM_RE.match(tfm)
    major = m.group(1) if m else "8"
    version = runtime_version or f"{major}.0.0"
    payload = {
        "runtimeOptions": {
            "tfm": tfm,
            "framework": {
                "name": "Microsoft.NETCore.App",
                "version": version,
            },
            "rollForward": "LatestMajor",
        }
    }
    out = Path(path)
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return out


def run_managed_cmd(program: Path, *, dotnet_exe: str | None = None) -> list[str]:
    """Return the argv prefix to execute a compiled ``.exe`` or ``.NET`` ``.dll``."""
    target = Path(program)
    if target.suffix.lower() == ".dll":
        host = dotnet_exe or find_dotnet()
        if not host:
            raise RouteError(f"dotnet host is required to execute {target}")
        return [host, str(target)]
    return [str(target)]


def find_roslyn_dir(*, require_analysis_dlls: bool = True) -> tuple[str, Path]:
    """Return ``(compiler_path, roslyn_dir)``, validating Roslyn analysis DLLs when required."""
    dn = find_dotnet_roslyn()
    fw = find_framework_csc()
    if os.environ.get("UMIG_CSC") and fw:
        csc_exe = fw[0]
        roslyn_dir = Path(csc_exe).resolve().parent
    elif dn is not None:
        csc_exe, roslyn_dir, _, _ = dn
    elif fw is not None:
        csc_exe = fw[0]
        roslyn_dir = Path(csc_exe).resolve().parent
    else:
        raise RouteError(
            "Roslyn compiler is required (install .NET 8/10 SDK, Visual Studio Build Tools, or set UMIG_CSC)"
        )
    if require_analysis_dlls:
        missing = [
            name for name in ("Microsoft.CodeAnalysis.dll", "Microsoft.CodeAnalysis.CSharp.dll")
            if not (roslyn_dir / name).is_file()
        ]
        if missing:
            raise RouteError(f"Roslyn assemblies missing in {roslyn_dir}: {', '.join(missing)}")
    return csc_exe, roslyn_dir


def _tool_sources(source: Path) -> list[Path]:
    """The file of a tool and those that continue it: ``Tool.cs``, ``Tool.Part.cs``."""
    return [source, *sorted(source.parent.glob(f"{source.stem}.*.cs"))]


@lru_cache(maxsize=64)
def _compile_roslyn_tool_cached(
    src_path_str: str,
    src_mtime_ns: int,
    src_size: int,
    cache_dir_str: str,
    exe_name: str | None,
    cache_tag: str,
    timeout: int,
    dn: tuple[str, Path, str, Path] | None,
    fw: tuple[str, ...] | None,
    umig_csc: str,
    umig_dotnet: str,
    umig_cache: str,
    path_env: str,
) -> tuple[tuple[str, ...], Path, tuple[str, ...], str]:
    del src_mtime_ns, src_size, umig_csc, umig_dotnet, umig_cache, path_env
    src_path = Path(src_path_str)
    cache_dir = Path(cache_dir_str)

    if dn is not None:
        dotnet_exe, roslyn_dir, tfm, ref_dir = dn
        missing = [
            name for name in ("Microsoft.CodeAnalysis.dll", "Microsoft.CodeAnalysis.CSharp.dll")
            if not (roslyn_dir / name).is_file()
        ]
        if missing:
            raise RouteError(f"Roslyn assemblies missing in {roslyn_dir}: {', '.join(missing)}")
        dll_name = (Path(exe_name).stem if exe_name else src_path.stem) + ".dll"
        digest = hashlib.sha256(
            cache_tag.encode("utf-8") + b" " + tfm.encode("utf-8") + b" " + str(roslyn_dir).encode("utf-8") + b"".join(p.read_bytes() for p in _tool_sources(src_path))
        ).hexdigest()[:16]
        target_dir = cache_dir / f"tool-{digest}"
        compile_prefix = (dotnet_exe, str(roslyn_dir / "csc.dll"))
        major = tfm.removeprefix("net").split(".")[0]

        def _build_dotnet(work: Path) -> None:
            out_dll = work / dll_name
            refs = [f"-r:{dll}" for dll in dotnet_reference_dlls(ref_dir)]
            refs += [f"-r:{roslyn_dir / ref}" for ref in ROSLYN_REFS if (roslyn_dir / ref).is_file()]
            cmd = [
                *compile_prefix,
                "-nologo",
                "-langversion:latest",
                "-optimize+",
                "-target:exe",
                f"-define:NET;NET{major}_0",
                *refs,
                f"-out:{out_dll}",
                *map(str, _tool_sources(src_path)),
            ]
            done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
            if done.returncode:
                raise RouteError(f"{src_path.name} failed to compile", [(done.stderr or done.stdout)[-4000:]])
            for dll in roslyn_dir.glob("*.dll"):
                dest = work / dll.name
                if not dest.exists():
                    shutil.copyfile(dll, dest)
            write_runtimeconfig(out_dll.with_suffix(".runtimeconfig.json"), tfm)

        built = publish_cache(_build_dotnet, target_dir, needs=dll_name)
        return compile_prefix, roslyn_dir, (dotnet_exe, str(built / dll_name)), tfm

    if fw is None:
        raise RouteError(
            "Roslyn compiler is required (install .NET 8/10 SDK, Visual Studio Build Tools, or set UMIG_CSC)"
        )
    csc_exe = fw[0]
    roslyn_dir = Path(csc_exe).resolve().parent
    missing = [
        name for name in ("Microsoft.CodeAnalysis.dll", "Microsoft.CodeAnalysis.CSharp.dll")
        if not (roslyn_dir / name).is_file()
    ]
    if missing:
        raise RouteError(f"Roslyn assemblies missing in {roslyn_dir}: {', '.join(missing)}")
    name = exe_name or f"{src_path.stem}.exe"
    digest = hashlib.sha256(
        cache_tag.encode("utf-8") + b" net48 " + str(roslyn_dir).encode("utf-8") + b"".join(p.read_bytes() for p in _tool_sources(src_path))
    ).hexdigest()[:16]
    target_dir = cache_dir / f"tool-{digest}"

    def _build_fw(work: Path) -> None:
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
            "-define:NETFRAMEWORK;NET48",
            *refs,
            f"-out:{exe}",
            *map(str, _tool_sources(src_path)),
        ]
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if done.returncode:
            raise RouteError(f"{src_path.name} failed to compile", [(done.stderr or done.stdout)[-4000:]])
        for dll in roslyn_dir.glob("*.dll"):
            shutil.copyfile(dll, work / dll.name)
        cfg_file = roslyn_dir / "csc.exe.config"
        if cfg_file.is_file():
            shutil.copyfile(cfg_file, work / f"{name}.config")

    built = publish_cache(_build_fw, target_dir, needs=name)
    return (csc_exe,), roslyn_dir, (str(built / name),), "net48"


def compile_roslyn_tool(
    source_cs: Path,
    cache_dir: Path,
    *,
    exe_name: str | None = None,
    cache_tag: str = "umig-roslyn-v2",
    timeout: int = 120,
) -> tuple[list[str], Path, list[str], str]:
    """Compile a Roslyn helper once into a content-addressed cache directory.

    Returns ``(compile_prefix, roslyn_dir, run_prefix, tfm)`` supporting both
    cross-platform ``dotnet`` SDKs and Windows Visual Studio ``csc.exe``.
    """
    src_path = Path(source_cs).resolve()
    stats = [p.stat() for p in _tool_sources(src_path)]
    configured_csc = os.environ.get("UMIG_CSC")
    dn = None if configured_csc else find_dotnet_roslyn()
    fw = None if dn is not None else find_framework_csc()
    fw_key = tuple(fw) if fw else None
    key = (
        str(src_path),
        max(st.st_mtime_ns for st in stats),
        sum(st.st_size for st in stats),
        str(Path(cache_dir)),
        exe_name,
        cache_tag,
        timeout,
        dn,
        fw_key,
        configured_csc or "",
        os.environ.get("UMIG_DOTNET", ""),
        os.environ.get("UMIG_CACHE", ""),
        os.environ.get("PATH", ""),
    )
    compile_prefix, roslyn_dir, run_prefix, tfm = _compile_roslyn_tool_cached(*key)
    if not Path(run_prefix[-1]).is_file():
        _compile_roslyn_tool_cached.cache_clear()
        compile_prefix, roslyn_dir, run_prefix, tfm = _compile_roslyn_tool_cached(*key)
    return list(compile_prefix), roslyn_dir, list(run_prefix), tfm


def clear_roslyn_cache() -> None:
    """Clear all in-process Roslyn toolchain discovery and helper compilation caches."""
    _find_dotnet_cached.cache_clear()
    _list_dotnet_sdks_cached.cache_clear()
    _find_framework_csc_cached.cache_clear()
    _find_dotnet_roslyn_cached.cache_clear()
    _find_csc_cached.cache_clear()
    _dotnet_reference_dlls_cached.cache_clear()
    _compile_roslyn_tool_cached.cache_clear()


def compile_roslyn_exe(
    source_cs: Path,
    cache_dir: Path,
    *,
    exe_name: str | None = None,
    cache_tag: str = "umig-roslyn-v1",
    timeout: int = 120,
) -> tuple[str, Path, Path]:
    """Compile a Roslyn helper once into a content-addressed cache directory."""
    compile_prefix, roslyn_dir, run_prefix, _ = compile_roslyn_tool(
        source_cs,
        cache_dir,
        exe_name=exe_name,
        cache_tag=cache_tag,
        timeout=timeout,
    )
    return compile_prefix[0], roslyn_dir, Path(run_prefix[-1])


__all__ = [
    "ROSLYN_REFS",
    "SUPPORTED_TFMS",
    "clear_roslyn_cache",
    "compile_roslyn_exe",
    "compile_roslyn_tool",
    "dotnet_reference_dlls",
    "find_csc",
    "find_dotnet",
    "find_dotnet_roslyn",
    "find_framework_csc",
    "find_roslyn_dir",
    "highest_dotnet_tfm",
    "list_dotnet_sdks",
    "resolve_tfm",
    "run_managed_cmd",
    "write_runtimeconfig",
]
