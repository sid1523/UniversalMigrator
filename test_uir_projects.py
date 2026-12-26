"""End-to-end migration checks. Only execute the trusted fixtures in this module."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from migrator import translate_universal
from test_uir import _SOURCES, _run_c_or_cpp, _run_java, _run_python_code
from universal_migrator.uir.frontends.ecma import typescript_path
from universal_migrator.uir.check import check_target
from universal_migrator.uir.pipeline import LANGS, main, migrate_project, migrate_repository, migrate_source

JS = "function add_one(x) { return x + 1; }\nconsole.log(add_one(41));"
TS = "const add_one = (x: number): number => x + 1;\nconsole.log(add_one(41));"
NODE = shutil.which("node")
try:
    TSC = typescript_path().with_name("tsc.js")
except ValueError:
    TSC = None


def run(code, target, root):
    if target == "python":
        return _run_python_code(code, root)
    if target in ("c", "cpp"):
        return _run_c_or_cpp(code, root, is_cpp=target == "cpp")
    if target == "java":
        return _run_java(code, root)
    if target == "rust":
        source = root / "main.rs"
        source.write_text(code, encoding="utf-8")
        exe = root / ("app.exe" if os.name == "nt" else "app")
        cmd = ["rustc", "--edition=2021", str(source), "-o", str(exe)]
        program = [str(exe)]
    else:
        source = root / ("app.ts" if target == "typescript" else "app.mjs")
        source.write_text(code, encoding="utf-8")
        cmd = ([NODE, str(TSC), "--strict", "--target", "es2020", "--typeRoots", "./empty", "--skipLibCheck",
                "--module", "commonjs", str(source)] if target == "typescript" else None)
        program = [NODE, str(source.with_suffix(".js") if cmd else source)]
    if cmd:
        if target == "rust":
            from compiler_pipeline.native_tools import msvc_rust_env
            built = subprocess.run(cmd, env=msvc_rust_env(), capture_output=True, text=True, timeout=45)
        else:
            built = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
        if built.returncode:
            raise AssertionError(built.stdout + built.stderr)
    return subprocess.run(program, capture_output=True, text=True, timeout=10)


class ProjectTests(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.base = Path(td.name)
        self.root = self.base / "src"
        self.root.mkdir()

    def source(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def check(self, code, lang, expected):
        with TemporaryDirectory() as directory:
            result = run(code, lang, Path(directory))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, expected)

    def test_linked_python_package(self):
        self.source("units/__init__.py", "from .delta import calculate\n")
        self.source("units/delta.py", "from .core import f as helper\ndef calculate(x: int) -> int:\n    return helper(x) * 2\n")
        self.source("units/core.py", "def f(x: int) -> int:\n    return x + 11\nif __name__ == '__main__':\n    print(999)\n")
        self.source("other.py", "def f(x: int) -> int:\n    return x - 1\n")
        self.source("unused.py", "this is not valid python !\n")
        self.source("app.py", "from units import calculate as calc\nimport other as tools\n"
                    "def main() -> None:\n    print(calc(tools.f(11)))\nif __name__ == '__main__':\n    main()\n")
        report = self.base / "report.json"
        dest = self.base / "target"
        self.assertEqual(main([str(self.root), "--entry", "app.py", "-o", str(dest), "--to", "python",
                               "--report", str(report), "--check"]), 0)
        doc = json.loads(report.read_text())
        self.assertEqual(doc["check"]["status"], "passed")
        self.assertEqual(len(doc["source_files"]), 5)
        self.assertTrue(all("unused" not in f for f in doc["source_files"]))
        output = (dest / "migrated.py").read_bytes()
        self.assertEqual(doc["output_digest"], hashlib.sha256(output).hexdigest())
        self.check(output.decode(), "python", "42\n")
        for lang in LANGS:
            with self.subTest(target=lang):
                mod, code = migrate_project(self.root, "app.py", lang)
                self.assertEqual(len(mod.source_files), 5)
                self.assertIn("calculate", code)
                if lang == "javascript" and NODE:
                    self.check(code, lang, "42\n")

    def test_missing_cycle_and_unsafe_inputs(self):
        self.source("m.py", "import n\n")
        self.source("n.py", "import m\n")
        with self.assertRaisesRegex(ValueError, "cyclic"):
            migrate_project(self.root, "m.py", "rust")
        self.source("m.py", "from missing import nope\n")
        with self.assertRaisesRegex(ValueError, "unresolved import"):
            migrate_project(self.root, "m.py", "python")
        self.source("m.py", "print(missing(7))\n")
        with self.assertRaisesRegex(ValueError, "unresolved project function"):
            migrate_project(self.root, "m.py", "python")
        self.source("m.py", "def f(x: int) -> int:\n    return x\nprint(f())\n")
        with self.assertRaisesRegex(ValueError, "argument count"):
            migrate_project(self.root, "m.py", "javascript")
        with self.assertRaisesRegex(ValueError, "project-relative"):
            migrate_project(self.root, "../other.py", "python")
        with self.assertRaisesRegex(ValueError, "unresolved local include"):
            migrate_source('#include "absent.h"\nint f(void) { return 3; }', "c", "rust")
        for src in ("with db() as c:\n    print(c)", "x = {v for v in xs}", "async def f():\n    return 1",
                    "try:\n    f()\nexcept ValueError:\n    g()\nexcept TypeError:\n    h()"):
            with self.subTest(src=src), self.assertRaisesRegex(ValueError, "unsupported Python|unresolved function f"):
                migrate_source(src, "python", "java")

    def test_local_static_dependencies(self):
        cases = [
            ("Main.java", "package app; class Main { public static void main(String[] args) { System.out.println(Box.twice(20)); }}",
             "Box.java", "package app; class Box { static long inc(long x) {return x+1;} static long twice(long n) {return inc(n)*2;} }"),
            ("Program.cs", "using System; class Program { static void Main(string[] args) { Console.WriteLine(Box.Twice(21)); }}",
             "Box.cs", "class Box { public static long Twice(long n) {return n * 2;} }"),
            ("main.rs", 'mod helper; fn main() { println!("{}", helper::twice(21)); }',
             "helper.rs", "pub fn twice(n: i64) -> i64 { n * 2 }"),
            ("hello.c", '#include "box.h"\n#include <stdio.h>\nint main(void) { printf("%d\\n", twice(21)); return 0; }',
             "include/box.h", "int twice(int n) { return n * 2; }\n"),
            ("demo.cpp", '#include "box.hpp"\n#include <iostream>\nint main() { std::cout << twice(21) << "\\n"; return 0; }',
             "box.hpp", "inline int twice(int n) { return n * 2; }\n"),
        ]
        for name, src, dep, helper in cases:
            with self.subTest(entry=name):
                self.source(name, src)
                self.source(dep, helper)
                mod, code = migrate_project(self.root, name, "python")
                self.assertEqual(len(mod.source_files), 2)
                self.check(code, "python", "42\n")
        self.source("Box.java", "package wrong; class Box { static long twice(long x) { return x * 2; } }")
        with self.assertRaisesRegex(ValueError, "unexpected package"):
            migrate_project(self.root, "Main.java", "python")
        self.source("main.rs", 'mod missing; fn main() { println!("{}", missing::f()); }')
        with self.assertRaisesRegex(ValueError, "missing or ambiguous"):
            migrate_project(self.root, "main.rs", "python")

    def test_no_partial_artifacts(self):
        src = self.source("a.py", "print(42)\n")
        bad = self.source("b.py", "def f(:\n")
        out = self.base / "out"
        report = self.base / "report.json"
        report.write_bytes(b"keep")
        result = migrate_repository(self.root, out, "python", "rust", overwrite=True, report_path=report)
        self.assertEqual((result["migrated_files"], result["withheld_files"], result["failed_files"]), (0, 1, 1))
        self.assertFalse(out.exists())
        self.assertEqual(report.read_bytes(), b"keep")
        self.assertEqual(main([str(src), "--to", "python", "-o", str(src), "--force"]), 2)
        self.assertEqual(main([str(src), "--to", "rust", "-o", str(out), "--force", "--report", str(src)]), 2)
        self.assertEqual(src.read_text(), "print(42)\n")
        bad.write_text("print(1)")
        out.mkdir()
        (out / "a.rs").write_bytes(b"old")
        replace = os.replace

        def fail_report(temp, dest):
            if dest == report and not Path(temp).name.startswith(".umig-old-"):
                raise OSError("publish failed")
            replace(temp, dest)

        with patch("universal_migrator.uir.artifacts.os.replace", side_effect=fail_report):
            with self.assertRaisesRegex(OSError, "publish failed"):
                migrate_repository(self.root, out, "python", "rust", overwrite=True, report_path=report)
        self.assertEqual((out / "a.rs").read_bytes(), b"old")
        self.assertFalse((out / "b.rs").exists())
        self.assertEqual(report.read_bytes(), b"keep")
        self.assertFalse(list(self.base.rglob(".umig-*")))

    def test_early_library_slice_and_compiler_gate(self):
        file = self.source("lib.py", "import unused_external_module\nSCALE = 2\n"
                           "def times(n: int) -> int:\n    return n * SCALE\n"
                           "def run(n: int) -> int:\n    return times(n) + 1\n"
                           "def cli():\n    with unused_external_module.open():\n        pass\n")
        dest = self.base / "out.py"
        args = [str(file), "-o", str(dest), "--library", "--export", "run", "--to", "python", "--check"]
        self.assertEqual(main(args), 0)
        code = dest.read_text(encoding="utf-8")
        self.assertNotIn("def cli(", code)
        self.check(code + "\nprint(run(20))\n", "python", "41\n")
        with patch("compiler_pipeline.lir_emit.emit_lir", return_value="def broken(:"):
            self.assertEqual(main([*args, "--force"]), 2)
        self.assertEqual(dest.read_text(encoding="utf-8"), code)
        with patch("universal_migrator.uir.check.shutil.which", return_value=None):
            with self.assertRaisesRegex(ValueError, "requires"):
                check_target("int f(void);", "c")
        with self.assertRaisesRegex(ValueError, "missing export"):
            migrate_project(self.root, "lib.py", "python", exports=["unknown"], include_main=False)

    def test_preprocessor_and_mutation_failures(self):
        for condition in ("(", "1 @ 2", "1 +", "2 3"):
            with self.assertRaisesRegex(ValueError, "#if"):
                migrate_source(f"#if {condition}\nint s = 1;\n#endif", "c", "java")
        result = migrate_source("#if 0xffu == 255\nint f(void) { return 42; }\n#endif", "c", "python")
        self.assertIn("def f(", result)
        for target in ("rust", "cpp", "c"):
            with self.assertRaisesRegex(ValueError, "another name for"):
                migrate_source("xs = [1, 2]\nys = xs\nys.append(3)\nprint(len(xs))\n", "python", target)

    def test_python_behavior_across_compilers(self):
        src = (
            "def count(s: str) -> int:\n    return len(s)\n"
            "def select(default: int, um_default: int) -> int:\n    return default or um_default\n"
            "def main() -> None:\n"
            "    for i in range(5, 0, -2):\n"
            "        if i == 3:\n            continue\n"
            "        print(i)\n"
            "    else:\n        print(99)\n"
            "    while True:\n        break\n    else:\n        print(999)\n"
            "    print(count('\U0001f600a'))\n    print(select(0, 7))\n    print(2 and 3)\n"
            "    print(-7 // 3)\n    print(-7 % 3)\n"
            "if __name__ == '__main__':\n    main()\n"
        )
        expected = "5\n1\n99\n2\n7\n3\n-3\n2\n"
        self.check(src, "python", expected)
        tools = {"python": True, "javascript": NODE, "typescript": NODE and TSC, "c": shutil.which("gcc"),
                 "cpp": shutil.which("g++"), "rust": shutil.which("rustc"), "java": shutil.which("javac")}
        for target, installed in tools.items():
            with self.subTest(target=target):
                code = migrate_source(src, "python", target)
                if installed:
                    self.check(code, target, expected)

    def test_source_units_and_arithmetic(self):
        for lang, source, expected in (
            ("rust", 'fn main() { println!("{}", "é".len()); }', "2\n"),
            ("java", 'class Main { public static void main(String[] args) { System.out.println("\\ud83d\\ude00".length()); } }', "2\n"),
            ("python", "print(7 / 2)\nprint(-7 % 3)", "3.5\n2\n"),
            ("java", "class Main { public static void main(String[] args) { System.out.println(-9223372036854775807L / 3L); System.out.println(-7L % 3L); } }", "-3074457345618258602\n-1\n"),
        ):
            for opt in (True, False):
                with self.subTest(lang=lang, optimized=opt):
                    self.check(migrate_source(source, lang, "python", optimize=opt), "python", expected)

    def test_cli_arguments_and_defaults(self):
        src = ("import sys\n"
               "def add(x: int, y: int = 2) -> int:\n    return x + y\n"
               "if len(sys.argv) > 1:\n    print(add(int(sys.argv[-1])))\n")
        self.source("cli.py", src)
        for lang in ("python", "javascript", "rust", "c", "cpp", "java", "typescript"):
            with self.subTest(target=lang):
                mod, code = migrate_project(self.root, "cli.py", lang)
                self.assertTrue(mod.uses_cli)
                if lang == "python":
                    result = _run_python_code(code, self.base, args=["40"])
                    self.assertEqual((result.returncode, result.stdout), (0, "42\n"), result.stderr)
                if lang == "javascript" and NODE:
                    app = self.base / "cli.mjs"
                    app.write_text(code, encoding="utf-8")
                    result = subprocess.run([NODE, str(app), "40"], capture_output=True, text=True, timeout=10)
                    self.assertEqual((result.returncode, result.stdout), (0, "42\n"), result.stderr)

    @unittest.skipUnless(NODE and TSC, "requires Node and TypeScript")
    def test_ecma_project_and_directions(self):
        self.source("app.ts", "import {sum as total} from './ops.js'; console.log(total([5, 7, 30]));")
        self.source("ops.ts", "export function sum(values: number[]): number { let s = 0; for (const x of values) s += x; return s; }")
        for lang in ("python", "javascript", "typescript"):
            with self.subTest(target=lang):
                mod, code = migrate_project(self.root, "app.ts", lang)
                self.assertEqual(len(mod.source_files), 2)
                self.check(code, lang, "42\n")
        for lang, src in (("javascript", JS), ("typescript", TS)):
            for target in LANGS:
                with self.subTest(source=lang, target=target):
                    code = translate_universal(src, lang, target)
                    self.assertIn("add_one", code)
                    if target == "python":
                        self.check(code, target, "42\n")
        for lang, src in _SOURCES.items():
            with self.subTest(source=lang):
                self.check(translate_universal(src, lang, "javascript"), "javascript", "42\n")
        for invalid in ("while (", "async function fail() {}", "console.log(missing())", "function f() { return new Widget(); }"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                migrate_source(invalid, "javascript", "python")
