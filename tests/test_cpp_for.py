"""Focused regressions for the C++ basic-for subset in the reference frontend."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from universal_migrator.legacy.frontend import Unsupported
from migrator import translate_legacy as translate


SOURCE = r'''#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
int64_t early_return(int64_t &updates) {
    for (int64_t i = 0LL; i < 4LL; updates = updates + 1LL) {
        return i;
    }
    return -1LL;
}
int main(void) {
    int64_t total = 0LL;
    for (int64_t i = 0LL; i < 6LL; i++) {
        if (i == 2LL) { continue; }
        total = total + i;
    }
    printf("%" PRId64 "\n", (int64_t)(total));

    int64_t outer = 42LL;
    int64_t visits = 0LL;
    for (int64_t outer = 0LL; outer < 10LL; outer += 1LL) {
        if (outer == 2LL) { continue; }
        if (outer == 5LL) { break; }
        visits = visits + 1LL;
    }
    printf("%" PRId64 "\n", (int64_t)(outer));
    printf("%" PRId64 "\n", (int64_t)(visits));

    int64_t pairs = 0LL;
    for (int64_t i = 0LL; i < 2LL; ++i) {
        for (int64_t j = 0LL; j < 5LL; j++) {
            if (j == 1LL) { continue; }
            if (j == 3LL) { break; }
            pairs = pairs + 1LL;
        }
    }
    printf("%" PRId64 "\n", (int64_t)(pairs));

    int64_t cursor = 0LL;
    for (; cursor < 2LL;) { cursor = cursor + 1LL; }
    int64_t assigned = 9LL;
    for (assigned = 0LL; assigned < 4LL; assigned = assigned + 1LL) {
        if (assigned == 2LL) { break; }
    }
    for (int64_t scoped = 0LL; scoped < 1LL; scoped++) { }
    int64_t scoped = 7LL;
    int64_t float_steps = 0LL;
    for (double fraction = 0.0; fraction < 1.0; fraction += 0.25) {
        float_steps = float_steps + 1LL;
    }
    int64_t ticks = 0LL;
    for (;;) {
        ticks = ticks + 1LL;
        if (ticks == 3LL) { break; }
    }
    int64_t updates = 0LL;
    int64_t result = early_return(updates);
    printf("%" PRId64 "\n", (int64_t)(cursor));
    printf("%" PRId64 "\n", (int64_t)(assigned));
    printf("%" PRId64 "\n", (int64_t)(scoped));
    printf("%" PRId64 "\n", (int64_t)(float_steps));
    printf("%" PRId64 "\n", (int64_t)(ticks));
    printf("%" PRId64 "\n", (int64_t)(result));
    printf("%" PRId64 "\n", (int64_t)(updates));
    return 0;
}
'''

EXPECTED = '13\n42\n4\n4\n2\n2\n7\n4\n3\n0\n0\n'


def execute_cpp(generated):
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        source = directory / 'main.cpp'
        program = directory / 'program.exe'
        source.write_text(generated, encoding='utf-8')
        compiled = subprocess.run(
            ['g++', '-std=c++17', '-O2', str(source), '-o', str(program)],
            capture_output=True, text=True, timeout=30,
        )
        if compiled.returncode:
            raise AssertionError('generated C++ compile failed: ' + compiled.stderr)
        ran = subprocess.run([str(program)], capture_output=True, text=True, timeout=10)
        if ran.returncode:
            raise AssertionError('generated C++ run failed: ' + ran.stderr)
        return ran.stdout


class CppForTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('g++'), 'g++ unavailable')
    def test_counted_loops_compile_and_preserve_control_timing_and_scope(self):
        generated = translate(SOURCE, 'cpp', 'cpp', advanced=True)
        self.assertEqual(execute_cpp(generated), EXPECTED)

    def test_cross_target_python_matches_cpp(self):
        generated = translate(SOURCE, 'cpp', 'python', advanced=True)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'main.py'
            path.write_text(generated, encoding='utf-8')
            ran = subprocess.run(
                [sys.executable, str(path)], capture_output=True, text=True, timeout=10,
            )
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout, EXPECTED)

    def test_unsupported_clauses_are_rejected(self):
        unsupported = (
            (SOURCE.replace('int64_t i = 0LL;', 'int64_t i = 0LL, j = 0LL;', 1),
             r'comma-separated C\+\+ for initializers'),
            (SOURCE.replace('i < 6LL', 'i', 1), 'condition requires a boolean expression'),
            (SOURCE.replace('i < 6LL; i++', 'i < 6LL; i++, i++', 1),
             r'comma-separated C\+\+ for updates'),
            (SOURCE.replace('int64_t i = 0LL; i < 6LL; i++', 'auto i = 0LL; i < 6LL; i++', 1),
             'for clause supports a scalar declaration'),
        )
        for source, message in unsupported:
            with self.subTest(source=source[:100]):
                with self.assertRaisesRegex(Unsupported, message):
                    translate(source, 'cpp', 'cpp', advanced=True)


if __name__ == '__main__':
    unittest.main()
