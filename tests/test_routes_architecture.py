"""Architecture tests for the compiler-backed routes framework."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline.routes import (
    TRAP_EXIT_CODE,
    build_report,
    get_route,
    list_routes,
    prefer_compiler_route,
    publish_outputs,
)
from compiler_pipeline.routes.conformance import (
    compare_outputs,
    list_library_mapping_pairs,
    load_library_mappings,
    load_probe_cases,
)
from universal_migrator.doctor import collect_report
from universal_migrator.schemas import SCHEMAS, validate_against_schema
from universal_migrator.strangle_plan import build_strangle_plan


class RoutesArchitectureTests(unittest.TestCase):
    def test_registry_and_contract(self):
        routes = list_routes()
        self.assertGreaterEqual(len(routes), 5)
        self.assertEqual(TRAP_EXIT_CODE, 70)
        self.assertEqual(prefer_compiler_route("java", "csharp"), "umig java-csharp")
        self.assertEqual(prefer_compiler_route("c", "rust"), "umig c-rust")
        self.assertEqual(prefer_compiler_route("c", "python"), "umig c-python")
        self.assertEqual(prefer_compiler_route("java", "python"), "umig java-python")
        self.assertEqual(prefer_compiler_route("typescript", "python"), "umig ts-python")
        self.assertEqual(prefer_compiler_route("javascript", "python"), "umig ts-python")
        self.assertEqual(prefer_compiler_route("csharp", "java"), "umig csharp-java")
        self.assertEqual(prefer_compiler_route("cpp", "csharp"), "umig cpp-csharp")
        self.assertEqual(prefer_compiler_route("rust", "c"), "umig rust-c")
        self.assertEqual(prefer_compiler_route("rust", "cpp"), "umig rust-cpp")
        self.assertEqual(prefer_compiler_route("rust", "java"), "umig rust-java")
        for tgt in ("c", "cpp", "rust", "csharp", "javascript", "typescript"):
            self.assertEqual(prefer_compiler_route("python", tgt), f"umig py-migrate --to {tgt}")
            self.assertIsNotNone(get_route("python", tgt))
        self.assertEqual(prefer_compiler_route("python", "java"), "umig python-java")
        self.assertIsNotNone(get_route("python", "java"))
        self.assertIsNotNone(get_route("java", "python"))
        self.assertIsNotNone(get_route("rust", "c"))
        self.assertIsNotNone(get_route("rust", "cpp"))
        self.assertIsNotNone(get_route("rust", "java"))

        rep = build_report(
            "java-python-v1",
            status="tested-only",
            source_language="java",
            target_language="python",
            frontend="javac 17 attributed AST",
            files=["migrated.py", "java_rt.py"],
        )
        self.assertFalse(rep["proof"])
        self.assertEqual(validate_against_schema(rep, "java-python-v1"), [])

        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "pub"
            publish_outputs(out, {"migrated.py": "print(1)\n"}, rep)
            self.assertTrue((out / "migrated.py").is_file())
            self.assertTrue((out / "report.json").is_file())

    def test_conformance_loaders_reuse_existing_knowledge(self):
        java_probes = load_probe_cases("java")
        self.assertGreaterEqual(len(java_probes), 4)
        pairs = list_library_mapping_pairs()
        self.assertIn(("java", "python"), pairs)
        self.assertIn(("typescript", "python"), pairs)
        self.assertIn(("csharp", "java"), pairs)
        self.assertIn(("java", "csharp"), pairs)
        ts2py = load_library_mappings("typescript", "python")
        self.assertIsNotNone(ts2py)
        self.assertGreaterEqual(len(ts2py["rows"]), 25)
        j2p = load_library_mappings("java", "python")
        self.assertIsNotNone(j2p)
        self.assertGreater(len(j2p["rows"]), 20)
        cmp_ok = compare_outputs((0, b"hi\r\n", b""), (0, b"hi\n", b""))
        self.assertTrue(cmp_ok["matched"])
        cmp_bad = compare_outputs((0, b"hi\n", b""), (1, b"bye\n", b""))
        self.assertFalse(cmp_bad["matched"])
        self.assertEqual(cmp_bad["differences"], ["exit", "stdout"])

    def test_schemas_and_doctor_capabilities(self):
        for schema in ("java-python-v1", "ts-python-v1", "csharp-java-v1", "cpp-csharp-v1", "rust-c-v1", "rust-cpp-v1", "py-target-v1", "python-java-v1", "c-python-v1", "rust-java-v1"):
            self.assertIn(schema, SCHEMAS)
        doc = collect_report()
        caps = doc["capabilities"]
        for name in ("java_csharp", "java_python", "ts_python", "csharp_java", "cpp_csharp", "c_rust", "c_rust_clang", "rust_c", "rust_cpp", "py_migrate", "python_java", "c_python", "rust_java"):
            self.assertIn(name, caps)

    def test_strangle_plan_routes_new_compiler_backed_pairs(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Foo.csproj").write_text('<Project Sdk="Microsoft.NET.Sdk"></Project>\n', encoding="utf-8")
            (root / "Program.cs").write_text("class Program { static void Main() {} }\n", encoding="utf-8")
            plan = build_strangle_plan(root, target_language="java")
            self.assertTrue(plan["steps"])
            self.assertIn("umig csharp-java", plan["steps"][0]["suggested_route"])

            jroot = Path(tmp) / "j"
            jroot.mkdir()
            (jroot / "pom.xml").write_text("<project><modelVersion>4.0.0</modelVersion></project>\n", encoding="utf-8")
            (jroot / "Main.java").write_text("class Main { public static void main(String[] a) {} }\n", encoding="utf-8")
            jplan = build_strangle_plan(jroot, target_language="python")
            self.assertTrue(jplan["steps"])
            self.assertIn("umig java-python", jplan["steps"][0]["suggested_route"])

    def test_shared_toolchains_stay_consistent(self):
        from compiler_pipeline import java_csharp
        from compiler_pipeline.routes import node_toolchain, roslyn_toolchain
        from universal_migrator.uir.frontends import ecma

        self.assertEqual(java_csharp.csc(), roslyn_toolchain.find_csc())
        self.assertTrue(callable(roslyn_toolchain.find_roslyn_dir))
        self.assertTrue(callable(roslyn_toolchain.compile_roslyn_exe))
        self.assertTrue(callable(node_toolchain.find_node_and_typescript))
        try:
            ts_a = node_toolchain.find_typescript()
            ts_b = ecma.typescript_path()
            self.assertEqual(ts_a, ts_b)
        except ValueError:
            pass


if __name__ == "__main__":
    unittest.main()
