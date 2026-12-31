"""Tests for doctor, explain, render-report, and repository suite command discovery."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from ci.lint_ratchet import compare_counts, count_ruff_codes, main as ratchet_main
from repository_engine.suite import discover_suite_commands
from universal_migrator.assess import assess_repository, main as assess_main
from universal_migrator.doctor import collect_report, main as doctor_main
from universal_migrator.explain import explain_code, main as explain_main
from universal_migrator.report_render import main as render_main, render_html, render_markdown
from universal_migrator.schemas import SCHEMAS, main as schema_main, validate_against_schema
from universal_migrator.strangle_plan import build_strangle_plan, main as strangle_plan_main
from universal_migrator.uir.pipeline import main as uir_main


class ToolsAndDiscoveryTests(unittest.TestCase):
    def test_doctor_report_and_cli_json(self):
        rep = collect_report()
        self.assertEqual(rep["schema"], "doctor-report-v1")
        self.assertIn("python", rep)
        self.assertIn("tools", rep)
        self.assertIn("capabilities", rep)
        self.assertTrue(rep["capabilities"]["uir_experimental"]["ready"])
        self.assertEqual(rep["tools"]["typescript"]["available"], rep["capabilities"]["javascript_typescript_input"]["compiler"] is not None)
        if rep["capabilities"]["java_csharp"]["ready"]:
            self.assertTrue(rep["tools"]["csc"]["available"])

        proc = subprocess.run(
            [sys.executable, "migrator.py", "doctor", "--json"],
            capture_output=True, text=True, check=True, timeout=30,
        )
        parsed = json.loads(proc.stdout)
        self.assertEqual(parsed["schema"], "doctor-report-v1")
        self.assertEqual(doctor_main([]), 0)

    def test_explain_known_and_unknown_codes(self):
        info = explain_code("SEMANTIC_PATH_UNAVAILABLE")
        self.assertIsNotNone(info)
        assert info is not None
        self.assertEqual(info["category"], "strict-policy")
        self.assertEqual(explain_main(["--list"]), 0)
        self.assertEqual(explain_main(["TOOL_UNAVAILABLE", "--json"]), 0)
        self.assertEqual(explain_main(["NO_SUCH_CODE"]), 2)

        proc = subprocess.run(
            [sys.executable, "migrator.py", "explain", "SEMANTIC_PATH_UNAVAILABLE", "--json"],
            capture_output=True, text=True, check=True, timeout=15,
        )
        self.assertEqual(json.loads(proc.stdout)["code"], "SEMANTIC_PATH_UNAVAILABLE")

    def test_render_report_markdown_and_html_escaping(self):
        sample = {
            "schema": "repository-suite-report-v1",
            "image": "umig-ci<script>",
            "matched": True,
            "proof": False,
            "cases": [{
                "id": "smoke",
                "comparison": "exact",
                "matched": True,
                "original": {"status": "passed", "exit_code": 0},
                "target": {"status": "passed", "exit_code": 0},
            }],
        }
        md = render_markdown(sample)
        self.assertIn("Repository Suite Verification Report", md)
        self.assertIn("`smoke`", md)

        html_out = render_html(sample)
        self.assertNotIn("<script>", html_out)
        self.assertIn("&lt;script&gt;", html_out)

        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            src = d / "report.json"
            out = d / "report.html"
            src.write_text(json.dumps(sample), encoding="utf-8")
            self.assertEqual(render_main([str(src), "-o", str(out), "--format", "html"]), 0)
            self.assertTrue(out.is_file())
            self.assertIn("Repository Suite Verification Report", out.read_text(encoding="utf-8"))

    def test_repository_discover_suite_commands(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
            (root / "Cargo.toml").write_text("[package]\nname='demo'\n", encoding="utf-8")
            (root / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.20)\n", encoding="utf-8")
            (root / "pom.xml").write_text("<project></project>\n", encoding="utf-8")
            (root / "App.csproj").write_text("<Project></Project>\n", encoding="utf-8")

            res = discover_suite_commands(root)
            ids = {c["id"] for c in res["candidates"]}
            self.assertEqual(ids, {"python-pytest", "rust-cargo-test", "cmake-ctest", "java-maven-test", "dotnet-test"})

            proc = subprocess.run(
                [sys.executable, "migrator.py", "repository", "discover-suite", str(root), "--json"],
                capture_output=True, text=True, check=True, timeout=15,
            )
            self.assertEqual(len(json.loads(proc.stdout)["candidates"]), 5)

    def test_assess_and_schema_validation_and_render(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            (root / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
            (root / "requirements.txt").write_text("git+https://example.com/repo.git\n", encoding="utf-8")
            (root / "app.py").write_text("def f() -> int:\n    return 1\n", encoding="utf-8")

            rep = assess_repository(root, target_language="rust")
            self.assertEqual(rep["schema"], "assess-report-v1")
            self.assertEqual(validate_against_schema(rep, "assess-report-v1"), [])
            self.assertTrue(rep["ranked_blockers"])
            blocker_codes = {b["code"] for b in rep["ranked_blockers"]}
            self.assertIn("REQUIREMENT_UNRESOLVED", blocker_codes)

            md = render_markdown(rep)
            self.assertIn("Migration Readiness Assessment", md)
            self.assertIn("REQUIREMENT_UNRESOLVED", md)

            out_json = Path(tmp) / "assess.json"
            self.assertEqual(assess_main([str(root), "--to", "rust", "-o", str(out_json), "--json"]), 0)
            self.assertEqual(schema_main(["assess-report-v1", "--validate", str(out_json)]), 0)
            self.assertEqual(schema_main(["--list"]), 0)
            self.assertEqual(schema_main(["no-such-schema"]), 2)
            self.assertIn("doctor-report-v1", SCHEMAS)
            self.assertEqual(validate_against_schema(collect_report(), "doctor-report-v1"), [])
            self.assertEqual(validate_against_schema(discover_suite_commands(root), "repository-suite-discovery-v1"), [])

    def test_lint_ratchet(self):
        items = [{"code": "F401"}, {"code": "F401"}, {"code": "E999"}]
        counts = count_ruff_codes(items)
        self.assertEqual(counts, {"E999": 1, "F401": 2})
        self.assertEqual(compare_counts(counts, {"E999": 1, "F401": 2}), [])
        self.assertEqual(compare_counts(counts, {"E999": 1, "F401": 1}), [("F401", 1, 2)])
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            ruff_json = d / "ruff.json"
            baseline = d / "baseline.json"
            ruff_json.write_text(json.dumps(items), encoding="utf-8")
            self.assertEqual(ratchet_main([str(baseline), "--update", "--from-json", str(ruff_json)]), 0)
            self.assertEqual(ratchet_main([str(baseline), "--from-json", str(ruff_json)]), 0)
            ruff_json.write_text(json.dumps([*items, {"code": "F401"}]), encoding="utf-8")
            self.assertEqual(ratchet_main([str(baseline), "--from-json", str(ruff_json)]), 1)

    def test_strangle_plan_and_uir_report(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            root.mkdir()
            (root / "CMakeLists.txt").write_text(
                "add_library(core STATIC core.c)\nadd_executable(app main.c)\ntarget_link_libraries(app PRIVATE core)\n",
                encoding="utf-8",
            )
            (root / "core.c").write_text("int dbl(int x) { return x * 2; }\n", encoding="utf-8")
            (root / "main.c").write_text("int main(void) { return 0; }\n", encoding="utf-8")

            sp = build_strangle_plan(root, target_language="rust")
            self.assertEqual(sp["schema"], "strangle-plan-v1")
            self.assertFalse(sp["authorization"])
            self.assertEqual(validate_against_schema(sp, "strangle-plan-v1"), [])
            self.assertGreaterEqual(sp["step_count"], 2)
            self.assertIn("Incremental Strangler Migration Plan", render_markdown(sp))

            sp_json = Path(tmp) / "plan.json"
            self.assertEqual(strangle_plan_main([str(root), "--to", "rust", "-o", str(sp_json)]), 0)
            self.assertEqual(schema_main(["strangle-plan-v1", "--validate", str(sp_json)]), 0)

            src = Path(tmp) / "sample.py"
            src.write_text("print(1 + 2)\n", encoding="utf-8")
            out_rs = Path(tmp) / "out.rs"
            uir_rep = Path(tmp) / "uir-report.json"
            self.assertEqual(
                uir_main([str(src), "-o", str(out_rs), "--from", "python", "--to", "rust", "--report", str(uir_rep)]),
                0,
            )
            rep_data = json.loads(uir_rep.read_text(encoding="utf-8"))
            self.assertEqual(rep_data["fidelity"], "unverified")
            self.assertEqual(validate_against_schema(rep_data, "uir-report-v1"), [])
            self.assertIn("UIR Experimental Migration Report", render_markdown(rep_data))


class CoverageGateTests(unittest.TestCase):
    def test_a_report_with_windows_paths_is_matched_to_git_paths(self):
        import contextlib
        import importlib.util
        import io
        import json
        import sys
        from tempfile import TemporaryDirectory
        from unittest import mock

        spec = importlib.util.spec_from_file_location('changed_coverage', Path(__file__).resolve().parents[1] / 'ci' / 'changed_coverage.py')
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        with TemporaryDirectory() as folder:
            report = Path(folder) / 'coverage.json'
            report.write_text(json.dumps({'files': {'pkg\\sub\\a.py': {'executed_lines': [1, 2, 3], 'missing_lines': [4]}}}), encoding='utf-8')
            for minimum, code in (('75', 0), ('76', 1)):
                with mock.patch.object(gate, 'changed_lines', return_value=[('pkg/sub/a.py', {1, 2, 3, 4})]), mock.patch.object(sys, 'argv', ['gate', str(report), 'base', '--minimum', minimum, '--only', 'pkg/sub/']), contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(gate.main(), code)
                self.assertIn('75.0%', out.getvalue())
                self.assertNotIn('Missing coverage data', out.getvalue())


if __name__ == "__main__":
    unittest.main()
