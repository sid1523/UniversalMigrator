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

    def test_adversarial_generator_injects_boundaries_and_is_deterministic(self):
        a1 = oracle.generate_program(17, "rust", complexity=3, adversarial=True)
        a2 = oracle.generate_program(17, "rust", complexity=3, adversarial=True)
        safe = oracle.generate_program(17, "rust", complexity=3, adversarial=False)
        self.assertEqual(oracle.render_program(a1, "rust"), oracle.render_program(a2, "rust"))
        self.assertNotEqual(oracle.render_program(a1, "rust"), oracle.render_program(safe, "rust"))

        saw_boundary_int = False
        saw_wide_shift = False
        for seed in range(40):
            rendered = oracle.render_program(
                oracle.generate_program(seed, "java", complexity=3, adversarial=True),
                "java",
            )
            if any(tok in rendered for tok in ("Long.MIN_VALUE", "Long.MAX_VALUE", "2147483647", "-2147483648")):
                saw_boundary_int = True
            if any(tok in rendered for tok in ("<< 31", "<< 32", ">> 63", "<< 63", ">> 32")):
                saw_wide_shift = True
            if saw_boundary_int and saw_wide_shift:
                break
        self.assertTrue(saw_boundary_int, "expected adversarial generator to inject i32/i64 boundary integers")
        self.assertTrue(saw_wide_shift, "expected adversarial generator to inject shift-by-width operators")

    def test_adversarial_data_generator_injects_unicode_and_duplicate_keys(self):
        from compiler_pipeline import oracle_data

        saw_unicode = False
        saw_dup_map = False
        saw_boundary_int = False
        for seed in range(60):
            prog = oracle_data.generate(seed, "python", size=6, adversarial=True)
            text = oracle_data.render(prog)
            if any(ch in text for ch in ("ß", "é", "²", "\\u00a0", "😀", "\\0")):
                saw_unicode = True
            if "table[" in text and "] = 1" in text and "] = 2" in text:
                saw_dup_map = True
            if any(str(v) in text for v in ("9223372036854775807", "-9223372036854775808", "2147483647")):
                saw_boundary_int = True
            if saw_unicode and saw_dup_map and saw_boundary_int:
                break
        self.assertTrue(saw_unicode, "expected non-ASCII / embedded NUL strings in adversarial data mode")
        self.assertTrue(saw_dup_map, "expected explicit duplicate map key overwrites in adversarial data mode")
        self.assertTrue(saw_boundary_int, "expected boundary integers in adversarial data mode")

    def test_generate_adversarial_probes_cover_all_five_categories(self):
        required = {"boundary_int", "float_edge", "unicode", "scoping_aliasing", "trap_boundary"}
        for lang in oracle.ALL_LANGS:
            with self.subTest(lang=lang):
                probes = oracle.generate_adversarial_probes(lang, seed=3)
                cats = {p.category for p in probes}
                self.assertEqual(cats, required, f"{lang} missing categories: {required - cats}")
                self.assertTrue(any(p.expects_trap for p in probes), f"{lang} should include trap probes")
                self.assertTrue(all(p.code.strip() for p in probes))

    def test_resolve_route_covers_all_compiler_backed_routes(self):
        expected_routes = {
            "java-python", "ts-python", "csharp-java", "c-rust", "rust-c",
            "rust-cpp", "cpp-csharp", "c-python", "py-migrate", "rust-java",
        }
        self.assertEqual(set(oracle.COMPILER_BACKED_ROUTES.values()), expected_routes)
        self.assertEqual(oracle.resolve_route("java", "python"), "java-python")
        self.assertEqual(oracle.resolve_route("javascript", "python"), "ts-python")
        self.assertEqual(oracle.resolve_route("python", "rust"), "py-migrate")
        self.assertIsNone(oracle.resolve_route("java", "rust"))

    def test_run_route_once_classifies_all_outcomes(self):
        from unittest.mock import patch
        from compiler_pipeline.routes.contract import RouteError

        with patch.object(oracle, "observe_program", return_value=(0, "42\n", "")):
            with patch.object(oracle, "_invoke_compiler_route", return_value=({"traps": {}}, "migrated.py")):
                with patch.object(oracle, "observe_directory", return_value=("ok", 0, "42\n", "")):
                    r = oracle.run_route_once("print(42)\n", "python", "java")
                    self.assertEqual(r["status"], "matched")
                with patch.object(oracle, "observe_directory", return_value=("ok", 70, "", "trap!")):
                    r = oracle.run_route_once("print(42)\n", "python", "java")
                    self.assertEqual(r["status"], "runtime_trap")
                with patch.object(oracle, "observe_directory", return_value=("build_failed", 1, "", "err")):
                    r = oracle.run_route_once("print(42)\n", "python", "java")
                    self.assertEqual(r["status"], "build_failed")
                with patch.object(oracle, "observe_directory", return_value=("ok", 0, "99\n", "")):
                    r = oracle.run_route_once("print(42)\n", "python", "java")
                    self.assertEqual(r["status"], "silent_wrong_output")
            with patch.object(oracle, "_invoke_compiler_route", side_effect=RouteError("unsupported construct")):
                r = oracle.run_route_once("print(42)\n", "python", "java")
                self.assertEqual(r["status"], "clean_refusal")

        # Trap boundary: source fails, target succeeding silently is P0 silent_wrong_output.
        with patch.object(oracle, "observe_program", return_value=(1, "", "ZeroDivisionError")):
            with patch.object(oracle, "_invoke_compiler_route", return_value=({"traps": {}}, "migrated.py")):
                with patch.object(oracle, "observe_directory", return_value=("ok", 0, "0\n", "")):
                    r = oracle.run_route_once("print(1 // 0)\n", "python", "java", expects_trap=True)
                    self.assertEqual(r["status"], "silent_wrong_output")
                with patch.object(oracle, "observe_directory", return_value=("ok", 70, "", "trap")):
                    r = oracle.run_route_once("print(1 // 0)\n", "python", "java", expects_trap=True)
                    self.assertEqual(r["status"], "matched")
                    self.assertTrue(r.get("trap_matched"))

    def test_oracle_nightly_supports_engine_routes_and_adversarial(self):
        from unittest.mock import patch
        from ci import oracle_nightly

        fake_res = {"status": "clean_refusal", "route": "java-python", "detail": "unsupported"}
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "nightly.json"
            md_out = Path(td) / "nightly.md"
            with patch.object(oracle, "run_route_once", return_value=fake_res):
                rc = oracle_nightly.main([
                    "--directions", "java-python",
                    "--engine", "routes",
                    "--adversarial",
                    "--mode", "exec",
                    "--exec-per-direction", "1",
                    "--per-direction", "1",
                    "--workers", "1",
                    "-o", str(out),
                    "--summary-md", str(md_out),
                ])
            self.assertEqual(rc, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["engine"], "routes")
            self.assertTrue(report["adversarial"])
            self.assertIn("clean_refusal", report["totals"])
            self.assertIn("runtime_trap", report["totals"])
            self.assertIn("silent_wrong_output", report["totals"])
            self.assertGreater(report["totals"]["clean_refusal"], 0)
            md = md_out.read_text(encoding="utf-8")
            self.assertIn("SilentP0", md)
            self.assertIn("java-python", md)

    def test_generator_hygiene_immutable_loop_vars_and_fuel(self):
        from compiler_pipeline import oracle_data

        def expr_has_mul(expr: oracle.OExpr) -> bool:
            if isinstance(expr, oracle.OBinary):
                return expr.op == "*" or expr_has_mul(expr.left) or expr_has_mul(expr.right)
            if isinstance(expr, oracle.OUnary):
                return expr_has_mul(expr.operand)
            if isinstance(expr, oracle.OTernary):
                return expr_has_mul(expr.cond) or expr_has_mul(expr.then_expr) or expr_has_mul(expr.else_expr)
            if isinstance(expr, oracle.OCall):
                return any(expr_has_mul(a) for a in expr.args)
            return False

        def check_stmts(stmts: tuple[oracle.OStmt, ...], *, in_loop: bool, forbidden: frozenset[str]) -> None:
            for st in stmts:
                if isinstance(st, (oracle.OAssign, oracle.OAugAssign)):
                    self.assertNotIn(st.name, forbidden, f"loop var {st.name} mutated inside its own loop")
                    if in_loop:
                        self.assertFalse(expr_has_mul(st.value), "safe loop body must not multiply repeatedly")
                elif isinstance(st, oracle.ODecl) and in_loop:
                    self.assertFalse(expr_has_mul(st.value), "safe loop body must not multiply repeatedly")
                elif isinstance(st, oracle.OIf):
                    check_stmts(st.then_body, in_loop=in_loop, forbidden=forbidden)
                    check_stmts(st.else_body, in_loop=in_loop, forbidden=forbidden)
                elif isinstance(st, oracle.OWhile):
                    check_stmts(st.body, in_loop=True, forbidden=forbidden | {st.counter})
                elif isinstance(st, oracle.OForRange):
                    self.assertNotEqual(st.step, 0)
                    check_stmts(st.body, in_loop=True, forbidden=forbidden | {st.var})

        for seed in range(1, 51):
            prog = oracle.generate_program(seed, "rust", complexity=3, adversarial=False)
            for fn in prog.funcs:
                check_stmts(fn.body, in_loop=False, forbidden=frozenset())
            check_stmts(prog.main_stmts, in_loop=False, forbidden=frozenset())
            rs_code = oracle.render_program(prog, "rust")
            self.assertIn("#![allow(", rs_code)
            ts_code = oracle.render_program(prog, "typescript")
            if "===" in ts_code or "!==" in ts_code:
                self.assertIn("as number", ts_code)

        bad_for = oracle.OracleProgram((), (oracle.OForRange("i1", 0, 5, 0, ()),), seed=0)
        with self.assertRaises(ValueError):
            oracle.render_program(bad_for, "python")

        # Rust negative-step OForRange with `continue` must advance at loop top and terminate cleanly.
        neg_prog = oracle.OracleProgram(
            (),
            (
                oracle.ODecl("acc", oracle.OInt(0)),
                oracle.OForRange(
                    "i1",
                    7,
                    1,
                    -2,
                    (
                        oracle.OAugAssign("acc", "+", oracle.OVar("i1")),
                        oracle.OIf(oracle.OBinary("==", oracle.OVar("i1"), oracle.OInt(5)), (oracle.OContinue(),), ()),
                        oracle.OAugAssign("acc", "+", oracle.OInt(100)),
                    ),
                ),
                oracle.OPrint(oracle.OVar("acc")),
            ),
            seed=11,
        )
        py_rc, py_out, py_err = oracle.observe_program(oracle.render_program(neg_prog, "python"), "python", timeout=10)
        self.assertEqual(py_rc, 0, py_err)
        if oracle.available_toolchains()["rust"]:
            rs_rc, rs_out, rs_err = oracle.observe_program(oracle.render_program(neg_prog, "rust"), "rust", timeout=10)
            self.assertEqual(rs_rc, 0, rs_err)
            self.assertEqual(rs_out, py_out)

        # oracle_data emits bounded loop fuel for mutating each-loops in Python/JS/TS.
        for lang in ("python", "javascript", "typescript"):
            prog = oracle_data.DataProgram(
                seed=0,
                lang=lang,
                funcs=(),
                body=(
                    ("make", "ints", "xs", (1, 2)),
                    ("each", "int", "e1", ("var", "ints", "xs"), (("push", "xs", ("lit", "int", 3)),)),
                ),
            )
            rendered = oracle_data.render(prog)
            self.assertIn("_fuel_e1", rendered, f"{lang} missing loop fuel guard")
            self.assertIn("break", rendered, f"{lang} missing fuel break")
        self.assertIn("as number", oracle_data.OPS["eq"][2]["typescript"])


if __name__ == "__main__":
    unittest.main()
