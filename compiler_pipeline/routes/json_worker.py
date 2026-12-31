"""Shared thread-safe newline-delimited JSON RPC worker base and pool.

Reused by ``compiler_pipeline.routes.javac_toolchain`` and
``compiler_pipeline.routes.node_toolchain`` for warm persistent helper
processes with strict per-request timeouts, hung-process eviction, crash
recovery, and ``atexit`` cleanup.
"""
from __future__ import annotations

import atexit
from collections import deque
import json
import queue
import subprocess
import threading
from pathlib import Path

from .contract import RouteError

MAX_WORKER_RESPONSE_BYTES = 4 * 1024 * 1024


class JsonWorkerError(RouteError):
    """Raised when a persistent JSON-line worker crashes or violates the RPC contract."""


class JsonWorkerTimeoutError(JsonWorkerError, TimeoutError):
    """Raised when a persistent JSON-line worker exceeds its per-request timeout."""


class PersistentJsonWorker:
    """Thread-safe newline-delimited JSON RPC worker backed by one warm subprocess."""

    label: str = "JSON"
    error_cls: type[JsonWorkerError] = JsonWorkerError
    timeout_error_cls: type[JsonWorkerTimeoutError] = JsonWorkerTimeoutError

    def __init__(
        self,
        cmd: tuple[str, ...],
        *,
        cwd: Path | None = None,
        max_response_bytes: int = MAX_WORKER_RESPONSE_BYTES,
    ):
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
        # Kill first: close() waits for the lock that a thread blocked in readline() holds until the pipe ends.
        if proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=2)
            except Exception:
                pass
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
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
                raise self.timeout_error_cls(
                    f"{self.label} worker timed out after {bounded_timeout:.2f}s",
                    [diag] if diag else (),
                ) from exc

            if kind == "LINE":
                try:
                    resp = json.loads(str(value))
                except json.JSONDecodeError as exc:
                    diag = self._stderr_summary()
                    self._kill_and_clear_locked()
                    raise self.error_cls(
                        f"{self.label} worker returned invalid JSON",
                        [str(value)[:400], *([diag] if diag else ())],
                    ) from exc
                if not isinstance(resp, dict):
                    diag = self._stderr_summary()
                    self._kill_and_clear_locked()
                    raise self.error_cls(
                        f"{self.label} worker returned non-object JSON response",
                        [str(value)[:400], *([diag] if diag else ())],
                    )
                return resp

            diag = self._stderr_summary()
            self._kill_and_clear_locked()
            if kind == "OVERSIZE":
                raise self.error_cls(f"{self.label} worker response exceeded {self.max_response_bytes} bytes")
            if kind == "EOF":
                raise self.error_cls(f"{self.label} worker closed unexpectedly", [diag] if diag else ())
            raise self.error_cls(f"{self.label} worker RPC failed: {value}", [diag] if diag else ())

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


class JsonWorkerPool:
    """Thread-safe pool of cached persistent JSON-line RPC workers."""

    def __init__(self, worker_cls: type[PersistentJsonWorker], *, default_timeout: float = 120.0):
        self._worker_cls = worker_cls
        self._default_timeout = default_timeout
        self._lock = threading.Lock()
        self._workers: dict[tuple[str, ...], PersistentJsonWorker] = {}
        atexit.register(self.shutdown)

    @staticmethod
    def _key(cmd: list[str] | tuple[str, ...], cwd: Path | None) -> tuple[str, ...]:
        return (str(cwd.resolve()) if cwd is not None else "", *map(str, cmd))

    def get(self, cmd: list[str] | tuple[str, ...], *, cwd: Path | None = None) -> PersistentJsonWorker:
        key = self._key(cmd, cwd)
        with self._lock:
            worker = self._workers.get(key)
            if worker is None:
                worker = self._worker_cls(tuple(map(str, cmd)), cwd=cwd)
                self._workers[key] = worker
            return worker

    def request(
        self,
        cmd: list[str] | tuple[str, ...],
        payload: dict[str, object],
        *,
        timeout: float | None = None,
        cwd: Path | None = None,
    ) -> dict[str, object]:
        key = self._key(cmd, cwd)
        worker = self.get(cmd, cwd=cwd)
        try:
            return worker.request(payload, timeout=self._default_timeout if timeout is None else timeout)
        except Exception:
            with self._lock:
                if self._workers.get(key) is worker:
                    self._workers.pop(key, None)
            worker.close()
            raise

    def evict(self, cmd: list[str] | tuple[str, ...], *, cwd: Path | None = None) -> None:
        key = self._key(cmd, cwd)
        with self._lock:
            worker = self._workers.pop(key, None)
        if worker is not None:
            worker.close()

    def active_pids(self) -> list[int]:
        with self._lock:
            workers = list(self._workers.values())
        return [pid for w in workers if (pid := w.pid) is not None]

    def shutdown(self) -> None:
        with self._lock:
            workers = list(self._workers.values())
            self._workers.clear()
        for worker in workers:
            worker.close()


__all__ = [
    "JsonWorkerError",
    "JsonWorkerPool",
    "JsonWorkerTimeoutError",
    "MAX_WORKER_RESPONSE_BYTES",
    "PersistentJsonWorker",
]
