"""Rust-only grammar and generated-code regression checks."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from migrator import translate_legacy as translate


class RustLanguageGapTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('rustc'), 'rustc unavailable')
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
            compiled = subprocess.run(
                ['rustc', '--edition=2021', str(src), '-o', str(binary)],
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
