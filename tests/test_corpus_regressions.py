"""Small, offline reproductions of failures in the pinned repository runs."""
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from universal_migrator.legacy import discover
from test_uir import _run_c_or_cpp, _run_python_code
from universal_migrator.uir.frontends import parse_to_uir
from universal_migrator.uir.frontends.c_preproc import CPreprocessor
from universal_migrator.uir.pipeline import _repo_include_dirs, migrate_source


class CorpusRegressions(unittest.TestCase):
    def test_csharp_array_defaults_preserve_runtime_types(self):
        source = """class X {
            static bool Flag() { var a = new bool[3]; return a[1]; }
            static string Text() { var a = new string[2]; return a[0]; }
            static double Number() { var a = new double[1]; return a[0]; }
        }"""
        code = migrate_source(source, "csharp", "python")
        with TemporaryDirectory() as tmp:
            result = _run_python_code(code + "\nprint(Flag(), Text(), Number())\n", Path(tmp))
            self.assertEqual(result.stdout.strip(), "False None 0.0", result.stderr)

    def test_string_length_uses_utf16_units(self):
        code = migrate_source("class X { static int F(string s) { return s.Length; } }", "csharp", "python")
        with TemporaryDirectory() as tmp:
            result = _run_python_code(code + "\nprint(F('a\\U0001f680'))\n", Path(tmp))
            self.assertEqual(result.stdout.strip(), "3", result.stderr)

    def test_nested_compat_headers_require_explicit_search_path(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            compat = root / "include" / "compat"
            compat.mkdir(parents=True)
            shim = compat / "stdint.h"
            shim.write_text("#error incompatible compiler")
            dirs = _repo_include_dirs(root, [shim], None)
            CPreprocessor(include_dirs=dirs).process("#include <stdint.h>")
            dirs = _repo_include_dirs(root, [shim], [compat])
            with self.assertRaisesRegex(ValueError, "incompatible compiler"):
                CPreprocessor(include_dirs=dirs).process("#include <stdint.h>")

    def test_tuple_array_size_is_not_an_index(self):
        source = "class X { static int F() { var a = new (bool, int)[3]; return a.Length; } }"
        code = migrate_source(source, "csharp", "python")
        with TemporaryDirectory() as tmp:
            result = _run_python_code(code + "\nprint(F())\n", Path(tmp))
            self.assertEqual(result.stdout.strip(), "3", result.stderr)

    def test_compact_directives_and_bounded_header_probe(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "src"
            nested = root / "detail"
            nested.mkdir(parents=True)
            (root / "config.h").write_text("#pragma once\n#define VALUE 9\n")
            (root.parent / "outside.h").write_text("#error outside")
            current = nested / "x.cpp"
            pp = CPreprocessor(include_dirs=[root], is_cpp=True)
            source = '''#if(__has_include("../config.h") && !__has_include("../../outside.h"))
#include"../config.h"
#if(SIZE_MAX > 0xffffffff && !__has_cpp_attribute(vendor::extension))
int/**/x = VALUE;
#endif
#else
#error wrong branch
#endif'''
            self.assertIn("int x = 9;", pp.process(source, current))
            with self.assertRaisesRegex(ValueError, "unresolved local include"):
                pp.process('#include "../../outside.h"', current)

    def test_header_cache_does_not_share_macro_environment(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "opts.h").write_text("#if(ON)\n#define RESULT 1\n#else\n#define RESULT 2\n#endif")
            for flag, expected in [(1, "1"), (0, "2")]:
                pp = CPreprocessor(include_dirs=[root], defines={"ON": str(flag)}, emit_includes=False)
                self.assertEqual(pp.process('#include "opts.h"\nRESULT').strip(), expected)

    def test_java_block_exit_preserves_fallthrough(self):
        source = "class X { static int f(int x) { done: { if (x > 0) break done; x = 7; } return x; }}"
        code = migrate_source(source, "java", "python")
        with TemporaryDirectory() as tmp:
            result = _run_python_code(code + "\nprint(f(1), f(0))\n", Path(tmp))
            self.assertEqual(result.stdout.strip(), "1 7", result.stderr)
        with self.assertRaisesRegex(ValueError, "nested transfer"):
            migrate_source(source.replace("if (", "while ("), "java", "python")

    def test_math_binding_respects_sibling_class(self):
        source = "class X { static int f(int x) { return Math.addExact(x, 1); }}"
        with TemporaryDirectory() as tmp:
            current = Path(tmp) / "X.java"
            with self.assertRaisesRegex(ValueError, "checked overflow"):
                parse_to_uir(source, "java", current_file=current)
            current.with_name("Math.java").write_text("class Math {}")
            parse_to_uir(source, "java", current_file=current)
            with self.assertRaisesRegex(ValueError, "checked overflow"):
                parse_to_uir("import java.lang.Math; " + source, "java", current_file=current)

    @unittest.skipUnless(shutil.which("g++"), "requires g++")
    def test_cpp_cli_file_size_loop_and_error_status(self):
        code = migrate_source('''import os as files
import sys
if len(sys.argv) == 1:
    sys.exit("missing input")
items: list[int] = []
for i in range(files.path.getsize(sys.argv[1])):
    items.append(i)
print(items[2])
''', "python", "cpp")
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "input"
            path.write_bytes(b"abc")
            run = _run_c_or_cpp(code, path.parent, is_cpp=True, args=[str(path)])
            self.assertEqual(run.stdout.strip(), "2", run.stderr)
            run = _run_c_or_cpp(code, path.parent, is_cpp=True)
            self.assertEqual((run.returncode, run.stderr), (1, "missing input\n"))

    def test_discovery_skips_graph_only_without_possible_native_entry(self):
        with TemporaryDirectory() as tmp, patch.object(discover, "analyze") as analyze:
            root = Path(tmp)
            path = Path("app.cs")
            paths = [(path, "csharp")]
            (root / path).write_text("class App { /* static void Main() {} */ }")
            self.assertEqual(discover._production_scope(root, paths, "csharp", None), paths)
            analyze.assert_not_called()
            (root / path).write_text("class App { static void Main() {} }")
            discover._production_scope(root, paths, "csharp", None)
            analyze.assert_called_once()
