"""Native tool lookup and bounded subprocess capture."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

from .scalar_ir import SemanticError


def _run(argv, *, cwd=None, timeout=20, input_bytes=None, env=None):
    try:
        if env is None and argv and Path(str(argv[0])).stem.lower() in ('rustc', 'cargo'):
            env = msvc_rust_env()
        p=subprocess.run(argv,cwd=cwd,input=input_bytes,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,check=False,env=env)
        return {'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr,'timeout':False}
    except subprocess.TimeoutExpired as exc:
        return {'returncode':None,'stdout':exc.stdout or b'','stderr':exc.stderr or b'','timeout':True}
    except OSError as exc: raise SemanticError('TOOL_EXECUTION_FAILED',str(exc)) from exc


def _tool(executable):
    p=shutil.which(executable)
    if not p: raise SemanticError('TOOL_UNAVAILABLE',executable)
    return p


def sanitizer_libraries(compiler, flags):
    """System libraries that Clang's own sanitizer runtime needs when it links as Visual C++ does."""
    if os.name!='nt' or 'clang' not in Path(compiler).name or not any(f.startswith('-fsanitize=') for f in flags): return []
    try:
        machine,resources=(subprocess.run([compiler,option],capture_output=True,text=True,timeout=20).stdout.strip() for option in ('-dumpmachine','-print-resource-dir'))
    except (OSError,subprocess.SubprocessError): return []
    if not machine.endswith('-msvc'): return []
    # Visual C++ has a runtime of the same name, made for its own compiler, which the linker would find first. Name Clang's own.
    own=[str(p) for p in sorted((Path(resources)/'lib').rglob('clang_rt.ubsan_standalone*.lib')) if machine.split('-')[0] in str(p) and 'dynamic' not in p.name] if resources else []
    return [*own,'-lshell32','-ldbghelp','-lonecore']


def _is_msvc_link(path: str) -> bool:
    low = path.lower()
    if "microsoft visual studio" in low or "\\vc\\tools\\msvc\\" in low:
        return True
    try:
        proc = subprocess.run([path], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5, check=False)
        return "Microsoft" in (proc.stdout + proc.stderr)
    except (OSError, subprocess.SubprocessError):
        return False


@lru_cache(maxsize=1)
def msvc_rust_env() -> dict[str, str] | None:
    """Return an environment containing MSVC link.exe and Windows SDK LIB paths, or None."""
    if os.name != "nt":
        return None
    existing = shutil.which("link.exe")
    if existing and _is_msvc_link(existing) and os.environ.get("LIB"):
        return None
    candidates: list[Path] = []
    if configured := os.environ.get("UMIG_MSVC_LINK"):
        candidates.append(Path(configured))
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base:
            candidates.extend(
                sorted(
                    Path(base).glob("Microsoft Visual Studio/*/*/VC/Tools/MSVC/*/bin/Hostx64/x64/link.exe"),
                    reverse=True,
                )
            )
    link_exe = next((p for p in candidates if p.is_file()), None)
    if link_exe is None:
        return None
    msvc_root = link_exe.parents[3]
    msvc_lib = msvc_root / "lib" / "x64"
    libs: list[str] = []
    if msvc_lib.is_dir():
        libs.append(str(msvc_lib))
    includes: list[str] = []
    msvc_inc = msvc_root / "include"
    if msvc_inc.is_dir():
        includes.append(str(msvc_inc))
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if not base:
            continue
        kits = sorted((Path(base) / "Windows Kits" / "10" / "Lib").glob("*/um/x64"), reverse=True)
        for um in kits:
            ucrt = um.parents[1] / "ucrt" / "x64"
            if um.is_dir() and ucrt.is_dir():
                libs.extend([str(ucrt), str(um)])
                sdk_ver = um.parents[1].name
                inc_root = Path(base) / "Windows Kits" / "10" / "Include" / sdk_ver
                for sub in ("ucrt", "shared", "um"):
                    if (inc_root / sub).is_dir():
                        includes.append(str(inc_root / sub))
                break
        if len(libs) >= 3:
            break
    if not libs:
        return None
    env = dict(os.environ)
    env["PATH"] = str(link_exe.parent) + os.pathsep + env.get("PATH", "")
    old_lib = env.get("LIB", "")
    env["LIB"] = os.pathsep.join(libs) + (os.pathsep + old_lib if old_lib else "")
    if includes:
        old_inc = env.get("INCLUDE", "")
        env["INCLUDE"] = os.pathsep.join(includes) + (os.pathsep + old_inc if old_inc else "")
    return env


@lru_cache(maxsize=1)
def rust_linker_available() -> bool:
    """Return True if rustc is on PATH and can compile+link a trivial executable."""
    rustc = shutil.which('rustc')
    if not rustc:
        return False
    try:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / 'probe.rs'
            out = Path(td) / ('probe.exe' if os.name == 'nt' else 'probe')
            src.write_text('fn main() {}\n', encoding='utf-8')
            proc = subprocess.run(
                [rustc, str(src), '-o', str(out)],
                env=msvc_rust_env(),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=20,
                check=False,
            )
            return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
