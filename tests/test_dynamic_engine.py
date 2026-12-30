"""The dynamic engine: JavaScript, TypeScript, Python and Java to the other languages, checked by running both programs."""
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


@pytest.mark.parametrize("target", ["java", "csharp", "python"])
def test_leaving_a_finally_block(tmp_path, target):
    need(target)
    report = dynamic.migrate([FIXTURES / "finally.js"], tmp_path / "out", target=target, compare=True, trusted=True)
    assert report["comparison"]["matched"]


@pytest.mark.parametrize("target", ["java", "csharp"])
def test_python_program_behaves_the_same(tmp_path, target):
    need(target)
    report = dynamic.migrate([FIXTURES / "features.py"], tmp_path / "out", target=target, compare=True, trusted=True)
    assert report["comparison"]["matched"]


@pytest.mark.parametrize("name", ["Features.java", "More.java", "Bank.java", "Maps.java", "Tricky.java"])
def test_java_to_javascript_behaves_the_same(tmp_path, name):
    need("java")
    report = dynamic.migrate([FIXTURES / name], tmp_path / "out", target="javascript", compare=True, trusted=True)
    assert report["comparison"]["matched"]


@pytest.mark.parametrize("target", ["csharp", "python"])
def test_java_program_behaves_the_same(tmp_path, target):
    need("java")
    need(target)
    report = dynamic.migrate([FIXTURES / "Features.java"], tmp_path / "out", target=target, compare=True, trusted=True)
    assert report["comparison"]["matched"]


JAVA_WITH_A_MISSING_PACKAGE = """package app;
import org.gone.Client;
public class Main {
    static Client client;
    static int twice(int n) { return n * 2; }
    public static void main(String[] args) {
        System.out.println(twice(21));
        client = new Client("x");
        System.out.println("not reached");
    }
}
"""


def test_a_java_package_that_is_not_there_stops_the_program_when_used(tmp_path):
    need("java")
    (tmp_path / "Main.java").write_text(JAVA_WITH_A_MISSING_PACKAGE, encoding="utf-8")
    report = dynamic.migrate([tmp_path / "Main.java"], tmp_path / "out", target="javascript")
    assert "Client" in " ".join(report["traps"])
    assert run([shutil.which("node"), tmp_path / "out" / "main_.js"]) == (70, "42\n")


def test_java_that_does_not_parse_is_refused(tmp_path):
    need("java")
    (tmp_path / "Bad.java").write_text("class Bad { void f( { } }", encoding="utf-8")
    with pytest.raises(RouteError):
        dynamic.migrate([tmp_path / "Bad.java"], tmp_path / "out", target="javascript", library=True)


@pytest.mark.parametrize("target", ["python", "csharp"])
def test_a_typed_java_route_hands_over_what_it_refuses(tmp_path, target):
    need("java")
    (tmp_path / "Main.java").write_text(JAVA_WITH_A_MISSING_PACKAGE, encoding="utf-8")
    report = invoke_route(get_route("java", target), [tmp_path / "Main.java"], tmp_path / "out", build=False, library=True)
    assert report["fallback_from"]["route"] == f"java-{target}"


def test_python_files_whose_names_differ_only_by_case(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("from . import config\nfrom .config import Config\n", encoding="utf-8")
    (tmp_path / "pkg" / "config.py").write_text("class Config:\n    a = 1\nfrom . import _config\n", encoding="utf-8")
    (tmp_path / "pkg" / "_config.py").write_text("b = 2\n", encoding="utf-8")
    (tmp_path / "main.py").write_text("import pkg\nprint(pkg.Config.a, pkg.config._config.b)\n", encoding="utf-8")
    report = dynamic.migrate([tmp_path / "main.py"], tmp_path / "out", target="javascript", compare=True, trusted=True)
    assert report["comparison"]["matched"]
    names = [n.lower() for n in report["files"]]
    assert len(names) == len(set(names))


def test_the_version_of_a_jvm_that_names_its_options_first():
    from compiler_pipeline.routes.javac_toolchain import _version_line

    assert _version_line('Picked up JAVA_TOOL_OPTIONS: -Xmx1g\nopenjdk version "17.0.1"\n') == 'openjdk version "17.0.1"'


@pytest.mark.parametrize("target", ["c", "cpp"])
def test_javascript_library_compiles(tmp_path, target):
    need(target)
    report = dynamic.migrate([FIXTURES / "features.js"], tmp_path / "out", target=target, library=True)
    assert report["status"] == "compiled"


@pytest.mark.parametrize("source,target", [("features.js", "rust"), ("features.js", "c"), ("features.py", "cpp"), ("features.py", "python3"), ("features.py", "java"), ("Features.java", "csharp")])
def test_output_is_the_same_every_time(tmp_path, source, target):
    if target == "python3":
        source, target = "features.js", "python"
    a, b = tmp_path / "a", tmp_path / "b"
    for out in (a, b):
        dynamic.migrate([FIXTURES / source], out, target=target, build=False)
    files = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
    assert files == sorted(p.relative_to(b) for p in b.rglob("*") if p.is_file())
    assert all((a / f).read_bytes() == (b / f).read_bytes() for f in files)


def test_the_cache_of_compiled_runtimes_does_not_change_the_output(tmp_path, monkeypatch):
    monkeypatch.setenv("UMIG_CACHE", str(tmp_path / "cache"))
    texts = []
    for i in range(2):  # the first run fills the cache
        out = tmp_path / str(i)
        dynamic.migrate([FIXTURES / "library.py"], out, target="java", library=True, build=False)
        texts.append({p.name: p.read_bytes() for p in out.iterdir() if p.name != "report.json"})
    assert any((tmp_path / "cache" / "dynamic" / "lowered").iterdir())
    assert texts[0] == texts[1]


def test_octal_escapes_and_numbers_of_old_javascript(tmp_path):
    source = tmp_path / "old.js"
    source.write_text(r"""console.log("\101\0\60\x41\\101".length, "\033[1m".charCodeAt(0), 017, 010 + 1, "\7".charCodeAt(0), "\0");""" + "\n", encoding="utf-8")
    node = shutil.which("node")
    expected = run([node, source])
    dynamic.migrate([source], tmp_path / "py", target="python", compare=True, trusted=True)
    dynamic.migrate([source], tmp_path / "ts", target="typescript")
    out = next((tmp_path / "ts").glob("old.*ts"))
    dynamic.migrate([out], tmp_path / "js", target="javascript")
    assert run([node, next((tmp_path / "js").glob("old.*js"))]) == expected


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
