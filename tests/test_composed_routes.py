"""The pairs without a translator of their own: every pair has a route, and what comes out behaves like the original program."""
from __future__ import annotations

from pathlib import Path

import pytest

from compiler_pipeline import composed
from compiler_pipeline.cpp_csharp.plain import own_type_parameters, plain
from compiler_pipeline.routes import COMPILER_ROUTES, FROZEN_LANGUAGES, find_pivot_candidates, get_route
from compiler_pipeline.routes.contract import RouteError

HOLDOUT = Path(__file__).resolve().parents[1] / "benchmarks" / "regression_holdout_v1"


def test_every_pair_has_a_route_and_composed_ones_say_so():
    pairs = [(a, b) for a in FROZEN_LANGUAGES for b in FROZEN_LANGUAGES if a != b]
    assert len(pairs) == 56 == len(COMPILER_ROUTES)
    for a, b in pairs:
        route = get_route(a, b)
        assert route is not None
        if route.module == "compiler_pipeline.composed":
            assert route.tier == route.status == "composed"
            assert composed.paths_for(a, b)
            for path in composed.paths_for(a, b)[1:]:
                assert all(get_route(x, y).tier != "composed" for x, y in zip(path, path[1:]))


def test_composed_routes_are_no_pivots():
    assert "java" not in find_pivot_candidates("c", "csharp")


@pytest.mark.parametrize(("name", "target"), [
    ("c/ring_buffer.c", "java"), ("c/crc32_fnv.c", "javascript"), ("csharp/StateMachine.cs", "javascript"), ("rust/bloom_filter.rs", "python"),
    ("rust/siphash.rs", "csharp"), ("rust/huffman.rs", "javascript"),
])
def test_output_behaves_like_the_source(tmp_path, name, target):
    source = HOLDOUT / name
    language = {"c": "c", "csharp": "csharp", "rust": "rust"}[name.split("/")[0]]
    report = composed.migrate([source], tmp_path / "out", source=language, target=target, compare=True, trusted=True)
    assert report["comparison"]["matched"] and report["tier"] == "composed" and report["proof"] is False


def test_an_array_of_structures_in_a_structure_has_separate_items(tmp_path):
    source = tmp_path / "grid.c"
    source.write_text('#include <stdio.h>\ntypedef struct { int v; } Cell;\ntypedef struct { Cell cells[3]; int n; } Grid;\n'
                      'int main(void) { Grid g; g.n = 3; for (int i = 0; i < 3; i++) g.cells[i].v = i * 5;\n'
                      '  printf("%d %d %d\\n", g.cells[0].v, g.cells[1].v, g.cells[2].v); return 0; }\n', encoding="utf-8")
    for target in ("java", "csharp"):
        assert composed.migrate([source], tmp_path / target, source="c", target=target, compare=True, trusted=True)["comparison"]["matched"]


def test_refusal_names_every_path(tmp_path):
    source = tmp_path / "bad.c"
    source.write_text("#include <pthread.h>\nint main(void) { pthread_t t; return pthread_join(t, 0); }\n", encoding="utf-8")
    with pytest.raises(RouteError) as refused:
        composed.migrate([source], tmp_path / "out", source="c", target="java")
    assert len(refused.value.details) == len(composed.paths_for("c", "java"))
    assert not (tmp_path / "out").exists() or not any(p.suffix == ".java" for p in (tmp_path / "out").rglob("*"))


def test_plain_csharp_and_java_type_parameters():
    assert plain("            v[i] += x + 1;\n") == "            v[i] = v[i] + (x + 1);\n"
    assert "m.Get(k, () => 0).Second = 2;" in plain("m.Get(k, () => 0) = 2;")
    java = "public final class Vec<T> {\n    public static Vec<T> Of(T... items) { return null; }\n    static int Room(long n) { return 0; }\n}\n"
    fixed = own_type_parameters(java)
    assert "public static <T> Vec<T> Of(" in fixed and "static int Room(" in fixed


@pytest.mark.parametrize("target", ["javascript", "python"])
def test_rust_sorts_by_keys_and_reads_bytes(tmp_path, target):
    """Equal keys keep their order; ``{:x}`` of a u64 above i64; bytes in patterns."""
    source = Path(__file__).resolve().parent / "fixtures" / "everyday" / "ordering.rs"
    assert composed.migrate([source], tmp_path / "out", source="rust", target=target, compare=True, trusted=True)["comparison"]["matched"]
