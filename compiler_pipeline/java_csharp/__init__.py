"""Whole-program Java to C# migration built on javac's attributed trees.

User code and every reachable JDK member are translated from source by the same
engine; ``runtime/`` holds the hand-written C# that replaces native members.
Anything without a translation is a hard error in user code and a loud trap in
runtime code. Nothing is guessed.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import quoteattr

from compiler_pipeline.routes.contract import RouteError
from compiler_pipeline.routes.javac_toolchain import (
    DEFAULT_JVM_FLAGS,
    JAVAC_EXPORTS,
    JAVAC_JVM_FLAGS,
    cache_slot,
    java_worker_request,
)
from compiler_pipeline.routes.javac_toolchain import (
    publish_cache as _publish,
)
from compiler_pipeline.routes.roslyn_toolchain import (
    dotnet_reference_dlls,
    find_csc,
    find_dotnet_roslyn,
    find_framework_csc,
    resolve_tfm,
    run_managed_cmd,
    write_runtimeconfig,
)
from universal_migrator.cache import INCREMENTAL_CACHE, hash_source_files
from universal_migrator.io import is_linked

HERE = Path(__file__).resolve().parent
_EXPORTS = list(JAVAC_EXPORTS)
_MODULES = ("java.base", "java.desktop", "java.logging", "java.management", "java.naming", "java.scripting", "java.sql", "java.xml")
_TABLES = ("dates", "more-dates", "locales")   # what TimeData.java writes
_LOCALE_EXPORTS = ["--add-exports", "java.base/sun.util.locale.provider=ALL-UNNAMED"]
_AGENT_EXPORTS = ["--add-exports", "java.base/jdk.internal.org.objectweb.asm=ALL-UNNAMED"]
_JVM = list(DEFAULT_JVM_FLAGS)
_SERVER_JVM = ["-Xss16m", "-Xshare:auto", "-XX:+UseSerialGC", "-Xmn200m"]   # the default collector takes twice the memory and is no faster here
_CSC_FLAGS = ["-nologo", "-deterministic", "-langversion:latest", "-platform:x64", "-optimize+", "-debug-", "-warn:0", "-nullable:disable"]
_DOTNET_CSC_FLAGS = ["-nologo", "-deterministic", "-langversion:latest", "-optimize+", "-debug-", "-warn:0", "-nullable:disable"]
NATIVE_BCL_SAFE_TYPES: tuple[str, ...] = ("java.nio.charset.StandardCharsets",)
# A program can tell these from the types of .NET: stable sorting, views, the text of a number, digits of other scripts, exceptions, protected fields.
NATIVE_BCL_FORBIDDEN_TYPES: frozenset[str] = frozenset({
    "java.io.ByteArrayInputStream",
    "java.io.ByteArrayOutputStream",
    "java.lang.Double",
    "java.lang.Float",
    "java.lang.Integer",
    "java.lang.Math",
    "java.lang.StringBuilder",
    "java.util.ArrayList",
    "java.util.HashMap",
    "java.util.Locale",
    "java.util.Objects",
})


def _resolve_native_bcl_files(native_bcl: bool, native_bcl_types: tuple[str, ...] | list[str] | None) -> tuple[list[Path], list[str]]:
    if not native_bcl and not native_bcl_types:
        return [], []
    requested = list(native_bcl_types) if native_bcl_types else list(NATIVE_BCL_SAFE_TYPES)
    forbidden = [t for t in requested if t in NATIVE_BCL_FORBIDDEN_TYPES]
    if forbidden:
        raise JavaCSharpError(
            "refusing unsafe --native-bcl replacement for types with observable JDK semantics",
            forbidden,
        )
    unknown = [t for t in requested if t not in NATIVE_BCL_SAFE_TYPES]
    if unknown:
        raise JavaCSharpError(
            f"unsupported --native-bcl type(s); allowed: {', '.join(NATIVE_BCL_SAFE_TYPES)}",
            unknown,
        )
    bcl_dir = HERE / "runtime" / "native_bcl"
    files: list[Path] = []
    enabled: list[str] = []
    for type_name in requested:
        f = bcl_dir / f"{type_name}.txt"
        if f.is_file():
            files.append(f)
            enabled.append(type_name)
    return files, enabled


_PROJECT = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>{kind}</OutputType>
    <TargetFramework>{tfm}</TargetFramework>
    <LangVersion>latest</LangVersion>
    <PlatformTarget>x64</PlatformTarget>
    <Deterministic>true</Deterministic>
    <Nullable>disable</Nullable>
    <ImplicitUsings>disable</ImplicitUsings>
    <TreatWarningsAsErrors>false</TreatWarningsAsErrors>
    <NoWarn>$(NoWarn);CS0108;CS0114;CS0162;CS0164;CS0168;CS0219;CS0649;CS1591</NoWarn>
  </PropertyGroup>
{items}</Project>
"""


class JavaCSharpError(RuntimeError):
    """The migration could not be carried out; ``details`` lists every reason."""

    def __init__(self, message, details=()):
        super().__init__(message + ("" if not details else ":\n  " + "\n  ".join(details)))
        self.details = list(details)


@dataclass
class Migration:
    directory: Path
    report: dict
    files: list[Path] = field(default_factory=list)
    resources: dict[str, Path] = field(default_factory=dict)   # what getResourceAsStream finds
    data: dict[str, Path] = field(default_factory=dict)   # tables of the translated runtime itself
    tfm: str = "net48"


def cache_root() -> Path:
    base = os.environ.get("UMIG_CACHE") or Path(tempfile.gettempdir()) / "umig-java-csharp"
    return Path(base)


@lru_cache(maxsize=8)
def _jdk_cached(javac_path: str | None) -> tuple[Path, str]:
    if not javac_path:
        raise JavaCSharpError("JDK 17 with lib/src.zip is required (javac is not on PATH)")
    home = Path(javac_path).resolve().parent.parent
    said = subprocess.run([str(home / "bin" / "java"), "-version"], capture_output=True, text=True, timeout=60).stderr.split("\n")
    version = next((line for line in said if not line.startswith("Picked up ")), "")  # the JVM names JAVA_TOOL_OPTIONS first
    if '"17' not in version:
        raise JavaCSharpError(f"JDK 17 is required, found {version}")
    if not (home / "lib" / "src.zip").is_file():
        raise JavaCSharpError(f"{home} has no lib/src.zip; install the JDK sources")
    return home, version


def _jdk() -> tuple[Path, str]:
    return _jdk_cached(shutil.which("javac"))


def _date_tables(version: str) -> Path:
    """Where the date names, zone names and time zones of this JDK are kept."""
    return cache_slot(cache_root() / ("dates-" + hashlib.sha256(version.encode() + (HERE / "TimeData.java").read_bytes()).hexdigest()[:16]))


@lru_cache(maxsize=8)
def _toolchain_cached(
    javac_path: str | None,
    umig_cache: str | None,
    source_sig: tuple[tuple[str, int, int], ...],
) -> tuple[Path, Path, Path]:
    del umig_cache, source_sig
    home, version = _jdk_cached(javac_path)
    sources = sorted(HERE.glob("*.java"))
    digest = hashlib.sha256(b"jar-3 " + version.encode())
    for source in sources:
        digest.update(source.read_bytes())

    def compile_tool(work):
        done = subprocess.run([str(home / "bin" / "javac"), *_EXPORTS, *_AGENT_EXPORTS, *_LOCALE_EXPORTS, "-nowarn", "-d", str(work), *map(str, sources)], capture_output=True, text=True, timeout=180)
        if done.returncode:
            raise JavaCSharpError("translator does not compile", [done.stderr[-4000:]])
        classes = list(work.glob("*.class"))
        with zipfile.ZipFile(work / "translator.jar", "w") as jar:   # class data sharing only covers jars
            jar.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\nPremain-Class: TraceAgent\n\n")
            for item in classes:
                jar.write(item, item.name)
                item.unlink()

    def extract(work):
        with zipfile.ZipFile(home / "lib" / "src.zip") as archive:
            names = archive.namelist()
            for module in _MODULES:
                with zipfile.ZipFile(work / f"{module}.jar", "w", zipfile.ZIP_DEFLATED) as out:   # one archive: javac probes loose files far more slowly
                    for name in names:
                        if name.startswith(module + "/") and name.endswith(".java"):
                            out.writestr(name[len(module) + 1:], archive.read(name))

    def dates(work):
        done = subprocess.run([str(home / "bin" / "java"), *_LOCALE_EXPORTS, "-cp", str(tool / "translator.jar"), "TimeData", *(str(work / f"{name}.txt") for name in _TABLES)], capture_output=True, text=True, timeout=180)
        if done.returncode:
            raise JavaCSharpError("cannot read the date names of the JDK", [done.stderr[-2000:]])
        for name in _TABLES:
            with open(work / f"{name}.gz", "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as packed:
                with (work / f"{name}.txt").open("rb") as source:
                    shutil.copyfileobj(source, packed)
            (work / f"{name}.txt").unlink()
        for name in ("tzdb.dat", "tzmappings"):
            if (home / "lib" / name).is_file() or name == "tzdb.dat":
                shutil.copyfile(home / "lib" / name, work / name)
            else:   # only the JDK for Windows maps the names of Windows; the output stops by name if it needs one that is not there
                (work / name).write_bytes(b"")

    root = cache_root()
    tool_dir = root / ("tool-" + digest.hexdigest()[:16])
    tool = _publish(compile_tool, tool_dir, needs="translator.jar")
    for old in root.glob("tool-*"):   # earlier engine versions; a week leaves running migrations alone
        if old != tool and time.time() - old.stat().st_mtime > 7 * 86400:
            shutil.rmtree(old, ignore_errors=True)
    jdk = _publish(extract, root / ("jdksrc-" + hashlib.sha256(" ".join([version, *_MODULES]).encode()).hexdigest()[:16]))
    _publish(dates, _date_tables(version))
    return home, tool, jdk


def toolchain() -> tuple[Path, Path, Path]:
    """Return (jdk home, compiled translator, directory with one source archive per JDK module)."""
    sources = sorted(HERE.glob("*.java"))
    source_sig = tuple((p.name, st.st_mtime_ns, st.st_size) for p in sources for st in (p.stat(),))
    key = (shutil.which("javac"), os.environ.get("UMIG_CACHE"), source_sig)
    home, tool, jdk = _toolchain_cached(*key)
    if not (tool / "translator.jar").is_file() or not jdk.is_dir():
        _toolchain_cached.cache_clear()
        home, tool, jdk = _toolchain_cached(*key)
    return home, tool, jdk


def csc() -> list[str] | None:
    """Locate a Roslyn compiler (Visual Studio ``csc.exe`` on Windows, or ``dotnet csc.dll``)."""
    return find_csc()


def run_command(program: Path) -> list[str]:
    """Return argv to execute a compiled ``.exe`` or cross-platform ``.NET`` ``.dll``."""
    try:
        return run_managed_cmd(program)
    except RouteError as error:
        raise JavaCSharpError(str(error)) from error


def _resolve_project_tfm(requested: str = "auto") -> str:
    try:
        return resolve_tfm(requested)
    except RouteError as error:
        if requested == "auto":
            return "net48" if os.name == "nt" else "net8.0"
        raise JavaCSharpError(str(error)) from error


_reserved = getattr(os.path, "isreserved", lambda part: Path(part).is_reserved())


def _validate_resources(resources):
    for name, source in (resources or {}).items():
        # Names enter both a filesystem path and a quoted Roslyn response file.
        if (not isinstance(name, str) or any(c in name for c in '\\:"\r\n\0')
                or any(part in ("", ".", "..") or part.endswith((" ", "."))
                       or _reserved(part)
                       for part in name.split("/"))):
            raise JavaCSharpError(f"invalid resource name {name!r}")
        path = Path(source)
        if is_linked(path.lstat()) or not path.is_file():
            raise JavaCSharpError(f"expected a regular resource file: {source}")


def _copy_resources(resources, root):
    _validate_resources(resources)
    copied = {}
    for name, source in (resources or {}).items():
        dest = root / name
        for directory in [root, *(root / p for p in reversed(Path(name).parents) if p.name)]:
            directory.mkdir(exist_ok=True)
            if is_linked(directory.lstat()):
                raise JavaCSharpError(f"linked resource directory: {directory}")
        if dest.absolute() != Path(source).absolute():
            if dest.is_symlink() or (dest.exists() and (not dest.is_file() or dest.stat().st_nlink != 1)):
                raise JavaCSharpError(f"unsafe resource destination: {dest}")
            shutil.copyfile(source, dest)
        copied[name] = dest
    return copied


def _compile_java(home, destination, sources, classpath, resources, timeout, *, folder="java"):
    """Compile a comparison baseline without annotation processing."""
    classes = destination / folder
    files = [Path(p).resolve().as_posix() for p in sources]
    if any(any(c in f for c in '"\n\r\\') for f in files):
        raise JavaCSharpError("invalid Java source filename")
    shutil.rmtree(classes, ignore_errors=True)
    classes.mkdir()
    listing = destination / "sources.txt"
    listing.write_text("\n".join(f'"{f}"' for f in files), encoding="utf-8")
    path = os.pathsep.join([str(classes.resolve()), *(str(Path(c).resolve()) for c in classpath)])
    done = subprocess.run([str(home / "bin" / "javac"), *JAVAC_JVM_FLAGS, "-nowarn", "-proc:none", "-encoding", "UTF-8",
                           "-cp", path, "-d", str(classes), f"@{listing}"],
                          capture_output=True, text=True, timeout=timeout)
    if done.returncode:
        raise JavaCSharpError("the Java sources do not compile", [done.stderr[-3000:]])
    _copy_resources(resources, classes)
    return path


def migrate(sources, destination, *, main=None, libraries=(), classpath=(), keep=(), accept=(), resources=None, trace=False, idiomatic=False, idiomatic_bounded=False, native_bcl=False, native_bcl_types=None, tfm="auto", timeout=300, use_daemon=True) -> Migration:
    """Translate Java ``sources`` and their reachable runtime into C# under ``destination``.

    ``accept`` names runtime members (``pkg.Class#member(params)``) whose loss the
    caller agrees to; each becomes a loud trap and is listed in the report.
    ``tfm`` selects the target framework (``auto|net8.0|net10.0|net48``).
    ``native_bcl`` opts into compact CLR BCL overrides for safe JDK types only
    (never ``java.util.HashMap`` or ``java.util.Locale``).
    """
    _validate_resources(resources)
    bcl_files, bcl_enabled = _resolve_native_bcl_files(native_bcl, native_bcl_types)
    effective_tfm = _resolve_project_tfm(tfm)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    cache_key: str | None = None
    if not trace and not os.environ.get("UMIG_TRAIL") and not os.environ.get("UMIG_BLAME") and not resources:
        cache_key = INCREMENTAL_CACHE.key_for(
            "java-csharp",
            f"bcl={','.join(bcl_enabled)}:id={int(bool(idiomatic))}:{int(bool(idiomatic_bounded))}",
            {
                "main": main,
                "classpath": list(map(str, classpath)),
                "keep": list(keep),
                "accept": list(accept),
                "idiomatic": bool(idiomatic),
                "idiomatic_bounded": bool(idiomatic_bounded),
                "native_bcl": bcl_enabled,
                "tfm": effective_tfm,
            },
            hash_source_files([Path(p) for p in (*sources, *libraries)]),
        )
        hit = INCREMENTAL_CACHE.get_artifacts(cache_key)
        if hit is not None:
            cached_files, cached_report = hit
            for stale in ("src", "lib", "jdk"):
                shutil.rmtree(destination / stale, ignore_errors=True)
            for rel, data in cached_files.items():
                tp = destination / rel
                tp.parent.mkdir(parents=True, exist_ok=True)
                tp.write_bytes(data)
            (destination / "report.json").write_text(json.dumps(cached_report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
            files = [destination / "JRT.cs"] + [destination / f for f in cached_report["files"]]
            tables = {f"umig/{Path(rel).name}": destination / rel for rel in cached_files if rel.startswith("jdk/") and Path(rel).suffix in (".gz", ".dat") or rel.endswith("tzmappings")}
            return Migration(destination, cached_report, files, {}, tables, effective_tfm)
    home, tool, jdk = toolchain()
    lines = [f"jdk {jdk}", f"out {destination}", "classpath " + os.pathsep.join(map(str, classpath))]
    lines += [f"override {p}" for p in sorted((HERE / "runtime").glob("*.txt"))]
    lines += [f"override {p}" for p in bcl_files]
    lines += [f"source {Path(p).resolve()}" for p in sources] + [f"library {Path(p).resolve()}" for p in libraries]
    lines += [f"accept {a}" for a in accept] + [f"keep {k}" for k in keep] + ([f"main {main}"] if main else []) + ([f"trace {destination / 'methods.txt'}"] if trace else [])
    if idiomatic or idiomatic_bounded:
        lines.append("idiomatic true")
    lines += [f"trail {t}" for t in os.environ.get("UMIG_TRAIL", "").split()]
    if any("\n" in line or "\r" in line for line in lines):
        raise JavaCSharpError("line breaks are invalid in translator arguments")
    report_path = destination / "report.json"
    report_path.unlink(missing_ok=True)   # never read the report of an earlier run
    (destination / "timings.json").unlink(missing_ok=True)
    for stale in ("src", "lib", "jdk"):
        shutil.rmtree(destination / stale, ignore_errors=True)
    request = destination / "request.txt"
    request.write_text("\n".join(lines) + "\n", encoding="utf-8")
    effective_daemon = use_daemon and not (os.environ.get("UMIG_TRAIL") or os.environ.get("UMIG_PROFILE"))
    if effective_daemon:
        server_cmd = [
            str(home / "bin" / "java"),
            "-Dfile.encoding=UTF-8",
            *_SERVER_JVM,
            *_EXPORTS,
            *_AGENT_EXPORTS,
            "-cp",
            str(tool / "translator.jar"),
            "Translator",
            "--server",
        ]
        try:
            resp = java_worker_request(server_cmd, {"config": str(request)}, timeout=timeout)
        except RouteError as error:
            raise JavaCSharpError("translator failed", error.details or [str(error)]) from error
        finally:
            request.unlink(missing_ok=True)
        returncode = int(resp.get("rc", 0 if resp.get("ok") else 1))
        diag = str(resp.get("error") or "")
    else:
        archive = tool / "classes.jsa"   # javac's own classes, memory-mapped on later runs
        sharing = [f"-XX:SharedArchiveFile={archive}"] if archive.is_file() else [f"-XX:ArchiveClassesAtExit={archive}"]
        if not (archive.is_file() or shutil.disk_usage(tool).free > 200 << 20):   # writing the archive only saves start-up time
            sharing = []
        try:
            done = subprocess.run([str(home / "bin" / "java"), *_JVM, *sharing, *_EXPORTS, *_AGENT_EXPORTS, "-cp", str(tool / "translator.jar"), "Translator", str(request)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        finally:
            request.unlink(missing_ok=True)
        if os.environ.get("UMIG_TRAIL") or os.environ.get("UMIG_PROFILE"):
            print(done.stderr)
        returncode = done.returncode
        diag = done.stderr or done.stdout
    if returncode not in (0, 1, 2) or not report_path.is_file():
        raise JavaCSharpError("translator failed", [diag[-3000:]])
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if returncode or report["errors"]:
        raise JavaCSharpError("migration rejected", report["errors"])
    if bcl_enabled:
        report["native_bcl"] = {"enabled": True, "types": bcl_enabled}
    shutil.copyfile(HERE / "runtime" / "JRT.cs", destination / "JRT.cs")
    if idiomatic or idiomatic_bounded:
        from .idiomatic import merge_ast_counts, rewrite_files
        ast_counts = report.pop("idiomatic_counts", {})
        text_summary = rewrite_files(
            destination,
            report["files"],
            include_bounded=idiomatic_bounded,
        )
        report["idiomatic_rewrites"] = merge_ast_counts(text_summary, ast_counts)
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")   # the same text as from the cache
    files = [destination / "JRT.cs"] + [destination / f for f in report["files"]]
    tables = {}
    table_root = None
    for needs, names in {"umig.Dates": ("dates.gz", "more-dates.gz", "tzdb.dat", "tzmappings"), "umig.Locales": ("locales.gz",)}.items():
        for name in names if f"jdk/{needs}.cs" in report["files"] else ():   # copied, so that the C# project builds without the cache
            if table_root is None:
                table_root = _date_tables(_jdk()[1])
            shutil.copyfile(table_root / name, destination / "jdk" / name)
            tables["umig/" + name] = destination / "jdk" / name
    embedded = _copy_resources(resources, destination / "resources")
    items = "".join(
        f"    <EmbeddedResource Include={quoteattr(path.relative_to(destination).as_posix())} LogicalName={quoteattr(name)} />\n"
        for name, path in sorted({**embedded, **tables}.items())
    )
    (destination / "Migrated.csproj").write_text(_PROJECT.format(kind="Exe" if main else "Library", tfm=effective_tfm, items=f"  <ItemGroup>\n{items}  </ItemGroup>\n" if items else ""), encoding="utf-8", newline="\n")
    if cache_key is not None:
        cached_map: dict[str, bytes] = {"JRT.cs": (destination / "JRT.cs").read_bytes(), "Migrated.csproj": (destination / "Migrated.csproj").read_bytes()}
        for rel in report["files"]:
            fp = destination / rel
            if fp.is_file():
                cached_map[rel] = fp.read_bytes()
        for tpath in tables.values():
            cached_map[tpath.relative_to(destination).as_posix()] = tpath.read_bytes()
        INCREMENTAL_CACHE.put_artifacts(cache_key, cached_map, report)
    return Migration(destination, report, files, embedded, tables, effective_tfm)


def _rsp_path(path: Path, base: Path) -> str:
    """Format a path relative to ``base`` as POSIX when contained, else absolute.

    The compiler runs inside ``base``, so a path relative to the caller must not be passed on.
    """
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def build(migration: Migration, *, output=None, library=False, tfm=None, timeout=300) -> Path:
    """Compile the generated C#; any compiler error is raised, never ignored."""
    try:
        effective_tfm = resolve_tfm(tfm or migration.tfm)
    except RouteError as error:
        raise JavaCSharpError(str(error)) from error
    _copy_resources(migration.resources, (Path(output).parent if output else migration.directory) / "resources")
    response = migration.directory / "build.rsp"
    resources = [
        f'-resource:"{_rsp_path(path, migration.directory)}","{name}"'
        for name, path in sorted({**migration.resources, **migration.data}.items())
    ]
    sources = [f'"{_rsp_path(f, migration.directory)}"' for f in migration.files]

    if effective_tfm != "net48":
        dn = find_dotnet_roslyn(preferred_tfm=effective_tfm)
        if dn is None:
            raise JavaCSharpError(f"no .NET SDK supporting {effective_tfm} found; install .NET SDK or pass --tfm net48")
        dotnet_exe, roslyn_dir, resolved_tfm, ref_dir = dn
        output = Path(output or migration.directory / "migrated.dll")
        out_arg = _rsp_path(output, migration.directory)
        major = resolved_tfm.removeprefix("net").split(".")[0]
        refs = [f'-r:"{dll}"' for dll in dotnet_reference_dlls(ref_dir)]
        response.write_text(
            "\n".join([*_DOTNET_CSC_FLAGS, f"-define:NET;NET{major}_0", *refs, f'-out:"{out_arg}"', "-target:" + ("library" if library else "exe"), *resources, *sources]),
            encoding="utf-8",
            newline="\n",
        )
        done = subprocess.run([dotnet_exe, str(roslyn_dir / "csc.dll"), f"@{response.name}"], cwd=str(migration.directory), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        if done.returncode:
            errors = [l.replace(str(migration.directory) + os.sep, "") for l in (done.stdout + "\n" + done.stderr).splitlines() if ": error " in l]
            raise JavaCSharpError(f"generated C# does not compile ({len(errors)} errors)", errors[:60] or [(done.stderr or done.stdout)[-2000:]])
        if not library:
            write_runtimeconfig(output.with_suffix(".runtimeconfig.json"), resolved_tfm)
        return output

    compiler = find_framework_csc()
    if compiler is None:
        raise JavaCSharpError("no .NET Framework C# compiler found; set UMIG_CSC to a Roslyn csc.exe or use --tfm net8.0")
    output = Path(output or migration.directory / ("migrated.dll" if library else "migrated.exe"))
    out_arg = _rsp_path(output, migration.directory)
    response.write_text("\n".join([*_CSC_FLAGS, "-define:NETFRAMEWORK;NET48", f'-out:"{out_arg}"', "-target:" + ("library" if library else "exe"), *resources, *sources]), encoding="utf-8", newline="\n")
    done = subprocess.run([*compiler, "-noconfig", "-r:System.dll", "-r:System.Core.dll", f"@{response.name}"], cwd=str(migration.directory), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if done.returncode:
        errors = [l.replace(str(migration.directory) + os.sep, "") for l in done.stdout.splitlines() if ": error " in l]
        raise JavaCSharpError(f"generated C# does not compile ({len(errors)} errors)", errors[:60])
    return output


def _rows(path: Path) -> dict[str, tuple[int, str, str, list[list[str]]]]:
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        name, calls, entered, left, first = line.split("\t")
        rows[name] = (int(calls), entered, left, [pair.split(":") for pair in first.split(",") if pair])
    return rows


def compare(sources, destination, *, main, runs=({},), classpath=(), libraries=(), keep=(), accept=(), resources=None, idiomatic=False, idiomatic_bounded=False, native_bcl=False, native_bcl_types=None, tfm="auto", timeout=300, use_daemon=True) -> dict:
    """Run a program on the JVM and as C#, and compare output and every user method call.

    ``runs`` holds ``{"args": [...], "stdin": bytes}`` items. Each user method gets the
    repository's certificate level ``tested-only`` when it was called and every compared
    call agreed on arguments, result and side effects, ``unverified`` when no run called
    it, or ``mismatch``. ``culprits`` are mismatching methods that were given equal input.
    """
    home, tool, _ = toolchain()
    destination = Path(destination)
    migration = migrate(sources, destination, main=main, libraries=libraries, classpath=classpath, keep=keep, accept=accept, resources=resources, trace=True, idiomatic=idiomatic, idiomatic_bounded=idiomatic_bounded, native_bcl=native_bcl, native_bcl_types=native_bcl_types, tfm=tfm, timeout=timeout, use_daemon=use_daemon)
    with ThreadPoolExecutor(max_workers=2) as pool:
        build_fut = pool.submit(build, migration, tfm=migration.tfm, timeout=timeout)
        java_fut = pool.submit(_compile_java, home, destination, [*sources, *libraries], classpath, resources, timeout)
        program = build_fut.result()
        path = java_fut.result()
    cs_cmd = run_command(program)
    methods = destination / "methods.txt"
    names = [line[2:] for line in methods.read_text(encoding="utf-8").splitlines() if line.startswith("M ")]
    functions = {name: {"status": "unverified", "calls": 0} for name in names}
    outcome = {"status": "match", "runs": [], "functions": functions, "culprits": [], "migration": migration.report}
    for number, run in enumerate(runs):
        java_trace, cs_trace = destination / f"java-{number}.trace", destination / f"csharp-{number}.trace"
        for stale in (java_trace, cs_trace):
            stale.unlink(missing_ok=True)
        extra = list(map(str, run.get("args", ())))

        def on_jvm(trace, *options: str, extra=extra, run=run):
            return subprocess.run([str(home / "bin" / "java"), *options, "-Dfile.encoding=UTF-8", "-Duser.language=en", "-Duser.country=US", "-Xss16m", "-XX:+UseSerialGC", *_AGENT_EXPORTS, f"-javaagent:{tool / 'translator.jar'}={methods}|{trace}", "-cp", path, main, *extra], input=run.get("stdin", b""), capture_output=True, timeout=timeout)

        # One after the other: both run in the caller's directory, where a program may write files the other would see.
        java = on_jvm(java_trace)
        csharp = subprocess.run([*cs_cmd, *extra], input=run.get("stdin", b""), capture_output=True, timeout=timeout, env={**os.environ, "UMIG_TRACE_OUT": str(cs_trace)})
        same = java.returncode == csharp.returncode and java.stdout.replace(b"\r\n", b"\n") == csharp.stdout.replace(b"\r\n", b"\n")
        outcome["runs"].append({"output": "match" if same else "mismatch", "java_exit": java.returncode, "csharp_exit": csharp.returncode, "csharp_stderr": csharp.stderr.decode("utf-8", "replace")[-2000:]})
        if not same:
            left, right = (x.stdout.decode("utf-8", "replace").splitlines() for x in (java, csharp))
            at = next((i for i, (a, b) in enumerate(zip(left, right)) if a != b), min(len(left), len(right)))
            outcome["runs"][-1]["first_difference"] = {"line": at + 1, "java": "\n".join(left[at:at + 1]), "csharp": "\n".join(right[at:at + 1])}
        if not java_trace.is_file() or not cs_trace.is_file():
            raise JavaCSharpError("a traced run left no record: " + ", ".join(name for name, trace in (("Java", java_trace), ("C#", cs_trace)) if not trace.is_file()), [java.stderr.decode("utf-8", "replace")[-2000:], csharp.stderr.decode("utf-8", "replace")[-2000:]])
        left, right, varying = _rows(java_trace), _rows(cs_trace), set()
        if left != right:   # what differs between two Java runs (threads, clocks) proves nothing either way
            again = destination / f"java-{number}-again.trace"
            differ = {name for name in left.keys() | right.keys() if left.get(name) != right.get(name)}
            for options in ((), ("-XX:TieredStopAtLevel=1",), (), ("-XX:TieredStopAtLevel=1",)):   # two threads can take turns alike twice
                on_jvm(again, *options)
                second = _rows(again)
                varying |= {name for name in left.keys() | second.keys() if left.get(name) != second.get(name)}
                if differ <= varying:
                    break
        for name in sorted(left.keys() | right.keys()):
            a, b = left.get(name, (0, "", "", [])), right.get(name, (0, "", "", []))
            entry = functions.setdefault(name, {"status": "unverified", "calls": 0})
            entry["calls"] += a[0]
            if a == b:
                if entry["status"] == "unverified" and "detail" not in entry:
                    entry["status"] = "tested-only"
                continue
            if name in varying:
                if entry["status"] != "mismatch":
                    entry.update(status="unverified", detail="differs between two Java runs")
                continue
            entry["status"] = "mismatch"
            entry["detail"] = "called %d times in Java, %d in C#" % (a[0], b[0]) if a[0] != b[0] else "digests differ"
            if any(x[0] == y[0] and x[1] != y[1] for x, y in zip(a[3], b[3])) and name not in outcome["culprits"]:
                outcome["culprits"].append(name)
        if not same:
            outcome["status"] = "mismatch"
    if any(f["status"] == "mismatch" for f in functions.values()):
        outcome["status"] = "mismatch"
    return outcome
