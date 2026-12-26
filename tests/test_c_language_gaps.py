"""Regression checks for sequencing C logical operands with scalar pointers."""
import shutil
import subprocess
import tempfile
from pathlib import Path

from universal_migrator.legacy.frontend import Unsupported
from migrator import translate_legacy as translate


SOURCE = r'''#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdbool.h>
static bool bump_to_two(int64_t *x) {
    *x = *x + 1LL;
    return *x == 2LL;
}
int main(void) {
    int64_t x = 1LL;
    if (bump_to_two(&x) && x == 2LL) {
        printf("%" PRId64 "\n", (int64_t)(x));
    }
    x = 1LL;
    if (bump_to_two(&x) || bump_to_two(&x)) {
        printf("%" PRId64 "\n", (int64_t)(x));
    }
    return 0;
}
'''


def main():
    generated = translate(SOURCE, 'c', 'c', advanced=True)
    # Compound effects inside one comparison are still rejected because C
    # does not sequence the comparison's operand evaluations.
    unsafe = SOURCE.replace(
        'bump_to_two(&x) && x == 2LL',
        'bump_to_two(&x) == bump_to_two(&x) && x == 2LL',
        1,
    )
    try:
        translate(unsafe, 'c', 'c', advanced=True)
    except Unsupported:
        pass
    else:
        raise AssertionError('unsequenced pointer-mutating calls were accepted')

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
            if run.stdout != '2\n2\n':
                raise AssertionError(f'expected short-circuit output, received {run.stdout!r}')
    print('C sequenced logical effects: pass')


import unittest as _unittest


class CLanguageGapTests(_unittest.TestCase):
    def test_c_sequenced_logical_effects(self):
        main()


if __name__ == '__main__':
    main()
