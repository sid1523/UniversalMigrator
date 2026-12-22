"""Native tool lookup and bounded subprocess capture."""
from __future__ import annotations
from functools import lru_cache
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from .scalar_ir import SemanticError


def _run(argv, *, cwd=None, timeout=20, input_bytes=None):
    try:
        p=subprocess.run(argv,cwd=cwd,input=input_bytes,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,check=False)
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
    try: machine=subprocess.run([compiler,'-dumpmachine'],capture_output=True,text=True,timeout=20).stdout.strip()
    except (OSError,subprocess.SubprocessError): return []
    return ['-lshell32','-ldbghelp','-lonecore'] if machine.endswith('-msvc') else []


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
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=20,
                check=False,
            )
            return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
