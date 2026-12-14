"""Focused Python grammar regressions for chained elif branches."""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from migrator import translate_legacy as translate


SOURCE = '''def classify(n: int) -> int:
    if n < 0:
        return -1
    elif n == 0:
        return 0
    elif n < 3:
        return 1
    else:
        return 2

print(classify(-1))
print(classify(0))
print(classify(2))
print(classify(3))
'''
TARGETS = ('python', 'c', 'cpp')


def run_generated(target, code):
    if target == 'python':
        p = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=20)
        if p.returncode:
            raise RuntimeError('run: ' + p.stderr)
        return p.stdout
    compiler = shutil.which({'c': 'gcc', 'cpp': 'g++'}[target])
    if compiler is None:
        return None
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        source_path = root / ('main.c' if target == 'c' else 'main.cpp')
        exe = root / ('program.exe' if sys.platform == 'win32' else 'program')
        source_path.write_text(code, encoding='utf-8')
        flags = ['-std=c11'] if target == 'c' else ['-std=c++17']
        build = subprocess.run([compiler, *flags, '-O2', str(source_path), '-o', str(exe)],
                               capture_output=True, text=True, timeout=30)
        if build.returncode:
            raise RuntimeError('compile: ' + build.stderr)
        p = subprocess.run([str(exe)], capture_output=True, text=True, timeout=20)
        if p.returncode:
            raise RuntimeError('run: ' + p.stderr)
        return p.stdout


def main():
    expected = subprocess.run([sys.executable, '-c', SOURCE], capture_output=True,
                              text=True, timeout=20).stdout
    cases = 0
    for advanced in (False, True):
        for target in TARGETS:
            generated = translate(
                SOURCE,
                'python',
                target,
                advanced=advanced,
                rich=not advanced,
            )
            assert generated == translate(
                SOURCE,
                'python',
                target,
                advanced=advanced,
                rich=not advanced,
            ), f'nondeterministic output: {advanced=}, {target=}'
            actual = run_generated(target, generated)
            if actual is not None:
                assert actual == expected, (
                    f'wrong output: {advanced=}, {target=}, '
                    f'expected={expected!r}, actual={actual!r}'
                )
                cases += 1
    print(f'Python elif regressions: {cases} generated programs passed')


import unittest as _unittest


class PythonGrammarTests(_unittest.TestCase):
    def test_python_elif_regressions(self):
        main()


if __name__ == '__main__':
    main()
