"""Regression tests for inferred signatures and Python's portable CLI binding."""
import unittest

from universal_migrator.legacy.frontend import Unsupported
from universal_migrator.portable import translate_modules
from test_migrator import available, execute


class PortableInferenceTests(unittest.TestCase):
    def test_native_call_arguments_preserve_sequence_and_short_circuiting(self):
        source = '''def announce_left():
    print("left")

def announce_right():
    print("right")

def left():
    announce_left()
    return "a"

def right():
    announce_right()
    return "cat"

def first(a, b):
    return a

print(left() in right())
print(first(left(), right()))
print(False and left() in right())
'''
        for target in ('c', 'cpp'):
            if not available(target):
                continue
            with self.subTest(target=target):
                generated = translate_modules({'app': source}, 'app', target)
                self.assertEqual(execute(target, generated), execute('python', source))

    def test_cross_module_calls_and_recursive_signatures(self):
        sources = {
            'app': '''from lib import copies
result = copies(3, [8])
print(result == [8, 8, 8], 8 in result, 0 not in result)
''',
            'lib': '''def copies(n, items):
    if n <= 0:
        return []
    previous = copies(n - 1, items)
    return items + previous
''',
        }
        self.assertEqual(execute('python', translate_modules(sources, 'app', 'python')), 'True True True\n')

    def test_rejects_underdetermined_and_incompatible_constraints(self):
        for source, diagnostic in (
            ('def identity(value):\n    return value\n', 'cannot infer parameter value'),
            ('def twice(value):\n    return value + value\nprint(twice(1))\nprint(twice("a"))\n',
             'incompatible Python inference constraint'),
            ('def value(known: bool):\n    if known:\n        return 1\nprint(value(True))\n',
             'missing return value'),
            ('def visit():\n    print(1)\nitem = visit()\nprint(item)\n', 'None from a procedure call'),
        ):
            with self.subTest(source=source), self.assertRaisesRegex(Unsupported, diagnostic):
                translate_modules({'app': source}, 'app', 'python')

    def test_rejects_shadowing_and_unbound_namespace_access(self):
        setup = '''import argparse
def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--field")
    args = parser.parse_args()
'''
        for suffix in ('    print(args.field)\n', '    print(args)\n',
                       '    args.field = "replacement"\n', '    print(parser)\n'):
            with self.subTest(suffix=suffix), self.assertRaises(Unsupported):
                translate_modules({'app': setup + suffix}, 'app', 'python')
        shadowed = {'app': setup + '    print(int(args.field))\n', 'argparse': 'pass\n'}
        with self.assertRaisesRegex(Unsupported, 'shadows'):
            translate_modules(shadowed, 'app', 'python')

    def test_closed_argparse_scope_and_optional_field(self):
        source = '''import argparse
if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="safe")
    parser.add_argument("--label")
    args = parser.parse_args()
    if args.label is None:
        print("missing")
    else:
        print(args.label.strip())
'''
        self.assertEqual(execute('python', translate_modules({'app': source}, 'app', 'python')), 'missing\n')


if __name__ == '__main__':
    unittest.main()
