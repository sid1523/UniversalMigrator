"""Bounded read-only file inventory; never follows symlinks or executes code."""
import hashlib
import os
import stat
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

from universal_migrator.io import is_linked, parse_manifest
from universal_migrator.io import read_regular as read_regular
from universal_migrator.languages import SOURCE_SUFFIXES

LANG = {'.c':'c','.h':'c-header','.C':'cpp','.cc':'cpp','.cpp':'cpp','.cxx':'cpp',
        '.hpp':'cpp-header','.hh':'cpp-header','.hxx':'cpp-header','.rs':'rust',
        '.py':'python','.pyi':'python','.java':'java','.cs':'csharp',
        **{suffix: lang for lang in ('javascript','typescript') for suffix in SOURCE_SUFFIXES[lang]}}
EXACT = {'CMakeLists.txt':'cmake','Makefile':'make','makefile':'make','GNUmakefile':'make',
         'meson.build':'meson','meson_options.txt':'meson','meson.options':'meson','build.ninja':'ninja',
         'BUILD':'bazel','BUILD.bazel':'bazel','WORKSPACE':'bazel','WORKSPACE.bazel':'bazel','MODULE.bazel':'bazel',
         'configure.ac':'autotools','configure.in':'autotools','Makefile.am':'autotools','Makefile.in':'autotools',
         'compile_commands.json':'compile-db','Cargo.toml':'cargo','Cargo.lock':'cargo-lock','build.rs':'cargo-script',
         'pyproject.toml':'python-project','setup.py':'setuptools-script','setup.cfg':'setuptools',
         'poetry.lock':'poetry-lock','uv.lock':'uv-lock','pom.xml':'maven','build.gradle':'gradle',
         'build.gradle.kts':'gradle','settings.gradle':'gradle','settings.gradle.kts':'gradle','build.xml':'ant',
         'package.json':'npm','Directory.Build.props':'msbuild','Directory.Build.targets':'msbuild','Directory.Packages.props':'msbuild',
         'NuGet.Config':'nuget','nuget.config':'nuget','packages.config':'nuget','packages.lock.json':'nuget-lock'}
SKIP = {'.git','.hg','.svn','__pycache__','.pytest_cache','.mypy_cache','.ruff_cache','.venv','node_modules'}

@dataclass(frozen=True)
class Limits:
    files: int = 100000
    file_bytes: int = 2 * 1024 * 1024
    total_bytes: int = 256 * 1024 * 1024
    entries: int = 200000
    def __post_init__(self):
        if min(self.files, self.file_bytes, self.total_bytes, self.entries) < 1: raise ValueError('positive limits required')


def system(path):
    name = path.name
    if name in EXACT: return EXACT[name]
    if name.startswith('requirements') and path.suffix in ('.txt','.in'): return 'requirements'
    if path.suffix in ('.csproj','.fsproj','.vbproj'): return 'msbuild-project'
    if path.suffix in ('.sln','.slnx'): return 'solution'
    if path.suffix == '.cmake': return 'cmake'
    if path.suffix == '.bzl': return 'bazel'
    return None


def role(path, build):
    if build: return 'build'
    parts = {p.lower() for p in path.parts[:-1]}; name = path.name.lower()
    if parts & {'vendor','vendored','third_party','third-party','external','deps'}: return 'vendored'
    if parts & {'generated','gen','obj','target','dist'} or name.endswith(('.g.cs','.generated.cs','.designer.cs')): return 'generated-candidate'
    if parts & {'test','tests','testing','testdata','__tests__'} or name.startswith('test_') or name.endswith(('_test.py','test.java','tests.cs')) or '.test.' in name or '.spec.' in name: return 'test'
    if parts & {'bench','benches','benchmark','benchmarks'} or name.startswith('bench_') or name == 'bench.rs': return 'benchmark'
    if parts & {'example','examples','sample','samples','demo','demos'}: return 'example'
    if parts & {'doc','docs','documentation'}: return 'documentation'
    if parts & {'tools','scripts','script','build-aux','ci','fuzz','contrib'} or name == 'build.py': return 'build-utility'
    return 'production-candidate'


def read_manifest(path, max_bytes):
    return parse_manifest(read_regular(path,max_bytes).decode('utf-8-sig'))


def inventory(root, graph, limits):
    root = Path(root).absolute()
    if is_linked(root.lstat()) or not root.is_dir(): raise ValueError('repository must be a real directory')
    count, total = 0, 0
    remaining_entries = max(limits.files, limits.entries)
    graph.node('repository','repository')
    def onerror(exc): graph.diag('repository','WALK_ERROR',str(exc.errno))
    stack = [(root, '')]
    while stack:
        base, rel_prefix = stack.pop()
        try:
            # Recheck queued directories after yielding to the caller.
            if base != root and is_linked(base.lstat()):
                graph.diag('repository', 'SYMLINK_SKIPPED', rel_prefix.rstrip('/'))
                continue
            with os.scandir(base) as it:
                entries = list(islice(it, remaining_entries + 1))
            remaining_entries -= len(entries)
            if remaining_entries < 0:
                # A partial scandir result has no deterministic ordering.
                graph.diag('repository', 'FILE_LIMIT', 'inventory entry budget exceeded')
                return
        except OSError as exc:
            onerror(exc)
            continue
        entries.sort(key=lambda e: e.name, reverse=True)
        subdirs = []
        while entries:
            entry = entries.pop()
            name = entry.name
            rel_posix = f'{rel_prefix}{name}'
            stat_error = None
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError as exc:
                if entry.is_dir(follow_symlinks=False):
                    onerror(exc)
                    continue
                stat_error = exc
                info = None
            # Never follow a link to determine whether its destination is a directory.
            linked = info is not None and is_linked(info)
            if info is not None and (linked or stat.S_ISDIR(info.st_mode)):
                if name in SKIP:
                    if name in {'.venv', 'node_modules'}:
                        graph.diag('repository', 'DEPENDENCY_TREE_EXCLUDED', rel_posix)
                elif linked:
                    graph.diag('repository', 'SYMLINK_SKIPPED', rel_posix)
                else:
                    subdirs.append((Path(entry.path), rel_posix + '/'))
                continue
            count += 1
            if count > limits.files:
                graph.diag('repository','FILE_LIMIT','inventory truncated'); return
            rel = Path(rel_posix)
            fid = 'file:' + rel_posix
            build = system(rel); lang = LANG.get(rel.suffix)
            try:
                if stat_error is not None:
                    raise stat_error
                if not stat.S_ISREG(info.st_mode):
                    graph.diag('repository','NONREGULAR_SKIPPED',rel_posix); continue
                remaining = limits.total_bytes-total
                if remaining <= 0:
                    graph.diag('repository','BYTE_LIMIT','inventory truncated'); return
                data = read_regular(entry.path, min(limits.file_bytes,remaining), _lstat=info)
            except (OSError,ValueError) as exc:
                graph.node(fid,'file',path=rel_posix,language=lang,build_system=build,role=role(rel,build),sha256=None)
                graph.diag(fid,'UNREADABLE_OR_LIMITED',type(exc).__name__); continue
            total += len(data)
            graph.node(fid,'file',path=rel_posix,language=lang,build_system=build,role=role(rel,build),
                       sha256=hashlib.sha256(data).hexdigest(),size=len(data))
            if lang or build: yield fid,data
        stack.extend(reversed(subdirs))
