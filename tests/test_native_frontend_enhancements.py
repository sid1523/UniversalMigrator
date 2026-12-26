"""Regression checks for native conditions, operator tokens, and C# scopes."""
import contextlib
import io
import unittest

from universal_migrator.legacy.frontend import Unsupported
from migrator import translate_legacy as translate


def run_as_python(source, language, **options):
    generated = translate(source, language, 'python', **options)
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        exec(compile(generated, '<translated fixture>', 'exec'), {'__name__': '__main__'})
    return output.getvalue()


def csharp_main(body):
    return 'using System; class Program { static void Main() { ' + body + ' } }'


class NativeConditionTests(unittest.TestCase):
    def test_typed_conditions_compose_with_else_if(self):
        c_family_source = r'''
            int main(void) {
                if (1LL > 2LL || 1LL == 2LL) { printf("%" PRId64 "\n", (int64_t)(0LL)); }
                else if (1LL < 2LL && 3LL < 4LL) { printf("%" PRId64 "\n", (int64_t)(1LL)); }
                else { printf("%" PRId64 "\n", (int64_t)(0LL)); }
                return 0;
            }
        '''
        fixtures = {
            'c': c_family_source,
            'cpp': c_family_source,
            'java': '''
                public class Main { public static void main(String[] args) {
                    if (1L > 2L || 1L == 2L) { System.out.println(0L); }
                    else if (1L < 2L && 3L < 4L) { System.out.println(1L); }
                    else { System.out.println(0L); }
                } }
            ''',
            'rust': '''
                fn main() {
                    if 1i64 > 2i64 || 1i64 == 2i64 { println!("{}", 0i64); }
                    else if 1i64 < 2i64 && 3i64 < 4i64 { println!("{}", 1i64); }
                    else { println!("{}", 0i64); }
                }
            ''',
        }
        for language, source in fixtures.items():
            with self.subTest(language=language):
                self.assertEqual(run_as_python(source, language, rich=True), '1\n')

    def test_decrement_is_not_two_unary_negations(self):
        c_family_source = r'''
            int main(void) {
                int64_t value = 5LL;
                printf("%" PRId64 "\n", (int64_t)(--value));
                return 0;
            }
        '''
        fixtures = {
            'c': c_family_source,
            'cpp': c_family_source,
            'java': '''public class Main { public static void main(String[] args) {
                long value = 5L;
                System.out.println(--value);
            } }''',
        }
        for language, source in fixtures.items():
            for options in ({}, {'rich': True}, {'advanced': True}):
                with self.subTest(language=language, options=options):
                    with self.assertRaises(Unsupported):
                        translate(source, language, 'python', **options)
        separated = c_family_source.replace('--value', '- -value')
        self.assertEqual(run_as_python(separated, 'c', rich=True), '5\n')
        rust = 'fn main() { let value: i64 = 5i64; println!("{}", --value); }'
        self.assertEqual(run_as_python(rust, 'rust', rich=True), '5\n')

    def test_c_family_for_operators_require_contiguous_spelling(self):
        for invalid_update in ('i+ +', 'i-/* comment */-', 'i+ = 1LL', 'int64_t k = 0LL'):
            source = f'int main(void) {{ for (int64_t i = 0LL; i < 1LL; {invalid_update}) {{ }} return 0; }}'
            for language in ('c', 'cpp'):
                with self.subTest(language=language, update=invalid_update):
                    with self.assertRaises(Unsupported):
                        translate(source, language, 'python', advanced=True)


class CSharpLexicalScopeTests(unittest.TestCase):
    def test_sibling_locals_and_repeated_loop_locals(self):
        source = csharp_main('''
            long total = 0L;
            { long item = 5L; item += 1L; total += item; }
            { double item = 2.0; if (item == 2.0) { total++; } }
            for (long i = 0L; i < 2L; i++) { total += i; }
            for (long i = 0L; i < 2L; i++) { { total += i; } }
            Console.WriteLine(total);
        ''')
        self.assertEqual(run_as_python(source, 'csharp'), '9\n')

    def test_standalone_block_local_cannot_escape(self):
        for use in ('Console.WriteLine(value);', 'value = 3L;'):
            with self.subTest(use=use):
                with self.assertRaisesRegex(Unsupported, 'variable value|undeclared value'):
                    translate(csharp_main('{ long value = 2L; } ' + use), 'csharp', 'python')

    def test_nested_declaration_conflicts_in_both_orders(self):
        for body in ('{long value = 1L;} long value = 2L;', 'long value = 2L; {long value = 1L;}'):
            with self.subTest(body=body):
                with self.assertRaisesRegex(Unsupported, 'shadows|conflicts'):
                    translate(csharp_main(body), 'csharp', 'python')

    def test_local_member_name_resolution(self):
        source = csharp_main('''
            long total = 0L;
            { long Console = 2L; Console += 1L; total = Console; }
            Console.WriteLine(total);
        ''')
        self.assertEqual(run_as_python(source, 'csharp'), '3\n')

        for body in ('{ long work = 2L; Console.WriteLine(work()); }',
                     '{ Console.WriteLine(work()); long work = 2L; }',
                     '{ { Console.WriteLine(work()); } long work = 2L; }'):
            with self.subTest(body=body):
                source = csharp_main(body).replace(
                    'static void Main()',
                    'static long work() { return 1L; } static void Main()',
                )
                with self.assertRaisesRegex(Unsupported, 'member name'):
                    translate(source, 'csharp', 'python')

    def test_scalar_literals_follow_csharp_spelling(self):
        source = '\ufeff' + csharp_main(r'''
            double left = 1_2D;
            double right = .1_2e2;
            string fromCodePoint = "a\x62\U0001F642";
            string fromCodeUnits = "\u0061b\uD83D\uDE42";
            if (left == right && fromCodePoint == fromCodeUnits) {
                Console.WriteLine(-9_223_372_036_854_775_808L);
                Console.WriteLine(00_012L);
            }
        ''')
        for optimize_ir in (False, True):
            with self.subTest(optimize_ir=optimize_ir):
                result = run_as_python(source, 'csharp', optimize_ir=optimize_ir)
                self.assertEqual(result, '-9223372036854775808\n12\n')

    def test_malformed_and_nonportable_literals_are_rejected(self):
        for value in ('1.', '1__d', '1e_2', '999999999999999999999999L',
                      r'"\q"', r'"\x"', r'"\0"', r'"\uD800"', r'"\U00110000"'):
            with self.subTest(value=value):
                with self.assertRaises(Unsupported):
                    translate(csharp_main('var value = ' + value + ';'), 'csharp', 'python')


if __name__ == '__main__':
    unittest.main()
