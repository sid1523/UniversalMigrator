"""Shared JDK 17 toolchain discovery, helper JAR caching, and safe JVM invocation.

Always resolves ``<jdk_home>/bin/java`` from ``javac`` so systems whose PATH
resolves ``java`` to an older runtime (e.g., JRE 1.8) still execute JDK 17 bytecode.
Includes a thread-safe persistent JVM JSON-line RPC worker pool with strict
per-request timeouts, hung-process eviction, crash recovery, and ``atexit`` cleanup.
"""
from __future__ import annotations

import atexit
from collections import deque
import hashlib
import json
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import zipfile
from pathlib import Path

from .contract import RouteError

MAX_WORKER_RESPONSE_BYTES = 4 * 1024 * 1024
_JAVA_POOL_LOCK = threading.Lock()
_JAVA_WORKERS: dict[tuple[str, ...], "PersistentJavaWorker"] = {}


class JavaWorkerError(RouteError):
    """Raised when a persistent JVM worker crashes or violates the RPC contract."""


class JavaWorkerTimeoutError(JavaWorkerError, TimeoutError):
    """Raised when a persistent JVM worker exceeds its per-request timeout."""


class PersistentJavaWorker:
    """Thread-safe newline-delimited JSON RPC worker backed by one warm JVM process."""

    def __init__(self, cmd: tuple[str, ...], *, cwd: Path | None = None, max_response_bytes: int = MAX_WORKER_RESPONSE_BYTES):
        self.cmd = tuple(cmd)
        self.cwd = cwd
        self.max_response_bytes = max_response_bytes
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._stderr_tail: deque[str] = deque(maxlen=64)
        self._stderr_thread: threading.Thread | None = None

    @property
    def pid(self) -> int | None:
        proc = self._proc
        return proc.pid if proc is not None and proc.poll() is None else None

    def is_alive(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    def _drain_stderr(self, stream) -> None:
        try:
            for line in stream:
                self._stderr_tail.append(line.rstrip("\r\n"))
        except Exception:
            pass

    def _start_locked(self) -> subprocess.Popen[str]:
        self._stderr_tail.clear()
        proc = subprocess.Popen(
            list(self.cmd),
            cwd=str(self.cwd) if self.cwd is not None else None,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        self._proc = proc
        if proc.stderr is not None:
            t = threading.Thread(target=self._drain_stderr, args=(proc.stderr,), daemon=True)
            t.start()
            self._stderr_thread = t
        return proc

    def _kill_and_clear_locked(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
        if proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=2)
            except Exception:
                pass

    def _stderr_summary(self) -> str:
        return "\n".join(self._stderr_tail)[-2000:]

    def request(self, payload: dict[str, object], *, timeout: float = 180.0) -> dict[str, object]:
        """Send one JSON request line and wait for one JSON response line with timeout."""
        line_out = json.dumps(payload, separators=(",", ":")) + "\n"
        bounded_timeout = max(0.05, float(timeout))
        with self._lock:
            proc = self._proc
            if proc is None or proc.poll() is not None:
                self._kill_and_clear_locked()
                proc = self._start_locked()

            out_q: queue.Queue[tuple[str, object]] = queue.Queue(maxsize=1)

            def _exchange() -> None:
                try:
                    assert proc.stdin is not None and proc.stdout is not None
                    proc.stdin.write(line_out)
                    proc.stdin.flush()
                    raw = proc.stdout.readline(self.max_response_bytes + 1)
                    if not raw:
                        out_q.put(("EOF", None))
                        return
                    if len(raw) > self.max_response_bytes:
                        out_q.put(("OVERSIZE", len(raw)))
                        return
                    if not raw.endswith("\n") and proc.poll() is not None:
                        out_q.put(("EOF", raw))
                        return
                    out_q.put(("LINE", raw))
                except Exception as exc:
                    out_q.put(("ERR", exc))

            worker = threading.Thread(target=_exchange, daemon=True)
            worker.start()
            try:
                kind, value = out_q.get(timeout=bounded_timeout)
            except queue.Empty as exc:
                diag = self._stderr_summary()
                self._kill_and_clear_locked()
                raise JavaWorkerTimeoutError(
                    f"JVM worker timed out after {bounded_timeout:.2f}s",
                    [diag] if diag else (),
                ) from exc

            if kind == "LINE":
                try:
                    resp = json.loads(str(value))
                except json.JSONDecodeError as exc:
                    diag = self._stderr_summary()
                    self._kill_and_clear_locked()
                    raise JavaWorkerError(
                        "JVM worker returned invalid JSON",
                        [str(value)[:400], *([diag] if diag else ())],
                    ) from exc
                if not isinstance(resp, dict):
                    diag = self._stderr_summary()
                    self._kill_and_clear_locked()
                    raise JavaWorkerError(
                        "JVM worker returned non-object JSON response",
                        [str(value)[:400], *([diag] if diag else ())],
                    )
                return resp

            diag = self._stderr_summary()
            self._kill_and_clear_locked()
            if kind == "OVERSIZE":
                raise JavaWorkerError(f"JVM worker response exceeded {self.max_response_bytes} bytes")
            if kind == "EOF":
                raise JavaWorkerError("JVM worker closed unexpectedly", [diag] if diag else ())
            raise JavaWorkerError(f"JVM worker RPC failed: {value}", [diag] if diag else ())

    def close(self) -> None:
        """Gracefully close stdin and stop the JVM process without leaving orphans."""
        with self._lock:
            proc = self._proc
            self._proc = None
            if proc is None:
                return
            if proc.stdin is not None:
                try:
                    proc.stdin.close()
                except Exception:
                    pass
            if proc.poll() is None:
                try:
                    proc.wait(timeout=0.5)
                except Exception:
                    try:
                        proc.terminate()
                        proc.wait(timeout=2)
                    except Exception:
                        try:
                            proc.kill()
                            proc.wait(timeout=1)
                        except Exception:
                            pass
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass


def get_java_worker(cmd: list[str] | tuple[str, ...], *, cwd: Path | None = None) -> PersistentJavaWorker:
    """Return the cached persistent JVM worker for ``cmd`` (creating it lazily)."""
    key = (str(cwd.resolve()) if cwd is not None else "", *map(str, cmd))
    with _JAVA_POOL_LOCK:
        worker = _JAVA_WORKERS.get(key)
        if worker is None:
            worker = PersistentJavaWorker(tuple(map(str, cmd)), cwd=cwd)
            _JAVA_WORKERS[key] = worker
        return worker


def java_worker_request(
    cmd: list[str] | tuple[str, ...],
    payload: dict[str, object],
    *,
    timeout: float = 180.0,
    cwd: Path | None = None,
) -> dict[str, object]:
    """Send a JSON-line request to the warm JVM worker for ``cmd``; evict on failure."""
    key = (str(cwd.resolve()) if cwd is not None else "", *map(str, cmd))
    worker = get_java_worker(cmd, cwd=cwd)
    try:
        return worker.request(payload, timeout=timeout)
    except Exception:
        with _JAVA_POOL_LOCK:
            if _JAVA_WORKERS.get(key) is worker:
                _JAVA_WORKERS.pop(key, None)
        worker.close()
        raise


def evict_java_worker(cmd: list[str] | tuple[str, ...], *, cwd: Path | None = None) -> None:
    """Evict and terminate a specific cached JVM worker if present."""
    key = (str(cwd.resolve()) if cwd is not None else "", *map(str, cmd))
    with _JAVA_POOL_LOCK:
        worker = _JAVA_WORKERS.pop(key, None)
    if worker is not None:
        worker.close()


def active_java_worker_pids() -> list[int]:
    """Return PIDs of currently alive JVM workers in the pool."""
    with _JAVA_POOL_LOCK:
        workers = list(_JAVA_WORKERS.values())
    pids = []
    for w in workers:
        pid = w.pid
        if pid is not None:
            pids.append(pid)
    return pids


def shutdown_java_workers() -> None:
    """Terminate all persistent JVM workers (registered with ``atexit``)."""
    with _JAVA_POOL_LOCK:
        workers = list(_JAVA_WORKERS.values())
        _JAVA_WORKERS.clear()
    for worker in workers:
        worker.close()


atexit.register(shutdown_java_workers)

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
