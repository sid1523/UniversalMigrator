"""Tests for test-gated Stage-2 `umig polish` and frozen-tier CLI quarantine."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline.routes.polish import main as polish_main, polish_directory
from universal_migrator.doctor import collect_report, format_text

REPO_ROOT = Path(__file__).resolve().parents[1]


class PolishAndCliTierTests(unittest.TestCase):
    def test_cli_help_and_doctor_quarantine_frozen_tiers(self):
        proc = subprocess.run(
            [sys.executable, "migrator.py", "--help"],
            cwd=REPO_ROOT, capture_output=True, text=True, check=True, timeout=15,
        )
        self.assertIn("frozen", proc.stdout.lower())
        self.assertIn("deprecated", proc.stdout.lower())
        for route in ("java-csharp", "c-rust", "java-python", "ts-python", "csharp-java", "cpp-csharp", "rust-c", "rust-cpp", "polish"):
            self.assertIn(route, proc.stdout)

        uproc = subprocess.run(
            [sys.executable, "migrator.py", "universal", "--help"],
            cwd=REPO_ROOT, capture_output=True, text=True, check=True, timeout=15,
        )
        self.assertIn("FROZEN / DEPRECATED", uproc.stdout)

        rep = collect_report()
        self.assertEqual(rep["capabilities"]["uir_experimental"]["tier"], "frozen-deprecated")
        self.assertEqual(rep["capabilities"]["legacy_portable"]["tier"], "frozen-deprecated")
        txt = format_text(rep)
        self.assertIn("[frozen]", txt)
        self.assertIn("java-csharp", txt)

    def test_polish_python_in_place_and_differential_gate(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "out"
            root.mkdir()
            (root / "report.json").write_text(json.dumps({"target_language": "python"}), encoding="utf-8")
            (root / "app.py").write_text(
                'def greet():\n    pass\n    msg = "" + "hello"   \n    print(msg)\n\n\n\n\ngreet()\n',
                encoding="utf-8",
            )
            cmd = f'"{sys.executable}" app.py'
            rep = polish_directory(
                root,
                baseline_cmd=cmd,
                target_cmd=cmd,
                in_place=True,
            )
            self.assertEqual(rep["status"], "polished")
            self.assertFalse(rep["proof"])
            self.assertTrue(rep["published"])
            self.assertGreaterEqual(rep["rewrites"].get("redundant_pass", 0), 1)
            self.assertGreaterEqual(rep["rewrites"].get("redundant_empty_str_concat", 0), 1)
            self.assertTrue(rep["gates"]["differential"]["passed"])
            polished = (root / "app.py").read_text(encoding="utf-8")
            self.assertNotIn("    pass\n", polished)
            self.assertNotIn('"" + ', polished)

    def test_polish_reverts_when_test_or_trap_gate_fails(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "out"
            root.mkdir()
            orig = 'def f():\n    pass\n    return 1\nprint(f())\n'
            (root / "app.py").write_text(orig, encoding="utf-8")
            # Simulate a failing test gate (exit 70 trap).
            trap_cmd = f'"{sys.executable}" -c "import sys; sys.exit(70)"'
            rep = polish_directory(root, lang="python", test_cmd=trap_cmd, in_place=True)
            self.assertEqual(rep["status"], "reverted")
            self.assertFalse(rep["published"])
            self.assertTrue(rep["gates"]["test"]["trapped"])
            # Original file must remain byte-for-byte untouched.
            self.assertEqual((root / "app.py").read_text(encoding="utf-8"), orig)
            rc = polish_main([str(root), "--lang", "python", "--test-cmd", trap_cmd, "--in-place", "--json", "--trusted"])
            self.assertEqual(rc, 2)

    def test_polish_runs_no_command_without_trusted(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "out"
            root.mkdir()
            (root / "app.py").write_text("x = 1\n", encoding="utf-8")
            marker = Path(tmp) / "ran"
            command = f'"{sys.executable}" -c "open(r\'{marker}\', \'w\')"'
            for option in ("--build-cmd", "--test-cmd"):
                self.assertEqual(polish_main([str(root), "--lang", "python", option, command, "--dry-run"]), 2)
                self.assertFalse(marker.exists())
            polish_main([str(root), "--lang", "python", "--test-cmd", command, "--dry-run", "--trusted"])
            self.assertTrue(marker.exists())

    def test_polish_brace_languages_preserve_strings_comments_and_for_headers(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "java_out"
            root.mkdir()
            src = (
                'class A {\n'
                '    String s = "a;;b"; // keep ;;\n'
                '    void f() {\n'
                '        int x = 1;;   \n'
                '        for (;;) { break; }\n'
                '    }\n'
                '}\n'
            )
            (root / "A.java").write_text(src, encoding="utf-8")
            rep = polish_directory(root, lang="java", in_place=True)
            self.assertEqual(rep["status"], "polished")
            updated = (root / "A.java").read_text(encoding="utf-8")
            self.assertIn('"a;;b"', updated)
            self.assertIn("// keep ;;", updated)
            self.assertIn("for (;;)", updated)
            self.assertIn("int x = 1;", updated)
            self.assertNotIn("int x = 1;;", updated)


if __name__ == "__main__":
    unittest.main()
