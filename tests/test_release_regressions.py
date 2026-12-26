"""Regression tests for strict arithmetic, selection, hashes and toolchain probes."""
import contextlib
from dataclasses import replace
import io
from itertools import product
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from compiler_pipeline.native import flow_project
from compiler_pipeline.managed_frontend import jdk_launcher
from universal_migrator.legacy.frontend import Unsupported
from migrator import translate
from compiler_pipeline.native import rust_frontend
from test_migrator import NATIVE_ABI, csharp_sdk_available
import compiler_pipeline.native.semantic_core as s


JAVA = '''public class Main {
    public static void main(String[] args) {
        int x = 2147483647;
        x += 1;
        System.out.println(x);
        long y = 9223372036854775807L;
        y++;
        System.out.println(y);
        System.out.println(x / -1);
        System.out.println(x % -1);
        System.out.println(-17 / 5);
        System.out.println(-17 % 5);
        long z = 2147483647 + 1;
        System.out.println(z);
        int n = 0;
        n += 4294967297L;
        System.out.println(n);
        System.out.println(2147483647 + 1L);
        System.out.println(-(-2147483648));
    }
}'''
EXPECTED = '-2147483648\n-9223372036854775808\n-2147483648\n0\n-3\n-2\n-2147483648\n1\n2147483648\n-2147483648\n'
RUST = s.SemanticProfile('rust', rust_overflow_checks=True, rust_panic='unwind')
C = s.SemanticProfile('c', abi=NATIVE_ABI)
CPP = s.SemanticProfile('cpp', abi=NATIVE_ABI)
CLI = Path(__file__).resolve().parents[1] / 'migrator.py'


@unittest.skipUnless(csharp_sdk_available(), '.NET 10 SDK unavailable')
class StrictCSharpTests(unittest.TestCase):
    def test_virtual_and_interface_dispatch_uses_the_concrete_type(self):
        source = '''using System;
interface IValue { long Get(); }
class Base : IValue { public virtual long Get() => 3; }
class Derived : Base { public override long Get() => 2147483647; }
class Other : Base { public new long Get() => 44; }
class Explicit : IValue { long IValue.Get() => 5; }
interface IDefault { long Get() => 7; }
class HasDefault : IDefault { }
class Program {
    static void Main() {
        Base a = new Derived();
        IValue b = a;
        Base c = new Other();
        IValue d = new Other();
        IValue e = new Explicit();
        IDefault f = new HasDefault();
        Console.WriteLine(b.Get() + 1);
        Console.WriteLine(c.Get());
        Console.WriteLine(d.Get());
        Console.WriteLine(new Other().Get());
        Console.WriteLine(e.Get());
        Console.WriteLine(f.Get());
    }
}'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'Program.cs').write_text(source, encoding='utf-8')
            (root / 'test.csproj').write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
                                            '<TargetFramework>net10.0</TargetFramework><OutputType>Exe</OutputType>'
                                            '</PropertyGroup></Project>', encoding='utf-8')
            (root / 'NuGet.Config').write_text('<configuration><packageSources><clear /></packageSources></configuration>',
                                               encoding='utf-8')
            original = subprocess.run(['dotnet', 'run', '--project', 'test.csproj'], cwd=root,
                                      capture_output=True, check=True, timeout=60)
            target = subprocess.run([sys.executable, '-c', translate(source, 'csharp', 'python')],
                                    capture_output=True, check=True, timeout=30)
        self.assertEqual(original.stdout, target.stdout)
        self.assertEqual(target.stdout.decode().splitlines(), ['2147483648', '3', '3', '44', '5', '7'])

    def test_compiled_source_matches_strict_python(self):
        from universal_migrator.bridges.dotnet import PROJECT_FILE, PROJECT_TEXT

        source = '''using System;
class Program {
    static void Main() {
        int x = int.MaxValue;
        x++;
        Console.WriteLine(x);
        long y = -17L;
        Console.Write(y / 5);
        Console.WriteLine(y % 5);
        bool b = x < 0 && y != 0;
        Console.WriteLine(b);
        int i = 0;
        while (i < 3) { i++; }
        if (b) { Console.WriteLine(i); } else { Console.WriteLine(0); }
    }
}'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'Program.cs').write_text(source, encoding='utf-8')
            (root / PROJECT_FILE).write_text(PROJECT_TEXT, encoding='utf-8')
            (root / 'NuGet.Config').write_text('<configuration><packageSources><clear /></packageSources></configuration>',
                                               encoding='utf-8')
            result = subprocess.run(['dotnet', 'build', '-v:q'], cwd=root, capture_output=True, timeout=60)
            self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
            original = subprocess.run(['dotnet', str(next((root / 'bin').rglob('UniversalMigrator.dll')))],
                                      capture_output=True, check=True, timeout=30)
            generated = translate(source, 'csharp', 'python')
            actual = subprocess.run([sys.executable, '-c', generated], capture_output=True, check=True, timeout=30)
            self.assertEqual((original.stdout, original.stderr), (actual.stdout, actual.stderr))

    def test_top_level_and_rejection_boundaries(self):
        result = io.StringIO()
        with contextlib.redirect_stdout(result):
            exec(translate('int x = 3; System.Console.WriteLine(x);', 'csharp', 'python'), {})
        self.assertEqual(result.getvalue(), '3\n')
        for source in ('System.Console.WriteLine(args.Length);',
                       'int x = int.MinValue; int y = -1; System.Console.WriteLine(x / y);',
                       'System.Console.WriteLine("text");'):
            with self.subTest(source=source), self.assertRaisesRegex(Unsupported, 'STRICT_CSHARP_SUBSET_UNSUPPORTED'):
                translate(source, 'csharp', 'python')


class StrictJavaTests(unittest.TestCase):
    @unittest.skipUnless(jdk_launcher(), 'JDK required')
    def test_widths_and_promotion(self):
        generated = translate(JAVA, 'java', 'python')
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exec(compile(generated, '<generated>', 'exec'), {})
        self.assertEqual(output.getvalue(), EXPECTED)

    @unittest.skipUnless(shutil.which('javac') and shutil.which('java'), 'Java toolchain unavailable')
    def test_actual_java_python_differential(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = root / 'Main.java'
            dst = root / 'main.py'
            src.write_text(JAVA, encoding='utf-8')
            subprocess.run(['javac', str(src)], check=True, capture_output=True, timeout=30)
            a = subprocess.run([jdk_launcher() or 'java', '-cp', d, 'Main'], check=True, capture_output=True, timeout=30)
            subprocess.run([sys.executable, str(CLI), str(src), str(dst), '--from', 'java', '--to', 'python'],
                           check=True, capture_output=True, timeout=30)
            b = subprocess.run([sys.executable, str(dst)], check=True, capture_output=True, timeout=30)
            self.assertEqual((a.returncode, a.stdout, a.stderr), (b.returncode, b.stdout, b.stderr))
            self.assertEqual(a.stdout.decode().splitlines(), EXPECTED.splitlines())

    @unittest.skipUnless(jdk_launcher(), 'JDK required')
    def test_long_arithmetic_chains_compile_and_wrap(self):
        for width, length in product((32, 64), (2, 99, 100, 110, 400, 1900)):
            typ, suffix = ('int', '') if width == 32 else ('long', 'L')
            maximum = (1 << (width - 1)) - 1
            expression = '+'.join(['x'] + [f'1{suffix}'] * length)
            source = ('public class Main { public static void main(String[] args) {'
                      f'{typ} x={maximum}{suffix}; System.out.println({expression});'
                      '}}')
            with self.subTest(width=width, length=length):
                generated = translate(source, 'java', 'python')
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    exec(compile(generated, '<generated>', 'exec'), {})
                self.assertEqual(output.getvalue(), f'{length - maximum - 2}\n')

    @unittest.skipUnless(jdk_launcher(), 'JDK required')
    def test_fixed_width_arithmetic_matches_integer_model(self):
        for left_width, right_width in product((32, 64), repeat=2):
            width = max(left_width, right_width)
            sign_bit = 1 << (width - 1)
            printed, expected = [], []
            limits = lambda bits: (-(1 << (bits - 1)), -17, -1, 1, 5, (1 << (bits - 1)) - 1)
            for left, right in product(limits(left_width), limits(right_width)):
                quotient = abs(left) // abs(right)
                if (left < 0) != (right < 0):
                    quotient = -quotient
                for symbol, value in (
                    ('+', left + right), ('-', left - right), ('*', left * right),
                    ('/', quotient), ('%', left - quotient * right),
                ):
                    a = str(left) + ('L' if left_width == 64 else '')
                    b = str(right) + ('L' if right_width == 64 else '')
                    printed.append(f'System.out.println({a} {symbol} {b});')
                    expected.append(str((value + sign_bit) % (2 * sign_bit) - sign_bit))
            source = ('public class Main { public static void main(String[] args) {'
                      + ''.join(printed) + '}}')
            output = io.StringIO()
            with self.subTest(left_width=left_width, right_width=right_width), contextlib.redirect_stdout(output):
                exec(compile(translate(source, 'java', 'python'), '<generated>', 'exec'), {})
                self.assertEqual(output.getvalue().splitlines(), expected)

    @unittest.skipUnless(jdk_launcher(), 'JDK required')
    def test_javac_tree_drives_overload_and_branch_lowering(self):
        source = '''public class Example {
            public static void main(String[] args) {
                int x = 0, y = 3;
                while (x < y) { x++; }
                boolean active = false;
                if (active) { x = 1 / 0; }
                else { x += Math.floorMod(-5L, 3) << 32; }
                System.out.println(x);
                System.out.println(active && (1 / 0 == 0));
                System.out.println(Long.rotateLeft(1L, 63));
            }
        }'''
        output = io.StringIO()
        with patch('compiler_pipeline.native.java_scalar.Parser', side_effect=AssertionError('unexpected legacy parser')):
            generated = translate(source, 'java', 'python')
        with contextlib.redirect_stdout(output):
            exec(compile(generated, '<generated>', 'exec'), {})
        self.assertEqual(output.getvalue().splitlines(), ['4', 'false', '-9223372036854775808'])

    @unittest.skipUnless(jdk_launcher(), 'JDK required')
    def test_javac_rejection_reaches_strict_dispatcher(self):
        source = JAVA.replace('int x = 2147483647;', 'final int x = 2147483647;')
        with self.assertRaisesRegex(Unsupported, 'JAVA_FRONTEND_REJECTED'):
            translate(source, 'java', 'python')

    def test_missing_jdk_fails_closed(self):
        with patch('compiler_pipeline.managed_frontend.jdk_launcher', return_value=None):
            with self.assertRaisesRegex(Unsupported, 'JAVA_FRONTEND_UNAVAILABLE'):
                translate(JAVA, 'java', 'python')

    def test_no_implicit_legacy_fallback(self):
        for source in ('System.out.println(1 / 0);', 'int x = 2147483648;',
                       'int x = 1L;', 'System.out.println(args.length);',
                       'while (true) {}', 'int x = 0; x = 1L;'):
            with self.subTest(source=source):
                text = 'public class Main { public static void main(String[] args) {' + source + '} }'
                with self.assertRaises(Unsupported):
                    translate(text, 'java', 'python')
        for lang in ('python', 'csharp', 'c', 'cpp', 'rust'):
            with self.assertRaisesRegex(Unsupported, 'SEMANTIC_PATH_UNAVAILABLE'):
                translate('unused', lang, 'java')
        self.assertIn('print', translate('print(1)', 'python', 'python', legacy_portable=True))

    def test_cli_rejects_without_creating_artifact(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = root / 'main.py'; src.write_text('print(1)')
            dst = root / 'output.py'
            command = [sys.executable, str(CLI), str(src), str(dst), '--from', 'python', '--to', 'python']
            result = subprocess.run(command, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 2)
            self.assertIn('SEMANTIC_PATH_UNAVAILABLE', result.stderr)
            self.assertFalse(dst.exists())
            result = subprocess.run(command + ['--legacy-portable'], capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('warning: --legacy-portable is deprecated', result.stderr)
            self.assertTrue(dst.is_file())


class RustSelectionTests(unittest.TestCase):
    def test_unselected_calls_not_resolved(self):
        source = ('pub fn increment(x:u32)->u32 { x.wrapping_add(1u32) } '
                  'pub fn twice(x:u32)->u32 { increment(increment(x)) } '
                  'pub fn other(x:u32)->u32 { x }')
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'source.rs'; path.write_text(source)
            selected = rust_frontend.extract(path, RUST, ['other', 'increment'], allow_uncompiled=True)
            self.assertEqual([f.name for f in selected], ['other', 'increment'])
            self.assertEqual(s.evaluate(selected[1], {'x': 2**32 - 1}), 0)
            with self.assertRaisesRegex(s.SemanticError, 'FUNCTION_UNRESOLVED'):
                rust_frontend.extract(path, RUST, ['missing'], allow_uncompiled=True)
            with self.assertRaisesRegex(s.SemanticError, 'unresolved expression: increment'):
                rust_frontend.extract(path, RUST, ['twice'], allow_uncompiled=True)
            with self.assertRaisesRegex(s.SemanticError, 'DOMAIN_INVALID'):
                rust_frontend.extract(path, RUST, ['other'], bounds={'increment': {'x': (0, 1)}}, allow_uncompiled=True)


@unittest.skipUnless(shutil.which('clang'), 'Clang AST extraction unavailable')
class HashTests(unittest.TestCase):
    def test_flow_project_relocation(self):
        reports = []
        with tempfile.TemporaryDirectory() as d:
            for folder in ('a', 'different-dir'):
                root = Path(d) / folder; root.mkdir()
                (root / 'src.c').write_text('int calc(int x) { return x > 0 ? x - 1 : x; }')
                config = {'target_profile': {'language': 'cpp', 'abi': NATIVE_ABI}, 'selections': [
                    {'file': 'src.c', 'functions': ['calc'],
                     'source_profile': {'language': 'c', 'abi': NATIVE_ABI}}]}
                reports.append(flow_project.migrate(root, config, root / 'out', trusted=True))
            a, b = reports
            for name in ('semantic_digest', 'ir_digest', 'artifact_digest', 'code_digest', 'files'):
                self.assertEqual(a[name], b[name], name)
            self.assertNotEqual(a['provenance_digest'], b['provenance_digest'])
            self.assertNotEqual(a['report_digest'], b['report_digest'])

    def test_scalar_semantics_and_provenance_independent(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'src.c'
            path.write_text('int calc(int x) { return x; }')
            f = s.clang_extract(path, C, ['calc'], trusted=True)[0]
            moved = replace(f, span=s.Span('/different/src.c', 0, 1), source_digest='different')
            self.assertEqual(s.semantic_digest(f), s.semantic_digest(moved))
            self.assertNotEqual(s.provenance_digest(f, []), s.provenance_digest(moved, []))
            changed = replace(f, body=s.Expr('literal', f.returns, value=1))
            self.assertNotEqual(s.semantic_digest(f), s.semantic_digest(changed))
            self.assertNotEqual(s.artifact_digest({'x': 'a'}), s.artifact_digest({'x': 'b'}))


class ToolchainTests(unittest.TestCase):
    def test_probe_falls_back_without_dropping_flags(self):
        flags = ['-fsanitize=undefined', '-fno-sanitize-recover=undefined']
        ok = {'returncode': 0, 'stdout': b'', 'stderr': b'', 'timeout': False}
        fail = {**ok, 'returncode': 1, 'stderr': b'UBSan missing'}
        with patch.object(s.shutil, 'which', side_effect=lambda tool: '/tools/' + tool), \
             patch.object(s, '_run', side_effect=[fail, ok, ok]) as run:
            tool, probes = s.native_verification_tool('c', flags)
        self.assertEqual(tool, '/tools/gcc')
        self.assertEqual(len(probes), 2)
        for call in run.call_args_list[:2]:
            self.assertTrue(all(flag in call.args[0] for flag in flags))

    def test_probe_missing_tool_is_unavailable(self):
        with patch.object(s.shutil, 'which', return_value=None):
            cert = s.differential_verify('int main(void){return 0;}', 'int main(void){return 0;}',
                                         C, CPP, [''], trusted=True)
        self.assertEqual(cert['status'], 'TOOL_UNAVAILABLE')
        self.assertFalse(cert['proof'])
        self.assertEqual(len(cert['compiler_runs']['source']['probes']), 2)


if __name__ == '__main__':
    unittest.main()
