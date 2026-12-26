"""Native syntax and preamble regressions motivated by upstream source."""
import unittest

from universal_migrator.legacy.frontend import Unsupported
from migrator import translate_legacy as translate
from test_native_frontend_enhancements import run_as_python


C_FAMILY_SOURCE = r"""
#pragma once
#include <stdint.h> // Integer types
#include <inttypes.h>
#include <stdio.h>

#define STEP -3LL
static int64_t adjust(int64_t value) { return value + STEP; }
#undef STEP
#define STEP 45LL

int main(void) {
    printf("%" PRId64 "\n", (int64_t)(adjust(STEP)));
    return 0;
}
"""

JAVA_SOURCE = r"""
package sample.tools;
import java.lang.System;
import java.lang.String;

@SuppressWarnings({"unused", "all"})
public final class App {
    private static long adjust(long value) { return value + 1L; }

    public static void main(final String... args) {
        System.out.println(adjust(41L));
        System.out.println('\t');
        System.out.println("hello");
    }
}
"""

RUST_SOURCE = r"""
#![allow(dead_code)]
#[cfg(test)]
mod tests;

#[cfg(not(test))]
#[inline(always)]
pub(crate) fn adjust(value: i64) -> i64 {
    value + 1i64
}

fn main() {
    println!("{}", adjust(41i64));
}
"""


class NativePreambleTests(unittest.TestCase):
    def test_c_macros_preserve_definitions_at_each_use(self):
        for language in ('c', 'cpp'):
            for options in ({'rich': True}, {'advanced': True}):
                with self.subTest(language=language, options=options):
                    self.assertEqual(run_as_python(C_FAMILY_SOURCE, language, **options), '42\n')

    def test_c_line_splicing_precedes_comment_and_directive_parsing(self):
        source = C_FAMILY_SOURCE.replace(
            '#define STEP 45LL', '#define STEP \\\n 45LL\n// hidden next line \\\n#error hidden',
        )
        self.assertEqual(run_as_python(source, 'c', advanced=True), '42\n')

    def test_c_external_directives_are_explicit_errors(self):
        for directive, diagnostic in (
            ('#include "helper.h"', 'unsupported preprocessor directive'),
            ('#if USER_SETTING', 'unsupported preprocessor directive'),
            ('#define STEP 3LL\n#define STEP 4LL', 'conflicting macro definition'),
        ):
            with self.subTest(directive=directive):
                with self.assertRaisesRegex(Unsupported, diagnostic):
                    translate(directive + '\nint main(void) { return 0; }', 'c', 'python', rich=True)

    def test_conditional_returns_preserve_lazy_evaluation_and_nesting(self):
        c_source = C_FAMILY_SOURCE.replace('return value + STEP;',
            'return value == 45LL ? value > 1LL ? value + STEP : 0LL : 1LL / 0LL;')
        java_source = JAVA_SOURCE.replace('return value + 1L;',
            'return value == 41L ? value > 1L ? value + 1L : 0L : 1L / value;')
        for language, source in (('c', c_source), ('cpp', c_source), ('java', java_source)):
            for options in ({'rich': True}, {'advanced': True}):
                with self.subTest(language=language, options=options):
                    expected = '42\n\t\nhello\n' if language == 'java' else '42\n'
                    self.assertEqual(run_as_python(source, language, **options), expected)

    def test_java_package_annotations_main_signature_and_text(self):
        for signature in ('final String... args', 'String args[]', 'java.lang.String[] args'):
            source = JAVA_SOURCE.replace('final String... args', signature)
            for options in ({'rich': True}, {'advanced': True}):
                with self.subTest(signature=signature, options=options):
                    self.assertEqual(run_as_python(source, 'java', **options), '42\n\t\nhello\n')

    def test_java_active_annotations_and_imports_fail(self):
        for modified, diagnostic in (
            (JAVA_SOURCE.replace('import java.lang.System;', 'import java.net.URI;'), 'dependency resolution'),
            (JAVA_SOURCE.replace('SuppressWarnings({"unused", "all"})', 'Custom'), 'unsupported Java annotation'),
            (JAVA_SOURCE.replace("'\\t'", "'😀'"), 'UTF-16 code unit'),
            (JAVA_SOURCE.replace('hello', r'\u00xx'), 'malformed Java Unicode escape'),
        ):
            with self.subTest(diagnostic=diagnostic):
                with self.assertRaisesRegex(Unsupported, diagnostic):
                    translate(modified, 'java', 'python', advanced=True)

    def test_java_unicode_preprocessing_preserves_comment_boundaries(self):
        source = JAVA_SOURCE.replace(
            'System.out.println("hello");',
            r'// comment ends at the escape \u000a System.out.println("\u0068ello \\u0061 \uD83D\uDE00");',
        )
        self.assertEqual(run_as_python(source, 'java', rich=True), '42\n\t\nhello \\u0061 😀\n')

    def test_rust_production_items_and_implicit_value_return(self):
        for options in ({'rich': True}, {'advanced': True}):
            with self.subTest(options=options):
                self.assertEqual(run_as_python(RUST_SOURCE, 'rust', **options), '42\n')

    def test_rust_attributes_needing_build_context_are_errors(self):
        for src in (
            RUST_SOURCE.replace('allow(dead_code)', 'no_std'),
            RUST_SOURCE.replace('cfg(not(test))', 'cfg(feature = "fast")'),
            RUST_SOURCE.replace('cfg(not(test))', 'cfg(test)'),
        ):
            with self.subTest(src=src):
                with self.assertRaisesRegex(Unsupported, 'Rust attribute|Rust cfg|cfg\\(test\\)'):
                    translate(src, 'rust', 'python', advanced=True)


if __name__ == '__main__':
    unittest.main()
