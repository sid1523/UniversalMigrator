"""Focused Rust bounded range-for migration regressions."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from compiler_pipeline.managed_frontend import jdk_launcher
from universal_migrator.legacy.frontend import Unsupported
from migrator import translate_legacy as translate


SOURCE = '''
fn low(log: &mut i64) -> i64 {
    *log = *log + 1i64;
    return 1i64;
}
fn high(log: &mut i64) -> i64 {
    *log = *log * 10i64 + 2i64;
    return 4i64;
}
fn main() {
    let mut log: i64 = 0i64;
    let mut total: i64 = 0i64;
    for i in low(&mut log)..high(&mut log) {
        total = total + i;
    }
    println!("{}", total);
    println!("{}", log);

    let mut shadow: i64 = 90i64;
    for shadow in 0i64..2i64 { }
    println!("{}", shadow);

    let mut changed: i64 = 0i64;
    for mut i in 0i64..3i64 {
        i = i + 10i64;
        changed = changed + i;
    }
    println!("{}", changed);

    let mut visits: i64 = 0i64;
    for i in 0i64..8i64 {
        if i == 2i64 { continue; }
        if i == 5i64 { break; }
        visits = visits + i;
    }
    println!("{}", visits);

    let mut pairs: i64 = 0i64;
    for i in 0i64..2i64 {
        for j in 0i64..3i64 { pairs = pairs + 1i64; }
    }
    println!("{}", pairs);

    for scoped in 0i64..1i64 { }
    let scoped: i64 = 7i64;
    println!("{}", scoped);

    let mut edge: i64 = 0i64;
    for i in 9223372036854775806i64..=9223372036854775807i64 {
        edge = edge + 1i64;
    }
    println!("{}", edge);

    let mut empty: i64 = 0i64;
    for i in 3i64..1i64 { empty = empty + 1i64; }
    for i in 3i64..=2i64 { empty = empty + 1i64; }
    println!("{}", empty);
}
'''
EXPECTED = '6\n12\n90\n33\n8\n6\n7\n2\n0\n'


def run_target(target, source):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        names = {
            'python': 'main.py', 'c': 'main.c', 'cpp': 'main.cpp',
            'java': 'Main.java', 'rust': 'main.rs',
        }
        name = names[target]
        generated = translate(source, 'rust', target, advanced=True)
        path = root / name
        path.write_text(generated, encoding='utf-8')

        def run(command):
            return subprocess.run(
                command, cwd=root, capture_output=True, text=True, timeout=60,
            )

        if target == 'python':
            command = [sys.executable, name]
        elif target == 'java':
            built = run(['javac', '--release', '8', name])
            if built.returncode:
                raise AssertionError('Java compile failed:\n' + built.stderr)
            command = [jdk_launcher() or 'java', '-cp', str(root), 'Main']
        elif target == 'rust':
            from compiler_pipeline.native_tools import msvc_rust_env
            built = subprocess.run(
                ['rustc', '--edition=2021', name, '-o', 'program'],
                cwd=root, env=msvc_rust_env(), capture_output=True, text=True, timeout=60,
            )
            if built.returncode:
                raise AssertionError('Rust compile failed:\n' + built.stderr)
            command = [str(root / 'program')]
        else:
            compiler = 'gcc' if target == 'c' else 'g++'
            standard = '-std=c11' if target == 'c' else '-std=c++17'
            built = run([compiler, standard, '-O2', name, '-o', 'program'])
            if built.returncode:
                raise AssertionError(f'{target} compile failed:\n' + built.stderr)
            command = [str(root / 'program')]

        result = run(command)
        if result.returncode:
            raise AssertionError(f'{target} run failed:\n' + result.stderr)
        return result.stdout


class RustRangeForTests(unittest.TestCase):
    def test_ranges_compile_and_match_on_native_rust_and_cross_targets(self):
        for target in ('python', 'c', 'cpp', 'java', 'rust'):
            with self.subTest(target=target):
                from compiler_pipeline.native_tools import rust_linker_available
                if target == 'rust' and not rust_linker_available():
                    self.skipTest('rustc native linker unavailable')
                self.assertEqual(run_target(target, SOURCE), EXPECTED)

    def test_unsupported_iterator_patterns_and_open_ranges_are_diagnostic(self):
        for loop in (
            'for x in values { }',
            'for (x, y) in 0i64..3i64 { }',
            'for x in ..3i64 { }',
            'for x in 0i64.. { }',
            'for x in 0i64..= { }',
        ):
            with self.subTest(loop=loop), self.assertRaises(Unsupported):
                translate('fn main() { ' + loop + ' }', 'rust', 'python', advanced=True)

    def test_immutable_range_binding_cannot_be_assigned(self):
        source = '''fn main() {
    for i in 0i64..2i64 { i = i + 1i64; }
}'''
        with self.assertRaisesRegex(Unsupported, 'assignment to immutable variable'):
            translate(source, 'rust', 'python', advanced=True)

    def test_immutable_binder_does_not_inherit_outer_mutability(self):
        source = '''fn main() {
    let mut i: i64 = 9i64;
    for i in 0i64..2i64 { i = i + 1i64; }
}'''
        with self.assertRaisesRegex(Unsupported, 'immutable or escaping reference assignment'):
            translate(source, 'rust', 'python', advanced=True)

    def test_range_binding_does_not_escape_its_loop(self):
        source = '''fn main() {
    for scoped in 0i64..1i64 { }
    println!("{}", scoped);
}'''
        with self.assertRaisesRegex(Unsupported, 'uninitialized or out-of-scope variable scoped'):
            translate(source, 'rust', 'python', advanced=True)

    def test_unsupported_float_endpoint_has_a_clear_diagnostic(self):
        source = 'fn main() { for i in 0.0..2.0 { } }'
        with self.assertRaisesRegex(Unsupported, 'Rust range end must be a supported signed 64-bit integer expression'):
            translate(source, 'rust', 'python', advanced=True)


if __name__ == '__main__':
    unittest.main()
