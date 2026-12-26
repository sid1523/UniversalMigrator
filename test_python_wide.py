"""Focused coverage for Python range-loop forms added to advanced mode."""
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path

from compiler_pipeline.managed_frontend import jdk_launcher
from migrator import Unsupported, translate_legacy as translate
from test_migrator import available, execute


def run_target(target, code):
    """Run generated code with toolchain flags supported by this machine."""
    with tempfile.TemporaryDirectory() as td:
        directory = Path(td)
        name = {'python': 'main.py', 'c': 'main.c', 'cpp': 'main.cpp',
                'java': 'Main.java', 'rust': 'main.rs'}[target]
        (directory / name).write_text(code, encoding='utf-8')

        def run(command):
            return subprocess.run(command, cwd=directory, capture_output=True,
                                  text=True, timeout=20)

        if target == 'python':
            command = [sys.executable, name]
        elif target == 'java':
            build = run(['javac', '--release', '8', name])
            if build.returncode:
                raise RuntimeError('compile: ' + build.stderr)
            command = [jdk_launcher() or 'java', '-cp', td, 'Main']
        else:
            flags = {
                'c': ['gcc', '-std=c11', '-O2'],
                'cpp': ['g++', '-std=c++17', '-O2'],
                'rust': ['rustc', '-C', 'overflow-checks=yes'],
            }[target]
            if target == 'rust':
                from compiler_pipeline.native_tools import msvc_rust_env
                build = subprocess.run(
                    flags + [name, '-o', 'program'],
                    cwd=directory, env=msvc_rust_env(), capture_output=True, text=True, timeout=60,
                )
            else:
                build = run(flags + [name, '-o', 'program'])
            if build.returncode:
                raise RuntimeError('compile: ' + build.stderr)
            command = [str(directory / 'program')]
        result = run(command)
        if result.returncode:
            raise RuntimeError('run: ' + result.stderr)
        return result.stdout


SOURCE = '''def start() -> int:
    print(100)
    return 8
def stop() -> int:
    print(200)
    return -3
def step() -> int:
    print(300)
    return -2
total = 0
for i in range(start(), stop(), step()):
    if i == 4:
        continue
    if i < 2:
        break
    total = total + i
print(total)
for j in range(2, 7):
    total = total + j
for k in range(3):
    total = total + k
for m in range(1, 6, 2):
    total = total + m
    m = 100
print(total)
'''


class PythonWideRangeTests(unittest.TestCase):
    def test_argument_order_negative_step_continue_and_two_argument_form(self):
        expected = execute('python', SOURCE)
        self.assertEqual(expected, '100\n200\n300\n16\n48\n')
        for target in ('python', 'c', 'cpp', 'java', 'rust'):
            if not available(target):
                continue
            with self.subTest(target=target):
                generated = translate(SOURCE, 'python', target, advanced=True)
                self.assertEqual(run_target(target, generated), expected)

    def test_advance_saturates_at_i64_edges_when_range_is_done(self):
        source = '''
for i in range(9223372036854775806, 9223372036854775807, 5):
    print(i)
for j in range(-9223372036854775807, -9223372036854775808, -5):
    print(j)
'''
        expected = execute('python', source)
        for target in ('python', 'c', 'cpp', 'java', 'rust'):
            if not available(target):
                continue
            with self.subTest(target=target):
                generated = translate(source, 'python', target, advanced=True)
                self.assertEqual(run_target(target, generated), expected)

    def test_zero_step_raises_value_error_in_python_output(self):
        source = 'for i in range(1, 4, 0):\n    pass\n'
        generated = translate(source, 'python', 'python', advanced=True)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'main.py'
            path.write_text(generated, encoding='utf-8')
            result = subprocess.run(
                [sys.executable, str(path)], capture_output=True, text=True, timeout=10
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('ValueError: range() arg 3 must not be zero', result.stderr)

    def test_unsupported_range_arity_and_exception_mode_are_clear(self):
        with self.assertRaisesRegex(Unsupported, 'one, two, or three'):
            translate('for i in range(1, 2, 3, 4):\n    pass\n', 'python', 'c', advanced=True)
        with self.assertRaisesRegex(Unsupported, 'explicit exception mode'):
            translate('''
try:
    pass
except ValueError:
    pass
for i in range(1, 4, 1):
    pass
''', 'python', 'c', advanced=True)


if __name__ == '__main__':
    unittest.main()
