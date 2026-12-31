"""Regression tests for lexer and expression grammar boundaries."""
import unittest

from universal_migrator.frontends.brace import BraceParser
from universal_migrator.legacy.frontend import Parser, Unsupported, lex as basic_lex
from universal_migrator.frontends.python import RichParser, lex as rich_lex


class GrammarRegressionTests(unittest.TestCase):
    def test_integer_frontend_uses_native_equality_precedence(self):
        parser = Parser('a == b < c', 'c')
        got = parser.expr()
        self.assertEqual(got, ('cmp', '==', ('var', 'a'),
                               ('cmp', '<', ('var', 'b'), ('var', 'c'))))

    def test_integer_frontend_rejects_comparison_chains(self):
        for lang, expr in [('python', 'a < b < c'), ('c', 'a < b < c'),
                           ('java', 'a == b == c')]:
            with self.subTest(lang=lang):
                parser = Parser(expr, lang)
                with self.assertRaisesRegex(Unsupported, 'chained comparison'):
                    parser.expr()

    def test_rich_python_frontend_rejects_comparison_chains(self):
        with self.assertRaisesRegex(Unsupported, 'chained comparison'):
            RichParser('x = a == b == c\n').program()

    def test_rich_lexer_keeps_string_hash_and_comment_boundaries(self):
        tokens = rich_lex('value = "a # b"  # ignored\n')
        self.assertEqual([t.text for t in tokens[:-1]],
                         ['value', '=', '"a # b"', '<nl>'])
        self.assertEqual(tokens[0].col, 1)
        self.assertEqual(tokens[1].col, 7)
        self.assertEqual(tokens[2].col, 9)

    def test_integer_frontend_whitespace_fast_path_keeps_columns(self):
        tokens = basic_lex('  value  =  3\n', 'python')
        self.assertEqual([t.text for t in tokens[:-1]],
                         ['<indent>', 'value', '=', '3', '<nl>', '<dedent>'])
        self.assertEqual(tokens[1].col, 3)
        self.assertEqual(tokens[2].col, 10)

    def test_brace_lexer_accepts_nested_rust_block_comments(self):
        source = '''fn main() {
    /* outer comment
       /* Rust permits nested block comments. */
       still inside outer */
    let mut value: i64 = 1i64;
    value = value + 1i64;
}
'''
        parsed = BraceParser(source, 'rust').program()
        self.assertEqual(parsed.main[0][0], 'decl')
        self.assertEqual(parsed.main[1][0], 'set')

    def test_brace_frontend_rejects_comparison_chains(self):
        source = '''fn main() {
    let a: i64 = 1i64;
    let b: i64 = 2i64;
    let c: i64 = 3i64;
    if a < b < c { }
}
'''
        with self.assertRaisesRegex(Unsupported, 'chained comparison'):
            BraceParser(source, 'rust').program()

    def test_brace_lexer_reports_unterminated_comment_location(self):
        with self.assertRaisesRegex(Unsupported, r'line 2:5: unterminated block comment'):
            BraceParser('fn main() {\n    /* never closed\n}', 'cpp')


if __name__ == '__main__':
    unittest.main()
