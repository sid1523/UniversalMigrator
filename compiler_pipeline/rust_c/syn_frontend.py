"""Cached offline ``syn``-based frontend for ``umig rust-c`` / ``umig rust-cpp``.

Builds ``rust_ast_tool`` once offline (using Cargo's local registry cache) into
``UMIG_CACHE/rust_ast_tool/``, keyed by the SHA-256 digest of ``Cargo.toml``
and ``src/main.rs``. Supports ``--frontend auto|rustc-syn|builtin``.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

from compiler_pipeline.native_tools import msvc_rust_env

from .parser import CrateFile, RustParseError, parse_rust

TOOL_DIR = Path(__file__).resolve().parent / "rust_ast_tool"


def _cache_dir() -> Path:
    base = os.environ.get("UMIG_CACHE") or str(Path(tempfile.gettempdir()) / "umig-rust-ast-tool")
    return Path(base) / "rust_ast_tool"


def _source_digest() -> str:
    h = hashlib.sha256()
    for rel in ("Cargo.toml", "src/main.rs"):
        p = TOOL_DIR / rel
        h.update(rel.encode("utf-8"))
        h.update(b"\x00")
        h.update(p.read_bytes())
        h.update(b"\x00")
    return h.hexdigest()[:16]


@lru_cache(maxsize=4)
def _ensure_tool_binary_cached(
    cache_env: str,
    cargo_mtime_ns: int,
    main_mtime_ns: int,
) -> Path | None:
    del cache_env, cargo_mtime_ns, main_mtime_ns
    exe_name = "umig-rust-ast-tool.exe" if os.name == "nt" else "umig-rust-ast-tool"
    digest = _source_digest()
    target_dir = _cache_dir() / digest
    bin_path = target_dir / "release" / exe_name
    if bin_path.is_file():
        return bin_path
    # Also check workspace-local prebuilt target dir (used in offline sandboxes).
    repo_root = Path(__file__).resolve().parents[2]
    local_bin = repo_root / "build" / "rust_ast_tool_test" / "release" / exe_name
    sources = [TOOL_DIR / "Cargo.toml", TOOL_DIR / "src" / "main.rs"]
    if local_bin.is_file() and local_bin.stat().st_mtime >= max(p.stat().st_mtime for p in sources):
        return local_bin   # but not one of older sources
    cargo = shutil.which("cargo")
    if cargo is None or not (TOOL_DIR / "Cargo.toml").is_file():
        return None
    target_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [cargo, "build", "--offline", "--release", "--manifest-path", str(TOOL_DIR / "Cargo.toml"), "--target-dir", str(target_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=msvc_rust_env(),
        timeout=180,
        check=False,
    )
    if proc.returncode != 0 or not bin_path.is_file():
        return None
    return bin_path


def ensure_tool_binary() -> Path | None:
    """Return the cached ``umig-rust-ast-tool`` binary path, building offline if needed."""
    cargo_toml = TOOL_DIR / "Cargo.toml"
    main_rs = TOOL_DIR / "src" / "main.rs"
    if not cargo_toml.is_file() or not main_rs.is_file():
        return None
    res = _ensure_tool_binary_cached(
        os.environ.get("UMIG_CACHE", ""),
        cargo_toml.stat().st_mtime_ns,
        main_rs.stat().st_mtime_ns,
    )
    if res is None:
        _ensure_tool_binary_cached.cache_clear()   # a failed build may succeed the next time
    elif not res.is_file():
        _ensure_tool_binary_cached.cache_clear()
        return _ensure_tool_binary_cached(
            os.environ.get("UMIG_CACHE", ""),
            cargo_toml.stat().st_mtime_ns,
            main_rs.stat().st_mtime_ns,
        )
    return res


def parse_rust_with_syn(source: str, filename: str = "<input>") -> tuple[CrateFile, dict[str, object]]:
    """Validate and expand Rust source via ``umig-rust-ast-tool``, then produce a ``CrateFile``."""
    tool = ensure_tool_binary()
    if tool is None:
        raise RustParseError("rustc-syn frontend binary could not be built offline", filename, 1)
    with tempfile.TemporaryDirectory(prefix="umig-syn-") as tmp:
        src_path = Path(tmp) / "input.rs"
        src_path.write_text(source, encoding="utf-8")
        proc = subprocess.run(
            [str(tool), str(src_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
    if proc.returncode != 0:
        raise RustParseError(f"umig-rust-ast-tool failed: {proc.stderr[:400]}", filename, 1)
    try:
        payload = json.loads(proc.stdout or "{}")
    except ValueError as exc:
        raise RustParseError(f"invalid JSON from umig-rust-ast-tool: {exc}", filename, 1) from exc
    if not payload.get("ok"):
        raise RustParseError(str(payload.get("error") or "syn frontend rejected input"), filename, int(payload.get("line") or 1))
    expanded = str(payload.get("expanded") or source)
    # Note: quote renders token streams without preserving original line breaks; parse cleanly.
    crate = parse_rust(expanded, filename=filename)
    meta = {
        "frontend": "rustc-syn",
        "items": list(payload.get("items", [])),
        "derives": dict(payload.get("derives", {})),
    }
    return crate, meta
