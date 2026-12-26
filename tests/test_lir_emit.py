"""Tests for direct JSON-roundtripped LIR emission and always-on verification (Phase P1.2)."""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

from compiler_pipeline.lir import contract_for_language, from_uir, lower_lir_for_target
from compiler_pipeline.lir_emit import EMITTERS, emit_lir
from universal_migrator.uir.frontends import parse_to_uir
from universal_migrator.uir.pipeline import migrate_file_to_uir_result, migrate_project, migrate_source

ALL_TARGETS = ("python", "c", "cpp", "java", "rust", "csharp", "javascript", "typescript")

SAMPLE_PY = (
    "def add(a: int, b: int) -> int:\n"
    "    return a + b\n\n"
    "def main() -> None:\n"
    "    print(add(19, 23))\n\n"
    "main()\n"
)


class DirectLIREmitTests(unittest.TestCase):
    def test_emitters_moved_out_of_uir(self):
        old_dir = pathlib.Path(__file__).resolve().parents[1] / "universal_migrator" / "uir" / "emitters"
        files = sorted(p.name for p in old_dir.iterdir() if p.is_file() and p.suffix == ".py")
        self.assertEqual(files, ["__init__.py"])
        self.assertEqual(set(EMITTERS.keys()), set(ALL_TARGETS))

    def test_json_roundtrip_emit_all_8_targets(self):
        mod = parse_to_uir(SAMPLE_PY, "python", module_name="sample")
        src_lir = from_uir(mod, source_contract=contract_for_language("python"))

        for target in ALL_TARGETS:
            with self.subTest(target=target):
                tgt_lir = lower_lir_for_target(src_lir, contract_for_language(target))
                roundtripped = json.loads(json.dumps(tgt_lir))
                code = emit_lir(roundtripped, target, include_main=True)
                self.assertIsInstance(code, str)
                self.assertTrue(code.strip())
                self.assertIn("add", code)

    def test_json_roundtrip_runtime_parity(self):
        mod = parse_to_uir(SAMPLE_PY, "python", module_name="sample")
        src_lir = from_uir(mod, source_contract=contract_for_language("python"))

        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)

            # Python
            py_lir = json.loads(json.dumps(lower_lir_for_target(src_lir, contract_for_language("python"))))
            py_path = root / "out.py"
            py_path.write_text(emit_lir(py_lir, "python"), encoding="utf-8")
            proc = subprocess.run(["python", str(py_path)], capture_output=True, text=True, timeout=15)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout.strip(), "42")

            # JavaScript
            if shutil.which("node"):
                js_lir = json.loads(json.dumps(lower_lir_for_target(src_lir, contract_for_language("javascript"))))
                js_path = root / "out.js"
                js_path.write_text(emit_lir(js_lir, "javascript"), encoding="utf-8")
                proc = subprocess.run(["node", str(js_path)], capture_output=True, text=True, timeout=15)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout.strip(), "42")

            # C
            if shutil.which("gcc"):
                c_lir = json.loads(json.dumps(lower_lir_for_target(src_lir, contract_for_language("c"))))
                c_path = root / "out.c"
                c_exe = root / "out_c"
                c_path.write_text(emit_lir(c_lir, "c"), encoding="utf-8")
                subprocess.run(["gcc", "-std=c11", str(c_path), "-o", str(c_exe), "-lm"], check=True, capture_output=True, text=True, timeout=30)
                proc = subprocess.run([str(c_exe)], capture_output=True, text=True, timeout=15)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout.strip(), "42")

            # C++
            if shutil.which("g++"):
                cpp_lir = json.loads(json.dumps(lower_lir_for_target(src_lir, contract_for_language("cpp"))))
                cpp_path = root / "out.cpp"
                cpp_exe = root / "out_cpp"
                cpp_path.write_text(emit_lir(cpp_lir, "cpp"), encoding="utf-8")
                subprocess.run(["g++", "-std=c++17", str(cpp_path), "-o", str(cpp_exe)], check=True, capture_output=True, text=True, timeout=30)
                proc = subprocess.run([str(cpp_exe)], capture_output=True, text=True, timeout=15)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout.strip(), "42")

            # Java
            javac = shutil.which("javac")
            if javac:
                java_exe = str(pathlib.Path(javac).with_name("java.exe" if pathlib.Path(javac).suffix.lower() == ".exe" else "java"))
                if not pathlib.Path(java_exe).exists():
                    java_exe = shutil.which("java")
            else:
                java_exe = None
            if javac and java_exe:
                j_lir = json.loads(json.dumps(lower_lir_for_target(src_lir, contract_for_language("java"))))
                j_dir = root / "java"
                j_dir.mkdir()
                j_path = j_dir / "Main.java"
                j_path.write_text(emit_lir(j_lir, "java"), encoding="utf-8")
                subprocess.run([javac, str(j_path)], check=True, capture_output=True, text=True, timeout=30)
                proc = subprocess.run([java_exe, "-cp", str(j_dir), "Main"], capture_output=True, text=True, timeout=15)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout.strip(), "42")

    def test_always_on_lir_verification_populated(self):
        # migrate_source
        code = migrate_source(SAMPLE_PY, "python", "javascript", use_cache=False)
        self.assertIn("function add", code)

        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            src = root / "sample.py"
            src.write_text(SAMPLE_PY, encoding="utf-8")

            # migrate_file_to_uir_result (default verify_lir=False)
            mod_f, code_f = migrate_file_to_uir_result(src, "python", "python")
            self.assertIn("def add", code_f)
            self.assertIsNotNone(mod_f.lir_verification)
            self.assertEqual(mod_f.lir_verification["memory_equivalence"]["status"], "EQUIVALENT")
            self.assertNotIn(mod_f.lir_verification["status"], ("COUNTEREXAMPLE", "MISMATCH", "UNSOUND_LOWERING"))

            # migrate_project (default verify_lir=False)
            mod_p, code_p = migrate_project(root, "sample.py", "javascript")
            self.assertIn("function add", code_p)
            self.assertIsNotNone(mod_p.lir_verification)
            self.assertEqual(mod_p.lir_verification["memory_equivalence"]["status"], "EQUIVALENT")
            self.assertNotIn(mod_p.lir_verification["status"], ("COUNTEREXAMPLE", "MISMATCH", "UNSOUND_LOWERING"))


if __name__ == "__main__":
    unittest.main()
