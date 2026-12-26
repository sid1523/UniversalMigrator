"""Shared error, trap, report, and atomic publication contract for compiler-backed routes."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Mapping

from universal_migrator.io import json_bytes, write_new_directory
from universal_migrator.uir.artifacts import check_path

TRAP_EXIT_CODE = 70
VALID_STATUSES = frozenset({"generated", "compiled", "tested-only", "rejected", "source_error"})


class RouteError(RuntimeError):
    """A migration could not be carried out; ``details`` lists every reason."""

    def __init__(self, message: str, details: list[str] | tuple[str, ...] = ()):
        self.details = list(details)
        super().__init__(message + ("" if not self.details else ":\n  " + "\n  ".join(self.details)))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def build_report(
    schema: str,
    *,
    status: str,
    source_language: str,
    target_language: str,
    frontend: str,
    files: list[str] | tuple[str, ...] = (),
    traps: Mapping[str, str] | None = None,
    errors: list[str] | tuple[str, ...] | None = None,
    counts: Mapping[str, int] | None = None,
    comparison: Mapping[str, object] | None = None,
    extra: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Build an honest, schema-aligned route report (never claims ``proof: True``)."""
    if status not in VALID_STATUSES:
        raise ValueError(f"invalid route status: {status!r}")
    report: dict[str, object] = {
        "schema": schema,
        "status": status,
        "source_language": source_language,
        "target_language": target_language,
        "frontend": frontend,
        "files": list(files),
        "traps": dict(traps or {}),
        "errors": list(errors or ()),
        "counts": dict(counts or {}),
        "proof": False,
    }
    if comparison is not None:
        report["comparison"] = dict(comparison)
    if extra:
        for key, value in extra.items():
            report[key] = value
    return report


def publish_outputs(
    destination: Path,
    outputs: Mapping[str, str | bytes],
    report: Mapping[str, object],
) -> Path:
    """Atomically write generated files and ``report.json`` into a new directory."""
    dest = check_path(Path(destination))
    if dest.exists():
        raise RouteError(f"output must be a new directory: {dest}")
    payload: dict[str, bytes] = {}
    for rel, content in outputs.items():
        norm = rel.replace("\\", "/").lstrip("/")
        if not norm or ".." in Path(norm).parts:
            raise RouteError(f"invalid relative output path: {rel!r}")
        payload[norm] = content.encode("utf-8") if isinstance(content, str) else bytes(content)
    payload["report.json"] = json_bytes(dict(report))
    write_new_directory(dest, payload)
    return dest
