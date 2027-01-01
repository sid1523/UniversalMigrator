"""Tests for unified route registry tiers, `umig c-cpp`, `umig migrate`, and strangle deduplication."""
from __future__ import annotations

import ast
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from compiler_pipeline.native import cxx_port
from compiler_pipeline.routes import (
    COMPILER_ROUTES,
    RouteError,
    describe_route,
    get_route,
    prefer_compiler_route,
)
from compiler_pipeline.routes import c_cpp, migrate_cli
from universal_migrator import cli as umig_cli
from universal_migrator import strangle_exec, strangle_plan
from universal_migrator.legacy.frontend import Unsupported as LegacyUnsupported
from universal_migrator.schemas import SCHEMAS, validate_against_schema

REPO_ROOT = Path(__file__).resolve().parents[1]


class CxxPortDecouplingTests(unittest.TestCase):
    def test_cxx_port_has_no_legacy_or_brace_frontend_imports(self):
        src = (REPO_ROOT / "compiler_pipeline" / "native" / "cxx_port.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        imported_modules: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_modules.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_modules.append(node.module)
        for mod in imported_modules:
            self.assertFalse(mod.startswith("universal_migrator.legacy"), f"legacy import remains: {mod}")
            self.assertFalse(mod.startswith("universal_migrator.frontends"), f"frontend import remains: {mod}")

    def test_cxx_port_error_is_backward_compatible_with_legacy_unsupported(self):
        err = cxx_port.CxxPortError("test refusal")
        self.assertIsInstance(err, ValueError)
        self.assertIsInstance(err, cxx_port.CxxPortError)
        self.assertIsInstance(err, LegacyUnsupported)
        self.assertEqual(str(err), "test refusal")

    def test_local_include_guard_and_native_include_dirs(self):
        lines = [(1, "#ifndef DEMO_H"), (2, "#define DEMO_H"), (3, "int f(void);"), (4, "#endif")]
        self.assertEqual(cxx_port._c_include_guard(lines), ("DEMO_H", {1, 2, 4}))

        defined_lines = [(1, "#if !defined(DEMO_H)"), (2, "#define DEMO_H"), (3, "#endif")]
        self.assertEqual(cxx_port._c_include_guard(defined_lines), ("DEMO_H", {1, 2, 3}))

        with_else = [(1, "#ifndef A"), (2, "#define A"), (3, "#else"), (4, "#endif")]
        self.assertIsNone(cxx_port._c_include_guard(with_else))

        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            inc = root / "include"
            inc.mkdir()
            self.assertEqual(cxx_port._native_include_dirs(root, ["include"]), (inc,))
            with self.assertRaises(cxx_port.CxxPortError):
                cxx_port._native_include_dirs(root, ["../outside"])
            with self.assertRaises(cxx_port.CxxPortError):
                cxx_port._native_include_dirs(root, ["missing"])


class RouteRegistryTierAndDocsTests(unittest.TestCase):
    def test_c_cpp_registered_and_schema_present(self):
        route = get_route("c", "cpp")
        self.assertIsNotNone(route)
        self.assertEqual(route.name, "c-cpp")
        self.assertEqual(route.command, "umig c-cpp")
        self.assertEqual(route.schema, "c-cpp-v1")
        self.assertEqual(route.module, "compiler_pipeline.routes.c_cpp")
        self.assertEqual(route.tier, "direct-compiler")
        self.assertEqual(prefer_compiler_route("c", "cpp"), "umig c-cpp")
        self.assertIn("c-cpp-v1", SCHEMAS)

    def test_route_tiers_and_describe_route_exposure(self):
        uir_names = {
            "c-python",
            "rust-java",
            "python-java",
            "py-c",
            "py-csharp",
        }
        for route in COMPILER_ROUTES:
            expected_tier = {"compiler_pipeline.dynamic": "dynamic", "compiler_pipeline.composed": "composed"}.get(
                route.module, "uir-engine" if route.name in uir_names else "direct-compiler")
            self.assertEqual(route.tier, expected_tier, f"unexpected tier on {route.name}")
            info = describe_route(route.source, route.target)
            self.assertTrue(info["direct_available"])
            self.assertEqual(info["direct"]["tier"], expected_tier)

    def test_updated_java_csharp_and_cpp_csharp_descriptions(self):
        j2cs = get_route("java", "csharp")
        self.assertIsNotNone(j2cs)
        self.assertIn(".NET 8/10", j2cs.description)
        self.assertIn("4.8", j2cs.description)

        cpp2cs = get_route("cpp", "csharp")
        self.assertIsNotNone(cpp2cs)
        self.assertIn("clang++", cpp2cs.frontend.lower())
        self.assertIn("--frontend auto", cpp2cs.frontend)
        self.assertIn("Clang JSON AST", cpp2cs.description)


class CCppRouteTests(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory(prefix="umig-ccpp-test-")
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)

    def test_missing_clang_reports_route_error_cleanly(self):
        src = self.root / "sample.c"
        src.write_text("int add(int a, int b) { return a + b; }\n", encoding="utf-8")
        out = self.root / "out"
        with patch("compiler_pipeline.native.cxx_port.shutil.which", return_value=None):
            with self.assertRaisesRegex(RouteError, "requires clang and clang\\+\\+"):
                c_cpp.migrate([src], out)
        self.assertFalse(out.exists())

    def test_validation_guards(self):
        src = self.root / "sample.c"
        src.write_text("int main(void) { return 0; }\n", encoding="utf-8")
        with self.assertRaisesRegex(RouteError, "unsupported C\\+\\+ standard"):
            c_cpp.migrate([src], self.root / "o1", standard=14)
        with self.assertRaisesRegex(RouteError, "--trusted"):
            c_cpp.migrate([src], self.root / "o2", compare=True, trusted=False)
        with self.assertRaisesRegex(RouteError, "not a library"):
            c_cpp.migrate([src], self.root / "o3", compare=True, trusted=True, library=True)

    @unittest.skipUnless(shutil.which("gcc") and shutil.which("g++"), "requires gcc and g++")
    def test_c_cpp_build_and_compare_with_gxx_fallback_and_schema(self):
        src = self.root / "prog.c"
        c_code = '#include <stdio.h>\nint main(void) { printf("42\\n"); return 0; }\n'
        src.write_text(c_code, encoding="utf-8")
        out = self.root / "ported"

        fake_artifacts = {"prog.cpp": c_code.encode("utf-8")}
        fake_report = {
            "format": "cxx-port-workspace-v1",
            "cxx_standard": 17,
            "inputs": {"prog.c": "0" * 64},
            "outputs": {"prog.cpp": "1" * 64},
            "renamed_identifiers": {},
            "macro_projected_units": [],
        }
        with patch("compiler_pipeline.routes.c_cpp.render_cxx_units", return_value=(fake_artifacts, fake_report)):
            rep = c_cpp.migrate([src], out, build=True, compare=True, trusted=True, standard=17)

        self.assertEqual(rep["schema"], "c-cpp-v1")
        self.assertEqual(rep["status"], "tested-only")
        self.assertFalse(rep["proof"])
        self.assertEqual(rep["tier"], "direct-compiler")
        self.assertTrue(rep["comparison"]["matched"])
        self.assertEqual(validate_against_schema(rep, "c-cpp-v1"), [])
        self.assertTrue((out / "prog.cpp").is_file())
        saved = json.loads((out / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(validate_against_schema(saved, "c-cpp-v1"), [])

    def test_c_cpp_cli_help(self):
        with self.assertRaises(SystemExit) as cm:
            umig_cli.main(["c-cpp", "--help"])
        self.assertEqual(cm.exception.code, 0)


class UnifiedMigrateCliTests(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory(prefix="umig-migrate-test-")
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)

    def test_cli_wires_migrate_ccpp_and_chained(self):
        self.assertEqual(umig_cli._COMMAND_MODULES["migrate"], "compiler_pipeline.routes.migrate_cli")
        self.assertEqual(umig_cli._COMMAND_MODULES["c-cpp"], "compiler_pipeline.routes.c_cpp")
        self.assertEqual(umig_cli._COMMAND_MODULES["chained"], "compiler_pipeline.routes.chained")
        for sub in ("migrate", "c-cpp", "chained"):
            with self.assertRaises(SystemExit) as cm:
                with redirect_stdout(io.StringIO()):
                    umig_cli.main([sub, "--help"])
            self.assertEqual(cm.exception.code, 0)

    def test_plan_modes_direct_chained_fallback_and_unavailable(self):
        direct_plan = migrate_cli.plan_migration("c", "rust")
        self.assertTrue(direct_plan["valid"])
        self.assertEqual(direct_plan["mode"], "direct")
        self.assertEqual(direct_plan["tier"], "direct-compiler")
        self.assertEqual(direct_plan["route"]["command"], "umig c-rust")
        self.assertFalse(direct_plan["proof"])

        uir_engine_plan = migrate_cli.plan_migration("c", "python")
        self.assertTrue(uir_engine_plan["valid"])
        self.assertEqual(uir_engine_plan["mode"], "direct")
        self.assertEqual(uir_engine_plan["tier"], "uir-engine")

        composed_plan = migrate_cli.plan_migration("c", "java")
        self.assertTrue(composed_plan["valid"])
        self.assertEqual(composed_plan["tier"], "composed")

        chain_plan = migrate_cli.plan_migration("c", "java", chained=True, auto_pivot=True)
        self.assertTrue(chain_plan["valid"])
        self.assertEqual(chain_plan["mode"], "chained")
        self.assertEqual(chain_plan["tier"], "chained")
        self.assertEqual(len(chain_plan["hops"]), 2)

        fallback_plan = migrate_cli.plan_migration("c", "java", fallback="uir")
        self.assertTrue(fallback_plan["valid"])
        self.assertEqual(fallback_plan["mode"], "uir-fallback")
        self.assertEqual(fallback_plan["tier"], "uir-fallback")

    def test_cli_plan_json_output_and_exit_codes(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = umig_cli.main(["migrate", "--from", "c", "--to", "cpp", "--dry-run"])
        self.assertEqual(rc, 0)
        doc = json.loads(buf.getvalue())
        self.assertTrue(doc["valid"])
        self.assertEqual(doc["mode"], "direct")
        self.assertEqual(doc["route"]["name"], "c-cpp")

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = umig_cli.main(["migrate", "--from", "c", "--to", "java", "--plan"])
        self.assertEqual(rc2, 0)
        self.assertEqual(json.loads(buf2.getvalue())["tier"], "composed")

    def test_live_direct_dispatch_and_uir_fallback_stamps_tier(self):
        py_src = self.root / "calc.py"
        py_src.write_text("def add(a: int, b: int) -> int:\n    return a + b\nprint(add(2, 3))\n", encoding="utf-8")
        out_direct = self.root / "out_direct"
        rep = migrate_cli.run_migration(
            [py_src],
            out_direct,
            source="python",
            target="c",
            build=False,
        )
        self.assertEqual(rep["tier"], "uir-engine")
        self.assertEqual(rep["target_language"], "c")
        self.assertFalse(rep["proof"])
        self.assertTrue((out_direct / "report.json").is_file())

        c_src = self.root / "math.c"
        c_src.write_text("int inc(int x) { return x + 1; }\nint main(void) { return 0; }\n", encoding="utf-8")
        # Without --fallback uir or --chained, c -> java takes the composed route, and its report says so.
        composed = migrate_cli.run_migration([c_src], self.root / "composed", source="c", target="java", build=False)
        self.assertEqual(composed["tier"], "composed")

        # With explicit --fallback uir, stamps tier="uir-fallback" and validates against uir-report-v1.
        out_fb = self.root / "out_fb"
        fb_rep = migrate_cli.run_migration(
            [c_src],
            out_fb,
            source="c",
            target="java",
            fallback="uir",
            build=False,
        )
        self.assertEqual(fb_rep["schema"], "uir-report-v1")
        self.assertEqual(fb_rep["tier"], "uir-fallback")
        self.assertFalse(fb_rep["proof"])
        self.assertEqual(validate_against_schema(fb_rep, "uir-report-v1"), [])
        saved_fb = json.loads((out_fb / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(saved_fb["tier"], "uir-fallback")

    def test_migrate_chained_dispatch(self):
        c_src = self.root / "app.c"
        c_src.write_text("int main(void) { return 0; }\n", encoding="utf-8")
        out_ch = self.root / "out_chained"
        fake_chain_report = {
            "schema": "chained-v1",
            "status": "generated",
            "source_language": "c",
            "target_language": "java",
            "chained": True,
            "pivot": "python",
            "proof": False,
        }
        with patch("compiler_pipeline.routes.chained.migrate_chained", return_value=fake_chain_report) as mock_chain:
            rep = migrate_cli.run_migration(
                [c_src],
                out_ch,
                source="c",
                target="java",
                chained=True,
                auto_pivot=True,
            )
        mock_chain.assert_called_once()
        self.assertTrue(rep["chained"])
        self.assertEqual(rep["tier"], "chained")


class StrangleDeduplicationTests(unittest.TestCase):
    def test_strangle_plan_covers_all_compiler_routes_and_preserves_bridges(self):
        for route in COMPILER_ROUTES:
            suggestion = strangle_plan._route_suggestion(route.source, route.target)
            if route.module in ("compiler_pipeline.dynamic", "compiler_pipeline.composed") and (route.source, route.target) not in (
                    strangle_plan._STRANGLER_ANNOTATIONS.keys() | strangle_plan._STRANGLER_ONLY_ROUTES.keys()):
                self.assertIsNone(suggestion, f"{route.name} writes whole programs, strangle-run cannot use it")
                continue
            self.assertIsNotNone(suggestion, f"strangle_plan missing registered route {route.name}")
            if (route.source, route.target) not in strangle_plan._STRANGLER_ONLY_ROUTES:
                self.assertIn(route.command, suggestion)

        # Strangler-only bridges preserved:
        self.assertEqual(strangle_plan._route_suggestion("python", "rust"), "umig pyo3")
        self.assertIn("umig strangle", strangle_plan._route_suggestion("cpp", "rust"))
        self.assertIn("umig managed", strangle_plan._route_suggestion("csharp", "python"))
        self.assertIn("umig c-cpp", strangle_plan._route_suggestion("c", "cpp"))

    def test_strangle_exec_c_cpp_prefers_c_cpp_route_when_clang_present(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "lib.c"
            src.write_text("int f(int x) { return x + 1; }\n", encoding="utf-8")
            step_dir = root / "step-1-lib"

            def fake_migrate(sources, out_dir, *, build=True, library=True):
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / "lib.cpp").write_text('extern "C" { int f(int x) { return x + 1; } }\n', encoding="utf-8")
                rep = {
                    "schema": "c-cpp-v1",
                    "status": "compiled",
                    "source_language": "c",
                    "target_language": "cpp",
                    "frontend": "clang JSON AST + clang++ C++17 compatibility lowering",
                    "files": ["lib.cpp"],
                    "traps": {},
                    "errors": [],
                    "proof": False,
                }
                (out_dir / "report.json").write_text(json.dumps(rep), encoding="utf-8")
                return rep

            with (
                patch("universal_migrator.strangle_exec.shutil.which", side_effect=lambda t: f"/usr/bin/{t}" if t in ("clang", "clang++") else None),
                patch("compiler_pipeline.routes.c_cpp.migrate", side_effect=fake_migrate) as mock_mig,
            ):
                outcome = strangle_exec._handle_c_cpp({
                    "num": 1,
                    "slug": "lib",
                    "step_dir": step_dir,
                    "main_srcs": [src],
                })
            mock_mig.assert_called_once()
            self.assertEqual(outcome["status"], "migrated")
            self.assertEqual(outcome["verification"], "compiled")
            self.assertTrue((step_dir / "lib.cpp").is_file())
            self.assertTrue((step_dir / "migrated.cpp").is_file())
            self.assertTrue((step_dir / "certificate-manifest.json").is_file())


if __name__ == "__main__":
    unittest.main()
