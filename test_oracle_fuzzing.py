"""Tests for Phase P2: random program generator, AST shrinker, differential oracle, and stdout verification."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from compiler_pipeline import fuzzing, ir_verify, lir, oracle


class OracleFuzzingTests(unittest.TestCase):
    def test_observer_uses_a_disposable_working_directory(self):
        source = 'from pathlib import Path\nimport sys\nprint(Path.cwd())\nprint(sys.stdin.read() == "")'
        code, output, _ = oracle.observe_program(source, "python")
        self.assertEqual(code, 0)
        directory, value = output.splitlines()
        self.assertEqual(value, "True")
        self.assertFalse(Path(directory).exists())

    def test_generator_deterministic_and_compilable_across_languages(self):
        p1 = oracle.generate_program(42, "python", complexity=2)
        p2 = oracle.generate_program(42, "python", complexity=2)
        self.assertEqual(oracle.render_program(p1, "python"), oracle.render_program(p2, "python"))
        self.assertNotEqual(
            oracle.render_program(p1, "python"),
            oracle.render_program(oracle.generate_program(43, "python", complexity=2), "python"),
        )
        tc = oracle.available_toolchains()
        for lang in oracle.ALL_LANGS:
            with self.subTest(lang=lang):
                code = oracle.render_program(p1, lang)
                self.assertTrue(code.strip())
                if tc[lang] and lang not in ("rust", "csharp"):
                    rc, out, err = oracle.observe_program(code, lang, timeout=15)
                    self.assertEqual(rc, 0, f"{lang} failed: {err}\n{code}")
                    self.assertTrue(out.strip(), f"{lang} produced empty stdout")

    def test_ir_verify_captures_and_checks_stdout(self):
        i64 = lir.scalar_type("i64")
        void = lir.scalar_type("void")
        contract = lir.contract_for_language("python")

        def build(val: int):
            blk = {
                "phis": [],
                "instructions": [
                    lir.make_inst("_v1", "const", i64, (), {"value": val}),
                    lir.make_inst(None, "print", void, ["_v1"], {"newline": True, "sep": " "}),
                ],
                "terminator": {"kind": "return", "targets": [], "exceptional_targets": [], "value": None, "attrs": {}},
                "predecessors": [],
            }
            fn = {
                "schema": lir.LIR_SCHEMA,
                "ir_version": lir.LIR_VERSION,
                "name": "emit",
                "parameters": [],
                "return_type": void,
                "contract": contract,
                "entry": "b0",
                "blocks": {"b0": blk},
            }
            return lir.make_lir_module("emit_mod", {"emit": fn}, contract, validate=False)

        m_ok = build(7)
        m_bad = build(9)
        r_ok = ir_verify.eval_lir_function(m_ok["functions"]["emit"], [])
        self.assertEqual(r_ok["status"], "ok")
        self.assertEqual(r_ok["stdout"], "7\n")

        same = ir_verify.verify_lir_transformation(m_ok, m_ok, use_smt=False, finite_limit=16)
        self.assertNotEqual(same["status"], "COUNTEREXAMPLE")

        diff = ir_verify.verify_lir_transformation(m_ok, m_bad, use_smt=False, finite_limit=16)
        self.assertEqual(diff["status"], "COUNTEREXAMPLE")
        self.assertEqual(diff["functions"]["emit"]["counterexample"]["error_kind"], "stdout_mismatch")

    def test_ast_shrinker_reduces_program(self):
        prog = oracle.generate_program(7, "python", complexity=3)
        orig_len = len(oracle.render_program(prog, "python").splitlines())

        def contains_print(cand: oracle.OracleProgram) -> bool:
            return any(isinstance(s, oracle.OPrint) for s in cand.main_stmts)

        shrunk, steps = oracle.shrink_program(prog, "python", contains_print, max_steps=150)
        shrunk_len = len(oracle.render_program(shrunk, "python").splitlines())
        self.assertTrue(contains_print(shrunk))
        self.assertGreater(steps, 0)
        self.assertLess(shrunk_len, orig_len)
        self.assertLessEqual(shrunk_len, 4)

    def test_run_direction_oracle_lir_and_exec(self):
        lir_rep = oracle.run_direction_oracle("python", "cpp", count=20, mode="lir", base_seed=100)
        self.assertEqual(lir_rep["generated"], 20)
        self.assertEqual(lir_rep["accepted"] + lir_rep["rejected"], lir_rep["baseline_ok"])
        if lir_rep["accepted"]:
            self.assertAlmostEqual(lir_rep["reliability"], lir_rep["matched"] / lir_rep["accepted"])

        exec_rep = oracle.run_direction_oracle("python", "javascript", count=3, mode="exec", base_seed=200)
        self.assertEqual(exec_rep["generated"], 3)
        self.assertEqual(exec_rep["accepted"] + exec_rep["rejected"], exec_rep["baseline_ok"])
        if exec_rep["accepted"]:
            self.assertAlmostEqual(exec_rep["reliability"], exec_rep["matched"] / exec_rep["accepted"])

    def test_append_stability_cases_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "stability.json"
            sample = [{
                "id": "oracle-python-cpp-deadbeef01",
                "source": "print(1)\n",
                "src": "python",
                "dst": "cpp",
                "expected": [0, "1\n", ""],
                "reject": None,
            }]
            self.assertEqual(oracle.append_stability_cases(path, sample), 1)
            self.assertEqual(oracle.append_stability_cases(path, sample), 0)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(len(data), 1)
            self.assertEqual(data[0]["id"], "oracle-python-cpp-deadbeef01")

    def test_fuzzing_cli_oracle_subcommand(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "oracle.json"
            rc = fuzzing.main([
                "oracle", "--src", "python", "--dst", "javascript",
                "--count", "10", "--seed", "11", "--output", str(out),
            ])
            self.assertEqual(rc, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["direction"], "python-javascript")
            self.assertEqual(report["generated"], 10)
            self.assertIn("reliability", report)

    def test_oracle_data_generates_list_params_shared_objects_and_map_loops(self):
        from compiler_pipeline import oracle_data

        saw_list_param = False
        saw_alias_add = False
        saw_map_sum = False
        for seed in range(120):
            prog = oracle_data.generate(seed, "python", size=8)
            if any(t in ("ints", "strs") for _, params, _, _, _ in prog.funcs for _, t in params):
                saw_list_param = True
            text = oracle_data.render(prog)
            if "alias" in text or any(s[0] == "alias_add" for s in prog.body):
                saw_alias_add = True
            if ".values():" in text:
                saw_map_sum = True
            if saw_list_param and saw_alias_add and saw_map_sum:
                break
        self.assertTrue(saw_list_param, "expected at least one helper with a list parameter")
        self.assertTrue(saw_alias_add, "expected at least one shared-object alias mutation")
        self.assertTrue(saw_map_sum, "expected at least one order-independent map value sum loop")
        # Smoke-check generated Python programs actually execute cleanly.
        for seed in range(10):
            prog = oracle_data.generate(seed, "python", size=6)
            rc, _, err = oracle.observe_program(oracle_data.render(prog), "python", timeout=10)
            self.assertEqual(rc, 0, f"seed {seed} failed: {err}")


if __name__ == "__main__":
    unittest.main()
