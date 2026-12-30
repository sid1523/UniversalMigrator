"""Shared JDK 17 toolchain discovery, helper JAR caching, and safe JVM invocation.

Always resolves ``<jdk_home>/bin/java`` from ``javac`` so systems whose PATH
resolves ``java`` to an older runtime (e.g., JRE 1.8) still execute JDK 17 bytecode.
Uses :mod:`compiler_pipeline.routes.json_worker` for the persistent JVM JSON-line
RPC worker pool with timeouts, hung-process eviction, crash recovery, and cleanup.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import time
import uuid
import zipfile
from functools import lru_cache
from pathlib import Path

from .contract import RouteError
from .json_worker import (
    MAX_WORKER_RESPONSE_BYTES,
    JsonWorkerError,
    JsonWorkerPool,
    JsonWorkerTimeoutError,
    PersistentJsonWorker,
)


class JavaWorkerError(JsonWorkerError):
    """Raised when a persistent JVM worker crashes or violates the RPC contract."""


class JavaWorkerTimeoutError(JavaWorkerError, JsonWorkerTimeoutError):
    """Raised when a persistent JVM worker exceeds its per-request timeout."""


class PersistentJavaWorker(PersistentJsonWorker):
    """Thread-safe newline-delimited JSON RPC worker backed by one warm JVM process."""

    label = "JVM"
    error_cls = JavaWorkerError
    timeout_error_cls = JavaWorkerTimeoutError

    def request(self, payload: dict[str, object], *, timeout: float = 180.0) -> dict[str, object]:
        return super().request(payload, timeout=timeout)


_JAVA_POOL = JsonWorkerPool(PersistentJavaWorker, default_timeout=180.0)


def get_java_worker(cmd: list[str] | tuple[str, ...], *, cwd: Path | None = None) -> PersistentJavaWorker:
    """Return the cached persistent JVM worker for ``cmd`` (creating it lazily)."""
    worker = _JAVA_POOL.get(cmd, cwd=cwd)
    assert isinstance(worker, PersistentJavaWorker)
    return worker


def java_worker_request(
    cmd: list[str] | tuple[str, ...],
    payload: dict[str, object],
    *,
    timeout: float = 180.0,
    cwd: Path | None = None,
) -> dict[str, object]:
    """Send a JSON-line request to the warm JVM worker for ``cmd``; evict on failure."""
    return _JAVA_POOL.request(cmd, payload, timeout=timeout, cwd=cwd)


def evict_java_worker(cmd: list[str] | tuple[str, ...], *, cwd: Path | None = None) -> None:
    """Evict and terminate a specific cached JVM worker if present."""
    _JAVA_POOL.evict(cmd, cwd=cwd)


def active_java_worker_pids() -> list[int]:
    """Return PIDs of currently alive JVM workers in the pool."""
    return _JAVA_POOL.active_pids()


def shutdown_java_workers() -> None:
    """Terminate all persistent JVM workers (registered with ``atexit``)."""
    _JAVA_POOL.shutdown()


_JAVAC_PACKAGES = ("api", "code", "comp", "file", "main", "parser", "tree", "util")
JAVAC_EXPORTS: tuple[str, ...] = tuple(
    flag
    for name in _JAVAC_PACKAGES
    for flag in ("--add-exports", f"jdk.compiler/com.sun.tools.javac.{name}=ALL-UNNAMED")
)
DEFAULT_JVM_FLAGS: tuple[str, ...] = ("-Xss16m", "-Xshare:auto", "-XX:+UseSerialGC", "-XX:TieredStopAtLevel=1")
JAVAC_JVM_FLAGS: tuple[str, ...] = ("-J-XX:+UseSerialGC", "-J-XX:TieredStopAtLevel=1")   # javac ends before heavier settings pay off


def route_cache_root(name: str = "routes") -> Path:
    base = os.environ.get("UMIG_CACHE")
    if base:
        return Path(base) / name
    return Path(tempfile.gettempdir()) / f"umig-{name}"


def _version_line(said: str) -> str:
    """The first line that is about the version: the JVM names the options it takes from JAVA_TOOL_OPTIONS before it."""
    return next((line.strip() for line in said.splitlines() if not line.startswith("Picked up ")), "")


@lru_cache(maxsize=32)
def _find_jdk17_cached(
    require_src_zip: bool,
    resolved_javac: str,
    path_env: str,
    java_home_env: str,
) -> tuple[Path, str]:
    del path_env, java_home_env
    home = Path(resolved_javac).parent.parent
    java_exe = home / "bin" / ("java.exe" if os.name == "nt" else "java")
    if not java_exe.is_file():
        raise RouteError(f"JDK sibling java binary not found at {java_exe}")
    proc = subprocess.run([str(java_exe), "-version"], capture_output=True, text=True, timeout=60, check=False)
    version = _version_line(proc.stderr or proc.stdout)
    if '"17' not in version:
        # Accept newer JDKs if javac is 17+ when checking, reject <17.
        javac_proc = subprocess.run([resolved_javac, "-version"], capture_output=True, text=True, timeout=60, check=False)
        jver = _version_line(javac_proc.stdout or javac_proc.stderr)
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


def find_jdk17(*, require_src_zip: bool = False) -> tuple[Path, str]:
    """Return ``(jdk_home, version_line)`` for JDK 17+, using sibling ``bin/java``."""
    javac = shutil.which("javac")
    if not javac:
        raise RouteError("JDK 17+ is required (javac is not on PATH)")
    resolved_javac = str(Path(javac).resolve())
    return _find_jdk17_cached(
        bool(require_src_zip),
        resolved_javac,
        os.environ.get("PATH", ""),
        os.environ.get("JAVA_HOME", ""),
    )


def java_binary(jdk_home: Path) -> Path:
    return Path(jdk_home) / "bin" / ("java.exe" if os.name == "nt" else "java")


def javac_binary(jdk_home: Path) -> Path:
    return Path(jdk_home) / "bin" / ("javac.exe" if os.name == "nt" else "javac")


def cache_slot(target: Path) -> Path:
    """``target``, or a sibling for this user when ``target`` exists but may not be read.

    A cache directory made by another account or by an elevated shell can be closed to this process. That must
    cost one rebuild, not break every later run.
    """
    try:
        os.scandir(target).close()
    except PermissionError:
        user = os.environ.get("USERNAME") or os.environ.get("USER") or "user"
        return target.with_name(f"{target.name}-{hashlib.sha256(user.encode()).hexdigest()[:8]}")
    except OSError:
        pass
    return target


def _work_dir(target: Path) -> Path:
    # Not mkdtemp: on Windows its directory is closed to everyone but the owner, and a rename keeps that.
    for _ in range(100):
        work = target.with_name(f"{target.name}-{uuid.uuid4().hex[:12]}.tmp")
        try:
            work.mkdir()
        except FileExistsError:
            continue
        return work
    raise RouteError(f"cannot create a work directory next to {target}")


def publish_cache(build, target: Path, *, needs: str | None = None) -> Path:
    """Build a cache directory once, tolerating concurrent builders.

    ``needs`` names a file a usable cache must hold; a directory that lost it (cleaned temp folder) is rebuilt.
    """
    target = cache_slot(target)
    if target.is_dir():
        if needs is None or (target / needs).is_file():
            return target
        shutil.rmtree(target, ignore_errors=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    for left in target.parent.glob(f"{target.name}-*.tmp"):   # of a run that was killed; a day leaves other builders alone
        try:
            if time.time() - left.stat().st_mtime > 86400:
                shutil.rmtree(left, ignore_errors=True)
        except OSError:
            pass   # another run was faster
    work = _work_dir(target)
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


@lru_cache(maxsize=64)
def _compile_helper_jar_cached(
    jdk_home_str: str,
    source_stats: tuple[tuple[str, int, int], ...],
    cache_dir_str: str,
    jar_name: str,
    extra_exports: tuple[str, ...],
    main_class: str | None,
    timeout: int,
) -> Path:
    jdk_home = Path(jdk_home_str)
    ordered = tuple(Path(s) for s, _, _ in source_stats)
    cache_dir = Path(cache_dir_str)
    digest = hashlib.sha256(b"umig-jar-v1 " + jdk_home_str.encode("utf-8"))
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

    return publish_cache(_build, target_dir, needs=jar_name) / jar_name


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
    ordered = tuple(sorted(Path(s) for s in sources))
    source_stats = tuple((str(s), s.stat().st_mtime_ns, s.stat().st_size) for s in ordered)
    key_exports = tuple(extra_exports)
    jdk_home_str = str(jdk_home)
    cache_dir_str = str(cache_dir)
    jar_path = _compile_helper_jar_cached(
        jdk_home_str,
        source_stats,
        cache_dir_str,
        jar_name,
        key_exports,
        main_class,
        timeout,
    )
    if not jar_path.is_file():
        _compile_helper_jar_cached.cache_clear()
        jar_path = _compile_helper_jar_cached(
            jdk_home_str,
            source_stats,
            cache_dir_str,
            jar_name,
            key_exports,
            main_class,
            timeout,
        )
    return jar_path


def clear_toolchain_cache() -> None:
    """Clear in-process JDK discovery and helper JAR caches."""
    _find_jdk17_cached.cache_clear()
    _compile_helper_jar_cached.cache_clear()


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


__all__ = [
    "DEFAULT_JVM_FLAGS",
    "JAVAC_JVM_FLAGS",
    "JAVAC_EXPORTS",
    "JavaWorkerError",
    "JavaWorkerTimeoutError",
    "MAX_WORKER_RESPONSE_BYTES",
    "PersistentJavaWorker",
    "active_java_worker_pids",
    "clear_toolchain_cache",
    "compile_helper_jar",
    "evict_java_worker",
    "find_jdk17",
    "get_java_worker",
    "java_binary",
    "java_worker_request",
    "javac_binary",
    "cache_slot",
    "publish_cache",
    "route_cache_root",
    "run_java",
    "shutdown_java_workers",
]
