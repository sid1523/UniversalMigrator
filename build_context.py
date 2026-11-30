"""Read-only compile database ingestion. No shell commands are executed.
Only explicitly supported flags are replayed; unknown semantic/build flags reject.
"""
from __future__ import annotations
from pathlib import Path
from dataclasses import dataclass
import hashlib
import os
import re
import shlex

from migration_io import parse_manifest
import semantic_core as s

@dataclass(frozen=True)
class CompileContext:
    file: Path
    directory: Path
    profile: s.SemanticProfile
    include_dirs: tuple[str,...]
    defines: tuple[str,...]
    database_digest: str
    flags: tuple[str,...]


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


def load(root, file, *, abi='LP64', database='compile_commands.json'):
    if any(not isinstance(value, str) or not value or Path(value).anchor for value in (file, database)):
        raise s.SemanticError('COMPILE_DB_INVALID', 'project-relative source and database paths required')
    root=Path(root).resolve(); path=(root/file).resolve(); db=(root/database).resolve()
    if not path.is_relative_to(root) or not db.is_relative_to(root): raise s.SemanticError('PROJECT_PATH_ESCAPE',str(file))
    data=db.read_bytes(); entries=parse_manifest(data.decode('utf-8-sig'))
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
    if not directory.is_relative_to(root): raise s.SemanticError('PROJECT_PATH_ESCAPE',str(directory))
    argv=_arguments(e)
    if not isinstance(argv,list) or not argv or any(not isinstance(x,str) or not x or '\x00' in x for x in argv): raise s.SemanticError('COMPILE_DB_INVALID','argv')
    tool=Path(argv[0]).name
    if os.name=='nt':tool=tool.lower().removesuffix('.exe')
    if tool not in ('clang','clang++','gcc','g++','cc','c++'): raise s.SemanticError('COMPILER_UNSUPPORTED',tool)
    lang='cpp' if tool in ('clang++','g++','c++') or path.suffix in ('.cpp','.cc','.cxx','.C') else 'c'
    # Require explicit exact standard: no guessing compiler defaults.
    std='-std=c17' if lang=='c' else '-std=c++20'; seen_std=False; sources=0; wrap=False; includes=[]; defines=[]; flags=[]; i=1
    def local(p):
        resolved=(directory/p).resolve()
        if not resolved.is_relative_to(root): raise s.SemanticError('PROJECT_PATH_ESCAPE',str(resolved))
        return resolved
    while i<len(argv):
        a=argv[i]; i+=1
        if a==std:
            if seen_std: raise s.SemanticError('COMPILE_DB_INVALID','duplicate standard')
            seen_std=True
        elif a=='-fwrapv': wrap=True
        elif a=='-c': pass
        elif a in ('-O0','-O1','-O2','-O3','-Os','-g','-Wall','-Wextra','-Werror','-pedantic','-pedantic-errors'): flags.append(a)
        elif a=='-o':
            if i>=len(argv): raise s.SemanticError('COMPILE_DB_INVALID','missing output')
            local(argv[i]); i+=1
        elif a=='-I' or a.startswith('-I'):
            if a=='-I':
                if i>=len(argv): raise s.SemanticError('COMPILE_DB_INVALID','missing include')
                p=argv[i]; i+=1
            else: p=a[2:]
            includes.append(str(local(p)))
        elif a=='-D' or a.startswith('-D'):
            if a=='-D':
                if i>=len(argv): raise s.SemanticError('COMPILE_DB_INVALID','missing define')
                d=argv[i]; i+=1
            else: d=a[2:]
            if not re.fullmatch(r'[A-Za-z][A-Za-z_0-9]*(?:=[A-Za-z_0-9+.-]+)?',d): raise s.SemanticError('DEFINE_UNSUPPORTED',d)
            defines.append(d)
        elif not a.startswith('-') and local(a)==path: sources+=1
        else: raise s.SemanticError('COMPILE_FLAG_UNSUPPORTED',a)
    if not seen_std or sources!=1: raise s.SemanticError('COMPILE_DB_INVALID','explicit standard and exactly one source argument required')
    # Compiler predefined macros differ. GCC DBs are recorded but not replayed through Clang.
    if tool not in ('clang','clang++'): raise s.SemanticError('COMPILER_FAMILY_MISMATCH','Clang database required for exact frontend replay')
    return CompileContext(path,directory,s.SemanticProfile(lang,abi,signed_wrap=wrap),tuple(includes),tuple(defines),hashlib.sha256(data).hexdigest(),tuple(flags))
