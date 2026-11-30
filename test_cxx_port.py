"""Regression coverage for C-specific expressions in the C++ port."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from cxx_port import translate_cxx
from frontend import Unsupported


@unittest.skipUnless(shutil.which('clang') and shutil.which('clang++'), 'requires clang and clang++')
class CxxPortTests(unittest.TestCase):
    def test_pointer_conversions_and_character_width_match_c(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'value.h').write_text('''#ifndef MIG_VALUE_H
#define MIG_VALUE_H
typedef struct { int n; } Value;
#endif
''', encoding='utf-8')
            source = root / 'program.c'
            source.write_text('''#include "value.h"
#include <stdio.h>
#include <stdlib.h>
#define UNBOX(value) get(value)
static int get(Value *value) { return value->n; }
static int add(int n) { return n + 2; }
int main(void) {
    Value *box = malloc(sizeof(Value));
    if (!box) return 1;
    const void *callback = add;
    box->n = ((int (*)(int))callback)(37);
    printf("%d %zu\\n", UNBOX((void *)box), sizeof('a'));
    free(box);
    return 0;
}
''', encoding='utf-8')
            generated = root / 'generated.cpp'
            generated.write_bytes(translate_cxx(source))
            self.assertIn('static_cast<Value *>(', generated.read_text(encoding='utf-8'))
            outputs = []
            for compiler, standard, path in [('clang', 'c11', source), ('clang++', 'c++17', generated)]:
                executable = root / (path.stem + '.exe')
                subprocess.run([compiler, f'-std={standard}', str(path), '-o', str(executable)], check=True,
                               capture_output=True, timeout=30)
                result = subprocess.run([str(executable)], check=True, capture_output=True, text=True, timeout=10)
                outputs.append(result.stdout)
            self.assertEqual(outputs[0], outputs[1])

    def test_quoted_header_cannot_leave_source_tree(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / 'project'
            project.mkdir()
            (root / 'outside.h').write_text('#define N 1\n', encoding='utf-8')
            source = project / 'input.c'
            source.write_text('#include "../outside.h"\nint main(void) { return N; }\n', encoding='utf-8')
            with self.assertRaisesRegex(Unsupported, 'quoted header outside source directory'):
                translate_cxx(source)


if __name__ == '__main__':
    unittest.main()
