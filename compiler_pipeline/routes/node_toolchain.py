"""Shared Node.js and TypeScript compiler API discovery and warm worker pool.

Uses :mod:`compiler_pipeline.routes.json_worker` for the persistent Node.js
JSON-line RPC worker pool with timeouts, hung-process eviction, crash recovery,
and ``atexit`` cleanup.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from .contract import RouteError
from .json_worker import (
    MAX_WORKER_RESPONSE_BYTES,
    JsonWorkerError,
    JsonWorkerPool,
    JsonWorkerTimeoutError,
    PersistentJsonWorker,
)


class NodeWorkerError(JsonWorkerError):
    """Raised when a persistent Node.js worker crashes or violates the RPC contract."""


class NodeWorkerTimeoutError(NodeWorkerError, JsonWorkerTimeoutError):
    """Raised when a persistent Node.js worker exceeds its per-request timeout."""


class PersistentNodeWorker(PersistentJsonWorker):
    """Thread-safe newline-delimited JSON RPC worker backed by one warm Node.js process."""

    label = "Node.js"
    error_cls = NodeWorkerError
    timeout_error_cls = NodeWorkerTimeoutError


_NODE_POOL = JsonWorkerPool(PersistentNodeWorker, default_timeout=120.0)


def get_node_worker(cmd: list[str] | tuple[str, ...], *, cwd: Path | None = None) -> PersistentNodeWorker:
    """Return the cached persistent worker for ``cmd`` (creating it lazily)."""
    worker = _NODE_POOL.get(cmd, cwd=cwd)
    assert isinstance(worker, PersistentNodeWorker)
    return worker


def node_worker_request(
    cmd: list[str] | tuple[str, ...],
    payload: dict[str, object],
    *,
    timeout: float = 120.0,
    cwd: Path | None = None,
) -> dict[str, object]:
    """Send a JSON-line request to the warm Node.js worker for ``cmd``; evict on failure."""
    return _NODE_POOL.request(cmd, payload, timeout=timeout, cwd=cwd)


def evict_node_worker(cmd: list[str] | tuple[str, ...], *, cwd: Path | None = None) -> None:
    """Evict and terminate a specific cached Node.js worker if present."""
    _NODE_POOL.evict(cmd, cwd=cwd)


def active_node_worker_pids() -> list[int]:
    """Return PIDs of currently alive Node.js workers in the pool."""
    return _NODE_POOL.active_pids()


def shutdown_node_workers() -> None:
    """Terminate all persistent Node.js workers (registered with ``atexit``)."""
    _NODE_POOL.shutdown()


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
    "MAX_WORKER_RESPONSE_BYTES",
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
