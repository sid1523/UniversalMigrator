"""Regression tests for Audit 2026-12-14 Milestones 1 & 2 (P0/P1 fixes)."""
from __future__ import annotations

import hashlib
import importlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from compiler_pipeline import certificate, managed_frontend
from migrator import main as migrator_main, translate, translate_universal
from repository_engine import suite as repo_suite
from universal_migrator.assess import _load_gap_descriptions
from universal_migrator.cache import TRANSLATION_CACHE
from universal_migrator.doctor import collect_report
from universal_migrator.schemas import SCHEMAS, validate_against_schema
from universal_migrator.strangle_plan import build_strangle_plan
from universal_migrator.uir.closure import prune_to_exports
from universal_migrator.uir.frontends import parse_to_uir
from universal_migrator.uir.pipeline import main as uir_main, migrate_repository, migrate_source


class AuditMilestone1And2Tests(unittest.TestCase):
    def test_p0_1_shared_catalog_and_packaged_gap_data(self):
        for mod_name in ("c", "cpp", "rust", "java", "csharp", "python"):
            mod = importlib.import_module(f"adapter_catalogs.{mod_name}")
            self.assertTrue(mod.TYPES)
            self.assertTrue(mod.OPERATIONS)
        import compiler_pipeline.library as lib
        self.assertTrue(hasattr(lib, "catalog_bindings"))

        gaps = _load_gap_descriptions()
        self.assertIn("production_target_selection", gaps)
        self.assertTrue(gaps["production_target_selection"])

        # Help paths for previously broken commands must exit 0.
        for sub in (["corpus", "--help"], ["fuzz", "--help"], ["native", "--help"], ["repository", "cxx-port", "--help"]):
            res = subprocess.run([sys.executable, "migrator.py", *sub], capture_output=True, text=True, timeout=20)
            self.assertEqual(res.returncode, 0, f"{sub}: {res.stderr}")

    def test_p0_2_output_collisions_overwrite_and_report_protection(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            src.mkdir()
            (src / "a.c").write_text("int f1(void) { return 1; }\n", encoding="utf-8")
            (src / "a.h").write_text("int f2(void);\n", encoding="utf-8")
            (src / "a_h.c").write_text("int f3(void) { return 3; }\n", encoding="utf-8")
            out = root / "out"
            with self.assertRaisesRegex(ValueError, "output path collision"):
                migrate_repository(src, out, "c", "python")
            self.assertFalse(out.exists(), "collision must reject before writing")

            # Existing output and report protection by default
            src2 = root / "src2"
            src2.mkdir()
            (src2 / "mod.c").write_text("int g(void) { return 7; }\n", encoding="utf-8")
            out2 = root / "out2"
            out2.mkdir()
            existing_py = out2 / "mod.py"
            existing_py.write_text("# keep me\n", encoding="utf-8")
            rep_file = root / "rep.json"
            rep_file.write_text('{"keep": true}', encoding="utf-8")

            with self.assertRaises(FileExistsError):
                migrate_repository(src2, out2, "c", "python")
            self.assertEqual(existing_py.read_text(encoding="utf-8"), "# keep me\n")

            # Clean output dir, existing report still blocks --repo-tree --report without --force
            out3 = root / "out3"
            rc = uir_main([str(src2), "-o", str(out3), "--from", "c", "--to", "python", "--repo-tree", "--report", str(rep_file)])
            self.assertEqual(rc, 2)
            self.assertFalse(out3.exists())
            self.assertEqual(rep_file.read_text(encoding="utf-8"), '{"keep": true}')

            # With --force, report is written and matches uir-repo-report-v1
            rc_ok = uir_main([str(src2), "-o", str(out3), "--from", "c", "--to", "python", "--repo-tree", "--report", str(rep_file), "--force"])
            self.assertEqual(rc_ok, 0)
            rep_doc = json.loads(rep_file.read_text(encoding="utf-8"))
            self.assertEqual(validate_against_schema(rep_doc, "uir-repo-report-v1"), [])

    def test_p0_4_cache_key_boundary_and_flags_parity(self):
        src = (
            "#ifdef B\n"
            "int pick(void) { return 2; }\n"
            "#else\n"
            "int pick(void) { return 1; }\n"
            "#endif\n"
        )
        TRANSLATION_CACHE.clear()
        out1 = migrate_source(src, "c", "python", defines={"A": "1,B=2"}, use_cache=True)
        out2 = migrate_source(src, "c", "python", defines={"A": "1", "B": "2"}, use_cache=True)
        self.assertIn("_um_i32(1)", out1)
        self.assertIn("_um_i32(2)", out2)

        TRANSLATION_CACHE.clear()
        _ = translate_universal("def f(x: int) -> int:\n    return x + 1\n", "python", "python", use_cache=False)
        self.assertEqual(len(TRANSLATION_CACHE._store), 0)

        # --universal --no-opt CLI & API parity must propagate optimize=False
        fold_src = "def k() -> int:\n    return 2 + 3\n"
        opt_out = translate(fold_src, "python", "python", universal=True, optimize_ir=True)
        noopt_out = translate(fold_src, "python", "python", universal=True, optimize_ir=False)
        self.assertIn("return 5", opt_out)
        self.assertIn("(2 + 3)", noopt_out)
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "k.py"
            o = Path(tmp) / "k_noopt.py"
            p.write_text(fold_src, encoding="utf-8")
            migrator_main([str(p), str(o), "--from", "python", "--to", "python", "--universal", "--no-opt"])
            self.assertIn("(2 + 3)", o.read_text(encoding="utf-8"))

    def test_suite_timeout_124_never_matches(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            orig, tgt = root / "orig", root / "tgt"
            orig.mkdir(); tgt.mkdir()
            bad_manifest = {"schema": "repository-suite-v1", "cases": [
                {"id": "t", "original": ["true"], "target": ["true"], "expected_exit_code": 124},
            ]}
            with self.assertRaisesRegex(ValueError, "expected_exit_code"):
                repo_suite.verify(orig, tgt, "umig-ci", bad_manifest)

            manifest = {"schema": "repository-suite-v1", "cases": [
                {"id": "t", "original": ["true"], "target": ["true"], "expected_exit_code": 0},
            ]}
            with patch("repository_engine.suite.subprocess.run", return_value=subprocess.CompletedProcess([], 124, b"out", b"")):
                res = repo_suite.verify(orig, tgt, "umig-ci", manifest)
            self.assertFalse(res["matched"])
            self.assertEqual(res["cases"][0]["original"]["status"], "timeout")
            self.assertEqual(res["cases"][0]["target"]["status"], "timeout")

    def test_certificate_replay_rejects_null_ir_and_unproved_claims(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_sem = root / "sem.json"
            bad_sem.write_text(json.dumps({"ir": None, "semantic_digest": "a" * 64}), encoding="utf-8")
            h = hashlib.sha256(bad_sem.read_bytes()).hexdigest()
            evidence = {
                "semantic_digest": "a" * 64,
                "provenance_digest": "b" * 64,
                "semantic_artifact": "sem.json",
                "toolchains": {"python": "3.13"},
                "functions": {"f": {"status": "tested-only", "evidence": "obs"}},
            }
            with self.assertRaisesRegex(ValueError, "verifiable FunctionIR"):
                certificate._replay_finite_proofs(evidence, root, {"sem.json": h})

            prose_proved = {
                "semantic_digest": "a" * 64,
                "provenance_digest": "b" * 64,
                "toolchains": {"python": "3.13"},
                "functions": {"f": {"status": "proved", "evidence": "trust me"}},
            }
            with self.assertRaisesRegex(ValueError, "proof payload"):
                certificate._validate_evidence(prose_proved)

    def test_closure_pruning_keeps_main_refs_and_rejects_missing(self):
        src = (
            "def f(x: int) -> int:\n"
            "    return x + 1\n"
            "def unused(x: int) -> int:\n"
            "    return x - 1\n"
            "print(f(1))\n"
        )
        mod = parse_to_uir(src, "python")
        kept = prune_to_exports(mod, ["main"])
        self.assertEqual([fn.name for fn in kept.functions], ["f"])

        with self.assertRaisesRegex(ValueError, "missing export"):
            prune_to_exports(mod, ["does_not_exist"])

    def test_strangle_plan_csproj_routing_and_missing_suite_gate(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Foo.csproj").write_text("<Project Sdk=\"Microsoft.NET.Sdk\"></Project>\n", encoding="utf-8")
            (root / "Program.cs").write_text("class Program { static void Main() {} }\n", encoding="utf-8")
            plan = build_strangle_plan(root, target_language="python")
            self.assertTrue(plan["steps"])
            routes = [s["suggested_route"] for s in plan["steps"]]
            self.assertTrue(all("strangle (C/C++" not in r for r in routes), routes)
            self.assertTrue(any("managed" in r for r in routes), routes)

            empty = Path(tmp) / "plain"
            empty.mkdir()
            (empty / "foo.c").write_text("int f(void) { return 1; }\n", encoding="utf-8")
            plan2 = build_strangle_plan(empty, target_language="rust")
            for st in plan2["steps"]:
                gate = st["verification_gate"]
                self.assertEqual(gate["mode"], "verification-unavailable")
                self.assertEqual(gate["commands"], [])
                self.assertTrue(gate["missing_requirements"])

    def test_schemas_nested_and_aligned_with_producers(self):
        self.assertEqual(validate_against_schema({"schema": "scalar-mir-v1", "functions": {"f": {}}}, "scalar-mir-v1"), [])
        self.assertTrue(validate_against_schema({"schema": "scalar-mir-v1", "functions": []}, "scalar-mir-v1"))
        self.assertTrue(validate_against_schema({"schema": "scalar-mir-v2", "functions": []}, "scalar-mir-v2"))

        cert_sample = {
            "statement": {
                "schema": "migration-certificate-v1",
                "evidence": {"semantic_digest": "a" * 64, "provenance_digest": "b" * 64, "toolchains": {"py": "3.13"}, "functions": {"f": {}}},
                "artifacts": {},
                "artifact_digest": "c" * 64,
            },
            "signature": "sig",
        }
        self.assertEqual(validate_against_schema(cert_sample, "migration-certificate-v1"), [])
        bad_doc = dict(collect_report())
        bad_doc["python"] = {}
        self.assertTrue(validate_against_schema(bad_doc, "doctor-report-v1"))
        self.assertIn("uir-repo-report-v1", SCHEMAS)

    def test_java_ast_server_timeout_kills_hung_process(self):
        class _HungPipe:
            def write(self, _): pass
            def flush(self): pass
            def readline(self):
                time.sleep(0.5)
                return ""

        class _FakeProc:
            def __init__(self):
                self.stdin = _HungPipe()
                self.stdout = _HungPipe()
                self.killed = False
            def poll(self): return None
            def kill(self): self.killed = True
            def wait(self, timeout=None): return 0

        fake = _FakeProc()
        with patch.object(managed_frontend.subprocess, "Popen", return_value=fake):
            managed_frontend._JAVA_SERVERS.clear()
            rc, lines, diag = managed_frontend._java_ast_via_server("java", Path("."), "A.java", "tmp", False, timeout=0.05)
            self.assertIsNone(rc)
            self.assertTrue(fake.killed)
            self.assertEqual(managed_frontend._JAVA_SERVERS, {})

    def test_p0_freeze_check_and_tool_skip_report(self):
        from ci import freeze_check, test_report

        repo_root = Path(__file__).resolve().parent
        self.assertEqual(freeze_check.check_freeze(repo_root), [])

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "foo_round9.py").write_text("# forbidden\n", encoding="utf-8")
            violations = freeze_check.check_freeze(root, check_imports=False)
            self.assertEqual(len(violations), 1)
            self.assertIn("foo_round9.py", violations[0])

            platform_xml = root / "platform.xml"
            platform_xml.write_text(
                '<testsuite><testcase classname="t" name="posix">'
                '<skipped message="bounded compiler inventory requires POSIX"/>'
                '</testcase></testsuite>',
                encoding="utf-8",
            )
            self.assertEqual(test_report.main([str(platform_xml), "--max-skips", "5", "--require-zero-tool-skips"]), 0)

            for msg in ("Clang required", ".NET 10 SDK unavailable", "C# compiler unavailable", "g++ unavailable"):
                tool_xml = root / "tool.xml"
                tool_xml.write_text(
                    f'<testsuite><testcase classname="t" name="tool">'
                    f'<skipped message="{msg}"/>'
                    f'</testcase></testsuite>',
                    encoding="utf-8",
                )
                self.assertEqual(test_report.main([str(tool_xml), "--max-skips", "5", "--require-zero-tool-skips"]), 1)
