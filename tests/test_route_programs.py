"""Whole C programs through every route from C; each is run and compared with its original."""
from pathlib import Path

import pytest

from compiler_pipeline.routes import list_routes
from compiler_pipeline.routes.dispatch import invoke_route

PROGRAMS = Path(__file__).parent / "data" / "routes"


@pytest.mark.parametrize("name", [r.name for r in list_routes() if r.source == "c"])
def test_wide_constants_and_a_nonzero_exit_match(tmp_path, name):
    route = next(r for r in list_routes() if r.name == name)
    report = invoke_route(route, [PROGRAMS / "sh.c"], tmp_path / "out", compare=True, trusted=True)
    assert report["status"] == "tested-only"


def test_a_hash_map_and_a_matrix_match_in_cpp(tmp_path):
    route = next(r for r in list_routes() if r.name == "c-cpp")
    for program in ("inv.c", "mat.c"):
        report = invoke_route(route, [PROGRAMS / program], tmp_path / program, compare=True, trusted=True)
        assert report["status"] == "tested-only"
