"""Regression coverage for C-specific expressions in the C++ port."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from compiler_pipeline.native.cxx_port import _rewrite, migrate_cxx_workspace, translate_cxx
from universal_migrator.legacy.frontend import Unsupported


class KeywordFieldRenameTests(unittest.TestCase):
    def test_a_renamed_field_leaves_includes_and_directives_alone(self):
        raw = b'#include <class.h>\n#pragma class\nstruct s { int class; };\n'
        at = raw.index(b'class;')
        field = {'kind': 'FieldDecl', 'name': 'class', 'loc': {'offset': at, 'tokLen': 5}}
        ast = {'kind': 'TranslationUnitDecl', 'inner': [{'kind': 'RecordDecl', 'name': 's', 'loc': {'offset': raw.index(b's {'), 'tokLen': 1}, 'inner': [field]}]}
        output, renamed = _rewrite(raw, ast, 's.c', 'um_')
        self.assertEqual(renamed, {'class': 'um_class'})
        self.assertEqual(output, raw.replace(b'int class;', b'int um_class;'))


@unittest.skipUnless(shutil.which('clang') and shutil.which('clang++'), 'requires clang and clang++')
class CxxPortTests(unittest.TestCase):
    def test_exports_c_function_linkage_after_macro_projection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'library.c'
            source.write_text(
                '#define RESULT int\n'
                'extern RESULT answer(void), unused(void);\n'
                'RESULT answer(void) { return 42; }\n',
                encoding='utf-8',
            )
            client = root / 'client.c'
            client.write_text('int answer(void);\nint main(void) { return answer() != 42; }\n', encoding='utf-8')
            generated = root / 'library.cpp'
            generated.write_bytes(translate_cxx(source))
            obj = root / 'client.o'
            executable = root / 'client.exe'
            subprocess.run(['clang', '-std=c11', '-c', str(client), '-o', str(obj)],
                           check=True, capture_output=True, timeout=30)
            subprocess.run(['clang++', '-std=c++17', str(generated), str(obj), '-o', str(executable)],
                           check=True, capture_output=True, timeout=30)
            subprocess.run([str(executable)], check=True, capture_output=True, timeout=10)

    def test_keyword_binding_is_consistent_across_units_and_macro_arguments(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            source = work / 'source'
            source.mkdir()
            output = work / 'ported'
            (source / 'api.h').write_text('int xor(int value);\n', encoding='utf-8')
            (source / 'lib.c').write_text('#include "api.h"\nint xor(int value) { return value + 1; }\n', encoding='utf-8')
            (source / 'main.c').write_text(r'''#include "api.h"
#include <stdio.h>
#define APPLY(operation, value) operation(value)
int main(void) {
    char *text = "xor";
    int um_cport_xor = 4;
    printf("%s %d\n", text, APPLY(xor, um_cport_xor));
}
''', encoding='utf-8')
            report = migrate_cxx_workspace(source, output, ['main.c', 'lib.c'])
            self.assertEqual(report['renamed_identifiers'], {'xor': 'um_cport__xor'})
            observed = []
            for cwd, compiler, names in [(source, 'clang', ['main.c', 'lib.c']), (output, 'clang++', ['main.cpp', 'lib.cpp'])]:
                exe = cwd / 'run.exe'
                subprocess.run([compiler, *names, '-o', str(exe)], cwd=cwd, check=True, capture_output=True, timeout=30)
                observed.append(subprocess.check_output([str(exe)], cwd=cwd, timeout=10).splitlines())
            self.assertEqual(observed, [[b'xor 5'], [b'xor 5']])

    def test_keyword_rename_rejects_an_argument_also_stringified(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'app.c'
            source.write_text('''#include <stdio.h>
void xor(void) {}
#define CALL(operation) do { puts(#operation); operation(); } while (0)
int main(void) { CALL(xor); }
''', encoding='utf-8')
            with self.assertRaisesRegex(Unsupported, 'transforming macro expansion'):
                translate_cxx(source)

    def test_register_and_declared_enum_values_survive_porting(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            original = work / 'app.c'
            original.write_text(r'''#include <stdio.h>
enum Mode { idle = 0, negative = -3, other };
struct Item { enum Mode mode; };
int main(void) {
    register const int count = sizeof("register");
    struct Item item = {-3};
    printf("%d %d\n", count, item.mode);
}
''', encoding='utf-8')
            generated = work / 'app.cpp'
            port = translate_cxx(original)
            generated.write_bytes(port)
            self.assertNotIn(b'register const', port)
            self.assertIn(b'"register"', port)
            self.assertIn(b'static_cast<enum Mode>(-3)', port)
            observed = []
            for compiler, standard, path in [('clang', 'c11', original), ('clang++', 'c++17', generated)]:
                executable = work / (compiler + '.exe')
                subprocess.run([compiler, '-std=' + standard, str(path), '-o', str(executable)],
                               check=True, capture_output=True, timeout=30)
                run = subprocess.run([str(executable)], check=True, capture_output=True, timeout=10)
                observed.append(run.stdout.splitlines())
            self.assertEqual(observed, [[b'9 -3'], [b'9 -3']])

    def test_project_ports_two_units_with_shared_angle_header(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / 'project'
            include = project / 'include'
            include.mkdir(parents=True)
            (include / 'counter.h').write_text('''#ifndef UM_COUNTER_H
#define UM_COUNTER_H
typedef struct { int count; } Counter;
Counter *counter_new(int count);
#endif
''', encoding='utf-8')
            (project / 'counter.c').write_text('''#include <counter.h>
#include <stdlib.h>
Counter *counter_new(int count) {
    Counter *result = malloc(sizeof(*result));
    if (result) { result->count = count; }
    return result;
}
''', encoding='utf-8')
            (project / 'app.c').write_text(r'''#include <counter.h>
#include <stdio.h>
#include <stdlib.h>
int main(void) {
    Counter *value = counter_new(COUNTER_SEED);
    if (!value) return 1;
    printf("%d\n", value->count);
    free(value);
}
''', encoding='utf-8')
            output = root / 'migrated'
            defines = ['COUNTER_SEED=-31']
            report = migrate_cxx_workspace(project, output, iter(['app.c', 'counter.c']),
                                           include_dirs=['include'], defines=defines)
            self.assertEqual(set(report['inputs']), {'app.c', 'counter.c', 'include/counter.h'})
            self.assertEqual(report['defines'], defines)
            self.assertIn('static_cast<Counter *>(', (output / 'counter.cpp').read_text(encoding='utf-8'))
            observed = []
            for tool, flags, cwd, sources in [('clang', ['-std=c11', '-I', 'include', '-DCOUNTER_SEED=-31'], project, ['app.c', 'counter.c']),
                                               ('clang++', ['-std=c++17'], output, ['app.cpp', 'counter.cpp'])]:
                exe = cwd / 'run.exe'
                subprocess.run([tool, *flags, *sources, '-o', str(exe)], cwd=cwd, capture_output=True, check=True, timeout=30)
                run = subprocess.run([str(exe)], cwd=cwd, capture_output=True, check=True, timeout=10)
                observed.append((run.stdout, run.stderr))
            self.assertEqual(observed[0], observed[1])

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
                subprocess.run([shutil.which(compiler), f'-std={standard}', str(path), '-o', str(executable)], check=True,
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

    def test_mixed_header_guards_and_inactive_includes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'first.h').write_text('''// file header
#pragma once
typedef struct { int count; } Value;
#include "second.h"
''')
            (root / 'second.h').write_text('''#ifndef EXAMPLE_SECOND_H
#define EXAMPLE_SECOND_H
#include "first.h" /* guarded cycle */
#if defined(UNAVAILABLE_PLATFORM)
#include "unavailable.h"
#endif
static Value make_value(void) { Value v = {41}; return v; }
#endif
''')
            source = root / 'app.c'
            source.write_text('''#include "first.h" // comment
#include "second.h"
#include "stdio.h"
int main(void) { printf("%d\\n", make_value().count + 1); }
''')
            translated = root / 'app.cpp'
            translated.write_bytes(translate_cxx(source))
            results = []
            for compiler, path in [('clang', source), ('clang++', translated)]:
                executable = root / f'{compiler}.exe'
                subprocess.run([shutil.which(compiler), str(path), '-o', str(executable)],
                               check=True, capture_output=True, timeout=30)
                results.append(subprocess.check_output([str(executable)], timeout=10).splitlines())
            self.assertEqual(results, [[b'42'], [b'42']])

    def test_unguarded_active_header_cycle_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'cycle.h').write_text('#include "cycle.h"\n')
            source = root / 'app.c'
            source.write_text('#include "cycle.h"\nint main(void) { return 0; }\n')
            with self.assertRaisesRegex(Unsupported, 'active recursive project include'):
                translate_cxx(source)

    def test_expanded_macro_preserves_stringification_and_runtime_cast(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source'
            source.mkdir()
            (source / 'app.c').write_text(r'''#include <stdio.h>
#include <stdbool.h>
static int value(int *p) { return p ? *p : 0; }
#define SHOW(p) (puts(#p), value(p))
int main(void) {
    int n = 42; void *data = &n; bool active = n != 0;
    if (active) printf("%d %d\n", SHOW(data), value(NULL));
}
''')
            output = root / 'generated'
            result = migrate_cxx_workspace(source, output, ['app.c'])
            self.assertEqual(result['macro_projected_units'], ['app.c'])
            executable = root / 'app.exe'
            subprocess.run([shutil.which('clang++'), str(output / 'app.cpp'), '-o', str(executable)],
                           check=True, capture_output=True, timeout=30)
            self.assertEqual(subprocess.check_output([str(executable)], timeout=10).splitlines(), [b'data', b'42 0'])

    @unittest.skipUnless(shutil.which('cmake') and shutil.which('ninja'), 'CMake and Ninja required')
    def test_evaluated_cmake_target_preserves_archive_order_and_per_unit_options(self):
        from repository_engine.cxx_target import port_cmake_target

        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            root = work / 'repo'
            root.mkdir()
            build = work / 'build'
            query = build / '.cmake/api/v1/query/codemodel-v2'
            query.parent.mkdir(parents=True)
            query.touch()
            (root / 'CMakeLists.txt').write_text('''cmake_minimum_required(VERSION 3.15)
project(example LANGUAGES C CXX)
add_library(inner STATIC inner.c)
target_compile_definitions(inner PRIVATE SEED=40)
add_library(outer STATIC outer.c)
target_compile_definitions(outer PRIVATE SEED=2)
target_link_libraries(outer PUBLIC inner)
add_executable(app app.c)
target_link_libraries(app PRIVATE outer)
add_executable(unrelated EXCLUDE_FROM_ALL other.cpp)
''')
            (root / 'inner.c').write_text('int base(void) { return SEED; }\n')
            (root / 'outer.c').write_text('int base(void);\nint total(void) { return SEED + base(); }\n')
            (root / 'app.c').write_text('int total(void);\nint main(void) { return total() != 42; }\n')
            (root / 'other.cpp').write_text('#error unrelated C++ target\n')
            subprocess.run(['cmake', '-G', 'Ninja', '-S', str(root), '-B', str(build)],
                           check=True, capture_output=True, timeout=60)
            index, = (build / '.cmake/api/v1/reply').glob('index-*.json')
            output = work / 'generated'
            report = port_cmake_target(root, index, 'app', output)
            self.assertEqual(report['archives'], ['inner', 'outer'])
            self.assertEqual(set(report['outputs']), {'app.cpp', 'inner.cpp', 'outer.cpp'})
            self.assertEqual(report['unit_options']['inner.c']['defines'], ('SEED=40',))
            self.assertEqual(report['unit_options']['outer.c']['defines'], ('SEED=2',))
            generated_build = work / 'generated-build'
            subprocess.run(['cmake', '-G', 'Ninja', '-S', str(output), '-B', str(generated_build)],
                           check=True, capture_output=True, timeout=60)
            subprocess.run(['cmake', '--build', str(generated_build)], check=True, capture_output=True, timeout=60)
            executable = generated_build / ('app.exe' if sys.platform == 'win32' else 'app')
            subprocess.run([str(executable)], check=True, capture_output=True, timeout=10)


if __name__ == '__main__':
    unittest.main()
