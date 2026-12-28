"""Shared Node.js and TypeScript compiler API discovery and warm worker pool."""
from __future__ import annotations

import atexit
from collections import deque
import json
import os
import queue
import shutil
import subprocess
import threading
from pathlib import Path

from .contract import RouteError

MAX_WORKER_RESPONSE_BYTES = 4 * 1024 * 1024
_WORKER_POOL_LOCK = threading.Lock()
_NODE_WORKERS: dict[tuple[str, ...], "PersistentNodeWorker"] = {}


class NodeWorkerError(RouteError):
    """Raised when a persistent Node.js worker crashes or violates the RPC contract."""


class NodeWorkerTimeoutError(NodeWorkerError, TimeoutError):
    """Raised when a persistent Node.js worker exceeds its per-request timeout."""


class PersistentNodeWorker:
    """Thread-safe newline-delimited JSON RPC worker backed by one warm Node.js process."""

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

    def request(self, payload: dict[str, object], *, timeout: float = 120.0) -> dict[str, object]:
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
                raise NodeWorkerTimeoutError(
                    f"Node.js worker timed out after {bounded_timeout:.2f}s",
                    [diag] if diag else (),
                ) from exc

            if kind == "LINE":
                try:
                    resp = json.loads(str(value))
                except json.JSONDecodeError as exc:
                    diag = self._stderr_summary()
                    self._kill_and_clear_locked()
                    raise NodeWorkerError(
                        "Node.js worker returned invalid JSON",
                        [str(value)[:400], *([diag] if diag else ())],
                    ) from exc
                if not isinstance(resp, dict):
                    diag = self._stderr_summary()
                    self._kill_and_clear_locked()
                    raise NodeWorkerError(
                        "Node.js worker returned non-object JSON response",
                        [str(value)[:400], *([diag] if diag else ())],
                    )
                return resp

            diag = self._stderr_summary()
            self._kill_and_clear_locked()
            if kind == "OVERSIZE":
                raise NodeWorkerError(f"Node.js worker response exceeded {self.max_response_bytes} bytes")
            if kind == "EOF":
                raise NodeWorkerError("Node.js worker closed unexpectedly", [diag] if diag else ())
            raise NodeWorkerError(f"Node.js worker RPC failed: {value}", [diag] if diag else ())

    def close(self) -> None:
        """Gracefully close stdin and stop the worker process without leaving orphans."""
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


def get_node_worker(cmd: list[str] | tuple[str, ...], *, cwd: Path | None = None) -> PersistentNodeWorker:
    """Return the cached persistent worker for ``cmd`` (creating it lazily)."""
    key = (str(cwd.resolve()) if cwd is not None else "", *map(str, cmd))
    with _WORKER_POOL_LOCK:
        worker = _NODE_WORKERS.get(key)
        if worker is None:
            worker = PersistentNodeWorker(tuple(map(str, cmd)), cwd=cwd)
            _NODE_WORKERS[key] = worker
        return worker


def node_worker_request(
    cmd: list[str] | tuple[str, ...],
    payload: dict[str, object],
    *,
    timeout: float = 120.0,
    cwd: Path | None = None,
) -> dict[str, object]:
    """Send a JSON-line request to the warm Node.js worker for ``cmd``; evict on failure."""
    key = (str(cwd.resolve()) if cwd is not None else "", *map(str, cmd))
    worker = get_node_worker(cmd, cwd=cwd)
    try:
        return worker.request(payload, timeout=timeout)
    except Exception:
        with _WORKER_POOL_LOCK:
            if _NODE_WORKERS.get(key) is worker:
                _NODE_WORKERS.pop(key, None)
        worker.close()
        raise


def evict_node_worker(cmd: list[str] | tuple[str, ...], *, cwd: Path | None = None) -> None:
    """Evict and terminate a specific cached Node.js worker if present."""
    key = (str(cwd.resolve()) if cwd is not None else "", *map(str, cmd))
    with _WORKER_POOL_LOCK:
        worker = _NODE_WORKERS.pop(key, None)
    if worker is not None:
        worker.close()


def active_node_worker_pids() -> list[int]:
    """Return PIDs of currently alive Node.js workers in the pool."""
    with _WORKER_POOL_LOCK:
        workers = list(_NODE_WORKERS.values())
    pids = []
    for w in workers:
        pid = w.pid
        if pid is not None:
            pids.append(pid)
    return pids


def shutdown_node_workers() -> None:
    """Terminate all persistent Node.js workers (registered with ``atexit``)."""
    with _WORKER_POOL_LOCK:
        workers = list(_NODE_WORKERS.values())
        _NODE_WORKERS.clear()
    for worker in workers:
        worker.close()


atexit.register(shutdown_node_workers)


def find_node() -> str | None:
    """Return the path to ``node`` on ``PATH``, or ``None``."""
    return shutil.which("node")


def find_typescript() -> Path:
    """Return the path to ``typescript.js`` from ``UMIG_TYPESCRIPT`` or ``tsc`` on ``PATH``."""
    configured = os.environ.get("UMIG_TYPESCRIPT")
    if configured:
        path = Path(configured)
        if path.is_absolute() and path.is_file():
            return path
        raise ValueError("UMIG_TYPESCRIPT must be an absolute path to typescript.js")
    tsc = shutil.which("tsc")
    if tsc:
        bindir = Path(tsc).resolve().parent
        for path in (
            bindir.parent / "lib/typescript.js",
            bindir / "node_modules/typescript/lib/typescript.js",
            bindir.parent / "typescript/lib/typescript.js",
        ):
            if path.is_file():
                return path
    raise ValueError("JS/TS input requires TypeScript on PATH or UMIG_TYPESCRIPT pointing to typescript.js")


def find_node_and_typescript() -> tuple[str, str]:
    """Return ``(node_exe, typescript_js)`` or raise ``RouteError``."""
    node = find_node()
    if not node:
        raise RouteError("Node.js is required for ts-python (node is not on PATH)")
    try:
        ts_js = str(find_typescript())
    except ValueError as exc:
        raise RouteError(f"TypeScript compiler API not found: {exc}") from exc
    return node, ts_js


__all__ = [
    "NodeWorkerError",
    "NodeWorkerTimeoutError",
    "PersistentNodeWorker",
    "active_node_worker_pids",
    "evict_node_worker",
    "find_node",
    "find_node_and_typescript",
    "find_typescript",
    "get_node_worker",
    "node_worker_request",
    "shutdown_node_workers",
]
