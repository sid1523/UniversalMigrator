"""Canonical patches and manifests of the polish step: build, check, apply, replay."""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import shutil
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Any

MANIFEST_SCHEMA = "polish-manifest-v1"
REPLAY_SCHEMA = "polish-replay-report-v1"
PATCH_FILENAME = "polish.patch"
MANIFEST_FILENAME = "polish.manifest.json"
REPORT_FILENAME = "polish-report.json"
_IGNORED_DIGEST_FILES = frozenset({PATCH_FILENAME, MANIFEST_FILENAME, REPORT_FILENAME})
_IGNORED_DIGEST_DIRS = frozenset({"__pycache__", ".pytest_cache", ".ruff_cache"})


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _normalize_lf(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _iter_project_files(root: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part in _IGNORED_DIGEST_DIRS for part in rel.parts):
            continue
        if rel.suffix == ".pyc" or rel.name in _IGNORED_DIGEST_FILES:
            continue
        out[rel.as_posix()] = path.read_bytes()
    return dict(sorted(out.items()))


def compute_dir_digest(root: Path) -> tuple[str, dict[str, str]]:
    """Compute deterministic overall and per-file SHA-256 digests for a directory."""
    file_hashes = {rel: _sha256_bytes(data) for rel, data in _iter_project_files(root).items()}
    canonical = json.dumps(file_hashes, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return _sha256_bytes(canonical), file_hashes


_NO_NEWLINE = "\\ No newline at end of file"


def _split_lines_keep_lf(text: str) -> tuple[list[str], bool]:
    norm = _normalize_lf(text)
    if not norm:
        return [], True
    ends_nl = norm.endswith("\n")
    lines = norm.split("\n")
    if ends_nl:
        lines = lines[:-1]
    return lines, ends_nl


def build_canonical_patch(original_files: dict[str, str], updated_files: dict[str, str]) -> str:
    """Build a canonical LF unified diff patch with sorted paths and no timestamps."""
    chunks: list[str] = []
    for rel in sorted(set(original_files) | set(updated_files)):
        orig = _normalize_lf(original_files.get(rel, ""))
        new = _normalize_lf(updated_files.get(rel, ""))
        if orig == new:
            continue
        # Lines keep their newline, so a last line that gains or loses one is part of the diff.
        for line in difflib.unified_diff(
            re.findall(r"[^\n]*\n|[^\n]+", orig),
            re.findall(r"[^\n]*\n|[^\n]+", new),
            fromfile=f"a/{rel}",
            tofile=f"b/{rel}",
        ):
            chunks.append(line if line.endswith("\n") else f"{line}\n{_NO_NEWLINE}\n")
    return "".join(chunks)


def _validate_patch_relpath(raw_path: str) -> str:
    if raw_path.startswith(("a/", "b/")):
        raw_path = raw_path[2:]
    if not raw_path or raw_path == "/dev/null":
        raise ValueError(f"unsupported patch file path: {raw_path!r}")
    if raw_path.startswith("/") or "\\" in raw_path or ":" in raw_path:
        raise ValueError(f"unsafe patch file path: {raw_path!r}")
    posix = PurePosixPath(raw_path)
    if posix.is_absolute() or any(part in ("", ".", "..") for part in posix.parts):
        raise ValueError(f"unsafe patch file path: {raw_path!r}")
    return posix.as_posix()


_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def apply_unified_patch(base_files: dict[str, bytes], patch_text: str) -> tuple[dict[str, bytes], list[str]]:
    """Apply a canonical unified diff patch deterministically in pure Python."""
    result = dict(base_files)
    changed: list[str] = []
    norm = _normalize_lf(patch_text)
    if not norm.strip():
        return result, changed

    lines = norm.split("\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]

    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if line == "":
            i += 1
            continue
        if not line.startswith("--- "):
            raise ValueError(f"unexpected patch header at line {i + 1}: {line!r}")
        if i + 1 >= n or not lines[i + 1].startswith("+++ "):
            raise ValueError(f"missing '+++' header after line {i + 1}")
        old_raw = line[4:].split("\t", 1)[0].strip()
        new_raw = lines[i + 1][4:].split("\t", 1)[0].strip()
        old_rel = _validate_patch_relpath(old_raw)
        new_rel = _validate_patch_relpath(new_raw)
        if old_rel != new_rel:
            raise ValueError(f"patch rename not supported: {old_rel!r} -> {new_rel!r}")
        rel = new_rel
        if rel not in result:
            raise ValueError(f"patch targets missing base file: {rel!r}")
        i += 2

        base_text = _normalize_lf(result[rel].decode("utf-8"))
        base_lines, base_ends_nl = _split_lines_keep_lf(base_text)
        out_lines: list[str] = []
        cursor = 0
        new_ends_nl = base_ends_nl
        saw_hunk = False

        while i < n and lines[i].startswith("@@ "):
            saw_hunk = True
            m = _HUNK_RE.match(lines[i])
            if not m:
                raise ValueError(f"invalid hunk header at line {i + 1}: {lines[i]!r}")
            old_start = int(m.group(1))
            old_count = int(m.group(2)) if m.group(2) is not None else 1
            new_count = int(m.group(4)) if m.group(4) is not None else 1
            i += 1

            target_idx = 0 if old_start == 0 else old_start - 1
            if target_idx < cursor or target_idx > len(base_lines):
                raise ValueError(f"hunk out of range in {rel} at line {old_start}")
            out_lines.extend(base_lines[cursor:target_idx])
            cursor = target_idx

            seen_old = 0
            seen_new = 0
            tag = " "
            while i < n and (seen_old < old_count or seen_new < new_count):
                hline = lines[i]
                if hline.startswith("\\"):
                    new_ends_nl = tag == "-"  # the marker describes the line above it
                    i += 1
                    continue
                if not hline:
                    raise ValueError(f"unexpected empty line inside hunk for {rel}")
                tag, content = hline[0], hline[1:]
                if tag == " ":
                    if cursor >= len(base_lines) or base_lines[cursor] != content:
                        raise ValueError(f"patch hunk context mismatch in {rel} at line {cursor + 1}")
                    out_lines.append(content)
                    cursor += 1
                    seen_old += 1
                    seen_new += 1
                elif tag == "-":
                    if cursor >= len(base_lines) or base_lines[cursor] != content:
                        raise ValueError(f"patch hunk deletion mismatch in {rel} at line {cursor + 1}")
                    cursor += 1
                    seen_old += 1
                elif tag == "+":
                    out_lines.append(content)
                    seen_new += 1
                else:
                    raise ValueError(f"invalid hunk line prefix {tag!r} in {rel}")
                i += 1

            if i < n and lines[i].startswith("\\"):
                new_ends_nl = tag == "-"
                i += 1
            if seen_old != old_count or seen_new != new_count:
                raise ValueError(f"patch hunk line count mismatch in {rel}")

        if not saw_hunk:
            raise ValueError(f"patch header for {rel} has no hunks")
        out_lines.extend(base_lines[cursor:])
        rebuilt = "\n".join(out_lines)
        if out_lines and new_ends_nl:
            rebuilt += "\n"
        result[rel] = rebuilt.encode("utf-8")
        if rel not in changed:
            changed.append(rel)

    return result, sorted(changed)


def build_polish_manifest(
    *,
    language: str,
    provider: str,
    style_profile: dict[str, Any],
    base_sha256: str,
    base_files: dict[str, str],
    patch_sha256: str,
    output_sha256: str,
    output_files: dict[str, str],
    changed_files: list[str],
    proof: bool,
) -> dict[str, Any]:
    style_bytes = json.dumps(style_profile, sort_keys=True, separators=(",", ":")).encode("utf-8")
    all_paths = sorted(set(base_files) | set(output_files))
    files_entry = {
        rel: {
            "base_sha256": base_files.get(rel, ""),
            "output_sha256": output_files.get(rel, ""),
            "changed": rel in changed_files,
        }
        for rel in all_paths
    }
    return {
        "schema": MANIFEST_SCHEMA,
        "language": language,
        "provider": provider,
        "style_profile_sha256": _sha256_bytes(style_bytes),
        "base_sha256": base_sha256,
        "patch_sha256": patch_sha256,
        "output_sha256": output_sha256,
        "changed_files": sorted(changed_files),
        "files": files_entry,
        "proof": bool(proof),
    }


def replay_polish_patch(
    base_dir: Path,
    patch_path: Path,
    *,
    out_dir: Path,
    manifest_path: Path | None = None,
) -> dict[str, Any]:
    """Deterministically replay a saved ``polish.patch`` with zero model calls and zero network."""
    root = Path(base_dir).resolve()
    patch_file = Path(patch_path).resolve()
    dest = Path(out_dir).resolve()
    if not root.is_dir():
        raise ValueError(f"base directory does not exist: {root}")
    if not patch_file.is_file():
        raise ValueError(f"patch file does not exist: {patch_file}")
    if dest == root:
        raise ValueError("replay output directory must be separate from base directory")
    if dest.exists():
        raise ValueError(f"output directory already exists: {dest}")

    patch_bytes = _normalize_lf(patch_file.read_text(encoding="utf-8")).encode("utf-8")
    actual_patch_sha = _sha256_bytes(patch_bytes)

    resolved_manifest: Path | None = None
    if manifest_path is not None:
        resolved_manifest = Path(manifest_path).resolve()
        if not resolved_manifest.is_file():
            raise ValueError(f"manifest file does not exist: {resolved_manifest}")
    else:
        sibling = patch_file.parent / MANIFEST_FILENAME
        if sibling.is_file():
            resolved_manifest = sibling

    manifest: dict[str, Any] | None = None
    if resolved_manifest is not None:
        manifest = json.loads(resolved_manifest.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or manifest.get("schema") != MANIFEST_SCHEMA:
            raise ValueError(f"invalid polish manifest schema in {resolved_manifest}")
        expected_patch_sha = str(manifest.get("patch_sha256") or "")
        if actual_patch_sha != expected_patch_sha:
            raise ValueError(
                f"patch SHA-256 mismatch: expected {expected_patch_sha}, got {actual_patch_sha}"
            )

    actual_base_sha, actual_base_files = compute_dir_digest(root)
    if manifest is not None:
        expected_base_sha = str(manifest.get("base_sha256") or "")
        if actual_base_sha != expected_base_sha:
            raise ValueError(
                f"base SHA-256 mismatch: expected {expected_base_sha}, got {actual_base_sha}"
            )

    base_contents = _iter_project_files(root)
    patched_contents, changed_files = apply_unified_patch(base_contents, patch_bytes.decode("utf-8"))

    with TemporaryDirectory(prefix="umig-replay-") as tmp:
        stage = Path(tmp) / "stage"
        shutil.copytree(root, stage)
        for rel in changed_files:
            target = stage / rel
            target.write_bytes(patched_contents[rel])
        actual_out_sha, actual_out_files = compute_dir_digest(stage)
        if manifest is not None:
            expected_out_sha = str(manifest.get("output_sha256") or "")
            if actual_out_sha != expected_out_sha:
                raise ValueError(
                    f"replayed output SHA-256 mismatch: expected {expected_out_sha}, got {actual_out_sha}"
                )
        shutil.copytree(stage, dest)

    return {
        "schema": REPLAY_SCHEMA,
        "status": "replayed",
        "provider": "none",
        "model_calls": 0,
        "proof": bool(manifest.get("proof", False)) if manifest else False,
        "manifest_verified": manifest is not None,
        "base_sha256": actual_base_sha,
        "patch_sha256": actual_patch_sha,
        "output_sha256": actual_out_sha,
        "files_changed": changed_files,
        "file_count": len(actual_out_files),
        "base_file_count": len(actual_base_files),
        "output": str(dest),
    }
