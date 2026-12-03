"""Bounded read-only file inventory; never follows symlinks or executes code."""
from dataclasses import dataclass
from pathlib import Path
import os, stat, hashlib
from migration_io import is_linked, parse_manifest

LANG = {'.c':'c','.h':'c-header','.C':'cpp','.cc':'cpp','.cpp':'cpp','.cxx':'cpp',
        '.hpp':'cpp-header','.hh':'cpp-header','.hxx':'cpp-header','.rs':'rust',
        '.py':'python','.pyi':'python','.java':'java','.cs':'csharp'}
EXACT = {'CMakeLists.txt':'cmake','Makefile':'make','makefile':'make','GNUmakefile':'make',
         'meson.build':'meson','meson_options.txt':'meson','meson.options':'meson','build.ninja':'ninja',
         'BUILD':'bazel','BUILD.bazel':'bazel','WORKSPACE':'bazel','WORKSPACE.bazel':'bazel','MODULE.bazel':'bazel',
         'configure.ac':'autotools','configure.in':'autotools','Makefile.am':'autotools','Makefile.in':'autotools',
         'compile_commands.json':'compile-db','Cargo.toml':'cargo','Cargo.lock':'cargo-lock','build.rs':'cargo-script',
         'pyproject.toml':'python-project','setup.py':'setuptools-script','setup.cfg':'setuptools',
         'poetry.lock':'poetry-lock','uv.lock':'uv-lock','pom.xml':'maven','build.gradle':'gradle',
         'build.gradle.kts':'gradle','settings.gradle':'gradle','settings.gradle.kts':'gradle','build.xml':'ant',
         'Directory.Build.props':'msbuild','Directory.Build.targets':'msbuild','Directory.Packages.props':'msbuild',
         'NuGet.Config':'nuget','nuget.config':'nuget','packages.config':'nuget','packages.lock.json':'nuget-lock'}
SKIP = {'.git','.hg','.svn','__pycache__','.pytest_cache','.mypy_cache','.ruff_cache','.venv','node_modules'}

@dataclass(frozen=True)
class Limits:
    files: int = 100000
    file_bytes: int = 2 * 1024 * 1024
    total_bytes: int = 256 * 1024 * 1024
    def __post_init__(self):
        if min(self.files,self.file_bytes,self.total_bytes) < 1: raise ValueError('positive limits required')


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
    if parts & {'test','tests','testing','testdata','__tests__'} or name.startswith('test_') or name.endswith(('_test.py','test.java','tests.cs')): return 'test'
    if parts & {'bench','benches','benchmark','benchmarks'} or name.startswith('bench_'): return 'benchmark'
    if parts & {'example','examples','sample','samples','demo','demos'}: return 'example'
    if parts & {'doc','docs','documentation'}: return 'documentation'
    if parts & {'tools','scripts','build-aux'}: return 'build-utility'
    return 'production-candidate'


def read_regular(path, max_bytes):
    # O_NOFOLLOW prevents terminal symlink substitution on POSIX. Repository is
    # assumed quiescent: this is not a defense against concurrent parent swaps.
    if is_linked(os.lstat(path)):
        raise ValueError('linked input')
    fd = os.open(path, os.O_RDONLY | getattr(os,'O_NOFOLLOW',0) | getattr(os,'O_NONBLOCK',0) | getattr(os,'O_BINARY',0))
    with os.fdopen(fd,'rb') as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > max_bytes: raise ValueError('nonregular or oversized input')
        data = f.read(max_bytes+1)
        if len(data)>max_bytes: raise ValueError('file exceeds byte limit')
        return data


def read_manifest(path, max_bytes):
    return parse_manifest(read_regular(path,max_bytes).decode('utf-8-sig'))


def inventory(root, graph, limits):
    root = Path(root).absolute()
    if not root.is_dir() or is_linked(root.lstat()): raise ValueError('repository must be a real directory')
    count, total = 0, 0
    graph.node('repository','repository')
    def onerror(exc): graph.diag('repository','WALK_ERROR',str(exc.errno))
    for base, dirs, names in os.walk(root, topdown=True, followlinks=False, onerror=onerror):
        base = Path(base)
        for name in sorted(dirs):
            p = base/name
            if name in SKIP:
                dirs.remove(name)
                if name in {'.venv','node_modules'}: graph.diag('repository','DEPENDENCY_TREE_EXCLUDED',p.relative_to(root).as_posix())
            else:
                try:
                    if not is_linked(p.lstat()):
                        continue
                except OSError as exc:
                    onerror(exc)
                else:
                    graph.diag('repository','SYMLINK_SKIPPED',p.relative_to(root).as_posix())
                dirs.remove(name)
        dirs.sort()
        for name in sorted(names):
            count += 1
            if count > limits.files:
                graph.diag('repository','FILE_LIMIT','inventory truncated'); return
            p = base/name; rel = p.relative_to(root); fid = 'file:'+rel.as_posix()
            build = system(rel); lang = LANG.get(p.suffix)
            try:
                info = p.lstat()
                if is_linked(info) or not stat.S_ISREG(info.st_mode):
                    graph.diag('repository','NONREGULAR_SKIPPED',rel.as_posix()); continue
                remaining = limits.total_bytes-total
                if remaining <= 0:
                    graph.diag('repository','BYTE_LIMIT','inventory truncated'); return
                data = read_regular(p,min(limits.file_bytes,remaining))
            except (OSError,ValueError) as exc:
                graph.node(fid,'file',path=rel.as_posix(),language=lang,build_system=build,role=role(rel,build),sha256=None)
                graph.diag(fid,'UNREADABLE_OR_LIMITED',type(exc).__name__); continue
            total += len(data)
            graph.node(fid,'file',path=rel.as_posix(),language=lang,build_system=build,role=role(rel,build),
                       sha256=hashlib.sha256(data).hexdigest(),size=len(data))
            if lang or build: yield fid,data
