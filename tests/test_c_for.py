"""C reference-front-end counted-loop lowering checks."""
import contextlib
import io
import shutil
import subprocess
import tempfile
from pathlib import Path

from universal_migrator.legacy.frontend import Unsupported
from migrator import translate_legacy as translate


SOURCE = r'''#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
int main(void) {
    int64_t sum = 0LL;
    int64_t i = 100LL;
    for (int64_t i = 0LL; i < 6LL; i++) {
        if (i == 2LL) { continue; }
        if (i == 5LL) { break; }
        sum = sum + i;
    }
    printf("%" PRId64 "\n", (int64_t)(sum));
    printf("%" PRId64 "\n", (int64_t)(i));
    for (i = 0LL; i < 3LL; i += 1LL) {
        sum = sum + 1LL;
    }
    printf("%" PRId64 "\n", (int64_t)(sum));
    printf("%" PRId64 "\n", (int64_t)(i));
    for (;;) {
        sum = sum + 1LL;
        break;
    }
    printf("%" PRId64 "\n", (int64_t)(sum));
    for (int64_t a = 0LL; a < 3LL; a++) {
        for (int64_t b = 0LL; b < 3LL; b++) {
            if (b == 1LL) { continue; }
            sum = sum + 1LL;
        }
    }
    for (int64_t c = 0LL; c < 3LL; c++) {
        for (int64_t d = 0LL; d < 3LL; d++) {
            if (d == 1LL) { break; }
            sum = sum + 1LL;
        }
    }
    printf("%" PRId64 "\n", (int64_t)(sum));
    return 0;
}
'''


def rejected(source, message):
    try:
        translate(source, 'c', 'c', advanced=True)
    except Unsupported as exc:
        if message not in str(exc):
            raise AssertionError(f'expected {message!r} in rejection, got {exc!r}') from exc
    else:
        raise AssertionError(f'unsupported C for-loop form was accepted: {message}')


def main():
    generated = translate(SOURCE, 'c', 'c', advanced=True)
    # The first initializer shadows an outer variable only until loop exit.
    assert generated.count('while (') >= 1
    # A continue must run the increment; otherwise this loop would not terminate.
    assert 'continue;' in generated

    python_output = io.StringIO()
    python_program = translate(SOURCE, 'c', 'python', advanced=True)
    with contextlib.redirect_stdout(python_output):
        exec(compile(python_program, '<translated-c-for>', 'exec'), {'__name__': '__main__'})
    assert python_output.getvalue() == '8\n100\n11\n3\n12\n21\n'

    out_of_scope = r'''#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
int main(void) {
    for (int64_t i = 0LL; i < 1LL; i++) { }
    printf("%" PRId64 "\n", (int64_t)(i));
    return 0;
}
'''
    rejected(out_of_scope, 'out-of-scope variable i')

    multi_declarator = r'''#include <stdint.h>
int main(void) {
    for (int64_t i = 0LL, j = 1LL; i < 2LL; i++) { }
    return 0;
}
'''
    rejected(multi_declarator, 'expected ;')

    gcc = shutil.which('gcc')
    if gcc:
        with tempfile.TemporaryDirectory() as td:
            source_path = Path(td) / 'generated.c'
            executable = Path(td) / 'generated.exe'
            source_path.write_text(generated, encoding='utf-8')
            build = subprocess.run(
                [gcc, '-std=c11', '-O0', str(source_path), '-o', str(executable)],
                capture_output=True, text=True, timeout=30,
            )
            if build.returncode:
                raise AssertionError('C build failed:\n' + build.stderr)
            run = subprocess.run(
                [str(executable)], capture_output=True, text=True, timeout=10,
            )
            if run.returncode:
                raise AssertionError('C program failed:\n' + run.stderr)
            if run.stdout != '8\n100\n11\n3\n12\n21\n':
                raise AssertionError(f'wrong C for-loop results: {run.stdout!r}')

            overflow = r'''#include <stdint.h>
int main(void) {
    for (int64_t i = 9223372036854775807LL; i == 9223372036854775807LL; i++) { }
    return 0;
}
'''
            overflow_path = Path(td) / 'overflow.c'
            overflow_executable = Path(td) / 'overflow.exe'
            overflow_path.write_text(translate(overflow, 'c', 'c', advanced=True), encoding='utf-8')
            overflow_build = subprocess.run(
                [gcc, '-std=c11', '-O0', str(overflow_path), '-o', str(overflow_executable)],
                capture_output=True, text=True, timeout=30,
            )
            if overflow_build.returncode:
                raise AssertionError('C overflow build failed:\n' + overflow_build.stderr)
            overflow_run = subprocess.run(
                [str(overflow_executable)], capture_output=True, text=True, timeout=10,
            )
            if overflow_run.returncode != 2:
                raise AssertionError(f'checked int64 loop update should trap, got {overflow_run.returncode}')
    print('C scoped for-loop lowering: pass')


import unittest as _unittest


class CForTests(_unittest.TestCase):
    def test_c_scoped_for_loop_lowering(self):
        main()


if __name__ == '__main__':
    main()
