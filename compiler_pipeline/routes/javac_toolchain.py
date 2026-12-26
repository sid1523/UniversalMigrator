"""Shared JDK 17 toolchain discovery, helper JAR caching, and safe invocation.

Always resolves ``<jdk_home>/bin/java`` from ``javac`` so systems whose PATH
resolves ``java`` to an older runtime (e.g., JRE 1.8) still execute JDK 17 bytecode.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

from .contract import RouteError

_JAVAC_PACKAGES = ("api", "code", "comp", "file", "main", "parser", "tree", "util")
JAVAC_EXPORTS: tuple[str, ...] = tuple(
    flag
    for name in _JAVAC_PACKAGES
    for flag in ("--add-exports", f"jdk.compiler/com.sun.tools.javac.{name}=ALL-UNNAMED")
)
DEFAULT_JVM_FLAGS: tuple[str, ...] = ("-Xss16m", "-Xshare:auto", "-XX:+UseSerialGC", "-XX:TieredStopAtLevel=1")


def route_cache_root(name: str = "routes") -> Path:
    base = os.environ.get("UMIG_CACHE")
    if base:
        return Path(base) / name
    return Path(tempfile.gettempdir()) / f"umig-{name}"


def find_jdk17(*, require_src_zip: bool = False) -> tuple[Path, str]:
    """Return ``(jdk_home, version_line)`` for JDK 17+, using sibling ``bin/java``."""
    javac = shutil.which("javac")
    if not javac:
        raise RouteError("JDK 17+ is required (javac is not on PATH)")
    home = Path(javac).resolve().parent.parent
    java_exe = home / "bin" / ("java.exe" if os.name == "nt" else "java")
    if not java_exe.is_file():
        raise RouteError(f"JDK sibling java binary not found at {java_exe}")
    proc = subprocess.run([str(java_exe), "-version"], capture_output=True, text=True, timeout=60, check=False)
    version = ((proc.stderr or proc.stdout).splitlines() or [""])[0].strip()
    if '"17' not in version:
        # Accept newer JDKs if javac is 17+ when checking, reject <17.
        javac_proc = subprocess.run([str(javac), "-version"], capture_output=True, text=True, timeout=60, check=False)
        jver = ((javac_proc.stdout or javac_proc.stderr).splitlines() or [""])[0].strip()
        major = 0
        for token in jver.split():
            head = token.split(".")[0].strip('"')
            if head.isdigit():
                major = int(head)
                break
        if major < 17:
            raise RouteError(f"JDK 17+ is required, found {version or jver}")
        version = version or jver
    if require_src_zip and not (home / "lib" / "src.zip").is_file():
        raise RouteError(f"{home} has no lib/src.zip; install the JDK sources")
    return home, version


def java_binary(jdk_home: Path) -> Path:
    return Path(jdk_home) / "bin" / ("java.exe" if os.name == "nt" else "java")


def javac_binary(jdk_home: Path) -> Path:
    return Path(jdk_home) / "bin" / ("javac.exe" if os.name == "nt" else "javac")


def publish_cache(build, target: Path) -> Path:
    """Build a cache directory once, tolerating concurrent builders."""
    if target.is_dir():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=target.name + "-", dir=target.parent))
    try:
        build(work)
        try:
            work.rename(target)
        except OSError:
            if not target.is_dir():
                raise
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return target


def compile_helper_jar(
    jdk_home: Path,
    sources: list[Path] | tuple[Path, ...],
    cache_dir: Path,
    *,
    jar_name: str = "translator.jar",
    extra_exports: list[str] | tuple[str, ...] = (),
    main_class: str | None = None,
    timeout: int = 180,
) -> Path:
    """Compile Java helper sources into a content-addressed cached JAR."""
    ordered = sorted(Path(s) for s in sources)
    digest = hashlib.sha256(b"umig-jar-v1 " + str(jdk_home).encode("utf-8"))
    for src in ordered:
        digest.update(src.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(src.read_bytes())
        digest.update(b"\0")
    target_dir = cache_dir / f"{jar_name.removesuffix('.jar')}-{digest.hexdigest()[:16]}"

    def _build(work: Path) -> None:
        cmd = [
            str(javac_binary(jdk_home)),
            *JAVAC_EXPORTS,
            *extra_exports,
            "-nowarn",
            "-encoding",
            "UTF-8",
            "-d",
            str(work),
            *map(str, ordered),
        ]
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if done.returncode:
            raise RouteError("Java translator helper failed to compile", [(done.stderr or done.stdout)[-4000:]])
        manifest = "Manifest-Version: 1.0\n"
        if main_class:
            manifest += f"Main-Class: {main_class}\n"
        manifest += "\n"
        jar_path = work / jar_name
        with zipfile.ZipFile(jar_path, "w") as jar:
            jar.writestr("META-INF/MANIFEST.MF", manifest)
            for item in sorted(work.rglob("*.class")):
                rel = item.relative_to(work).as_posix()
                jar.write(item, rel)
                item.unlink()

    return publish_cache(_build, target_dir) / jar_name


def run_java(
    jdk_home: Path,
    classpath: str | Path,
    main_class: str,
    args: list[str] | tuple[str, ...] = (),
    *,
    cwd: Path | None = None,
    stdin: bytes = b"",
    timeout: int = 60,
    extra_jvm_flags: list[str] | tuple[str, ...] = (),
) -> subprocess.CompletedProcess[bytes]:
    """Run ``main_class`` using ``jdk_home/bin/java`` with UTF-8 encoding."""
    cmd = [
        str(java_binary(jdk_home)),
        "-Dfile.encoding=UTF-8",
        *extra_jvm_flags,
        "-cp",
        str(classpath),
        main_class,
        *args,
    ]
    return subprocess.run(cmd, cwd=cwd, input=stdin, capture_output=True, timeout=timeout, check=False)
