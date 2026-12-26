"""Shared Node.js and TypeScript compiler API discovery for routes and UIR."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from .contract import RouteError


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


__all__ = ["find_node", "find_node_and_typescript", "find_typescript"]
