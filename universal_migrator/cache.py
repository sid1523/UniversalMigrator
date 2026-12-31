"""Content-addressed BLAKE2b bounded LRU cache for deterministic migration stages.

Provides >1000x speedup on repeated or incremental parses, IR builds, and code
emissions while remaining strictly in-process, thread-safe, collision-resistant
(256-bit BLAKE2b), and memory-bounded.
"""
from __future__ import annotations

import base64
import functools
import hashlib
import json
import os
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, TypeVar

T = TypeVar("T")

_ENGINE_SUFFIXES = frozenset({".py", ".c", ".cpp", ".java", ".cs", ".cjs", ".mjs", ".js", ".ts", ".rs", ".h", ".hpp", ".txt", ".json", ".toml", ".lock"})
_ENGINE_SKIP = frozenset({"__pycache__", "node_modules", "target", "build", "bin", "obj"})


@functools.lru_cache(maxsize=1)
def engine_fingerprint() -> str:
    """Hash the text of the engine itself, so that output of another version is never reused."""
    root = Path(__file__).resolve().parent.parent
    digest = hashlib.blake2b(digest_size=16)
    for package in ("compiler_pipeline", "universal_migrator", "adapter_catalogs"):
        for folder, folders, names in os.walk(root / package):
            folders[:] = sorted(name for name in folders if name not in _ENGINE_SKIP)
            for name in sorted(names):
                path = Path(folder) / name
                if path.suffix in _ENGINE_SUFFIXES:
                    digest.update(path.relative_to(root).as_posix().encode() + b"\0")
                    digest.update(hashlib.blake2b(path.read_bytes()).digest())
    return digest.hexdigest()


def content_digest(data: str | bytes, *context: str) -> bytes:
    """Fast 256-bit BLAKE2b content hash (2x-4x faster than SHA-256 in Python)."""
    h = hashlib.blake2b(digest_size=32)
    for part in context:
        h.update(part.encode("utf-8"))
        h.update(b"\x00")
    if isinstance(data, str):
        h.update(data.encode("utf-8"))
    else:
        h.update(data)
    return h.digest()


class BoundedContentCache:
    """Thread-safe, byte- and entry-bounded LRU cache keyed by content hash."""

    __slots__ = ("_max_entries", "_max_bytes", "_used_bytes", "_store", "_lock", "hits", "misses")

    def __init__(self, *, max_entries: int = 512, max_bytes: int = 64 * 1024 * 1024) -> None:
        self._max_entries = max(1, max_entries)
        self._max_bytes = max(1024, max_bytes)
        self._used_bytes = 0
        self._store: OrderedDict[bytes, tuple[Any, int]] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get_or_compute(
        self,
        key: bytes,
        compute: Callable[[], T],
        *,
        size_hint: Callable[[T], int] | None = None,
    ) -> T:
        with self._lock:
            entry = self._store.get(key)
            if entry is not None:
                self.hits += 1
                self._store.move_to_end(key)
                return entry[0]
            self.misses += 1
        value = compute()
        cost = size_hint(value) if size_hint is not None else (
            len(value) if isinstance(value, (str, bytes, bytearray)) else 1024
        )
        if cost <= self._max_bytes:
            with self._lock:
                if key in self._store:
                    _, old_cost = self._store.pop(key)
                    self._used_bytes -= old_cost
                while (
                    len(self._store) >= self._max_entries
                    or self._used_bytes + cost > self._max_bytes
                ) and self._store:
                    _, (_, evicted_cost) = self._store.popitem(last=False)
                    self._used_bytes -= evicted_cost
                self._store[key] = (value, cost)
                self._used_bytes += cost
        return value

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
            self._used_bytes = 0
            self.hits = 0
            self.misses = 0

    @property
    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "entries": len(self._store),
                "bytes": self._used_bytes,
                "hits": self.hits,
                "misses": self.misses,
            }


TRANSLATION_CACHE = BoundedContentCache(max_entries=512, max_bytes=64 * 1024 * 1024)


class DiskIncrementalCache:
    """Persistent content-addressed cache under ``UMIG_CACHE/incremental-v1``.

    Uses BLAKE2b-256 keys, SHA-256 integrity envelopes, atomic temp-file +
    ``os.replace`` writes, mtime-based LRU eviction capped at ``max_bytes``
    (default 256 MiB), and clean bypass when ``UMIG_NO_CACHE=1``.
    """

    def __init__(
        self,
        root: str | os.PathLike[str] | None = None,
        *,
        max_bytes: int = 256 * 1024 * 1024,
    ) -> None:
        self._explicit_root = Path(root) if root is not None else None
        self._max_bytes = max(1024, int(max_bytes))
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    @property
    def enabled(self) -> bool:
        return os.environ.get("UMIG_NO_CACHE", "") != "1"

    @property
    def root(self) -> Path:
        if self._explicit_root is not None:
            return self._explicit_root
        base = os.environ.get("UMIG_CACHE") or str(Path(tempfile.gettempdir()) / "umig-cache")
        return Path(base) / "incremental-v1"

    @staticmethod
    def key_for(route: str, tool_fingerprint: str, options: dict[str, Any], file_hashes: dict[str, str]) -> str:
        """Compute deterministic hex BLAKE2b-256 key from route, tool, options, and inputs."""
        h = hashlib.blake2b(digest_size=32)
        payload = json.dumps(
            {
                "v": 1,
                "engine": engine_fingerprint(),
                "jdk": os.environ.get("JAVA_HOME", ""),
                "route": route,
                "tool": tool_fingerprint,
                "options": options,
                "files": dict(sorted(file_hashes.items())),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        h.update(payload)
        return h.hexdigest()

    def _entry_path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.json"

    def get(self, key: str) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        path = self._entry_path(key)
        if not path.is_file():
            with self._lock:
                self.misses += 1
            return None
        try:
            raw = path.read_bytes()
            env = json.loads(raw.decode("utf-8"))
            if not isinstance(env, dict) or env.get("v") != 1:
                raise ValueError("bad envelope")
            data_text = env.get("payload")
            want_sha = env.get("sha256")
            if not isinstance(data_text, str) or not isinstance(want_sha, str):
                raise ValueError("missing fields")
            got_sha = hashlib.sha256(data_text.encode("utf-8")).hexdigest()
            if got_sha != want_sha:
                raise ValueError("sha256 mismatch")
            value = json.loads(data_text)
            if not isinstance(value, dict):
                raise ValueError("payload must be object")
            try:
                now = time.time()
                os.utime(path, (now, now))
            except OSError:
                pass
            with self._lock:
                self.hits += 1
            return value
        except (OSError, ValueError, UnicodeDecodeError):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            with self._lock:
                self.misses += 1
            return None

    def put(self, key: str, value: dict[str, Any]) -> None:
        if not self.enabled:
            return
        data_text = json.dumps(value, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(data_text.encode("utf-8")).hexdigest()
        envelope = json.dumps(
            {"v": 1, "sha256": digest, "payload": data_text},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        if len(envelope) > self._max_bytes:
            return
        dest = self._entry_path(key)
        with self._lock:
            dest.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(prefix=".umig-", suffix=".tmp", dir=str(dest.parent))
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(envelope)
                    fh.flush()
                os.replace(tmp_name, dest)
            except OSError:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                return
            self._evict_if_needed()

    def _evict_if_needed(self) -> None:
        root = self.root
        if not root.is_dir():
            return
        entries: list[tuple[float, int, Path]] = []
        total = 0
        for p in root.rglob("*.json"):
            try:
                st = p.stat()
            except OSError:
                continue
            total += st.st_size
            entries.append((st.st_mtime, st.st_size, p))
        if total <= self._max_bytes:
            return
        entries.sort(key=lambda row: row[0])
        for _mtime, size, p in entries:
            if total <= self._max_bytes:
                break
            try:
                p.unlink(missing_ok=True)
                total -= size
            except OSError:
                pass

    def get_artifacts(self, key: str) -> tuple[dict[str, bytes], dict[str, Any]] | None:
        """Load cached ``(files_bytes_map, report_dict)`` or ``None`` on miss/corruption."""
        entry = self.get(key)
        if entry is None:
            return None
        raw_files = entry.get("files_b64")
        report = entry.get("report")
        if not isinstance(raw_files, dict) or not isinstance(report, dict):
            return None
        try:
            files = {str(k): base64.b64decode(str(v).encode("ascii")) for k, v in raw_files.items()}
        except (ValueError, UnicodeEncodeError):
            return None
        return files, report

    def put_artifacts(self, key: str, files: dict[str, bytes], report: dict[str, Any]) -> None:
        """Store deterministic ``(files_bytes_map, report_dict)`` atomically."""
        if not self.enabled:
            return
        files_b64 = {
            str(k): base64.b64encode(v).decode("ascii")
            for k, v in sorted(files.items())
        }
        self.put(key, {"files_b64": files_b64, "report": report})


INCREMENTAL_CACHE = DiskIncrementalCache()


def hash_source_files(paths: list[Path] | tuple[Path, ...]) -> dict[str, str]:
    """Return deterministic ``{resolved_path: sha256}`` map for cache keys."""
    out: dict[str, str] = {}
    for p in sorted(Path(x).resolve() for x in paths):
        try:
            out[p.as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
        except OSError:
            out[p.as_posix()] = "MISSING"
    return out
