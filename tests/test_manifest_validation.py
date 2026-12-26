"""Regression coverage for malformed manifest/proof mappings."""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from universal_migrator.legacy import discover
from universal_migrator.legacy.frontend import Unsupported
from universal_migrator.io import parse_manifest, read_bounded_bytes, read_regular, write_new_file
from universal_migrator.legacy.project import migrate_project
from compiler_pipeline.native.proof import domains_checked
from universal_migrator.legacy.workspace import migrate_workspace, migrate_workspace_data


class MappingValidationTests(unittest.TestCase):
    def test_java_resources_are_contained_before_copying(self):
        from compiler_pipeline.java_csharp import JavaCSharpError, _copy_resources

        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / 'resources'
            source = Path(td) / 'input'
            source.write_bytes(b'payload')
            for name in ('../outside', '/outside', 'a/../outside', r'..\outside',
                         'X:outside', 'bad\noption', 'bad"option', 'a//b'):
                with self.subTest(name=name), self.assertRaises(JavaCSharpError):
                    _copy_resources({'first': source, name: source}, root)
                self.assertFalse(root.exists())
            copied = _copy_resources({'data/input': source}, root)
            self.assertEqual(copied['data/input'].read_bytes(), b'payload')

    def test_wide_manifest_depth_bound_in_later_sibling(self):
        prefix = '[{},[],{"first":0},'
        parse_manifest(prefix + '[' * 255 + '0' + ']' * 255 + ']')
        with self.assertRaisesRegex(Unsupported, 'nesting exceeds 256'):
            parse_manifest(prefix + '[' * 256 + '0' + ']' * 256 + ']')

    def test_bounded_read_checks_metadata_and_open_file(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'input'
            path.write_bytes(b'abc')
            old = path.lstat()
            self.assertEqual(read_bounded_bytes(path, 3), b'abc')
            with patch('universal_migrator.io.os.open') as opened:
                with self.assertRaisesRegex(Unsupported, 'size bound'):
                    read_bounded_bytes(path, 2)
                opened.assert_not_called()
            path.write_bytes(b'abcd')
            with self.assertRaisesRegex(ValueError, 'changed'):
                read_regular(path, 5, _lstat=old)
            path.write_bytes(b'')
            self.assertEqual(read_regular(path, 0), b'')
            with self.assertRaises(ValueError):
                read_regular(path, -2)

    def test_proof_domain_keys_are_checked_before_sorting(self):
        with self.assertRaises(Unsupported):
            domains_checked({'x': [0, 1], 7: [0, 1]})

    def test_workspace_module_keys_are_checked_before_sorting(self):
        data = {
            'entry': 'main',
            'modules': {
                'main': {'path': 'main.py', 'language': 'python'},
                7: {'path': 'other.py', 'language': 'python'},
            },
        }
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(Unsupported):
                migrate_workspace_data(Path(td), data, Path(td) / 'out', 'c', 'python')

    def test_project_and_workspace_reject_repeated_json_keys(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            manifest, output = root / 'manifest.json', root / 'out'
            duplicate = '{"app":null,"app":null}'
            for depth in range(6):
                with self.subTest(depth=depth):
                    manifest.write_text(duplicate, encoding='utf-8')
                    with self.assertRaisesRegex(Unsupported, 'duplicate manifest key'):
                        migrate_project(manifest, output, 'python')
                    with self.assertRaisesRegex(Unsupported, 'duplicate manifest key'):
                        migrate_workspace(manifest, output, 'python', 'python')
                    self.assertFalse(output.exists())
                duplicate = '{"nested":[' + duplicate + ']}'

    def test_workspace_imports_must_be_an_object_for_python(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / 'app.py').write_text('print(1)\n', encoding='utf-8')
            data = {'entry': 'app', 'modules': {'app': {'path': 'app.py', 'language': 'python', 'imports': []}}}
            with self.assertRaisesRegex(Unsupported, 'imports must be an object'):
                migrate_workspace_data(root, data, root / 'out', 'python', 'python')


class ProjectOutputTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = b'\xef\xbb\xbfprint(42)\r\n'
        (self.root / 'app.py').write_bytes(self.source)
        self.manifest = self.root / 'project.json'
        self.manifest.write_text('{"entry":"app","modules":{"app":"app.py"}}', encoding='utf-8-sig')

    def test_reports_hash_unmodified_file_bytes_and_outputs_are_reproducible(self):
        left, right = self.root / 'left', self.root / 'right'
        report = migrate_project(self.manifest, left, 'python')
        self.assertEqual(report, migrate_project(self.manifest, right, 'python'))
        self.assertEqual(report['inputs']['app'], hashlib.sha256(self.source).hexdigest())
        self.assertEqual(report['sha256'], hashlib.sha256((left / 'main.py').read_bytes()).hexdigest())
        for path in left.iterdir():
            self.assertEqual(path.read_bytes(), (right / path.name).read_bytes())

    def test_existing_output_is_preserved_and_failed_output_is_removed(self):
        output = self.root / 'out'
        output.mkdir()
        sentinel = output / 'main.py'
        sentinel.write_bytes(b'existing')
        with self.assertRaises(FileExistsError):
            migrate_project(self.manifest, output, 'python')
        self.assertEqual(sentinel.read_bytes(), b'existing')

        new_output = self.root / 'retry'

        def write(path, data):
            if path.name == 'migration.json':
                raise OSError('simulated write failure')
            write_new_file(path, data)

        with patch('universal_migrator.io.write_new_file', side_effect=write):
            with self.assertRaisesRegex(OSError, 'simulated write failure'):
                migrate_project(self.manifest, new_output, 'csharp')
        self.assertFalse(new_output.exists())
        self.assertEqual(migrate_project(self.manifest, new_output, 'csharp')['output'], 'Program.cs')


class DiscoveryTests(unittest.TestCase):
    def test_unique_python_guard_scopes_discovery_to_import_closure(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / 'src'
            source.mkdir()
            (source / 'app.py').write_text('from helpers import inc\nif __name__ == "__main__":\n    print(inc(-1))\n',
                                           encoding='utf-8')
            (source / 'helpers.py').write_text('def inc(value: int) -> int:\n    return value + 1\n', encoding='utf-8')
            (source / 'setup.py').write_text('import setuptools\n', encoding='utf-8')
            (source / 'non-module.py').write_text('', encoding='utf-8')
            (source / 'native.c').write_text('', encoding='utf-8')
            (source / 'example.py').write_text('def unused():\n    if __name__ == "__main__":\n        pass\n',
                                               encoding='utf-8')
            out = root / 'out'
            report = discover.migrate_discovered(source, out, 'python', 'python')
            self.assertEqual(set(report['inputs']), {'app', 'helpers'})
            for entry in (source / 'app.py', out / 'main.py'):
                run = subprocess.run([sys.executable, '-B', str(entry)], capture_output=True, check=True, timeout=10)
                self.assertEqual(run.stdout.splitlines(), [b'0'])
            (source / 'helpers.py').write_text('import unsupported_library\n', encoding='utf-8')
            with self.assertRaisesRegex(Unsupported, 'module imports require'):
                discover.discover(source, 'python')

    def test_nested_python_graph_resolves_relative_imports_and_package_initializers(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / 'src'
            package = source / 'tools'
            package.mkdir(parents=True)
            (source / 'setup.py').write_text('import setuptools\n', encoding='utf-8')
            (package / '__init__.py').write_text('"""Package metadata."""\nfrom .math import twice\n', encoding='utf-8')
            (package / 'math.py').write_text('def twice(x: int) -> int:\n    return 2 * x\n', encoding='utf-8')
            (package / 'cli.py').write_text('from . import twice\nif __name__ == "__main__":\n    print(twice(21))\n', encoding='utf-8')

            output = root / 'out'
            report = discover.migrate_discovered(source, output, 'python', 'python', entry='tools/cli.py')
            self.assertEqual(report['entry'], 'tools.cli')
            self.assertEqual(set(report['inputs']), {'tools', 'tools.cli', 'tools.math'})
            result = subprocess.run([sys.executable, str(output / 'main.py')], check=True, capture_output=True,
                                    text=True, timeout=10)
            self.assertEqual(result.stdout, '42\n')

            manifest = json.loads((output / 'discovered-workspace.json').read_bytes())
            rerun = root / 'rerun'
            migrate_workspace_data(source, manifest, rerun, 'python', 'python')
            self.assertEqual((output / 'main.py').read_bytes(), (rerun / 'main.py').read_bytes())

    def test_nested_python_graph_rejects_untranslated_package_side_effects(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            package = root / 'src' / 'tools'
            package.mkdir(parents=True)
            (package / '__init__.py').write_text('print(99)\n', encoding='utf-8')
            (package / 'cli.py').write_text('print(42)\n', encoding='utf-8')
            with self.assertRaisesRegex(Unsupported, 'top-level side effects'):
                discover.migrate_discovered(root / 'src', root / 'out', 'python', 'python', entry='tools.cli')

    def test_nested_native_workspace_keeps_relative_paths_and_links_prototypes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / 'src'
            (source / 'core-lib').mkdir(parents=True)
            (source / 'core-lib' / 'math.c').write_text('int64_t twice(int64_t x) { return x * 2LL; }', encoding='utf-8')
            (source / 'cli').mkdir()
            (source / 'cli' / 'main.c').write_text('''int64_t twice(int64_t);
int main(void) {
    printf("%" PRId64 "\\n", (int64_t)(twice(21LL)));
    return 0;
}
''', encoding='utf-8')
            output = root / 'out'
            discover.migrate_discovered(source, output, 'python', 'c')
            manifest = json.loads((output / 'discovered-workspace.json').read_bytes())
            self.assertEqual(manifest['entry'], 'cli.main')
            self.assertEqual({spec['path'] for spec in manifest['modules'].values()}, {'cli/main.c', 'core-lib/math.c'})
            result = subprocess.run([sys.executable, str(output / 'main.py')], check=True, capture_output=True,
                                    text=True, timeout=10)
            self.assertEqual(result.stdout, '42\n')

    def test_native_workspaces_link_local_headers_and_record_exact_inputs(self):
        header = b'#pragma once\nint64_t twice(int64_t n);\n'
        for language, suffix in (('c', 'c'), ('cpp', 'cpp')):
            with self.subTest(language=language), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                src = root / 'src'
                src.mkdir()
                (src / 'twice.h').write_bytes(header)
                (src / f'helper.{suffix}').write_text('''#include "twice.h"
int64_t twice(int64_t n) { return n * 2LL; }
''', encoding='utf-8')
                (src / f'main.{suffix}').write_text('''#include "twice.h"
#include "twice.h"
int main(void) {
    printf("%" PRId64 "\\n", (int64_t)(twice(21LL)));
    return 0;
}
''', encoding='utf-8')
                output = root / 'out'
                report = discover.migrate_discovered(src, output, 'python', language)
                self.assertEqual(report['inputs']['header:twice.h'], hashlib.sha256(header).hexdigest())
                run = subprocess.run([sys.executable, str(output / 'main.py')], check=True,
                                     capture_output=True, text=True, timeout=10)
                self.assertEqual(run.stdout, '42\n')

    def test_native_include_guards_match_the_original_compiler(self):
        for lang, suffix, tool in [('c', 'c', 'gcc'), ('cpp', 'cpp', 'g++')]:
            if not shutil.which(tool):
                continue
            with self.subTest(lang=lang), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                src = root / 'src'
                src.mkdir()
                (src / 'inner.h').write_text('#ifndef INNER_H /* guard */\n#define INNER_H\n'
                                             'static int64_t value(void) { return 42LL; }\n#endif\n', encoding='utf-8')
                (src / 'outer.h').write_text('/* license */\n#if !defined(OUTER_H)\n#define OUTER_H\n'
                                             '#include "inner.h"\n#endif /* OUTER_H */\n', encoding='utf-8')
                main = src / f'main.{suffix}'
                main.write_text('#include <stdint.h>\n#include <inttypes.h>\n#include <stdio.h>\n'
                                '#include "outer.h"\n#include "inner.h"\n#include "outer.h"\n'
                                'int main(void) { printf("%" PRId64 "\\n", (int64_t)(value())); return 0; }\n',
                                encoding='utf-8')
                executable = root / 'original.exe'
                subprocess.run([tool, str(main), '-o', str(executable)], check=True, capture_output=True, timeout=30)
                expected = subprocess.run([str(executable)], check=True, capture_output=True, text=True, timeout=10)
                output = root / 'out'
                discover.migrate_discovered(src, output, 'python', lang)
                migrated = subprocess.run([sys.executable, str(output / 'main.py')], check=True, capture_output=True,
                                          text=True, timeout=10)
                self.assertEqual((expected.stdout, expected.stderr), (migrated.stdout, migrated.stderr))
                (src / 'outer.h').write_text('#ifndef OUTER_H\n#define OUTER_H\n#else\n#error test\n#endif\n',
                                             encoding='utf-8')
                with self.assertRaisesRegex(Unsupported, 'unsupported preprocessor directive'):
                    discover.discover(src, lang)

    def test_java_and_csharp_link_same_namespace_static_functions(self):
        sources = {
            'java': ('java', 'package demo; public class Main { public static void main(String[] args) { '
                     'System.out.println(Numbers.twice(21L)); } }',
                     'package demo; class Numbers { static long twice(long n) { return n * 2L; } }'),
            'csharp': ('cs', 'using System; namespace Demo; static class MainClass { static void Main() { '
                       'Console.WriteLine(Numbers.twice(21L)); } }',
                       'namespace Demo; static class Numbers { internal static long twice(long n) => n * 2L; }'),
        }
        for language, (suffix, main, helper) in sources.items():
            with self.subTest(language=language), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                src = root / 'src'
                src.mkdir()
                (src / f'Main.{suffix}').write_text(main, encoding='utf-8')
                numbers = src / f'Numbers.{suffix}'
                numbers.write_text(helper, encoding='utf-8')
                output = root / 'out'
                discover.migrate_discovered(src, output, 'python', language)
                run = subprocess.run([sys.executable, str(output / 'main.py')], check=True,
                                     capture_output=True, text=True, timeout=10)
                self.assertEqual(run.stdout, '42\n')
                numbers.write_text(helper.replace('internal ', '').replace('static long', 'private static long'),
                                   encoding='utf-8')
                with self.assertRaisesRegex(Unsupported, 'private imported function'):
                    discover.migrate_discovered(src, root / 'private', 'python', language)

    def test_java_entry_rejects_missing_and_inaccessible_project_imports(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / 'src'
            (src / 'app').mkdir(parents=True)
            (src / 'mathlib').mkdir()
            (src / 'app/App.java').write_text('''package app;
import mathlib.Tools;
public class App { public static void main(String[] args) { System.out.println(Tools.twice(21L)); } }
''', encoding='utf-8')
            with self.assertRaisesRegex(Unsupported, 'unresolved Java class mathlib.Tools'):
                discover.discover(src, 'java', entry='app/App.java')
            (src / 'mathlib/Tools.java').write_text('''package mathlib;
public class Tools { static long twice(long n) { return n * 2L; } }
''', encoding='utf-8')
            with self.assertRaisesRegex(Unsupported, 'inaccessible Java member mathlib.Tools.twice'):
                discover.migrate_discovered(src, root / 'out', 'python', 'java', entry='app/App.java')

    def test_csharp_project_using_rejects_ambiguous_class_binding(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / 'src'
            src.mkdir()
            (src / 'App.cs').write_text('''using System;
using Left;
using Right;
static class App { static void Main() { Console.WriteLine(Tools.Value()); } }
''', encoding='utf-8')
            for namespace in ('Left', 'Right'):
                (src / (namespace + '.cs')).write_text(
                    f'namespace {namespace}; static class Tools {{ public static long Value() => 1L; }}',
                    encoding='utf-8')
            with self.assertRaisesRegex(Unsupported, 'ambiguous C# imported class Tools'):
                discover.migrate_discovered(src, root / 'out', 'python', 'csharp')

    def test_rust_entry_discovery_follows_declared_module_files(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / 'src'
            (src / 'numbers').mkdir(parents=True)
            (src / 'main.rs').write_text('mod numbers; fn main() { println!("{}", numbers::twice(21)); }',
                                        encoding='utf-8')
            (src / 'numbers/mod.rs').write_text('mod base; pub(crate) fn twice(n: i64) -> i64 { base::twice(n) }',
                                               encoding='utf-8')
            base = src / 'numbers/base.rs'
            base.write_text('pub fn twice(n: i64) -> i64 { n * 2 }', encoding='utf-8')
            (src / 'other.rs').write_text('use unrelated::code;', encoding='utf-8')
            output = root / 'out'
            discover.migrate_discovered(src, output, 'python', 'rust', entry='main.rs')
            run = subprocess.run([sys.executable, str(output / 'main.py')], check=True,
                                 capture_output=True, text=True, timeout=10)
            self.assertEqual(run.stdout, '42\n')
            base.write_text('fn twice(n: i64) -> i64 { n * 2 }', encoding='utf-8')
            with self.assertRaisesRegex(Unsupported, 'private imported function'):
                discover.migrate_discovered(src, root / 'private', 'python', 'rust', entry='main.rs')

    def test_discovers_real_python_entry_and_uses_same_source_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / 'src'
            src.mkdir()
            (src / 'main.py').write_text('def twice(x: int) -> int:\n    return 2 * x\n', encoding='utf-8')
            (src / 'app.py').write_text('from main import twice\nprint(twice(21))\n', encoding='utf-8')
            output = root / 'out'
            with patch.object(discover, 'read_unit', wraps=discover.read_unit) as read:
                report = discover.migrate_discovered(src, output, 'python', 'python')
                self.assertEqual(read.call_count, 2)
            self.assertEqual(report['entry'], 'app')
            manifest = json.loads((output / 'discovered-workspace.json').read_bytes())
            self.assertEqual(manifest['entry'], 'app')
            self.assertEqual(set(manifest['modules']), {'app', 'main'})

    def test_local_forward_prototypes_are_not_treated_as_external_imports(self):
        for lang, suffix in [('c', '.c'), ('cpp', '.cpp')]:
            with self.subTest(language=lang), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                src = root / 'src'
                src.mkdir()
                (src / ('helper' + suffix)).write_text('int64_t exported(int64_t x) { return x; }', encoding='utf-8')
                (src / ('main' + suffix)).write_text('''static int64_t local(int64_t);
int64_t exported(int64_t);
int main(void) {
    printf("%" PRId64 "\\n", (int64_t)(local(42LL)));
    return 0;
}
static int64_t local(int64_t x) { return exported(x); }
''', encoding='utf-8')
                manifest = discover.discover(src, lang)
                self.assertEqual(manifest['modules']['main']['imports'], {'exported': 'helper.exported'})
                output = root / 'out'
                migrate_workspace_data(src, manifest, output, 'python', lang)
                self.assertIn('f_4_main_local(42)', (output / 'main.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
