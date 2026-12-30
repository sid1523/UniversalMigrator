"""The dynamic engine: JavaScript, TypeScript and Python to the other languages, checked by running both programs."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from compiler_pipeline import dynamic
from compiler_pipeline.routes import get_route
from compiler_pipeline.routes.contract import RouteError
from compiler_pipeline.routes.dispatch import invoke_route

FIXTURES = Path(__file__).parent / "fixtures" / "dynamic"
TOOLS = {"java": ("javac",), "csharp": ("dotnet",), "c": ("gcc",), "cpp": ("g++",), "rust": ("cargo",), "python": ()}

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def need(target: str) -> None:
    for tool in TOOLS[target]:
        if not shutil.which(tool):
            pytest.skip(f"needs {tool}")


def run(argv, **options):
    env = dict(os.environ, PYTHONUTF8="1")
    done = subprocess.run([str(a) for a in argv], capture_output=True, timeout=120, env=env, **options)
    return done.returncode, done.stdout.replace(b"\r\n", b"\n").decode("utf-8")


@pytest.mark.parametrize("name", ["features.py", "library.py"])
def test_python_to_javascript_behaves_the_same(tmp_path, name):
    report = dynamic.migrate([FIXTURES / name], tmp_path / "out", target="javascript", compare=True, trusted=True)
    assert report["comparison"]["matched"]


@pytest.mark.parametrize("target", ["java", "csharp", "python"])
def test_javascript_program_behaves_the_same(tmp_path, target):
    need(target)
    report = dynamic.migrate([FIXTURES / "features.js"], tmp_path / "out", target=target, compare=True, trusted=True)
    assert report["comparison"]["matched"]


@pytest.mark.parametrize("target", ["java", "csharp"])
def test_python_program_behaves_the_same(tmp_path, target):
    need(target)
    report = dynamic.migrate([FIXTURES / "features.py"], tmp_path / "out", target=target, compare=True, trusted=True)
    assert report["comparison"]["matched"]


@pytest.mark.parametrize("target", ["c", "cpp"])
def test_javascript_library_compiles(tmp_path, target):
    need(target)
    report = dynamic.migrate([FIXTURES / "features.js"], tmp_path / "out", target=target, library=True)
    assert report["status"] == "compiled"


@pytest.mark.parametrize("source,target", [("features.js", "rust"), ("features.js", "c"), ("features.py", "cpp"), ("features.py", "python3"), ("features.py", "java")])
def test_output_is_the_same_every_time(tmp_path, source, target):
    if target == "python3":
        source, target = "features.js", "python"
    a, b = tmp_path / "a", tmp_path / "b"
    for out in (a, b):
        dynamic.migrate([FIXTURES / source], out, target=target, build=False)
    files = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
    assert files == sorted(p.relative_to(b) for p in b.rglob("*") if p.is_file())
    assert all((a / f).read_bytes() == (b / f).read_bytes() for f in files)


def test_types_are_erased_and_added(tmp_path):
    src = tmp_path / "shape.ts"
    src.write_text("export interface P { x: number }\nexport const f = (p: P): number => p.x + 1;\nconsole.log(f({ x: 2 }));\n", encoding="utf-8")
    dynamic.migrate([src], tmp_path / "js", target="javascript")
    js = tmp_path / "js" / "shape.js"
    assert "interface" not in js.read_text(encoding="utf-8")
    assert run(["node", js]) == (0, "3\n")
    dynamic.migrate([js], tmp_path / "ts", target="typescript")
    assert [p.stem for p in (tmp_path / "ts").glob("*.*ts")] == ["shape"]


def test_a_module_that_is_not_there_stops_the_program_when_used(tmp_path):
    src = tmp_path / "app.py"
    src.write_text("import nowhere\nprint('before')\nnowhere.go()\nprint('after')\n", encoding="utf-8")
    dynamic.migrate([src], tmp_path / "out", target="javascript")
    assert run(["node", tmp_path / "out" / "main_.js"]) == (70, "before\n")


def test_a_file_that_does_not_parse_stops_only_its_importers(tmp_path):
    (tmp_path / "bad.py").write_text("x = 01\n", encoding="utf-8")
    src = tmp_path / "app.py"
    src.write_text("try:\n    import bad\nexcept SyntaxError as e:\n    print('caught')\n", encoding="utf-8")
    report = dynamic.migrate([src, tmp_path / "bad.py"], tmp_path / "out", target="javascript")
    assert "bad" in report["traps"]
    assert run(["node", tmp_path / "out" / "main_.js"]) == run([sys.executable, src]) == (0, "caught\n")
    with pytest.raises(RouteError):
        dynamic.migrate([tmp_path / "bad.py"], tmp_path / "out2", target="javascript")


def test_the_engine_takes_over_what_a_typed_route_refuses(tmp_path):
    src = tmp_path / "app.py"
    src.write_text("def f(*a, **k):\n    return a, k\n\nprint(f(1, 'x', z=[2.5]))\n", encoding="utf-8")
    report = invoke_route(get_route("python", "javascript"), [src], tmp_path / "out")
    assert report["schema"] == dynamic.SCHEMA and report["fallback_from"]["reason"]
    assert run(["node", tmp_path / "out" / "main_.js"]) == run([sys.executable, src])


def test_comparison_needs_trust(tmp_path):
    with pytest.raises(RouteError):
        dynamic.migrate([FIXTURES / "features.py"], tmp_path / "out", target="javascript", compare=True)
