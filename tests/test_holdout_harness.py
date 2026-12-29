"""Tests for the blind holdout benchmark suite and scorecard harness."""
from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from benchmarks.regression_holdout_v1 import runner


class HoldoutHarnessTests(unittest.TestCase):
    def test_governance_readme_exists(self):
        readme = runner.HOLDOUT_DIR / "README.md"
        self.assertTrue(readme.is_file(), "benchmarks/regression_holdout_v1/README.md must exist")
        text = readme.read_text(encoding="utf-8")
        self.assertIn("DO NOT tune", text)
        self.assertIn("cold first-pass", text)
        self.assertIn("silent_mismatch", text)

    def test_discovers_32_programs_across_all_8_languages_and_10_routes(self):
        programs = runner.discover_holdout_programs()
        self.assertEqual(len(programs), 32, f"expected 32 holdout programs, got {len(programs)}")
        langs = {p["lang"] for p in programs}
        expected_langs = {"c", "cpp", "java", "csharp", "rust", "python", "typescript", "javascript"}
        self.assertEqual(langs, expected_langs)

        routes = {r for p in programs for r, _ in p["routes"]}
        expected_routes = {
            "java-python", "ts-python", "csharp-java", "c-rust", "rust-c",
            "rust-cpp", "cpp-csharp", "c-python", "py-migrate", "rust-java",
        }
        self.assertEqual(routes, expected_routes)

    def test_classify_outcome_taxonomy(self):
        self.assertEqual(runner.classify_outcome("matched"), "matched")
        self.assertEqual(runner.classify_outcome("clean_refusal"), "clean_refusal")
        self.assertEqual(runner.classify_outcome("rejected"), "clean_refusal")
        self.assertEqual(runner.classify_outcome("runtime_trap"), "trap")
        self.assertEqual(runner.classify_outcome("build_failed"), "build_error")
        self.assertEqual(runner.classify_outcome("silent_wrong_output"), "silent_mismatch")
        self.assertEqual(runner.classify_outcome("runtime_mismatch"), "silent_mismatch")
        self.assertEqual(runner.classify_outcome("migrator_crash"), "migrator_crash")
        self.assertEqual(runner.classify_outcome("timeout"), "timeout")
        self.assertEqual(runner.classify_outcome("baseline_failed"), "source_error")
        # Unknown statuses fail loud as silent_mismatch.
        self.assertEqual(runner.classify_outcome("mystery"), "silent_mismatch")

    def test_run_holdout_schema_and_markdown_rendering(self):
        fake_seq = [
            {"status": "matched", "expected": [0, "ok\n", ""], "actual": [0, "ok\n", ""]},
            {"status": "silent_wrong_output", "expected": [0, "1\n", ""], "actual": [0, "2\n", ""], "detail": "stdout mismatch"},
            {"status": "clean_refusal", "detail": "unsupported feature"},
            {"status": "runtime_trap", "expected": [0, "x\n", ""], "actual": [70, "", "trap"]},
            {"status": "build_failed", "detail": "javac error"},
        ]
        idx = 0

        def fake_run_route(*args, **kwargs):
            nonlocal idx
            item = fake_seq[idx % len(fake_seq)]
            idx += 1
            return item

        tc = {lang: True for lang in runner.LANGUAGE_ROUTES}
        with patch.object(runner, "available_toolchains", return_value=tc):
            with patch.object(runner, "run_route_once", side_effect=fake_run_route):
                sc = runner.run_holdout(langs_filter={"java", "cpp"})

        self.assertEqual(sc["schema"], runner.SCHEMA)
        self.assertEqual(sc["total_runs"], sum(sc["totals"].values()))
        self.assertEqual(sc["totals"]["silent_mismatch"], len(sc["silent_mismatches"]))
        self.assertIn("java-python", sc["by_route"])
        self.assertIn("cpp-csharp", sc["by_route"])

        md = runner.render_markdown(sc)
        self.assertIn("silent_mismatch", md)
        self.assertIn("Silent Mismatches (P0", md)
        self.assertIn("java-python", md)
        self.assertIn("cpp-csharp", md)

    def test_baseline_scorecard_if_present_matches_schema(self):
        sc_path = runner.HOLDOUT_DIR / "baseline_scorecard.json"
        md_path = runner.HOLDOUT_DIR / "BASELINE.md"
        if not sc_path.is_file():
            self.skipTest("baseline_scorecard.json not generated yet")
        self.assertTrue(md_path.is_file(), "BASELINE.md must accompany baseline_scorecard.json")
        sc = json.loads(sc_path.read_text(encoding="utf-8"))
        self.assertEqual(sc["schema"], runner.SCHEMA)
        self.assertGreaterEqual(sc["program_count"], 20)
        self.assertEqual(sc["total_runs"], len(sc["results"]))
        self.assertEqual(sc["total_runs"], sum(sc["totals"].values()))
        self.assertEqual(sc["totals"]["silent_mismatch"], len(sc["silent_mismatches"]))


if __name__ == "__main__":
    unittest.main()
