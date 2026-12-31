"""Read-only compile database ingestion. No shell commands are executed.
Only explicitly supported flags are replayed; unknown semantic/build flags reject.
"""
from __future__ import annotations

import hashlib
import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

import compiler_pipeline.native.semantic_core as s
from universal_migrator.io import parse_manifest

STANDARDS = {
    'c': frozenset(f'{family}{version}' for family in ('c', 'gnu') for version in ('89', '90', '99', '11', '17', '18')),
    'cpp': frozenset(f'{family}{version}' for family in ('c++', 'gnu++') for version in ('11', '14', '17', '20', '23')),
}
FLAGS = frozenset(('-O0', '-O1', '-O2', '-O3', '-Os', '-g', '-Wall', '-Wextra', '-Werror',
                   '-pedantic', '-pedantic-errors', '-fPIC', '-fpic', '-fPIE', '-fpie', '-pthread'))
_NO_WARN_FLAG_RE = re.compile(r'-Wno-[A-Za-z0-9-]+')
_COMPILER_TOOL_RE = re.compile(r'(clang\+\+|clang|gcc|g\+\+|cc|c\+\+)(?:-[0-9]+(?:\.[0-9]+)*)?')
_DEFINE_RE = re.compile(r'[A-Za-z_][A-Za-z_0-9]*(?:=[A-Za-z_0-9+.-]+)?')


def replay_flag(flag):
    return flag in FLAGS or _NO_WARN_FLAG_RE.fullmatch(flag) is not None


@dataclass(frozen=True)
class CompileContext:
    file: Path
    directory: Path
    profile: s.SemanticProfile
    include_dirs: tuple[str,...]
    defines: tuple[str,...]
    database_digest: str
    flags: tuple[str,...]
    standard: str
    system_include_dirs: tuple[str,...]
    recorded_compiler: str


def _arguments(entry):
    if 'arguments' in entry:
        return entry['arguments']
    command = entry.get('command')
    if not isinstance(command, str) or not command.strip() or '\x00' in command:
        raise s.SemanticError('COMPILE_DB_INVALID', 'expected a compiler command or argument array')
    if os.name != 'nt':
        return shlex.split(command)

    import ctypes
    from ctypes import wintypes

    parse = ctypes.WinDLL('shell32', use_last_error=True).CommandLineToArgvW
    parse.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    parse.restype = ctypes.POINTER(wintypes.LPWSTR)
    release = ctypes.WinDLL('kernel32').LocalFree
    release.argtypes = [wintypes.HLOCAL]
    release.restype = wintypes.HLOCAL
    argc = ctypes.c_int()
    argv = parse(command.lstrip(), ctypes.byref(argc))
    if not argv:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return argv[:argc.value]
    finally:
        release(ctypes.cast(argv, wintypes.HLOCAL))


def load(root, file, *, abi='LP64', database='compile_commands.json', external_database=False):
    if (not isinstance(file,str) or not file or Path(file).anchor or not isinstance(database,str)
            or not database or (Path(database).anchor and not external_database)):
        raise s.SemanticError('COMPILE_DB_INVALID', 'project-relative source and database paths required')
    root=Path(root).resolve(); path=(root/file).resolve(); db_raw=(root/database); db=db_raw.resolve()
    if not path.is_relative_to(root) or (not external_database and not db.is_relative_to(root)):
        raise s.SemanticError('PROJECT_PATH_ESCAPE',str(file))
    from universal_migrator.io import is_linked
    if not db.is_file() or is_linked(db_raw.lstat()):
        raise s.SemanticError('COMPILE_DB_INVALID', 'compile database must be a regular unlinked file')
    with db.open('rb') as stream:
        data = stream.read(32 * 1024 * 1024 + 1)
    if len(data) > 32 * 1024 * 1024:
        raise s.SemanticError('COMPILE_DB_INVALID', 'compile database exceeds 32 MiB limit')
    entries=parse_manifest(data.decode('utf-8-sig'))
    if not isinstance(entries,list): raise s.SemanticError('COMPILE_DB_INVALID','expected list')
    matches=[]
    for entry in entries:
        if not isinstance(entry, dict) or any(not isinstance(entry.get(key), str) for key in ('file', 'directory')):
            raise s.SemanticError('COMPILE_DB_INVALID', 'each row must specify file and directory strings')
        directory=Path(entry['directory'])
        if not directory.is_absolute(): raise s.SemanticError('COMPILE_DB_INVALID','directory must be absolute')
        if (directory/entry['file']).resolve()==path: matches.append(entry)
    if len(matches)!=1: raise s.SemanticError('COMPILE_DB_AMBIGUOUS',str(path))
    e=matches[0]; directory=Path(e['directory']).resolve()
    argv=_arguments(e)
    if not isinstance(argv,list) or not argv or any(not isinstance(x,str) or not x or '\x00' in x for x in argv): raise s.SemanticError('COMPILE_DB_INVALID','argv')
    tool=Path(argv[0]).name.removesuffix('.exe')
    family=_COMPILER_TOOL_RE.fullmatch(tool)
    if not family: raise s.SemanticError('COMPILER_UNSUPPORTED',tool)
    lang='cpp' if family[1] in ('clang++','g++','c++') or path.suffix in ('.cpp','.cc','.cxx','.C') else 'c'
    # Require explicit exact standard: no guessing compiler defaults.
    standard=None; sources=0; wrap=False; includes=[]; system_includes=[]; defines=[]; flags=[]; i=1
    def local(p):
        resolved=(directory/p).resolve()
        if not resolved.is_relative_to(root): raise s.SemanticError('PROJECT_PATH_ESCAPE',str(resolved))
        return resolved
    while i<len(argv):
        a=argv[i]; i+=1
        if a.startswith('-std=') and a[5:] in STANDARDS[lang]:
            if standard is not None: raise s.SemanticError('COMPILE_DB_INVALID','duplicate standard')
            standard=a[5:]
        elif a=='-fwrapv': wrap=True
        elif a=='-c': pass
        elif replay_flag(a): flags.append(a)
        elif a=='-o':
            if i>=len(argv): raise s.SemanticError('COMPILE_DB_INVALID','missing output')
            i+=1  # The compilation database's output is never opened.
        elif a=='-I' or a.startswith('-I'):
            if a=='-I':
                if i>=len(argv): raise s.SemanticError('COMPILE_DB_INVALID','missing include')
                p=argv[i]; i+=1
            else: p=a[2:]
            includes.append(str(local(p)))
        elif a.startswith('-isystem'):
            p=a[len('-isystem'):]
            if not p:
                if i>=len(argv): raise s.SemanticError('COMPILE_DB_INVALID','missing system include')
                p=argv[i]; i+=1
            p_path = Path(p)
            resolved = (directory/p_path).resolve()
            if not p_path.is_absolute() and not resolved.is_relative_to(root):
                raise s.SemanticError('PROJECT_PATH_ESCAPE', str(resolved))
            if '..' in p_path.parts and not resolved.is_relative_to(root):
                raise s.SemanticError('PROJECT_PATH_ESCAPE', str(resolved))
            system_includes.append(str(resolved))
        elif a=='-D' or a.startswith('-D'):
            if a=='-D':
                if i>=len(argv): raise s.SemanticError('COMPILE_DB_INVALID','missing define')
                d=argv[i]; i+=1
            else: d=a[2:]
            if not _DEFINE_RE.fullmatch(d): raise s.SemanticError('DEFINE_UNSUPPORTED',d)
            defines.append(d)
        elif not a.startswith('-') and (directory/a).resolve()==path: sources+=1
        else: raise s.SemanticError('COMPILE_FLAG_UNSUPPORTED',a)
    if standard is None or sources!=1: raise s.SemanticError('COMPILE_DB_INVALID','explicit standard and exactly one source argument required')
    return CompileContext(path,directory,s.SemanticProfile(lang,abi,signed_wrap=wrap),tuple(includes),
                          tuple(defines),hashlib.sha256(data).hexdigest(),tuple(flags),standard,
                          tuple(system_includes),tool)
