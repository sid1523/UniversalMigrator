"""Pytest configuration: keep repo root and tests/ importable for cross-test helpers."""
from __future__ import annotations

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent

for _p in (str(TESTS_DIR), str(REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def pytest_configure(config):
    """Keep each xdist worker's long-lived Java translator to the light compiler.

    HotSpot's optimising compiler uses about four times the processor time for
    the few translations one worker does, which pays off only on an idle machine.
    """
    if hasattr(config, "workerinput"):
        from compiler_pipeline import java_csharp

        java_csharp._SERVER_JVM.append("-XX:TieredStopAtLevel=1")
