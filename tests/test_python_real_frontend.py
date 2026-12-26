"""Regression coverage for Python syntax found in upstream sources."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from universal_migrator.bridges.cython_backend import translate_script
from universal_migrator.legacy.frontend import Unsupported
from migrator import translate_legacy as translate
from universal_migrator.frontends.python import RichParser
from universal_migrator.portable import translate_modules
from test_migrator import available, execute


class PythonRealFrontendTests(unittest.TestCase):
    def test_cython_script_main_uses_a_separate_module_registration(self):
        with tempfile.TemporaryDirectory() as directory:
            entry = Path(directory) / '__main__.py'
            body = b'print("embedded entry")\n'
            entry.write_bytes(body)
            with patch('universal_migrator.bridges.cython_backend.check_mode'), patch('universal_migrator.bridges.cython_backend.compile_source') as compile_source:
                translate_script(entry, 'c')
            compile_source.assert_called_once_with(body, 'c', 'um_embedded_main', script=True)

    def test_docstrings_numbers_and_main_guard_in_each_python_mode(self):
        source = '''"""Module documentation.
        Includes # text and [ unbalanced delimiters.
"""
def identity(value: int) -> int:
    (r"""Function documentation"""
     " with another literal")
    return value

if __name__ == '__main__':
    print(identity(0x2_0) + 0b10 + 0o10)
    print(identity(-0x8000_0000_0000_0000))
'''
        expected = execute('python', source)
        self.assertEqual(expected, '42\n-9223372036854775808\n')
        for flags in ({}, {'rich': True}, {'advanced': True}):
            with self.subTest(flags=flags):
                self.assertEqual(execute('python', translate(source, 'python', 'python', **flags)), expected)

    def test_typed_literal_values_match_python(self):
        source = r'''value = ("""first line
second line [#]""" r"\t" "\u2603" '\x41' "\101")
print(value)
print(1_2.5 == 12.5)
'''
        expected = execute('python', source)
        for flags in ({'rich': True}, {'advanced': True}):
            for target in ('python', 'c', 'cpp', 'java', 'rust'):
                if not available(target):
                    continue
                with self.subTest(flags=flags, target=target):
                    self.assertEqual(execute(target, translate(source, 'python', target, **flags)), expected)

    def test_static_imports_keep_dotted_paths_and_aliases(self):
        parsed = RichParser('''"""Package documentation."""
from __future__ import annotations
from .tools.deep import (
    twice,
    even as is_even,
)
from ... import helper
''').program()
        self.assertEqual(parsed.imports, {'twice': ('.tools.deep', 'twice'),
                                         'is_even': ('.tools.deep', 'even'),
                                         'helper': ('...', 'helper')})

    def test_unaliased_dotted_imports_follow_the_selected_package_members(self):
        from universal_migrator.legacy.discover import migrate_discovered
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            root = work / 'project'
            package = root / 'pkg'
            package.mkdir(parents=True)
            (package / '__init__.py').write_text('from .one import first\n')
            (package / 'one.py').write_text('def first() -> int:\n    return 20\n')
            (package / 'two.py').write_text('def second() -> int:\n    return 22\n')
            app = root / 'app.py'
            app.write_text('import pkg.one, pkg.two\nimport pkg\nprint(pkg.first() + pkg.two.second())\n')
            result = migrate_discovered(root, work / 'generated', 'python', 'python', entry='app.py')
            self.assertEqual(set(result['inputs']), {'app', 'pkg', 'pkg.one', 'pkg.two'})
            original = subprocess.check_output([sys.executable, '-B', str(app)])
            migrated = subprocess.check_output([sys.executable, str(work / 'generated' / 'main.py')])
            self.assertEqual(migrated, original)
            app.write_text('import pkg.one\nprint(pkg.two.second())\n')
            with self.assertRaisesRegex(Unsupported, 'explicitly imported module path'):
                migrate_discovered(root, work / 'rejected', 'python', 'python', entry='app.py')

    def test_imported_modules_skip_only_their_entry_guard(self):
        modules = {
            'app': """from helper import value
if __name__ == "__main__":
    print(value())
""",
            'helper': '''"""Module documentation."""
def value() -> int:
    """Function documentation."""
    return 42

if __name__ == "__main__":
    print(99)
''',
        }
        generated = translate_modules(modules, 'app', 'python')
        self.assertEqual(execute('python', generated), '42\n')

    def test_unsupported_constructs_are_not_dropped(self):
        for source, diagnostic in [
            ('@deco\ndef value() -> int:\n    return 1\n', 'decorators'),
            ('import argparse\nprint(1)\n', 'module import'),
            ('if __name__ == "__main__":\n    print(1)\nprint(2)\n', 'final top-level'),
            ('print(b"abc")\n', 'unsupported Python text or bytes literal'),
            (r'"\x"' + '\nprint(1)\n', 'invalid Python string literal'),
        ]:
            with self.subTest(source=source):
                with self.assertRaisesRegex(Unsupported, diagnostic):
                    translate(source, 'python', 'python', rich=True)


if __name__ == '__main__':
    unittest.main()
