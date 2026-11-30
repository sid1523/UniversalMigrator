"""Regression coverage for Python syntax found in upstream sources."""

import unittest

from frontend import Unsupported
from migrator import translate_legacy as translate
from rich import RichParser, translate_modules
from test_migrator import available, execute


class PythonRealFrontendTests(unittest.TestCase):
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
            ('import os\nprint(1)\n', 'module import'),
            ('if __name__ == "__main__":\n    print(1)\nprint(2)\n', 'final top-level'),
            ('print(b"abc")\n', 'unsupported Python text or bytes literal'),
            (r'"\x"' + '\nprint(1)\n', 'invalid Python string literal'),
        ]:
            with self.subTest(source=source):
                with self.assertRaisesRegex(Unsupported, diagnostic):
                    translate(source, 'python', 'python', rich=True)


if __name__ == '__main__':
    unittest.main()
