"""Rust-only grammar and generated-code regression checks."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from universal_migrator.frontends.brace import lex
from compiler_pipeline.native_tools import rust_linker_available
from migrator import translate_legacy as translate
from universal_migrator.frontends.python import string


class RustLanguageGapTests(unittest.TestCase):
    def test_multiline_strings_preserve_values_and_following_positions(self):
        tokens = lex('println!("first\\\r\n \t\r\n    second");\nprintln!("third\nfourth");', 'rust')
        strings = [token for token in tokens if token.text.startswith('"')]
        self.assertEqual([string(token.text) for token in strings], ['firstsecond', 'third\nfourth'])
        self.assertEqual([token.line for token in tokens if token.text == ';'], [3, 5])

    @unittest.skipUnless(rust_linker_available(), 'rustc native linker unavailable')
    def test_else_if_chain_lowers_and_executes(self):
        source = '''fn main() {
    let x: i64 = 2i64;
    if x == 1i64 {
        println!("{}", 1i64);
    } else if x == 2i64 {
        println!("{}", 2i64);
    } else {
        println!("{}", 3i64);
    }
}
'''
        generated = translate(source, 'rust', 'rust', advanced=True)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / 'generated.rs'
            binary = root / 'generated.exe'
            src.write_text(generated, encoding='utf-8')
            from compiler_pipeline.native_tools import msvc_rust_env
            compiled = subprocess.run(
                ['rustc', '--edition=2021', str(src), '-o', str(binary)],
                env=msvc_rust_env(),
                capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            executed = subprocess.run(
                [str(binary)], capture_output=True, text=True, timeout=20,
            )
            self.assertEqual(executed.returncode, 0, executed.stderr)
            self.assertEqual(executed.stdout, '2\n')


if __name__ == '__main__':
    unittest.main()
