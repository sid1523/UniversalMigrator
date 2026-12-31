"""Regression tests for java-csharp pending conformance boundaries and generic throws reflection."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline import java_csharp
from compiler_pipeline.java_csharp import JavaCSharpError

if java_csharp.csc() is None:
    raise unittest.SkipTest('no Roslyn csc compiler')

PENDING = Path(__file__).resolve().parent.parent / 'validation' / 'java_csharp_pending' / 'conformance'


class JavaCSharpPendingBoundaries(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        try:
            java_csharp.toolchain()   # not on import: every pytest worker would start its own JVM at once
        except JavaCSharpError as error:
            raise unittest.SkipTest(str(error)) from error

    def setUp(self):
        self._temporary = TemporaryDirectory()
        self.root = Path(self._temporary.name)
        self.addCleanup(self._temporary.cleanup)

    def test_method_get_generic_exception_types_matches_jvm(self):
        source = self.root / 'GenericThrows.java'
        source.write_text(
            '\n'.join([
                'import java.io.IOException;',
                'import java.lang.reflect.Method;',
                'import java.util.Arrays;',
                'import java.util.List;',
                'public class GenericThrows<E extends Exception> {',
                '    public void clsVar() throws E {}',
                '    public void plain() throws IOException {}',
                '    public <X extends IOException> void mixed(List<String> s) throws X, IllegalStateException {}',
                '    public static void main(String[] args) throws Exception {',
                '        for (String name : new String[]{"clsVar", "plain", "mixed"}) {',
                '            Method m = name.equals("mixed")',
                '                ? GenericThrows.class.getDeclaredMethod(name, List.class)',
                '                : GenericThrows.class.getDeclaredMethod(name);',
                '            System.out.println(name + ": " + Arrays.toString(m.getGenericExceptionTypes()));',
                '        }',
                '    }',
                '}',
            ]),
            encoding='utf-8',
        )
        result = java_csharp.compare(
            [source],
            self.root / 'out',
            main='GenericThrows',
            runs=[{'args': []}],
            use_daemon=False,
        )
        self.assertEqual(result['runs'][0]['output'], 'match', result['runs'][0])
        self.assertEqual(result['runs'][0]['java_exit'], 0)
        self.assertEqual(result['runs'][0]['csharp_exit'], 0)

    def test_locale_formats_traps_on_currency_after_matching_prefix(self):
        src = PENDING / 'LocaleFormats.java'
        expected = (PENDING / 'expected' / 'LocaleFormats.txt').read_text(encoding='utf-8').splitlines()
        mig = java_csharp.migrate([src], self.root / 'locale_out', main='LocaleFormats', use_daemon=False)
        built = java_csharp.build(mig)
        done = subprocess.run(
            java_csharp.run_command(built),
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=60,
        )
        self.assertEqual(done.returncode, 70)
        self.assertIn('java.util.Currency of a number format', done.stderr)
        self.assertEqual(done.stdout.splitlines(), expected[:14])

    def test_generics_reflect_rejects_only_record_components_and_annotated_type(self):
        src = PENDING / 'GenericsReflect.java'
        with self.assertRaises(JavaCSharpError) as ctx:
            java_csharp.migrate([src], self.root / 'generics_out', main='GenericsReflect', use_daemon=False)
        message = str(ctx.exception)
        self.assertNotIn('getGenericExceptionTypes()', message)
        self.assertIn('java.lang.Class#getRecordComponents()', message)
        self.assertIn('java.lang.reflect.Method#getAnnotatedReturnType()', message)


if __name__ == '__main__':
    unittest.main()
