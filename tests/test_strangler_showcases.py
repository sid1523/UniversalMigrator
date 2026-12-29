"""Tests running all 3 Phase 11 Enterprise Strangler Showcases offline."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import shutil

import pytest

from compiler_pipeline.routes.roslyn_toolchain import find_csc

ROOT = Path(__file__).resolve().parents[1]


def _load_verify(rel: str):
    path = ROOT / rel
    spec = importlib.util.spec_from_file_location(path.stem + "_" + path.parent.name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.verify


@pytest.mark.skipif(not (shutil.which("rustc") and shutil.which("gcc")), reason="requires rustc and gcc")
def test_showcase_c_to_rust() -> None:
    res = _load_verify("examples/strangler_showcases/c_to_rust/verify.py")()
    assert res["status"] == "tested-only"


@pytest.mark.skipif(not (find_csc() and shutil.which("javac")), reason="requires csc and javac")
def test_showcase_java_to_csharp() -> None:
    res = _load_verify("examples/strangler_showcases/java_to_csharp/verify.py")()
    assert res["status"] == "match"
    assert res["cert_verified"] is True


@pytest.mark.skipif(not shutil.which("node"), reason="requires node")
def test_showcase_ts_to_python() -> None:
    res = _load_verify("examples/strangler_showcases/ts_to_python/verify.py")()
    assert res["status"] == "tested-only"
    assert res["tests_matched"] == 2
