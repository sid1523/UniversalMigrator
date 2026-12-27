"""Shared error, trap, report, and atomic publication contract for compiler-backed routes."""
from __future__ import annotations

import hashlib
import json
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


def new_destination(destination) -> Path:
    dest = check_path(Path(destination))
    if dest.exists():
        raise RouteError(f"output must be a new directory: {dest}")
    return dest


def source_files(paths, suffixes: frozenset[str], *, skip_dirs: tuple[str, ...] = ()) -> list[Path]:
    """The files named in ``paths``, and those with one of ``suffixes`` below the directories there."""
    found: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if not p.exists():
            raise RouteError(f"no such file or directory: {p}")
        found.extend([p] if p.is_file() else sorted(
            f for f in p.rglob("*")
            if f.suffix.lower() in suffixes and f.is_file() and not any(d in f.parts for d in skip_dirs)))
    return list(dict.fromkeys(p.resolve() for p in found))


def read_translation(gen_dir: Path, proc, *, route: str, tool: str) -> tuple[dict, dict[str, bytes]]:
    """The report and the files that a translator process left in ``gen_dir``."""
    said = proc.stderr or proc.stdout
    if isinstance(said, bytes):
        said = said.decode("utf-8", "replace")
    report = gen_dir / "report.json"
    if not report.is_file():
        raise RouteError(f"{tool} exited without writing report.json", [said[-4000:]])
    raw = json.loads(report.read_text(encoding="utf-8-sig"))
    if raw.get("status") != "translated":
        raise RouteError(f"{route} {raw.get('status', 'rejected')}", raw.get("errors") or [said[-2000:]])
    return raw, {rel: (gen_dir / rel).read_bytes() for rel in raw.get("files", [])}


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
    dest = new_destination(destination)
    payload: dict[str, bytes] = {}
    for rel, content in outputs.items():
        norm = rel.replace("\\", "/").lstrip("/")
        if not norm or ".." in Path(norm).parts:
            raise RouteError(f"invalid relative output path: {rel!r}")
        payload[norm] = content.encode("utf-8") if isinstance(content, str) else bytes(content)
    payload["report.json"] = json_bytes(dict(report))
    write_new_directory(dest, payload)
    return dest
