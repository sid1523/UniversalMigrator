"""Whole Rust programs print the same after migration to C."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROGRAMS = sorted((ROOT / "tests/data/rust_c").glob("*.rs"))


@unittest.skipUnless(shutil.which("rustc") and shutil.which("gcc"), "needs rustc and gcc")
class RustCProgramTests(unittest.TestCase):
    def test_whole_programs_match(self) -> None:
        self.assertTrue(PROGRAMS)
        for source in PROGRAMS:
            with self.subTest(source.name), tempfile.TemporaryDirectory() as tmp:
                run = subprocess.run(
                    [sys.executable, "-m", "universal_migrator.cli", "rust-c", str(source), "--out", str(Path(tmp) / "out"), "--compare", "--trusted"],
                    cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
                )
                self.assertEqual(run.returncode, 0, (run.stdout + run.stderr)[-2000:])
                self.assertIn('"matched": true', run.stdout)
                self.assertIn('"traps": 0', run.stdout)


if __name__ == "__main__":
    unittest.main()
