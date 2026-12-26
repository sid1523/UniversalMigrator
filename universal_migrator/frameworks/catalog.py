"""Selected mainstream libraries. Inventory is evidence, never migration authorization."""
import os
import re
import stat
import tomllib
from dataclasses import dataclass
from pathlib import Path
from xml.etree.ElementTree import ParseError

from universal_migrator.io import parse_manifest, read_bounded_text


@dataclass(frozen=True)
class Library:
    language: str
    name: str
    package: str
    category: str

LIBRARIES = {key: Library(lang, name, package, category) for key,lang,name,package,category in [
 ('fastapi','python','FastAPI','fastapi','web'), ('flask','python','Flask','flask','web'),
 ('django','python','Django','django','web'), ('numpy','python','NumPy','numpy','numerical'), ('pandas','python','pandas','pandas','data'),
 ('json-c','c','json-c','json-c','json'), ('sqlite','c','SQLite','sqlite3','database'), ('curl','c','libcurl','libcurl','http'), ('openssl','c','OpenSSL','openssl','crypto'), ('zlib','c','zlib','zlib','compression'),
 ('nlohmann','cpp','nlohmann/json','nlohmann_json','json'), ('boost','cpp','Boost','Boost','general'), ('qt','cpp','Qt','Qt6','gui'), ('opencv','cpp','OpenCV','OpenCV','vision'), ('eigen','cpp','Eigen','Eigen3','numerical'),
 ('spring','java','Spring Boot','org.springframework.boot:spring-boot-starter-web','web'), ('hibernate','java','Hibernate','org.hibernate.orm:hibernate-core','orm'), ('jackson','java','Jackson','com.fasterxml.jackson.core:jackson-databind','json'), ('junit','java','JUnit','org.junit.jupiter:junit-jupiter','test'), ('guava','java','Guava','com.google.guava:guava','general'),
 ('serde','rust','Serde / serde_json','serde_json','json'), ('tokio','rust','Tokio','tokio','async'), ('axum','rust','Axum','axum','web'), ('reqwest','rust','Reqwest','reqwest','http'), ('clap','rust','Clap','clap','cli'),
 ('aspnet','csharp','ASP.NET Core','Microsoft.AspNetCore.App','web'), ('efcore','csharp','Entity Framework Core','Microsoft.EntityFrameworkCore','orm'), ('newtonsoft','csharp','Newtonsoft.Json','Newtonsoft.Json','json'), ('xunit','csharp','xUnit','xunit','test'), ('dapper','csharp','Dapper','Dapper','database'),
]}

_NORM_RE = re.compile(r'[-_.]+')
_REQ_LINE_RE = re.compile(r'^\s*([A-Za-z0-9][A-Za-z0-9_.-]*)(?=\s*(?:\[|[<>=!~;@#]|$))')
_PYPROJECT_DEP_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]*')
_GRADLE_DEP_RE = re.compile(
    r'''\s*(?:implementation|api|compileOnly|runtimeOnly|testImplementation|testRuntimeOnly)\s*\(?\s*(['"])([A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+):[A-Za-z0-9_.+\-]+\1\s*\)?\s*;?\s*(?://.*)?'''
)
_CMAKE_FIND_RE = re.compile(r'^\s*find_package\s*\(\s*([A-Za-z0-9_-]+)(?=\s|\))', re.I)
_CMAKE_PKG_RE = re.compile(r'^\s*pkg_check_modules\s*\(\s*\w+\s+(?:REQUIRED\s+)?(?:IMPORTED_TARGET\s+)?([\w-]+)(?=\s|\)|[<>=])', re.I)


def _normalize(name):
    return _NORM_RE.sub('-',name).lower()

def _match(language, package):
    for key, lib in LIBRARIES.items():
        if lib.language != language: continue
        if language=='python' and _normalize(package)==_normalize(lib.package): yield key
        elif language!='python' and package.lower()==lib.package.lower(): yield key
        elif key=='serde' and package=='serde': yield key
        elif key=='spring' and package.startswith('org.springframework.boot:spring-boot-starter'): yield key
        elif key=='junit' and package.startswith('org.junit.jupiter:junit-jupiter'): yield key
        elif key=='hibernate' and package=='org.hibernate:hibernate-core': yield key
        elif key=='efcore' and package.startswith('Microsoft.EntityFrameworkCore.'): yield key
        elif key=='qt' and package=='Qt5': yield key
        elif key=='xunit' and package.lower().startswith('xunit.'): yield key

def _parse_xml(text):
    from repository_engine.build_paths import xml as _safe_xml
    return _safe_xml(text)


def declarations(path):
    """Direct literal declarations only; never execute build scripts or resolve dependencies."""
    name=path.name
    if name not in ('requirements.txt','pyproject.toml','Cargo.toml','pom.xml','CMakeLists.txt','build.gradle','build.gradle.kts','vcpkg.json','Directory.Packages.props') and path.suffix!='.csproj': return
    text=read_bounded_text(path,2000000)
    if name=='requirements.txt':
        for line in text.splitlines():
            m=_REQ_LINE_RE.match(line)
            if m: yield 'python',m[1]
    elif name=='pyproject.toml':
        obj=tomllib.loads(text); project=obj.get('project',{})
        groups=[project.get('dependencies',[]), *project.get('optional-dependencies',{}).values()]
        if any(not isinstance(group,list) or any(not isinstance(dep,str) for dep in group) for group in groups):
            raise ValueError('expected lists of Python dependency strings')
        for dep in (dep for group in groups for dep in group):
            m=_PYPROJECT_DEP_RE.match(dep)
            if m: yield 'python',m[0]
        for pkg in obj.get('tool',{}).get('poetry',{}).get('dependencies',{}).keys():
            if pkg!='python': yield 'python',pkg
    elif name=='Cargo.toml':
        obj=tomllib.loads(text)
        for table in [obj, *obj.get('target',{}).values(), obj.get('workspace',{})]:
            for section in ('dependencies','dev-dependencies','build-dependencies'):
                for alias,value in table.get(section,{}).items():
                    if isinstance(value,dict) and value.get('workspace'): continue
                    if not isinstance(value,(dict,str)):
                        raise ValueError('invalid Cargo dependency declaration')
                    pkg=value.get('package',alias) if isinstance(value,dict) else alias
                    if not isinstance(pkg,str) or not pkg:
                        raise ValueError('invalid Cargo dependency name')
                    yield 'rust',pkg
    elif name=='pom.xml':
        root=_parse_xml(text)
        for node in root.findall('./{*}dependencies/{*}dependency'):
            group=node.findtext('{*}groupId'); artifact=node.findtext('{*}artifactId')
            if group and artifact: yield 'java',group+':'+artifact
    elif name in ('build.gradle','build.gradle.kts'):
        # Single-line literal dependency calls only. No script evaluation.
        for line in text.splitlines():
            m=_GRADLE_DEP_RE.fullmatch(line)
            if m: yield 'java',m[2]
    elif name=='vcpkg.json':
        obj=parse_manifest(text)
        if not isinstance(obj,dict) or not isinstance(obj.get('dependencies',[]),list):
            raise ValueError('expected vcpkg dependency list')
        for dep in obj.get('dependencies',[]):
            if isinstance(dep, str):
                pkg = dep
            elif isinstance(dep, dict) and isinstance(dep.get('name'), str):
                pkg = dep['name']
            else:
                raise ValueError('invalid vcpkg dependency record')
            if not pkg:
                raise ValueError('invalid vcpkg dependency name')
            pkg={'curl':'libcurl','sqlite3':'sqlite3','qtbase':'Qt6','opencv4':'OpenCV','eigen3':'Eigen3','nlohmann-json':'nlohmann_json'}.get(pkg,pkg)
            for lang in ('c','cpp'): yield lang,pkg
    elif path.suffix=='.csproj' or name=='Directory.Packages.props':
        root=_parse_xml(text)
        if root.get('Sdk')=='Microsoft.NET.Sdk.Web': yield 'csharp','Microsoft.AspNetCore.App'
        for node in root.iter():
            if node.tag.split('}')[-1] in ('PackageReference','FrameworkReference','PackageVersion') and node.get('Include'): yield 'csharp',node.get('Include')
    else:
        for line in text.splitlines():
            m=_CMAKE_FIND_RE.match(line)
            if m:
                package={'SQLite3':'sqlite3','CURL':'libcurl','OpenSSL':'openssl','ZLIB':'zlib'}.get(m[1],m[1]);
                # CMake does not establish whether a native dependency is C or C++ source.
                for lang in ('c','cpp'): yield lang,package
            m=_CMAKE_PKG_RE.match(line)
            if m:
                for lang in ('c','cpp'): yield lang,m[1]

class FrameworkBudgetError(ValueError):
    """Raised when framework inventory exceeds file or byte limits."""


def inventory(root, *, max_files=100000, max_total_bytes=256*1024*1024):
    from universal_migrator.io import is_linked
    raw_root = Path(root)
    if not raw_root.exists() or is_linked(raw_root.lstat()):
        raise ValueError('inventory requires a non-linked repository directory')
    root=raw_root.resolve()
    if not root.is_dir(): raise ValueError('inventory requires a repository directory')
    evidence=set(); errors=[]; file_count=0; total_bytes=0
    excluded={'.git','.venv','venv','node_modules','target','bin','obj','build','__pycache__'}
    def on_walk_error(exc):
        target = getattr(exc, 'filename', None) or str(root)
        try:
            rel = str(Path(target).resolve().relative_to(root))
        except ValueError:
            rel = str(target)
        errors.append({'file': rel, 'error': str(exc)})
    for directory, dirs, files in os.walk(root,followlinks=False,onerror=on_walk_error):
        folder=Path(directory)
        kept = []
        for d in sorted(dirs):
            if d in excluded: continue
            dp = folder / d
            try:
                if is_linked(dp.lstat()): continue
            except OSError as exc:
                errors.append({'file': str(dp.relative_to(root)), 'error': str(exc)}); continue
            kept.append(d)
        dirs[:] = kept
        for name in sorted(files):
            path=folder/name
            try:
                st = path.lstat()
                if is_linked(st) or not stat.S_ISREG(st.st_mode) or not path.resolve().is_relative_to(root): continue
                file_count += 1; total_bytes += st.st_size
                if file_count > max_files or total_bytes > max_total_bytes:
                    raise FrameworkBudgetError('framework inventory budget exceeded')
                # Commit only after the entire manifest has parsed successfully.
                local={(key,str(path.relative_to(root)),pkg) for lang,pkg in declarations(path) for key in _match(lang,pkg)}
                evidence.update(local)
            except FrameworkBudgetError as exc:
                errors.append({'file':str(path.relative_to(root)),'error':str(exc)})
                raise
            except (ValueError,OSError,ParseError,TypeError,AttributeError,KeyError,RecursionError) as exc:
                errors.append({'file':str(path.relative_to(root)),'error':str(exc)})
    return {'evidence':[{'framework':key,'file':file,'declaration':pkg} for key,file,pkg in sorted(evidence)],'parse_errors':errors,'scope':'literal dependency declarations only (including optional, workspace and central version declarations); not dependency resolution or proof of usage'}
