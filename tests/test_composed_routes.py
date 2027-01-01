"""The pairs without a translator of their own: every pair has a route, and what comes out behaves like the original program."""
from __future__ import annotations

import sys
import subprocess
from itertools import pairwise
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
                assert all(get_route(x, y).tier != "composed" for x, y in pairwise(path))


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


@pytest.mark.parametrize(("name", "target"), [
    ("json_tokenizer", "javascript"), ("scanner", "python"), ("scanner", "javascript"), ("ranges", "javascript"), ("ranges", "csharp"),
    ("messages", "javascript"), ("messages", "python"), ("leaving_a_match", "python"),
])
def test_rust_reads_text_and_bytes_by_ranges(tmp_path, name, target):
    """Brackets as byte literals, ``s[a..b]`` in bytes, from_utf8, ``parse().map_err(..)?``, and ``break`` in a match."""
    source = HOLDOUT / "rust" / f"{name}.rs" if name == "json_tokenizer" else Path(__file__).resolve().parent / "fixtures" / "everyday" / f"{name}.rs"
    assert composed.migrate([source], tmp_path / "out", source="rust", target=target, compare=True, trusted=True)["comparison"]["matched"]


@pytest.mark.parametrize("name", ["json_tokenizer", "scanner", "messages", "leaving_a_match"])
def test_the_same_in_java(tmp_path, name):
    from compiler_pipeline import rust_java

    source = HOLDOUT / "rust" / f"{name}.rs" if name == "json_tokenizer" else Path(__file__).resolve().parent / "fixtures" / "everyday" / f"{name}.rs"
    text = source.read_text(encoding="utf-8").translate({0xE9: "e", 0x20AC: "E"}).replace("226, 130, 172", "69, 70, 71")   # Java prints in the charset of the console
    (tmp_path / "main.rs").write_text(text, encoding="utf-8")
    assert rust_java.migrate([tmp_path / "main.rs"], tmp_path / "out", compare=True, trusted=True)["comparison"]["matched"]


@pytest.mark.parametrize(("body", "said"), [
    ('let s = "\\u{e9}!"; let i = s.len() - 2; println!("{}", &s[i..]);', "splits a character"),
    ('let v: Vec<i32> = vec![1, 2, 3]; let k = v.len() + 1; let mut n = 0; for x in &v[1..k] { n += x; } println!("{}", n);', "outside of what"),
    ('let b: Vec<u8> = vec![97, 237, 160, 128]; println!("{}", std::str::from_utf8(&b).unwrap());', "not UTF-8"),
])
def test_a_range_that_rust_stops_at_stops(tmp_path, body, said):
    source = tmp_path / "main.rs"
    source.write_text(f'fn main() {{ println!("start"); {body} }}\n', encoding="utf-8")
    composed.migrate([source], tmp_path / "out", source="rust", target="python", build=False)
    made = next(p for p in (tmp_path / "out").rglob("*.py"))
    done = subprocess.run([sys.executable, str(made)], capture_output=True, text=True, timeout=60)
    assert done.returncode and done.stdout.strip() == "start" and said in done.stderr


def test_a_part_that_is_lent_to_be_changed_is_refused(tmp_path):
    source = tmp_path / "main.rs"
    source.write_text('fn main() { let mut v: Vec<i32> = vec![3, 2, 1, 0]; for x in &mut v[1..] { *x += 1; } println!("{}", v[1]); }\n', encoding="utf-8")
    with pytest.raises(RouteError):
        composed.migrate([source], tmp_path / "out", source="rust", target="python")


def test_a_java_code_point_as_text(tmp_path):
    from compiler_pipeline import dynamic

    source = tmp_path / "Main.java"
    source.write_text("public class Main { public static void main(String[] a) { long c = 43L; char q = 'q'; Character b = 'b';\n"
                      "  System.out.println(Character.toString((int) c) + Character.toString(q) + Character.toString(b) + b.toString()); } }\n", encoding="utf-8")
    assert dynamic.migrate([source], tmp_path / "out", target="javascript", compare=True, trusted=True)["comparison"]["matched"]


@pytest.mark.parametrize(("name", "target"), [
    ("tuples", "javascript"), ("tuples", "csharp"), ("tuple_results", "python"), ("tuple_copies", "javascript"), ("tuple_copies", "python"), ("tuple_copies", "csharp"),
    ("map_keys", "python"), ("number_keys", "csharp"), ("parts_in_place", "javascript"),
])
def test_rust_tuples_map_keys_and_parts_in_place(tmp_path, name, target):
    source = Path(__file__).resolve().parent / "fixtures" / "everyday" / f"{name}.rs"
    assert composed.migrate([source], tmp_path / "out", source="rust", target=target, compare=True, trusted=True)["comparison"]["matched"]


@pytest.mark.parametrize("name", ["tuple_results", "tuple_copies", "map_keys", "number_keys", "parts_in_place"])
def test_rust_tuples_map_keys_and_parts_in_place_in_java(tmp_path, name):
    from compiler_pipeline import rust_java

    source = Path(__file__).resolve().parent / "fixtures" / "everyday" / f"{name}.rs"
    assert rust_java.migrate([source], tmp_path / "out", compare=True, trusted=True)["comparison"]["matched"]


@pytest.mark.parametrize("name", ["tuple_order", "sort_by", "entries", "record_keys", "read_first", "lists_in_rust", "maps_and_text_in_rust", "sorted_maps", "text_order",
                                  "struct_fields", "float_methods", "decimals", "counters", "counters_down", "trees", "linked_lists", "linked_lists_in_place", "bytes_and_flags",
                                  "options_in_place", "parse_errors", "programs_1", "programs_2", "programs_3", "programs_4", "programs_5",
                                  "programs_6", "programs_7", "programs_8", "programs_9", "programs_10", "programs_11", "numbers_left_open"])
@pytest.mark.parametrize("target", ["java", "javascript", "python", "csharp"])
def test_everyday_rust(tmp_path, name, target):
    """Comparing, sorting and printing; lists, maps, sets and iterators. Each program prints what real Rust prints."""
    from compiler_pipeline import rust_java

    source = Path(__file__).resolve().parent / "fixtures" / "everyday" / f"{name}.rs"
    made = (rust_java.migrate([source], tmp_path / "out", compare=True, trusted=True) if target == "java"
            else composed.migrate([source], tmp_path / "out", source="rust", target=target, compare=True, trusted=True))
    assert made["comparison"]["matched"]


@pytest.mark.parametrize(("body", "said"), [
    ("let k: Vec<String> = m.keys().cloned().collect(); println!(\"{}\", k[0]);", "order of a map's keys"),   # whichever key comes first
    ("let mut k: Vec<String> = m.keys().cloned().collect(); println!(\"{}\", k[0]); k.sort();", "order of a map's keys"),   # read before it is sorted
    ("println!(\"{:?}\", m);", "order of a map's keys"),
    ("let s: HashSet<(i32, i32)> = [(1, 2), (3, 4)].into_iter().collect(); for p in &s { println!(\"{}\", p.0); }", "order of a map's keys"),
    ("let s: HashSet<i32> = [1, 2].into_iter().collect(); let v: Vec<i32> = s.into_iter().collect(); println!(\"{:?}\", v);", "order of a map's keys"),
])
def test_what_rust_leaves_open_is_refused(tmp_path, body, said):
    source = tmp_path / "main.rs"
    source.write_text('use std::collections::{HashMap, HashSet};\nfn main() { let mut m: HashMap<String, i32> = HashMap::new(); m.insert("b".to_string(), 2);\n'
                      f'  m.insert("a".to_string(), 1); println!("{{}}", m["a"]); {body} }}\n', encoding="utf-8")
    with pytest.raises(RouteError) as refused:
        composed.migrate([source], tmp_path / "out", source="rust", target="python")
    assert said in str(refused.value)


def test_a_length_that_is_read_before_a_call_changes_it():
    """``v.size() + add(v)`` reads the size first, whatever the source language is."""
    from universal_migrator.uir.pipeline import migrate_source

    java = """import java.util.*;
public class Main {
    static int put(List<Integer> v, int x) { v.add(x); return v.size(); }
    public static void main(String[] args) {
        List<Integer> v = new ArrayList<>();
        System.out.println(v.size() + " " + put(v, 4) + " " + v.size());
        int t = v.size() * 100 + put(v, 5);
        System.out.println(t);
    }
}
"""
    made = migrate_source(java, "java", "python")
    done = subprocess.run([sys.executable, "-c", getattr(made, "code", made)], capture_output=True, text=True, timeout=60)
    assert done.stdout.split("\n")[:2] == ["0 1 1", "102"]


def test_an_iterator_that_is_kept_is_refused(tmp_path):
    """``next`` would have to move it on."""
    source = tmp_path / "main.rs"
    source.write_text('fn main() { let mut it = "a b".split(\' \'); let a = it.next(); let b = it.next(); println!("{:?} {:?}", a, b); }\n', encoding="utf-8")
    with pytest.raises(RouteError, match="kept in a variable"):
        composed.migrate([source], tmp_path / "out", source="rust", target="python")
