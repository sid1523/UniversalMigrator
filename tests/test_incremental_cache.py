"""Tests for Phase 10.3 persistent DiskIncrementalCache."""
from __future__ import annotations

import json
from pathlib import Path
import time

from universal_migrator.cache import DiskIncrementalCache, hash_source_files


def test_disk_incremental_cache_roundtrip_and_invalidation(tmp_path: Path) -> None:
    cache = DiskIncrementalCache(tmp_path / "cache", max_bytes=1024 * 1024)
    src = tmp_path / "a.py"
    src.write_text("def f(): return 1\n", encoding="utf-8")

    k1 = cache.key_for("demo-route", "v1", {"opt": True}, hash_source_files([src]))
    assert cache.get_artifacts(k1) is None

    cache.put_artifacts(k1, {"out.rs": b"fn f() -> i64 { 1 }\n"}, {"status": "compiled"})
    hit = cache.get_artifacts(k1)
    assert hit is not None
    files, report = hit
    assert files == {"out.rs": b"fn f() -> i64 { 1 }\n"}
    assert report == {"status": "compiled"}

    # Editing 1 file invalidates the key cleanly.
    src.write_text("def f(): return 2\n", encoding="utf-8")
    k2 = cache.key_for("demo-route", "v1", {"opt": True}, hash_source_files([src]))
    assert k2 != k1
    assert cache.get_artifacts(k2) is None


def test_disk_incremental_cache_corrupt_entry_and_no_cache_bypass(tmp_path: Path, monkeypatch) -> None:
    cache = DiskIncrementalCache(tmp_path / "cache", max_bytes=1024 * 1024)
    k = cache.key_for("r", "t", {}, {"x": "abc"})
    cache.put(k, {"ok": True})
    assert cache.get(k) == {"ok": True}

    # Corrupt entry payload so SHA-256 verification fails.
    entry = tmp_path / "cache" / k[:2] / f"{k}.json"
    bad = json.loads(entry.read_text(encoding="utf-8"))
    bad["payload"] = '{"ok":false}'
    entry.write_text(json.dumps(bad), encoding="utf-8")
    assert cache.get(k) is None
    assert not entry.exists()

    # UMIG_NO_CACHE=1 bypasses both reads and writes.
    monkeypatch.setenv("UMIG_NO_CACHE", "1")
    cache.put(k, {"ok": True})
    assert cache.get(k) is None
    assert not entry.exists()


def test_disk_incremental_cache_evicts_over_cap(tmp_path: Path) -> None:
    cache = DiskIncrementalCache(tmp_path / "cache", max_bytes=4096)
    keys = []
    for i in range(10):
        k = cache.key_for("r", "t", {"i": i}, {})
        keys.append(k)
        cache.put(k, {"blob": "x" * 700})
    total = sum(p.stat().st_size for p in (tmp_path / "cache").rglob("*.json"))
    assert total <= 4096


def test_disk_incremental_cache_50_file_single_edit_under_2s(tmp_path: Path) -> None:
    cache = DiskIncrementalCache(tmp_path / "cache", max_bytes=16 * 1024 * 1024)
    files = []
    for i in range(50):
        p = tmp_path / f"mod_{i:02d}.txt"
        p.write_text(f"module {i}\n", encoding="utf-8")
        files.append(p)

    # Cold per-file cache populate
    for p in files:
        fk = cache.key_for("per-file", "v1", {"name": p.name}, hash_source_files([p]))
        cache.put_artifacts(fk, {f"{p.stem}.out": p.read_bytes()}, {"file": p.name})

    # Edit exactly 1 of 50 files and re-run incremental pass.
    files[25].write_text("module 25 edited\n", encoding="utf-8")
    t0 = time.perf_counter()
    rebuilt = 0
    reused = 0
    for p in files:
        fk = cache.key_for("per-file", "v1", {"name": p.name}, hash_source_files([p]))
        hit = cache.get_artifacts(fk)
        if hit is not None:
            reused += 1
        else:
            cache.put_artifacts(fk, {f"{p.stem}.out": p.read_bytes()}, {"file": p.name})
            rebuilt += 1
    elapsed = time.perf_counter() - t0
    assert rebuilt == 1
    assert reused == 49
    assert elapsed < 2.0


def test_ts_python_cold_warm_byte_identical(tmp_path: Path, monkeypatch) -> None:
    from compiler_pipeline.ts_python import migrate

    monkeypatch.setenv("UMIG_CACHE", str(tmp_path / "umig-cache"))
    monkeypatch.delenv("UMIG_NO_CACHE", raising=False)
    src = tmp_path / "calc.js"
    src.write_text("function mul(a, b) { return a * b; }\nmodule.exports = { mul };\n", encoding="utf-8")

    out1 = tmp_path / "out1"
    out2 = tmp_path / "out2"
    r1 = migrate([src], out1)
    r2 = migrate([src], out2)
    assert r1 == r2
    assert (out1 / "migrated.py").read_bytes() == (out2 / "migrated.py").read_bytes()
    assert (out1 / "js_rt.py").read_bytes() == (out2 / "js_rt.py").read_bytes()


def test_key_changes_with_the_engine(monkeypatch):
    """Output of an older translator must not be served after an upgrade."""
    from universal_migrator import cache

    monkeypatch.setattr(cache, "engine_fingerprint", lambda: "one")
    before = DiskIncrementalCache.key_for("r", "t", {}, {"x": "abc"})
    monkeypatch.setattr(cache, "engine_fingerprint", lambda: "two")
    assert DiskIncrementalCache.key_for("r", "t", {}, {"x": "abc"}) != before


def test_engine_fingerprint_sees_every_file_of_the_engine(monkeypatch, tmp_path):
    from universal_migrator import cache

    module = tmp_path / "universal_migrator" / "cache.py"
    files = [tmp_path / "adapter_catalogs" / "packs" / "json.json", tmp_path / "compiler_pipeline" / "runtime" / "js_runtime.c"]
    for file in (module, *files):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("1", encoding="utf-8")
    monkeypatch.setattr(cache, "__file__", str(module))
    for file in files:
        before = cache.engine_fingerprint.__wrapped__()
        file.write_text("2", encoding="utf-8")
        assert cache.engine_fingerprint.__wrapped__() != before, file.name


def test_the_packages_in_the_fingerprint_exist():
    import inspect
    from pathlib import Path
    import re

    from universal_migrator import cache

    names = re.search(r"for package in \(([^)]*)\)", inspect.getsource(cache.engine_fingerprint.__wrapped__))
    assert names
    for name in re.findall(r'"(\w+)"', names[1]):
        assert (Path(cache.__file__).parents[1] / name).is_dir(), name
