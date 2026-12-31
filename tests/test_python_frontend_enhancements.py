"""Differential coverage for logical lines and comma placement in Python input."""

import unittest

from migrator import Unsupported, translate_legacy as translate
from test_migrator import available, execute
from test_python_wide import run_target


MODES = {
    'basic': {},
    'rich': {'rich': True},
    'advanced': {'advanced': True},
}

SCALAR = r'''def classify(
    value: int,
    increment: int,
) -> int:
    if (
        value < 0
    ):
        return -1
    elif (
        value < 3  # Indentation inside the condition is ignored.
):
        return 1 + \
            increment
    else:
        return 2

case = classify(
    2,

    # Blank and comment lines do not end the call.
    4,
)
print(case,)
print(classify(-1, 4,),)
print(classify(9, 4))
'''


class PythonFrontendEnhancementTests(unittest.TestCase):
    def test_multiline_functions_calls_conditions_and_basic_elif(self):
        expected = execute('python', SCALAR)
        self.assertEqual(expected, '5\n-1\n2\n')
        for mode, options in MODES.items():
            for target in ('python', 'c', 'cpp', 'java', 'rust'):
                if not available(target):
                    continue
                with self.subTest(mode=mode, target=target):
                    generated = translate(SCALAR, 'python', target, **options)
                    self.assertEqual(run_target(target, generated), expected)

    def test_multiline_lists_and_subscripts_in_typed_modes(self):
        source = '''values: list[
    int
] = [
    2,
    # Comments inside the literal do not participate in indentation.
    4,
]
values[
    1
] = 9
print(values[
    1
],)
'''
        expected = execute('python', source)
        self.assertEqual(expected, '9\n')
        for mode in ('rich', 'advanced'):
            with self.subTest(mode=mode):
                generated = translate(source, 'python', 'python', **MODES[mode])
                self.assertEqual(run_target('python', generated), expected)

    def test_advanced_method_parameters_and_explicit_exception(self):
        source = '''class Counter:
    def __init__(
        self,
        value: int,
    ) -> None:
        self.value = value

    def get(self,) -> int:
        return self.value

counter = Counter(8,)
print(counter.get(),)
try:
    raise ValueError(
        "[ # a delimiter and a comment marker in a string",
    )
except ValueError:
    print(10,)
'''
        expected = execute('python', source)
        self.assertEqual(expected, '8\n10\n')
        generated = translate(source, 'python', 'python', advanced=True)
        self.assertEqual(run_target('python', generated), expected)

    def test_physical_newline_styles_and_continuation_tabs(self):
        source = 'value = (\n\t4 +\n\t5\n)\nprint(value)'
        for mode, options in MODES.items():
            for newline in ('\n', '\r\n', '\r'):
                with self.subTest(mode=mode, newline=newline):
                    generated = translate(source.replace('\n', newline), 'python', 'python', **options)
                    self.assertEqual(run_target('python', generated), '9\n')

    def test_malformed_logical_lines_report_physical_locations(self):
        cases = (
            ('print(\n    1\n', r'line 1:6: unclosed delimiter'),
            ('print(\n    1\n]', r'line 3:1: unmatched closing delimiter'),
            ('print(1) \\ \n', r'line 1:10: unexpected character after line continuation'),
            ('print(1) \\\n', r'line 1:10: unfinished line continuation'),
            ('if True:\n  \tprint(1)\n', r'line 2: only space indentation is supported'),
            ('finally = 1\n', r'line 1:1: unsupported identifier'),
            ('print(1,,)\n', r'line 1:9: expected \)'),
        )
        for mode, options in MODES.items():
            for source, diagnostic in cases:
                with self.subTest(mode=mode, source=source):
                    with self.assertRaisesRegex(Unsupported, diagnostic):
                        translate(source, 'python', 'python', **options)


if __name__ == '__main__':
    unittest.main()
