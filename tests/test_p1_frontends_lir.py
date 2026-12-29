"""Tests for Phase P1.3: strict javac, strict Roslyn, and scalar-mir-v2 as LIR frontends."""
from __future__ import annotations

import contextlib
import io
import pathlib
import shutil
import subprocess
import tempfile
import unittest

from test_migrator import csharp_sdk_available

import compiler_pipeline.native.semantic_core as core
from compiler_pipeline import (
    csharp_scalar_frontend,
    java_scalar_frontend,
    lir,
    mir,
    pipeline,
)
from compiler_pipeline.native import flow_engine


def _make_sample_flow_program():
    i32 = core.IntegerType(32, False)
    span = core.Span("sample.c", 0, 1)
    src_profile = core.SemanticProfile("c", abi="LP64")

    def lit(v):
        return flow_engine.Value(core.Expr("literal", i32, value=v, span=span))

    def param(n):
        return flow_engine.Value(core.Expr("parameter", i32, value=n, span=span))

    def add(a, b):
        return flow_engine.Value(core.Expr("add", i32, (a.core, b.core), span=span))

    fn = flow_engine.Function(
        name="accumulate",
        signature="int accumulate(int)",
        parameters=(core.Parameter("n", i32, (0, 10)),),
        returns=i32,
        body=(
            flow_engine.Statement("let", span=span, name="s", type=i32, value=lit(0)),
            flow_engine.Statement("let", span=span, name="i", type=i32, value=lit(0)),
            flow_engine.Statement(
                "while",
                span=span,
                value=flow_engine.Value(core.Expr("lt", core.BOOL, (param("i").core, param("n").core), span=span)),
                body=(
                    flow_engine.Statement("assign", span=span, name="s", type=i32, value=add(param("s"), param("i"))),
                    flow_engine.Statement("assign", span=span, name="i", type=i32, value=add(param("i"), lit(1))),
                ),
            ),
            flow_engine.Statement("return", span=span, value=param("s")),
        ),
        source=src_profile,
        span=span,
        source_digest="0" * 64,
        source_validation="synthetic",
    )
    return flow_engine.Program((fn,))


class StrictJavaLIRFrontendTests(unittest.TestCase):
    SAMPLE_JAVA = (
        "public class Source {\n"
        "    public static void main(String[] args) {\n"
        "        int x = 10;\n"
        "        int m = Integer.MAX_VALUE;\n"
        "        int y = Math.abs(-7);\n"
        "        boolean ok = (x > 5) && (y == 7);\n"
        "        int pick = ok ? (x + y) : 0;\n"
        "        int i = 0;\n"
        "        while (i < 3) {\n"
        "            pick += i;\n"
        "            i++;\n"
        "        }\n"
        "        System.out.println(pick);\n"
        "        System.out.println(m > 0);\n"
        "    }\n"
        "}\n"
    )

    @unittest.skipUnless(shutil.which("javac"), "requires javac")
    def test_java_lower_to_lir_and_translate(self):
        lir_mod = java_scalar_frontend.lower_to_lir(self.SAMPLE_JAVA)
        lir.validate_lir_module(lir_mod)
        self.assertEqual(lir_mod["source_contract"]["language"], "java")
        self.assertIn("__main__", lir_mod["functions"])

        # Strict Python translation verifies via LIR and preserves exact output
        py_code = java_scalar_frontend.translate(self.SAMPLE_JAVA)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            exec(compile(py_code, "<strict-java>", "exec"), {"__name__": "__main__"})
        self.assertEqual(buf.getvalue(), "20\ntrue\n")

        # Direct LIR emission to Python
        py_lir_code = java_scalar_frontend.translate_to_target(self.SAMPLE_JAVA, target="python")
        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            exec(compile(py_lir_code, "<strict-java-lir-py>", "exec"), {"__name__": "__main__"})
        self.assertEqual(buf2.getvalue().splitlines()[0], "20")

        # Direct LIR emission to JavaScript
        if shutil.which("node"):
            js_code = java_scalar_frontend.translate_to_target(self.SAMPLE_JAVA, target="javascript")
            with tempfile.TemporaryDirectory() as td:
                p = pathlib.Path(td) / "out.js"
                p.write_text(js_code, encoding="utf-8")
                proc = subprocess.run(["node", str(p)], capture_output=True, text=True, timeout=15)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout.splitlines()[0], "20")


class StrictCSharpLIRFrontendTests(unittest.TestCase):
    SAMPLE_CS = (
        "int x = 10;\n"
        "int y = 5;\n"
        "bool ok = (x > y) && (y > 0);\n"
        "int pick = ok ? (x + y) : 0;\n"
        "int i = 0;\n"
        "while (i < 4) {\n"
        "    pick += i;\n"
        "    i++;\n"
        "}\n"
        "System.Console.WriteLine(pick);\n"
    )

    def test_synthetic_roslyn_tree_runs_lir_verification(self):
        tree = {
            "kind": "CompilationUnit",
            "has_directives": False,
            "children": [
                {
                    "kind": "GlobalStatement",
                    "children": [
                        {
                            "kind": "ExpressionStatement",
                            "children": [
                                {
                                    "kind": "InvocationExpression",
                                    "type": "void",
                                    "console_print": True,
                                    "name": "WriteLine",
                                    "dispatch": None,
                                    "children": [
                                        {
                                            "kind": "ArgumentList",
                                            "children": [
                                                {
                                                    "kind": "Argument",
                                                    "children": [
                                                        {
                                                            "kind": "NumericLiteralExpression",
                                                            "type": "int",
                                                            "literal": 42,
                                                            "children": [],
                                                        }
                                                    ],
                                                }
                                            ],
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                }
            ],
        }
        lowering = csharp_scalar_frontend.Lowering()
        code = lowering.program(tree)
        self.assertIsNotNone(lowering.normalized_block)
        lir_mod = lir.from_managed_scalar_ast(lowering.normalized_block, language="csharp", func_name="main")
        lir.validate_lir_module(lir_mod)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            exec(compile(code, "<csharp-synth>", "exec"), {"__name__": "__main__"})
        self.assertEqual(buf.getvalue().strip(), "42")

    @unittest.skipUnless(csharp_sdk_available(), ".NET 10 SDK unavailable")
    def test_live_roslyn_lower_to_lir_and_translate(self):
        lir_mod = csharp_scalar_frontend.lower_to_lir(self.SAMPLE_CS)
        lir.validate_lir_module(lir_mod)
        self.assertEqual(lir_mod["source_contract"]["language"], "csharp")
        self.assertIn("__main__", lir_mod["functions"])

        py_code = csharp_scalar_frontend.translate(self.SAMPLE_CS)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            exec(compile(py_code, "<strict-cs>", "exec"), {"__name__": "__main__"})
        self.assertEqual(buf.getvalue().strip(), "21")

        py_lir_code = csharp_scalar_frontend.translate_to_target(self.SAMPLE_CS, target="python")
        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            exec(compile(py_lir_code, "<strict-cs-lir-py>", "exec"), {"__name__": "__main__"})
        self.assertEqual(buf2.getvalue().strip(), "21")

        if shutil.which("node"):
            js_code = csharp_scalar_frontend.translate_to_target(self.SAMPLE_CS, target="javascript")
            with tempfile.TemporaryDirectory() as td:
                p = pathlib.Path(td) / "out.js"
                p.write_text(js_code, encoding="utf-8")
                proc = subprocess.run(["node", str(p)], capture_output=True, text=True, timeout=15)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout.strip(), "21")


class ScalarMirV2LIRFrontendTests(unittest.TestCase):
    def test_mir_to_lir_and_pipeline_include_lir(self):
        program = _make_sample_flow_program()
        src_contract = lir.contract_for_language("c")
        lir_mod = mir.to_lir(program, source_contract=src_contract, name="acc_mod")
        lir.validate_lir_module(lir_mod)
        self.assertIn("accumulate", lir_mod["functions"])

        # Default pipeline.analyze keeps exact legacy pass list
        default_analysis = pipeline.analyze(program)
        self.assertEqual(default_analysis["passes"], ["mir", "dependencies", "intervals"])

        # include_lir=True builds scalar-mir-v2 -> LIR -> memory analysis
        lir_analysis = pipeline.analyze(program, include_lir=True)
        self.assertEqual(lir_analysis["mir_v2"]["schema"], "scalar-mir-v2")
        self.assertIn("lir", lir_analysis)
        self.assertIn("lir_digest", lir_analysis)
        self.assertIn("accumulate", lir_analysis["memory"])

    def test_flow_engine_lower_and_lower_via_lir(self):
        program = _make_sample_flow_program()
        c_tgt = core.SemanticProfile("c", abi="LP64")
        cpp_tgt = core.SemanticProfile("cpp", abi="LP64")
        rust_tgt = core.SemanticProfile("rust", abi="LP64", rust_overflow_checks=False, rust_panic="abort")

        # flow_engine.lower verifies through scalar-mir-v2 -> umig-lir-v1
        rep = flow_engine.lower(program, cpp_tgt)
        self.assertEqual(rep["analysis"]["passes"], ["mir", "dependencies", "intervals"])
        self.assertEqual(rep["lir_verification"]["mir_schema"], "scalar-mir-v2")
        self.assertEqual(rep["lir_verification"]["memory_status"], "EQUIVALENT")
        self.assertNotIn(rep["lir_verification"]["ir_verify_status"], ("MISMATCH", "COUNTEREXAMPLE", "UNSOUND_LOWERING"))

        # flow_engine.lower_via_lir emits directly through lir_emit
        for tgt, marker in ((c_tgt, "accumulate"), (cpp_tgt, "accumulate"), (rust_tgt, "fn accumulate")):
            with self.subTest(target=tgt.language):
                out = flow_engine.lower_via_lir(program, tgt)
                self.assertIn(marker, out["code"])
                self.assertEqual(out["lir_verification"]["mir_schema"], "scalar-mir-v2")
                self.assertEqual(out["lir_verification"]["memory_status"], "EQUIVALENT")


if __name__ == "__main__":
    unittest.main()
