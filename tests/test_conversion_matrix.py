"""Differential checks for the default six-language conversion routes."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from universal_migrator.legacy.frontend import Unsupported
from migrator import LANGS, translate_legacy as translate
from test_migrator import available, execute


SOURCES = {
    'python': '''total = 0
for i in range(7):
    total += i
print("sum")
print(f"{total * 2}")
''',
    'c': r'''#include <stdint.h>
#include <stdio.h>
#include <inttypes.h>
int main(void) {
    int64_t total = 0LL;
    for (int64_t i = 0LL; i < 7LL; i++) { total += i; }
    puts("sum");
    printf("%" PRId64 "\n", (int64_t)(total * 2LL));
}''',
    'cpp': '''#include <cstdint>
#include <iostream>
int main() {
    int64_t total = 0LL;
    for (int64_t i = 0LL; i < 7LL; i++) { total += i; }
    std::cout << "sum" << std::endl;
    std::cout << total * 2LL << std::endl;
}''',
    'java': '''public class Main {
    public static void main(String[] args) {
        long total = 0L;
        for (int i = 0; i < 8; i++) {
            if (i == 7) continue;
            total += i;
        }
        System.out.println("su" + "m");
        System.out.println("" + total * 2L);
    }
}''',
    'rust': '''fn main() {
    let mut total = 0;
    for i in 0..7 { total += i; }
    println!("sum");
    println!("{}", total * 2);
}''',
    'csharp': '''using System;
long total = 0;
foreach (var value in new long[] {1, 2, 3, 4, 5, 6}) { total += value; }
Console.WriteLine("sum");
Console.WriteLine(total * 2);
''',
}


class ConversionMatrixTests(unittest.TestCase):
    def test_default_translation_for_every_language_pair(self):
        expected = 'sum\n42\n'
        with ThreadPoolExecutor(max_workers=min(12, max(4, os.cpu_count() or 4))) as pool:
            originals = {lang: pool.submit(execute, lang, src) for lang, src in SOURCES.items() if available(lang)}
            generated = {}
            for source_lang, source in SOURCES.items():
                for target in LANGS:
                    with self.subTest(source=source_lang, target=target):
                        code = translate(source, source_lang, target)
                        self.assertEqual(code, translate(source, source_lang, target))
                        if available(target):
                            generated[source_lang, target] = pool.submit(execute, target, code)
            for lang, result in originals.items():
                with self.subTest(original=lang):
                    self.assertEqual(result.result(), expected)
            for (source_lang, target), result in generated.items():
                with self.subTest(source=source_lang, target=target):
                    self.assertEqual(result.result(), expected)

    def test_advanced_csharp_output_preserves_graphs_and_exceptions(self):
        if not available('csharp'):
            self.skipTest('C# compiler unavailable')
        path = Path(__file__).resolve().parents[1] / 'examples' / 'graph_and_exceptions.py'
        source = path.read_text(encoding='utf-8')
        self.assertEqual(execute('csharp', translate(source, 'python', 'csharp', advanced=True)),
                         execute('python', source))

    def test_csharp_target_counts_utf16_for_empty_search_and_writes_unicode(self):
        if not available('csharp'):
            self.skipTest('C# compiler unavailable')
        source = '''public class Main {
    public static void main(String[] args) {
        String unicode = "A🐍";
        System.out.println(unicode);
        System.out.println(unicode.lastIndexOf(""));
    }
}'''
        self.assertEqual(execute('csharp', translate(source, 'java', 'csharp')), 'A🐍\n3\n')

    def test_csharp_matches_python_unicode_length_and_lazy_interpolation(self):
        if not available('csharp'):
            self.skipTest('C# compiler unavailable')
        source = '''value = "A🐍"
zero = 0
print(f"{len(value)} {True if zero == 0 else 1 // zero == 0}")
'''
        for mode in ({'rich': True}, {'advanced': True}):
            for optimize in (True, False):
                with self.subTest(mode=mode, optimize=optimize):
                    code = translate(source, 'python', 'csharp', optimize_ir=optimize, **mode)
                    self.assertEqual(execute('csharp', code), '2 True\n')

    def test_native_float_division_preserves_infinity_and_nan(self):
        source = '''public class Main {
    public static void main(String[] args) {
        double zero = -0.0;
        double negativeInfinity = 1.0 / zero;
        double notANumber = zero / zero;
        System.out.println(negativeInfinity < 0.0 && notANumber != notANumber);
    }
}'''
        with ThreadPoolExecutor(max_workers=min(12, max(4, os.cpu_count() or 4))) as pool:
            outputs = {target: pool.submit(execute, target, translate(source, 'java', target))
                       for target in LANGS if available(target)}
            for target, output in outputs.items():
                with self.subTest(target=target):
                    self.assertEqual(output.result(), 'true\n')

    def test_typed_jumps_at_the_end_of_java_loops(self):
        source = '''public class Main {
    public static void main(String[] args) {
        for (int i = 0; i < 1; i++) { break; }
        for (int i = 0; i < 1; i++) { continue; }
        System.out.println(42);
    }
}'''
        for target in ('python', 'java'):
            if available(target):
                with self.subTest(target=target):
                    self.assertEqual(execute(target, translate(source, 'java', target, rich=True)), '42\n')
        escaped = source.replace('System.out.println(42);', 'System.out.println(i);')
        with self.assertRaisesRegex(Unsupported, 'uninitialized variable i'):
            translate(escaped, 'java', 'python', rich=True)

    def test_array_updates_and_nested_continue_in_managed_foreach(self):
        body = '''
            long[] items = new long[] {1L, 2L, 3L};
            FILL(items, 5L);
            items[0] = 1L;
            COPY(items, 0, items, 1, 2);
            long total = 0L;
            FOREACH {
                long index = 0L;
                while (index < 2L) {
                    index += 1L;
                    if (index == 1L) continue;
                    total += item;
                }
                if (item == 1L) continue;
                total += 10L;
            }
            PRINT(total);
        '''
        java = body.replace('FILL', 'Arrays.fill').replace('COPY', 'System.arraycopy')
        java = java.replace('FOREACH', 'for (long item : items)').replace('PRINT', 'System.out.println')
        java = 'import java.util.Arrays; public class Main { public static void main(String[] args) {' + java + '}}'
        csharp = body.replace('FILL', 'Array.Fill').replace('COPY', 'Array.Copy')
        csharp = 'using System;' + csharp.replace('FOREACH', 'foreach (long item in items)').replace('PRINT', 'Console.WriteLine')
        for language, source in (('java', java), ('csharp', csharp)):
            with self.subTest(language=language):
                generated = translate(source, language, 'python', rich=True)
                self.assertEqual(execute('python', generated), '17\n')

    def test_long_decimal_literals_match_with_and_without_optimization(self):
        digits = '0' * 5000 + '42'
        source = f'public class Main {{ public static void main(String[] args) {{ System.out.println(Long.parseLong("{digits}")); }} }}'
        for optimize in (True, False):
            with self.subTest(optimize=optimize):
                self.assertEqual(execute('python', translate(source, 'java', 'python', optimize_ir=optimize)), '42\n')

    def test_c_family_forward_declaration_and_integer_limits(self):
        source = r'''#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
int64_t floor_value(void);
int main(void) { printf("%" PRId64 "\n", (int64_t)(floor_value())); }
int64_t floor_value(void) { return INT64_MIN; }
'''
        for lang in ('c', 'cpp'):
            with self.subTest(source=lang):
                self.assertEqual(execute('python', translate(source, lang, 'python')), '-9223372036854775808\n')
                with self.assertRaisesRegex(Unsupported, 'unresolved native prototypes'):
                    translate(source.rsplit('int64_t floor_value(void)', 1)[0], lang, 'python')

    def test_cli_preserves_crlf_inside_verbatim_strings(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            source = directory / 'Program.cs'
            output = directory / 'result.py'
            source.write_bytes(b'using System;\r\nConsole.Write(@"first\r\nsecond");\r\n')
            cli = Path(__file__).resolve().parents[1] / 'migrator.py'
            subprocess.run([sys.executable, str(cli), str(source), str(output), '--legacy-portable', '--from', 'csharp', '--to', 'python'],
                           check=True, capture_output=True, timeout=30)
            self.assertIn(r"'first\r\nsecond'", output.read_text(encoding='utf-8'))
