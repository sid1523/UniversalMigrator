"""One language table, one route dispatcher, registered report schemas, and the guards around them."""
from __future__ import annotations

import json
from pathlib import Path
import re

import pytest

from compiler_pipeline import ir_verify
from compiler_pipeline.routes import COMPILER_ROUTES, dispatch, route_oracle
from compiler_pipeline.routes.polish import _check_brace_function_safety
from repository_engine.engine import analyze
from universal_migrator import errors, languages
from universal_migrator.legacy import frontend
from universal_migrator.schemas import SCHEMAS
from universal_migrator.strangle_exec import _ROUTE_HANDLERS, execute_strangle_plan
from universal_migrator.strangle_plan import build_strangle_plan
from universal_migrator.uir.pipeline import EXT_BY_LANG, migrate_repository

ROOT = Path(__file__).resolve().parents[1]


def test_there_is_one_unsupported_error():
    assert frontend.Unsupported is errors.Unsupported


@pytest.mark.parametrize(("name", "lang"), [("a.C", "cpp"), ("a.c", "c"), ("A.PY", "python"), ("b.Cpp", "cpp"), ("x.TS", "typescript")])
def test_suffixes_match_in_any_case(name, lang):
    assert {k for k, v in languages.SOURCE_SUFFIXES.items() if languages.has_suffix(Path(name), v)} == {lang}
    assert languages.has_suffix(Path(name), EXT_BY_LANG[lang])


def test_every_registered_route_has_a_schema():
    assert {route.schema for route in COMPILER_ROUTES} <= set(SCHEMAS)


def test_every_emitted_schema_literal_is_registered():
    names = set()
    for folder in ("compiler_pipeline", "universal_migrator", "repository_engine"):
        for path in (ROOT / folder).rglob("*.py"):
            if "py_direct" not in path.parts:
                names |= set(re.findall(r'(?:"schema": |SCHEMA = )"([a-z0-9-]+-v\d+)"', path.read_text(encoding="utf-8")))
    assert names - set(SCHEMAS) <= {"umig-handoff-library-mapping-v1", "strangle-plan-v1"}


def test_dispatcher_passes_each_route_only_what_it_takes(monkeypatch):
    calls = {}

    class Module:
        def __init__(self, name):
            self.name = name

        def migrate(self, sources, out_dir, **options):
            calls[self.name] = options
            return {"status": "generated"}

    monkeypatch.setattr(dispatch.importlib, "import_module", Module)
    for route in COMPILER_ROUTES:
        if route.module != "compiler_pipeline.java_csharp":
            dispatch.invoke_route(route, [], Path("out"), library=True)
    assert set(calls["compiler_pipeline.ts_python"]) == {"compare", "trusted"}
    assert set(calls["compiler_pipeline.java_python"]) == {"compare_runs", "trusted"}
    assert calls["compiler_pipeline.cpp_csharp"]["library"] is True
    assert "library" not in calls["compiler_pipeline.rust_c"]


def test_strangler_handlers_are_registered_routes_or_bridges():
    routes = {(route.source, route.target) for route in COMPILER_ROUTES}
    assert set(_ROUTE_HANDLERS) - routes <= {("csharp", "python"), ("python", "rust")}


def _npm_project(root: Path) -> None:
    (root / "src").mkdir(parents=True)
    (root / "package.json").write_text(json.dumps({"name": "tiny", "version": "1.0.0", "dependencies": {"left-pad": "^1"}}), encoding="utf-8")
    (root / "src/sum.ts").write_text("export function sum(a: number, b: number): number { return a + b; }\nconsole.log(sum(2, 3));\n", encoding="utf-8")
    (root / "src/sum.test.ts").write_text("import { sum } from './sum';\n", encoding="utf-8")


def test_npm_project_is_a_strangler_step(tmp_path):
    _npm_project(tmp_path / "repo")
    graph = analyze(tmp_path / "repo")
    assert {n["name"] for n in graph.nodes.values() if n.get("ecosystem") == "npm"} == {"left-pad"}
    steps = build_strangle_plan(tmp_path / "repo", target_language="python")["steps"]
    assert [(s["source_languages"], s["route_available"]) for s in steps] == [(["typescript"], True)]


@pytest.mark.parametrize("where", ["repo", "repo/out", "."])
def test_strangler_does_not_write_into_the_repository(tmp_path, where):
    _npm_project(tmp_path / "repo")
    before = sorted(tmp_path.rglob("*"))
    with pytest.raises(ValueError, match="overlap"):
        execute_strangle_plan(tmp_path / "repo", tmp_path / where, target_language="python")
    assert sorted(tmp_path.rglob("*")) == before


def test_strangler_keeps_an_output_that_has_files(tmp_path):
    _npm_project(tmp_path / "repo")
    (tmp_path / "out").mkdir()
    (tmp_path / "out/keep.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(ValueError, match="already has files"):
        execute_strangle_plan(tmp_path / "repo", tmp_path / "out", target_language="python")


def test_repository_report_is_written_when_a_file_fails(tmp_path):
    source = tmp_path / "in"
    source.mkdir()
    (source / "good.py").write_text("def f(a: int) -> int:\n    return a\n", encoding="utf-8")
    (source / "bad.py").write_text("def (\n", encoding="utf-8")
    report = tmp_path / "report.json"
    result = migrate_repository(source, tmp_path / "out", "python", "java", report_path=report)
    assert (result["migrated_files"], result["failed_files"]) == (0, 1)
    assert json.loads(report.read_text(encoding="utf-8"))["failed_files"] == 1
    assert not list((tmp_path / "out").rglob("*.java"))


@pytest.mark.parametrize(("kind", "value", "fails"), [("i32", 2**31 - 1, True), ("i64", 2**31 - 1, False), ("u32", 2**32 - 1, True), ("i8", 127, True)])
def test_overflow_check_uses_the_width_of_the_operation(kind, value, fails):
    check = ir_verify._decode_overflow_check("a", "b", {"operator": "add", "int_kind": kind})
    if fails:
        with pytest.raises(ir_verify._EvalTrap):
            check({"a": value, "b": 1})
    else:
        check({"a": value, "b": 1})


def test_an_accidental_value_error_is_not_a_refusal():
    def caught(action):
        try:
            action()
        except ValueError as exc:
            return exc

    def refuse():
        raise ValueError("unsupported")

    assert route_oracle._is_accidental(caught(lambda: int("x")))
    assert not route_oracle._is_accidental(caught(refuse))


@pytest.mark.parametrize(("candidate", "gate"), [
    ("public static int g(int a) { return a; }", "signature"),
    ("public static long f(int a) { return a; }", "signature"),
    ("public static int f(int b) { return b; }", "signature"),
    ("public static int f(int a)\n{\n    return a; // same\n}", ""),
])
def test_brace_polish_keeps_the_declaration(candidate, gate):
    ok, found, _ = _check_brace_function_safety("public static int f(int a) { return a; }", candidate, "java")
    assert (ok, found) == (not gate, gate)


