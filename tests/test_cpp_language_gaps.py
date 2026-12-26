"""Focused C++ reference-call sequencing regression tests."""
import subprocess
import tempfile
from pathlib import Path

from universal_migrator.legacy.frontend import Unsupported
from migrator import translate_legacy as translate


SOURCE = r'''#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
bool stop_after_increment(int64_t &value) {
    value = value + 1LL;
    return false;
}
bool add_ten(int64_t &value) {
    value = value + 10LL;
    return true;
}
int main(void) {
    int64_t and_value = 0LL;
    if (stop_after_increment(and_value) && add_ten(and_value)) {
    }
    printf("%" PRId64 "\n", (int64_t)(and_value));
    int64_t or_value = 0LL;
    if (add_ten(or_value) || add_ten(or_value)) {
    }
    printf("%" PRId64 "\n", (int64_t)(or_value));
    return 0;
}
'''


def main():
    generated = translate(SOURCE, 'cpp', 'cpp', advanced=True)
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
            raise AssertionError('C++ compile failed: ' + compiled.stderr)
        ran = subprocess.run([str(program)], capture_output=True, text=True, timeout=10)
        if ran.returncode:
            raise AssertionError('generated program failed: ' + ran.stderr)
        assert ran.stdout == '1\n10\n', repr(ran.stdout)

    # The whole logical operand may be a mutating call. Wrapping that call in
    # another operator still has unspecified subexpression evaluation order.
    composite = SOURCE.replace(
        'stop_after_increment(and_value) && add_ten(and_value)',
        'stop_after_increment(and_value) && (add_ten(and_value) == true)',
    )
    try:
        translate(composite, 'cpp', 'cpp', advanced=True)
    except Unsupported as exc:
        assert 'effectful reference call' in str(exc)
    else:
        raise AssertionError('compound effectful C++ logical operand was accepted')

    print('C++ sequencing regressions passed')


import unittest as _unittest


class CppLanguageGapTests(_unittest.TestCase):
    def test_cpp_sequencing_regressions(self):
        main()


if __name__ == '__main__':
    main()
