"""C# namespace, method, and string syntax exercised through translation."""

import contextlib
import io
import unittest

from universal_migrator.frontends.csharp import lex_csharp
from universal_migrator.legacy.frontend import Unsupported
from migrator import translate_legacy as translate


def python_stdout(source, *, optimize_ir=True):
    program = translate(source, 'csharp', 'python', optimize_ir=optimize_ir)
    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout):
        exec(compile(program, '<migrated C# fixture>', 'exec'), {'__name__': '__main__'})
    return stdout.getvalue()


class ModernCSharpTests(unittest.TestCase):
    def test_namespaces_and_expression_bodied_methods(self):
        members = '''using System;
            internal static partial class Example {
                private static long Twice(long value) => 2L * value;
                public static void Main() => Console.WriteLine(Twice(21L));
            }'''
        for source in ('namespace Sample.CLI; ' + members, 'namespace Sample.CLI { ' + members + ' }'):
            with self.subTest(source=source):
                self.assertEqual(python_stdout(source), '42\n')

    def test_interpolation_and_multiline_verbatim_text(self):
        source = r'''using System;
            namespace Sample.Output;
            public static class Example {
                private static string Label(string tag, long number, bool enabled)
                    => $"{{{tag}}}: {number - 1L}, {enabled}";
                public static void Main() {
                    string path = @"C:\sample\""quoted"".txt";
                    Console.WriteLine(Label("item", 4L, true));
                    Console.WriteLine($@"Path: {path}
second");
                    Console.WriteLine(@$"Literals: {{text}}, {"a}b"}, {$"{2L}"}");
                    Console.WriteLine($"{(-9223372036854775808L)}");
                    Console.WriteLine("");
                }
            }'''
        expected = '{item}: 3, True\nPath: C:\\sample\\"quoted".txt\nsecond\nLiterals: {text}, a}b, 2\n-9223372036854775808\n\n'
        for optimize in (True, False):
            with self.subTest(optimize=optimize):
                self.assertEqual(python_stdout(source, optimize_ir=optimize), expected)

    def test_crlf_in_verbatim_text_and_diagnostic_positions(self):
        source = 'class C { static void Main() { Console.WriteLine(@"line 1\r\nline 2"); } }'
        self.assertEqual(python_stdout(source), 'line 1\r\nline 2\n')
        with self.assertRaisesRegex(Unsupported, 'line 2:4: unsupported C# character'):
            lex_csharp('@"a\r\nb" #')

    def test_nonportable_formats_and_bad_braces_are_rejected(self):
        with self.assertRaisesRegex(Unsupported, 'unterminated C# interpolation'):
            lex_csharp('$"text {1L')
        for value, diagnostic in (
            ('$"{1L:D2}"', 'alignment and format'),
            ('$"{1L,5}"', 'alignment and format'),
            ('$"{1.2}"', 'interpolation requires'),
            ('$"text }"', 'unescaped closing brace'),
            ('"""plain"""', 'raw string literals'),
        ):
            with self.subTest(value=value):
                source = f'class Example {{ static void Main() {{ Console.WriteLine({value}); }} }}'
                with self.assertRaisesRegex(Unsupported, diagnostic):
                    translate(source, 'csharp', 'python')

    def test_shadowed_console_and_unsupported_apis_remain_rejected(self):
        for source, diagnostic in (
            ('class Console { static void Main() => Console.WriteLine("test"); }', 'current class'),
            ('using Other.Library; class Example { static void Main() {} }', 'unsupported C# using'),
            ('class Example { static async Task Main() {} }', 'async methods require'),
            ('namespace Example; class App { static External value(string path) => new(path); }', 'expected long'),
        ):
            with self.subTest(source=source):
                with self.assertRaisesRegex(Unsupported, diagnostic):
                    translate(source, 'csharp', 'python')


if __name__ == '__main__':
    unittest.main()
