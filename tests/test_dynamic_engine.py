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


def same_as_the_source(tmp_path, target: str, sources, entry: Path) -> None:
    report = dynamic.migrate(sources, tmp_path / "out", target=target, entry=entry, compare=True, trusted=True)
    assert report["comparison"]["matched"]


@pytest.mark.parametrize("target", ["c", "cpp", "rust", "csharp"])
def test_javascript_program_for_the_runtime_behaves_the_same(tmp_path, target):
    """numbers, strings, objects, promises, deep recursion and more, as one program: see fixtures/dynamic/runtime/all.js."""
    need(target)
    same_as_the_source(tmp_path, target, [*sorted((FIXTURES / "runtime").glob("*.js")), FIXTURES / "features.js", FIXTURES / "finally.js"], FIXTURES / "runtime" / "all.js")


@pytest.mark.parametrize("target", ["c", "cpp", "rust", "csharp"])
def test_python_program_for_the_runtime_behaves_the_same(tmp_path, target):
    need(target)
    same_as_the_source(tmp_path, target, sorted((FIXTURES / "runtime").glob("*.py")), FIXTURES / "runtime" / "all.py")


@pytest.mark.parametrize("target", ["c", "cpp", "rust", "csharp"])
def test_java_program_for_the_runtime_behaves_the_same(tmp_path, target):
    need("java")
    need(target)
    same_as_the_source(tmp_path, target, [FIXTURES / "runtime" / "Low.java"], FIXTURES / "runtime" / "Low.java")


@pytest.mark.parametrize("name", ["features.py", "library.py", "Features.java", "More.java", "Bank.java", "Maps.java", "Tricky.java"])
def test_older_programs_behave_the_same_in_c(tmp_path, name):
    need("java")
    need("c")
    same_as_the_source(tmp_path, "c", [FIXTURES / name], FIXTURES / name)


def test_comparison_sees_a_runtime_that_is_wrong(tmp_path, monkeypatch):
    need("c")
    (tmp_path / "main.js").write_text("console.log(6 << 3);\n", encoding="utf-8")
    build = dynamic.build_output

    def break_and_build(target, out, **options):
        runtime = out / "js_runtime.c"
        text = runtime.read_text(encoding="utf-8")
        assert text.count("Val js_shl(Val a, Val b) {") == 1
        runtime.write_text(text.replace("Val js_shl(Val a, Val b) {", "Val js_shl(Val a, Val b) { return js_num(47);"), encoding="utf-8")
        return build(target, out, **options)

    monkeypatch.setattr(dynamic, "build_output", break_and_build)
    with pytest.raises(RouteError, match="line 1 of standard output: '48' became '47'"):
        dynamic.migrate([tmp_path / "main.js"], tmp_path / "out", target="c", compare=True, trusted=True)


@pytest.mark.parametrize("last", ["throw new RangeError('late');", "Promise.reject(new Error('lost'));", "throw { a: 1 };", "console.error('Uncaught x'); throw 5;"])
def test_javascript_that_ends_with_an_error_can_be_compared(tmp_path, last):
    (tmp_path / "main.js").write_text(f"console.log('before');\n{last}\n", encoding="utf-8")
    report = dynamic.migrate([tmp_path / "main.js"], tmp_path / "out", target="python", compare=True, trusted=True)
    assert report["comparison"]["matched"]


def test_the_error_itself_is_still_compared():
    node = b"C:\\a b\\m.js:1\r\nthrow new Error('x')\r\n^\r\n\r\nError: x\r\n    at m.js:1:7\r\n\r\nNode.js v22.16.0\r\n"
    assert dynamic._without_node_place(node) == dynamic._without_node_place(b"Uncaught Error: x\n    at <anonymous>\n") == b"Error: x\n"
    assert dynamic._without_node_place(node) != dynamic._without_node_place(b"Uncaught Error: y\n    at <anonymous>\n")
    assert dynamic._without_node_place(b"warning\n" + node) == b"warning\nError: x\n"


def test_kept_objects_do_not_hide_a_changed_header(tmp_path, monkeypatch):
    need("c")
    monkeypatch.setenv("UMIG_CACHE", str(tmp_path / "cache"))

    def built(name, value):
        out = tmp_path / name
        out.mkdir()
        (out / "js_runtime.h").write_text(f"#define VALUE {value}\n", encoding="utf-8")
        (out / "js_runtime.c").write_text('#include "js_runtime.h"\nint value(void) { return VALUE; }\n', encoding="utf-8")
        (out / "main.c").write_text("int value(void);\nint main(void) { return value(); }\n", encoding="utf-8")
        return run(dynamic.build_output("c", out, library=False))[0]

    assert [built("a", 3), built("b", 3), built("c", 4)] == [3, 3, 4]
    assert len(list((tmp_path / "cache" / "dynamic" / "objects").iterdir())) == 2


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


def test_rust_program_that_panics_does_not_succeed(tmp_path):
    need("rust")
    (tmp_path / "main.js").write_text("console.log('started');\n", encoding="utf-8")
    dynamic.migrate([tmp_path / "main.js"], tmp_path / "out", target="rust")
    main = tmp_path / "out" / "src" / "main.rs"
    text = main.read_text(encoding="utf-8")
    assert text.count("        js::run(") == 1
    main.write_text(text.replace("        js::run(", '        if std::env::args().count() > 1 { panic!("broken runtime"); }\n        js::run('), encoding="utf-8")
    built = subprocess.run(["cargo", "build", "--offline", "--quiet"], cwd=tmp_path / "out", capture_output=True, timeout=600)
    assert built.returncode == 0, built.stderr.decode("utf-8", "replace")[-2000:]
    program = next(p for p in (tmp_path / "out" / "target" / "debug").iterdir() if p.stem == "migrated" and p.suffix in ("", ".exe"))
    assert run([program]) == (0, "started\n")
    assert run([program, "panic"])[0] == 101


def test_python_names_do_not_hide_what_the_output_uses(tmp_path):
    """A local variable `m` hid the module object `m`, and every global with it."""
    src = tmp_path / "app.py"
    src.write_text("def g(x):\n    return x + 1\n\ndef f(xs, exports=1, require=2):\n    t = 0\n    for m in xs:\n        t += g(m)\n    return t + exports + require, sorted(locals())\n\n"
                   "def h(m):\n    return [g(m) for m in m], (lambda m: g(m))(5), g(m[0])\n\nclass C:\n    m = 3\n    def n(self, m=4):\n        return g(m) + self.m\n\n"
                   "m = 7\nprint(f([1, 2]), h([1, 2]), C().n(), C().n(m=1), C.m, m, g(m))\n", encoding="utf-8")
    dynamic.migrate([src], tmp_path / "out", target="javascript", compare=True, trusted=True)


def test_python_shows_the_characters_that_python_does_not_print(tmp_path):
    src = tmp_path / "app.py"
    src.write_text("text = 'a\\u3000\\xa0\\xad\\x85\\u2003\\u200b\\u2028\\u0378\\ue000\\ufeff\\U0001f600\\U000e0001\\U00100000\\u00e9\\u65e5 '\nprint(repr(text), [text], ascii(text))\n"
                   "print([c.isprintable() for c in text], ''.isprintable(), 'a b'.isprintable())\n", encoding="utf-8")
    dynamic.migrate([src], tmp_path / "out", target="javascript", compare=True, trusted=True)


def test_java_patterns_match_whole_characters(tmp_path):
    need("java")
    same_as_the_source(tmp_path, "javascript", [FIXTURES / "Wide.java"], FIXTURES / "Wide.java")


@pytest.mark.parametrize("target", ["java", "csharp", "python", "c", "cpp", "rust"])
def test_the_functions_of_math_are_those_of_v8(tmp_path, target):
    """To the last digit: C libraries differ from each other."""
    need(target)
    expected = (FIXTURES / "maths.txt").read_text(encoding="utf-8")
    if subprocess.run(["node", "-p", "process.arch"], capture_output=True, text=True, check=True).stdout.strip() == "x64":
        assert run(["node", FIXTURES / "maths.js"]) == (0, expected)
    # Node for ARM is built with fused multiply-add, which changes last digits; the output follows the one for x64 everywhere.
    dynamic.migrate([FIXTURES / "maths.js"], tmp_path / "out", target=target, build=False)
    program = dynamic.build_output(target, tmp_path / "out", library=False)
    assert run(program, cwd=tmp_path / "out") == (0, expected)


@pytest.mark.parametrize("target", ["c", "csharp"])
def test_the_case_of_every_letter(tmp_path, target):
    """These runtimes have the tables of Unicode 16; Java, Python and Rust know the letters of their own version."""
    need(target)
    expected = (FIXTURES / "letters.txt").read_text(encoding="utf-8")
    if subprocess.run(["node", "-p", "process.versions.unicode"], capture_output=True, text=True, check=True).stdout.strip() == "16.0":
        assert run(["node", FIXTURES / "letters.js"]) == (0, expected)
    # A Node.js of another version knows other letters; the output follows the recorded ones everywhere.
    dynamic.migrate([FIXTURES / "letters.js"], tmp_path / "out", target=target, build=False)
    program = dynamic.build_output(target, tmp_path / "out", library=False)
    assert run(program, cwd=tmp_path / "out") == (0, expected)


@pytest.mark.parametrize("name", ["patterns.js", "listed.js"])
@pytest.mark.parametrize("target", ["c", "csharp", "java", "python", "rust"])
def test_what_the_migration_of_node_semver_found(tmp_path, target, name):
    """Random patterns against random texts, and classes and functions as values."""
    need(target)
    same_as_the_source(tmp_path, target, [FIXTURES / name], FIXTURES / name)


def test_a_pattern_stays_quick_on_a_long_text(tmp_path):
    """A pattern of node-semver on a long run of blanks: each start must not read the whole run again."""
    need("java")
    source = tmp_path / "long.js"
    source.write_text(r'const s = " ".repeat(100000); console.log((s + "1.2.3").replace(/(\s*)([<>]?=?)\s*(\d+\.\d+)/g, "$1$2$3").length, /^(a|b)$|^$/.test(s), s.replace(/\s+$/, "").length);', encoding="utf-8")
    same_as_the_source(tmp_path, "java", [source], source)


def test_the_cube_root_of_a_java_program_is_that_of_java(tmp_path):
    need("java")
    same_as_the_source(tmp_path, "javascript", [FIXTURES / "Cube.java"], FIXTURES / "Cube.java")


def test_a_python_program_keeps_the_functions_of_the_c_library(tmp_path):
    source = tmp_path / "m.py"
    source.write_text("import math\nprint(math.sin(1.0))\n", encoding="utf-8")
    for target, name, line in (("c", "js_runtime.c", "#define SYSTEM_MATH 1"), ("rust", "src/js.rs", "SYSTEM_MATH: bool = true"), ("java", "Js.java", "SYSTEM_MATH = true"), ("csharp", "Js.cs", "SYSTEM_MATH = true")):
        dynamic.migrate([source], tmp_path / target, target=target, build=False)
        assert line in (tmp_path / target / name).read_text(encoding="utf-8")


def test_the_generated_maths_is_up_to_date():
    assert subprocess.run([sys.executable, str(Path(__file__).parent.parent / "ci" / "make_math.py"), "--check"], check=False).returncode == 0


@pytest.mark.parametrize("name", ["features.js", "finally.js", "maths.js", "Features.java", "More.java", "Maps.java", "Tricky.java"])
def test_python_output_runs_with_the_runtime_of_the_repository(tmp_path, name):
    """The output holds a copy of the runtime; here the file itself runs, so that its lines are measured."""
    dynamic.migrate([FIXTURES / name], tmp_path / "out", target="python", entry=FIXTURES / name)
    here = Path(dynamic.__file__).parent / "runtime"
    start = "import sys, runpy; sys.path.insert(0, sys.argv[1]); import js_runtime; sys.path.insert(0, sys.argv[2]); sys.argv = [sys.argv[2] + '/main.py']; runpy.run_path(sys.argv[0], run_name='__main__')"
    assert run([sys.executable, "-c", start, here, tmp_path / "out"]) == run([sys.executable, tmp_path / "out" / "main.py"])
