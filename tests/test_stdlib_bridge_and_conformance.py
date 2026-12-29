"""Comprehensive tests for stdlib_bridge, active matrix conformance, engine_route --adapters, and frameworks_bridge."""
from __future__ import annotations

from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline.routes import engine_route as er
from compiler_pipeline.routes.conformance import (
    audit_pair_stdlib_coverage,
    check_mapping_rows_for_route,
    list_library_mapping_pairs,
)
from compiler_pipeline.routes.frameworks_bridge import (
    detect_framework_boundaries,
    list_supported_framework_operations,
    suggest_target_framework,
)
from compiler_pipeline.routes.stdlib_bridge import (
    AdapterRuleSet,
    AdapterValidationError,
    DEFAULT_LIBRARY_RULES_PATH,
    bridge_summary,
    library_rules_for_symbol,
    lookup_stdlib_op,
    normalize_language,
    render_stdlib_call,
)
from universal_migrator.schemas import validate_against_schema


class StdlibBridgeTests(unittest.TestCase):
    def test_lookup_and_render_across_language_pairs(self):
        # java -> python
        rotl = lookup_stdlib_op("java", "python", "Integer.rotateLeft")
        self.assertIsNotNone(rotl)
        assert rotl is not None
        self.assertEqual(rotl["op_id"], "bitwise.rotl32")
        self.assertEqual(rotl["effect"], "pure")
        self.assertEqual(rotl["form"], "expression")
        self.assertTrue(rotl["contract"])
        rendered_rotl = render_stdlib_call("java", "python", "Integer.rotateLeft", ["val", "shift"])
        self.assertIsNotNone(rendered_rotl)
        assert rendered_rotl is not None
        self.assertIn("val", rendered_rotl["code"])
        self.assertIn("shift", rendered_rotl["code"])
        self.assertEqual(rendered_rotl["imports"], [])

        mabs = lookup_stdlib_op("java", "python", "Math.abs")
        self.assertIsNotNone(mabs)
        assert mabs is not None
        self.assertIn(mabs["op_id"], ("math.f64.abs", "math.int.abs"))
        self.assertTrue(mabs["ambiguous"])
        self.assertEqual(set(mabs["alternatives"]), {"math.f64.abs", "math.int.abs"})
        rendered_abs = render_stdlib_call("java", "python", "Math.abs", ["x"])
        self.assertIsNotNone(rendered_abs)
        assert rendered_abs is not None
        self.assertIn("x", rendered_abs["code"])

        # c -> rust
        bswap = render_stdlib_call("c", "rust", "__builtin_bswap32", ["word"])
        self.assertIsNotNone(bswap)
        assert bswap is not None
        self.assertEqual(bswap["op_id"], "bitwise.bswap32")
        self.assertIn("swap_bytes()", bswap["code"])

        # library_rules.json review rule for C malloc
        malloc_op = lookup_stdlib_op("c", "rust", "malloc")
        self.assertIsNotNone(malloc_op)
        assert malloc_op is not None
        self.assertTrue(malloc_op["review_required"])
        self.assertIsNone(malloc_op["template"])
        self.assertIsNone(render_stdlib_call("c", "rust", "malloc", ["n"]))
        self.assertTrue(library_rules_for_symbol("c", "__builtin_bswap32"))

        # ts -> python (using short alias "ts")
        self.assertEqual(normalize_language("ts"), "typescript")
        clz = render_stdlib_call("ts", "python", "Math.clz32", ["num"])
        self.assertIsNotNone(clz)
        assert clz is not None
        self.assertEqual(clz["op_id"], "bitwise.clz32")
        self.assertEqual(clz["source_language"], "typescript")
        self.assertIn("bit_length()", clz["code"])

        enc = render_stdlib_call("ts", "python", "TextEncoder.encode", ["text"])
        self.assertIsNotNone(enc)
        assert enc is not None
        self.assertEqual(enc["op_id"], "bytes.from_utf8")
        self.assertIn("utf-8", enc["code"])

        # rust -> c
        r2c = render_stdlib_call("rust", "c", "u32::rotate_left", ["v", "k"])
        self.assertIsNotNone(r2c)
        assert r2c is not None
        self.assertEqual(r2c["op_id"], "bitwise.rotl32")
        self.assertIn("uint32_t", r2c["code"])
        self.assertIn("stdint.h", r2c["imports"])

        # csharp -> java
        cs2j = render_stdlib_call("csharp", "java", "Convert.ToBase64String", ["buf"])
        self.assertIsNotNone(cs2j)
        assert cs2j is not None
        self.assertEqual(cs2j["op_id"], "encoding.base64_encode")
        self.assertIn("Base64.getEncoder", cs2j["code"])
        self.assertIn("java.util.Base64", cs2j["imports"])

        # python -> cpp
        bl = render_stdlib_call("python", "cpp", "int.bit_length", ["n"])
        self.assertIsNotNone(bl)
        assert bl is not None
        self.assertEqual(bl["op_id"], "bitwise.bit_length")
        self.assertIn("std::uint64_t", bl["code"])
        self.assertIn("cstdint", bl["imports"])

        b64 = render_stdlib_call("python", "cpp", "base64.b64encode", ["payload"])
        self.assertIsNotNone(b64)
        assert b64 is not None
        self.assertEqual(b64["op_id"], "encoding.base64_encode")
        self.assertIn("_um_base64_encode", b64["code"])

    def test_safe_argument_substitution_rejects_unsafe_inputs(self):
        # Repeated parameter in bitwise.rotl32 must reject complex expression with potential side effects
        with self.assertRaisesRegex(ValueError, "temporary"):
            render_stdlib_call("java", "python", "Integer.rotateLeft", ["next_val()", "3"])

        # Wrong arity
        with self.assertRaisesRegex(ValueError, "expected 2 arguments"):
            render_stdlib_call("java", "python", "Integer.rotateLeft", ["x"])

        # Passing a bare string instead of a sequence of args
        with self.assertRaisesRegex(ValueError, "sequence"):
            render_stdlib_call("python", "cpp", "int.bit_length", "x")

        # Empty or NUL argument
        with self.assertRaisesRegex(ValueError, "nonempty"):
            render_stdlib_call("python", "cpp", "int.bit_length", ["   "])
        with self.assertRaisesRegex(ValueError, "NUL"):
            render_stdlib_call("python", "cpp", "int.bit_length", ["a\x00b"])

        # Unknown symbol returns None cleanly
        self.assertIsNone(lookup_stdlib_op("python", "cpp", "no.such.symbol"))
        self.assertIsNone(render_stdlib_call("python", "cpp", "no.such.symbol", ["x"]))

    def test_bridge_summary(self):
        summary_core = bridge_summary("c", "rust")
        self.assertEqual(summary_core["source_language"], "c")
        self.assertEqual(summary_core["target_language"], "rust")
        self.assertGreaterEqual(summary_core["stdlib_operations"], 166)
        self.assertTrue(summary_core["adapter_catalog_available"])
        self.assertGreater(summary_core["adapter_catalog_shared_operations"], 50)
        self.assertGreater(summary_core["builtin_library_rules"], 10)

        summary_ts = bridge_summary("ts", "python")
        self.assertEqual(summary_ts["source_language"], "typescript")
        self.assertFalse(summary_ts["adapter_catalog_available"])
        self.assertEqual(summary_ts["adapter_catalog_shared_operations"], 0)
        self.assertGreaterEqual(summary_ts["stdlib_operations"], 166)


class AdapterRuleSetTests(unittest.TestCase):
    def test_loads_default_library_rules_json(self):
        rule_set = AdapterRuleSet.from_file(DEFAULT_LIBRARY_RULES_PATH)
        self.assertGreaterEqual(len(rule_set.rules), 16)
        self.assertEqual(
            rule_set.sha256,
            hashlib.sha256(DEFAULT_LIBRARY_RULES_PATH.read_bytes()).hexdigest(),
        )
        # __builtin_expect has identity_hint -> renders first arg cleanly
        expect_call = rule_set.render("c", "rust", "__builtin_expect", ["cond", "1"])
        self.assertIsNotNone(expect_call)
        assert expect_call is not None
        self.assertEqual(expect_call["code"], "(cond)")

        # __builtin_bswap32 enriches stdlib_registry template with library_rules contract
        bswap = rule_set.lookup("c", "rust", "__builtin_bswap32")
        self.assertIsNotNone(bswap)
        assert bswap is not None
        self.assertIn("swap_bytes()", str(bswap["template"]))
        self.assertEqual(bswap["source"], "user_adapter")

    def test_user_override_takes_priority_over_stdlib_registry(self):
        payload = {
            "schema": 1,
            "rules": [
                {
                    "id": "custom.java.abs",
                    "source_lang": "java",
                    "target_lang": "python",
                    "source_symbol": "Math.abs",
                    "target_template": "fast_abs({x})",
                    "imports": ["custom_math"],
                },
                {
                    "id": "custom.py.pos_add",
                    "source_lang": "py",
                    "target_lang": "cpp",
                    "source_symbol": "acme.add2",
                    "target_template": "acme::add({0}, {1})",
                    "imports": ["acme/math.hpp"],
                },
            ],
        }
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "adapters.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            adapters = AdapterRuleSet.from_file(path)

            # Overridden symbol uses user rule before stdlib_registry
            res = render_stdlib_call("java", "python", "Math.abs", ["v"], adapters=adapters)
            self.assertIsNotNone(res)
            assert res is not None
            self.assertEqual(res["source"], "user_adapter")
            self.assertEqual(res["rule_id"], "custom.java.abs")
            self.assertEqual(res["code"], "fast_abs(v)")
            self.assertEqual(res["imports"], ["custom_math"])

            # Non-overridden symbol falls back to stdlib_registry
            fallback = adapters.render("java", "python", "Integer.rotateLeft", ["v", "3"])
            self.assertIsNotNone(fallback)
            assert fallback is not None
            self.assertEqual(fallback["source"], "stdlib_registry")
            self.assertEqual(fallback["op_id"], "bitwise.rotl32")

            # Positional placeholder rule
            pos = adapters.render("python", "cpp", "acme.add2", ["a", "b"])
            self.assertIsNotNone(pos)
            assert pos is not None
            self.assertEqual(pos["code"], "acme::add(a, b)")
            self.assertEqual(pos["imports"], ["acme/math.hpp"])

            summ = bridge_summary("java", "python", adapters=adapters)
            self.assertEqual(summ["user_adapter_rules"], 1)
            self.assertEqual(summ["user_adapter_rule_ids"], ["custom.java.abs"])
            self.assertEqual(summ["user_adapters_sha256"], adapters.sha256)

    def test_validation_errors(self):
        bad_docs = [
            # missing rules list
            {"schema": 1},
            # unsupported language
            {"rules": [{"source_lang": "cobol", "target_lang": "python", "source_symbol": "X", "target_template": "x()"}]},
            # malformed format braces
            {"rules": [{"source_lang": "java", "target_lang": "python", "source_symbol": "X", "target_template": "f({x"}]},
            # attribute access in placeholder
            {"rules": [{"source_lang": "java", "target_lang": "python", "source_symbol": "X", "target_template": "{x.__class__}"}]},
            # mixed positional and named placeholders
            {"rules": [{"source_lang": "java", "target_lang": "python", "source_symbol": "X", "target_template": "f({0}, {y})"}]},
            # non-contiguous positional placeholders
            {"rules": [{"source_lang": "java", "target_lang": "python", "source_symbol": "X", "target_template": "f({0}, {2})"}]},
            # explicit parameters mismatch
            {"rules": [{"source_lang": "java", "target_lang": "python", "source_symbol": "X", "parameters": ["a"], "target_template": "f({b})"}]},
            # non-list imports
            {"rules": [{"source_lang": "java", "target_lang": "python", "source_symbol": "X", "target_template": "f({x})", "imports": "math"}]},
            # duplicate explicit rule ids
            {
                "rules": [
                    {"id": "dup", "source_lang": "java", "target_lang": "python", "source_symbol": "A", "target_template": "a({x})"},
                    {"id": "dup", "source_lang": "java", "target_lang": "python", "source_symbol": "B", "target_template": "b({x})"},
                ]
            },
            # invalid form
            {"rules": [{"source_lang": "java", "target_lang": "python", "source_symbol": "X", "target_template": "f({x})", "form": "macro"}]},
        ]
        for idx, doc in enumerate(bad_docs):
            with self.subTest(case=idx):
                with self.assertRaises(AdapterValidationError):
                    AdapterRuleSet.from_dict(doc)

        with TemporaryDirectory() as tmp:
            missing = Path(tmp) / "nope.json"
            with self.assertRaises(AdapterValidationError):
                AdapterRuleSet.from_file(missing)
            broken = Path(tmp) / "broken.json"
            broken.write_text("{not json", encoding="utf-8")
            with self.assertRaises(AdapterValidationError):
                AdapterRuleSet.from_file(broken)


class EngineRouteAdaptersPlumbingTests(unittest.TestCase):
    def test_engine_route_migrate_and_cli_wire_adapters(self):
        observed_in_lower: list[list[str]] = []

        def custom_lower(files: list[Path], target: str, library: bool, exports: list[str]) -> str:
            active = er.current_adapters()
            if active is not None:
                observed_in_lower.append(active.rule_ids)
            return "print(42)\n"

        def apply_hook(code: str, target: str, rule_set: AdapterRuleSet) -> str:
            hit = rule_set.lookup("python", target, "acme.banner")
            if hit and hit.get("template"):
                return f"# adapter:{hit['rule_id']}={hit['template']}\n{code}"
            return code

        route = er.EngineRoute(
            source="python",
            label="Python",
            schema="py-target-v1",
            frontend="test-python",
            check=er.check_python,
            run_source=er.run_python_source,
            lower=custom_lower,
            apply_adapters=apply_hook,
        )

        adapter_doc = {
            "schema": 1,
            "rules": [
                {
                    "id": "acme.py_banner",
                    "source_lang": "python",
                    "target_lang": "python",
                    "source_symbol": "acme.banner",
                    "target_template": "ok",
                    "imports": [],
                }
            ],
        }

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "app.py"
            src.write_text("print(42)\n", encoding="utf-8")
            adapters_path = root / "user_adapters.json"
            adapters_bytes = json.dumps(adapter_doc).encode("utf-8")
            adapters_path.write_bytes(adapters_bytes)
            expected_sha = hashlib.sha256(adapters_bytes).hexdigest()

            # Without adapters: backward-compatible report without "adapters" field
            out_plain = root / "out_plain"
            rep_plain = er.migrate(route, src, out_plain, target="python", build=True)
            self.assertNotIn("adapters", rep_plain)
            self.assertEqual(validate_against_schema(rep_plain, "py-target-v1"), [])

            # With adapters via migrate(...)
            out_ad = root / "out_ad"
            rep_ad = er.migrate(route, src, out_ad, target="python", build=True, adapters=adapters_path)
            self.assertEqual(rep_ad["status"], "compiled")
            self.assertFalse(rep_ad["proof"])
            self.assertEqual(validate_against_schema(rep_ad, "py-target-v1"), [])
            self.assertIn("adapters", rep_ad)
            self.assertEqual(rep_ad["adapters"]["sha256"], expected_sha)
            self.assertEqual(rep_ad["adapters"]["rule_ids"], ["acme.py_banner"])
            self.assertEqual(rep_ad["adapters"]["applicable_rule_ids"], ["acme.py_banner"])
            self.assertEqual(observed_in_lower, [["acme.py_banner"]])
            self.assertIsNone(er.current_adapters())
            generated_py = (out_ad / "migrated.py").read_text(encoding="utf-8")
            self.assertIn("# adapter:acme.py_banner=ok", generated_py)

            # Verify prepare() also sees current_adapters() on default lowering
            observed_in_prepare: list[list[str]] = []

            def prepare_spy(text: str, target: str) -> str:
                active = er.current_adapters()
                if active is not None:
                    observed_in_prepare.append(active.rule_ids)
                return text

            default_route = er.EngineRoute(
                source="python",
                label="Python",
                schema="py-target-v1",
                frontend="test-python",
                check=er.check_python,
                run_source=er.run_python_source,
                prepare=prepare_spy,
            )
            rep_prep = er.migrate(default_route, src, root / "out_prep", target="python", build=True, adapters=adapters_path)
            self.assertEqual(rep_prep["status"], "compiled")
            self.assertEqual(observed_in_prepare, [["acme.py_banner"]])
            self.assertIsNone(er.current_adapters())

            # With adapters via run_cli(--adapters ...)
            out_cli = root / "out_cli"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = er.run_cli(
                    route,
                    [str(src), "--out", str(out_cli), "--adapters", str(adapters_path)],
                    prog="umig test-route",
                    description="test",
                    targets=("python",),
                )
            self.assertEqual(rc, 0)
            cli_report = json.loads(buf.getvalue())
            self.assertEqual(cli_report["adapters"]["sha256"], expected_sha)
            self.assertEqual(cli_report["adapters"]["rule_ids"], ["acme.py_banner"])

            # Invalid adapter file raises RouteError cleanly
            bad_adapters = root / "bad.json"
            bad_adapters.write_text('{"rules": [{"source_lang": "invalid"}]}', encoding="utf-8")
            with self.assertRaisesRegex(er.RouteError, "invalid adapter rules file"):
                er.migrate(route, src, root / "out_bad", target="python", adapters=bad_adapters)


class ActiveMatrixConformanceTests(unittest.TestCase):
    def test_audit_pair_stdlib_coverage_across_all_56_pairs(self):
        pairs = list_library_mapping_pairs()
        self.assertEqual(len(pairs), 56)

        total_rows = 0
        total_covered = 0
        for src, dst in pairs:
            audit = audit_pair_stdlib_coverage(src, dst)
            self.assertTrue(audit["available"], f"missing mapping for {src}->{dst}")
            self.assertEqual(audit["source_language"], src)
            self.assertEqual(audit["target_language"], dst)
            self.assertEqual(audit["exact"] + audit["differs"] + audit["none"], audit["total"])
            self.assertEqual(audit["bridge_covered"] + audit["bridge_uncovered"], audit["total"])
            self.assertGreater(audit["bridge_covered"], 0, f"expected >0 bridge coverage for {src}->{dst}")
            self.assertGreaterEqual(audit["bridge_coverage_ratio"], 0.0)
            self.assertLessEqual(audit["bridge_coverage_ratio"], 1.0)
            total_rows += audit["total"]
            total_covered += audit["bridge_covered"]

        self.assertGreater(total_rows, 1800)
        self.assertGreater(total_covered, 1000)

        # User adapter override can cover an otherwise uncovered row (e.g. java->python Boolean.parseBoolean)
        base_j2p = audit_pair_stdlib_coverage("java", "python")
        override = AdapterRuleSet.from_dict({
            "rules": [{
                "id": "j2py.parse_bool",
                "source_lang": "java",
                "target_lang": "python",
                "source_symbol": "Boolean.parseBoolean",
                "target_template": "({s} is not None and ({s}).lower() == 'true')",
            }]
        })
        boosted_j2p = audit_pair_stdlib_coverage("java", "python", adapters=override)
        self.assertEqual(boosted_j2p["bridge_covered"], base_j2p["bridge_covered"] + 1)

    def test_check_mapping_rows_for_route_static_and_execute(self):
        check = check_mapping_rows_for_route("java", "python", limit=15, execute=False)
        self.assertTrue(check["available"])
        self.assertFalse(check["proof"])
        self.assertEqual(check["checked"], 15)
        self.assertEqual(check["inconsistent"], 0)
        self.assertIsNotNone(check["route"])
        self.assertEqual(check["route"]["name"], "java-python")
        self.assertGreater(check["bridge_covered"], 5)
        self.assertGreater(check["bridge_rendered"], 5)
        self.assertGreater(check["probes_synthesized"], 5)
        self.assertEqual(check["route_counts"], {"skipped": 15})

        # Unregistered direct pair reports pivot candidates cleanly
        chained_check = check_mapping_rows_for_route("c", "java", limit=5, execute=True)
        self.assertTrue(chained_check["available"])
        self.assertIsNone(chained_check["route"])
        self.assertTrue(chained_check["pivot_candidates"])
        self.assertEqual(chained_check["route_counts"], {"no_direct_route": 5})

        # Execute mode against a registered route never crashes even when probes refuse or tools are absent
        live_check = check_mapping_rows_for_route("python", "c", limit=3, execute=True)
        self.assertTrue(live_check["available"])
        self.assertEqual(live_check["checked"], 3)
        self.assertEqual(live_check["inconsistent"], 0)
        self.assertFalse(live_check["proof"])
        self.assertEqual(sum(live_check["route_counts"].values()), 3)


class FrameworksBridgeTests(unittest.TestCase):
    def test_detect_flask_project_boundaries(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "requirements.txt").write_text("Flask==3.1.2\nnumpy==2.3.5\n", encoding="utf-8")
            (root / "app.py").write_text(
                "from flask import Flask, jsonify\n"
                "app = Flask(__name__)\n"
                "@app.get('/health')\n"
                "def health():\n"
                "    return jsonify({'ok': True})\n",
                encoding="utf-8",
            )
            report = detect_framework_boundaries(root, "python", "java")
            self.assertFalse(report["proof"])
            self.assertTrue(report["summary"]["has_framework_boundaries"])
            fw_ids = {d["framework"] for d in report["detected_frameworks"]}
            self.assertIn("flask", fw_ids)
            self.assertIn("numpy", fw_ids)

            flask_det = next(d for d in report["detected_frameworks"] if d["framework"] == "flask")
            self.assertEqual(flask_det["evidence_sources"], ["manifest", "import"])
            self.assertTrue(flask_det["web_lowerable"])

            flask_adapter = next(a for a in report["boundary_adapters"] if a["framework"] == "flask")
            self.assertEqual(flask_adapter["boundary_kind"], "http_router")
            self.assertEqual(flask_adapter["target_framework"], "spring")
            self.assertEqual(flask_adapter["adapter_strategy"], "web_route_bridge")
            self.assertTrue(flask_adapter["web_lower_supported"])

            manifest_files = {h["manifest_file"] for h in report["manifest_hints"]}
            self.assertIn("pom.xml", manifest_files)

            # Flask -> Rust recommends Axum + Cargo.toml
            rust_report = detect_framework_boundaries(root, "python", "rust")
            rust_adapter = next(a for a in rust_report["boundary_adapters"] if a["framework"] == "flask")
            self.assertEqual(rust_adapter["target_framework"], "axum")
            self.assertTrue(rust_adapter["web_lower_supported"])
            self.assertIn("Cargo.toml", {h["manifest_file"] for h in rust_report["manifest_hints"]})

    def test_detect_express_project_boundaries(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "package.json").write_text(
                json.dumps({
                    "name": "demo-api",
                    "dependencies": {"express": "^4.19.0", "axios": "^1.7.0"},
                    "devDependencies": {"vitest": "^2.0.0"},
                }),
                encoding="utf-8",
            )
            src_dir = root / "src"
            src_dir.mkdir()
            (src_dir / "server.ts").write_text(
                "import express from 'express';\n"
                "import axios from 'axios';\n"
                "const app = express();\n"
                "app.get('/ping', (_req, res) => res.json({ pong: true }));\n",
                encoding="utf-8",
            )
            report = detect_framework_boundaries(root, "ts", "python")
            self.assertEqual(report["source_language"], "typescript")
            self.assertEqual(report["target_language"], "python")
            fw_ids = {d["framework"] for d in report["detected_frameworks"]}
            self.assertIn("express", fw_ids)
            self.assertIn("axios", fw_ids)
            self.assertIn("vitest", fw_ids)

            express_det = next(d for d in report["detected_frameworks"] if d["framework"] == "express")
            self.assertEqual(express_det["evidence_sources"], ["manifest", "import"])

            express_adapter = next(a for a in report["boundary_adapters"] if a["framework"] == "express")
            self.assertEqual(express_adapter["target_framework"], "fastapi")
            self.assertEqual(express_adapter["adapter_strategy"], "strangler_http_boundary")
            self.assertIn("requirements.txt", {h["manifest_file"] for h in report["manifest_hints"]})

    def test_detect_spring_and_aspnet_project_boundaries(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pom.xml").write_text(
                '<project xmlns="http://maven.apache.org/POM/4.0.0">\n'
                "  <dependencies>\n"
                "    <dependency><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-web</artifactId></dependency>\n"
                "    <dependency><groupId>com.fasterxml.jackson.core</groupId><artifactId>jackson-databind</artifactId></dependency>\n"
                "    <dependency><groupId>org.junit.jupiter</groupId><artifactId>junit-jupiter</artifactId></dependency>\n"
                "  </dependencies>\n"
                "</project>\n",
                encoding="utf-8",
            )
            java_dir = root / "src" / "main" / "java"
            java_dir.mkdir(parents=True)
            (java_dir / "App.java").write_text(
                "import org.springframework.boot.SpringApplication;\n"
                "import com.fasterxml.jackson.databind.ObjectMapper;\n"
                "public class App {}\n",
                encoding="utf-8",
            )
            report = detect_framework_boundaries(root, "java", "csharp")
            fw_ids = {d["framework"] for d in report["detected_frameworks"]}
            self.assertEqual(fw_ids, {"spring", "jackson", "junit"})

            by_fw = {a["framework"]: a for a in report["boundary_adapters"]}
            self.assertEqual(by_fw["spring"]["target_framework"], "aspnet")
            self.assertTrue(by_fw["spring"]["web_lower_supported"])
            self.assertEqual(by_fw["jackson"]["target_framework"], "newtonsoft")
            self.assertIn("json_scalar", by_fw["jackson"]["reusable_operations"])
            self.assertEqual(by_fw["jackson"]["adapter_strategy"], "typed_extension_emitter")
            self.assertEqual(by_fw["junit"]["target_framework"], "xunit")
            self.assertIn("Migrated.csproj", {h["manifest_file"] for h in report["manifest_hints"]})

            # ASP.NET -> Java
            cs_root = Path(tmp) / "dotnet_app"
            cs_root.mkdir()
            (cs_root / "Api.csproj").write_text(
                '<Project Sdk="Microsoft.NET.Sdk.Web"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>\n',
                encoding="utf-8",
            )
            (cs_root / "Program.cs").write_text(
                "var builder = WebApplication.CreateBuilder(args);\nvar app = builder.Build();\n",
                encoding="utf-8",
            )
            cs_report = detect_framework_boundaries(cs_root, "csharp", "java")
            self.assertEqual([d["framework"] for d in cs_report["detected_frameworks"]], ["aspnet"])
            self.assertEqual(cs_report["boundary_adapters"][0]["target_framework"], "spring")
            self.assertTrue(cs_report["boundary_adapters"][0]["web_lower_supported"])

    def test_empty_project_and_operation_helpers(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "plain.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            report = detect_framework_boundaries(root, "python", "rust")
            self.assertFalse(report["summary"]["has_framework_boundaries"])
            self.assertEqual(report["boundary_adapters"], [])

        all_ops = list_supported_framework_operations()
        self.assertGreaterEqual(len(all_ops), 25)
        jackson_ops = list_supported_framework_operations("jackson")
        self.assertTrue(any(o["operation"] == "json_scalar" for o in jackson_ops))

        suggestion = suggest_target_framework("flask", "java")
        self.assertIsNotNone(suggestion)
        assert suggestion is not None
        self.assertEqual(suggestion["target_framework"], "spring")
        self.assertIsNone(suggest_target_framework("unknown_fw", "java"))


if __name__ == "__main__":
    unittest.main()
