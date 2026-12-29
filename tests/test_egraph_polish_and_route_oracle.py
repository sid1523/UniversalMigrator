"""Comprehensive tests for Z3-validated e-graph polish and RouteOracle fuzzer/shrinker."""
from __future__ import annotations

import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import compiler_pipeline.native.semantic_core as core
from compiler_pipeline import oracle, oracle_data, ruler
from compiler_pipeline.routes import list_routes
from compiler_pipeline.routes import egraph_polish
from compiler_pipeline.routes.egraph_polish import polish_expressions, polish_expressions_detailed
from compiler_pipeline.routes.polish import main as polish_main, polish_directory
from compiler_pipeline.routes.route_oracle import (
    OUTCOMES,
    RouteOracle,
    fuzz_route,
    main as route_oracle_main,
    parse_seed_spec,
    resolve_compiler_route,
    shrink_source_lines,
)
from compiler_pipeline.routes.contract import RouteError
from compiler_pipeline.smt import find_z3_library


class EGraphPolishTests(unittest.TestCase):
    def test_python_redundant_masks_identities_and_double_ops_z3_verified(self):
        self.assertIsNotNone(find_z3_library(), "expected Z3 shared library in test environment")
        src = (
            "# preserve this comment\n"
            "def compute(x: int, y: int) -> int:\n"
            "    a = ((x & 0xFFFFFFFF) & 0xFFFFFFFF)\n"
            "    b = x + 0\n"
            "    c = x * 1\n"
            "    d = x ^ 0\n"
            "    e = x & x\n"
            "    f = x | x\n"
            "    g = x - x\n"
            "    h = -(-x)\n"
            "    k = ~(~x)\n"
            "    m = int(int(x))\n"
            "    return a + b + c + d + e + f + g + h + k + m + ((y & 0xFF) & 0xFF)\n"
        )
        updated, counts, meta = polish_expressions_detailed(src, "python", require_smt=True)
        self.assertTrue(meta["smt_available"])
        self.assertGreaterEqual(meta["smt_proved"], 8)
        self.assertEqual(meta["fallback_proved"], 0)
        self.assertGreaterEqual(counts["egraph_redundant_mask"], 2)
        self.assertGreaterEqual(counts["egraph_identity"], 5)
        self.assertGreaterEqual(counts["egraph_double_op"], 3)
        self.assertIn("# preserve this comment", updated)
        self.assertNotIn("((x & 0xFFFFFFFF) & 0xFFFFFFFF)", updated)
        self.assertNotIn("((y & 0xFF) & 0xFF)", updated)
        self.assertNotIn("x + 0", updated)
        self.assertNotIn("x * 1", updated)
        self.assertNotIn("x ^ 0", updated)
        self.assertNotIn("x & x", updated)
        self.assertNotIn("x | x", updated)
        self.assertNotIn("x - x", updated)
        self.assertNotIn("-(-x)", updated)
        self.assertNotIn("~(~x)", updated)
        self.assertNotIn("int(int(x))", updated)

        # Functional equivalence check on concrete values.
        ns_before: dict[str, object] = {}
        ns_after: dict[str, object] = {}
        exec(compile(src, "<before>", "exec"), ns_before)
        exec(compile(updated, "<after>", "exec"), ns_after)
        fn_b = ns_before["compute"]
        fn_a = ns_after["compute"]
        for vx in (-1, 0, 1, 42, 0x123456789, -0x80000000):
            for vy in (0, 255, 256, -7):
                self.assertEqual(fn_b(vx, vy), fn_a(vx, vy))

    def test_python_fails_closed_on_unknown_types_calls_and_division(self):
        src = (
            "def untyped(x):\n"
            "    return x + 0\n"
            "def floats(x: float) -> float:\n"
            "    return (x * 0) + (x - x)\n"
            "def strings(s: str) -> str:\n"
            "    return s * 1\n"
            "def side_effects(x: int) -> int:\n"
            "    a = side_call(x) * 0\n"
            "    b = side_call(x) - side_call(x)\n"
            "    c = (x // 1)\n"
            "    return a + b + c\n"
        )
        updated, counts = polish_expressions(src, "python", require_smt=True)
        self.assertEqual(updated, src)
        self.assertEqual(sum(counts.values()), 0)

    def test_ruler_rules_accept_sound_and_reject_unsound_rewrites(self):
        # 1. Real synthesized Ruler report (u32) + a sound u32 wrapping rule `(x + y) - y -> x`.
        u32 = core.IntegerType(32, False)
        x_u = core.Expr("parameter", u32, value="x")
        y_u = core.Expr("parameter", u32, value="y")
        synthesized = ruler.synthesize(32, max_expressions=64, max_rules=4, refinement_budget=0)
        self.assertEqual(synthesized["status"], "SYNTHESIZED")
        custom_sound_report = {
            "rules": [
                *synthesized["rules"],
                {
                    "before": core._ir_to_dict(core.Expr("sub", u32, (core.Expr("add", u32, (x_u, y_u)), y_u))),
                    "after": core._ir_to_dict(x_u),
                    "status": "equivalent",
                },
            ]
        }

        py_masked = (
            "def cancel_u32(x: int, y: int) -> int:\n"
            "    return (((x & 0xFFFFFFFF) + (y & 0xFFFFFFFF)) - (y & 0xFFFFFFFF)) & 0xFFFFFFFF\n"
        )
        py_out, py_counts, py_meta = polish_expressions_detailed(
            py_masked, "python", ruler_report=custom_sound_report, require_smt=True
        )
        self.assertGreaterEqual(py_meta["ruler_rules_loaded"], 1)
        self.assertGreaterEqual(py_meta["smt_proved"], 1)
        self.assertEqual(sum(py_counts.values()), 1)
        self.assertIn("return x & 0xFFFFFFFF", py_out)

        c_u32 = (
            "#include <stdint.h>\n"
            "uint32_t cancel_u32(uint32_t x, uint32_t y) {\n"
            "    return (x + y) - y;\n"
            "}\n"
        )
        c_out, c_counts, c_meta = polish_expressions_detailed(
            c_u32, "c", ruler_report=custom_sound_report, require_smt=True
        )
        self.assertGreaterEqual(c_meta["smt_proved"], 1)
        self.assertEqual(sum(c_counts.values()), 1)
        self.assertIn("return x;", c_out)

        # 2. Forged UNSOUND rule (`x + 1 -> x` on u32) must be rejected by Z3!
        forged_unsound = {
            "rules": [
                {
                    "before": core._ir_to_dict(core.Expr("add", u32, (x_u, core.Expr("literal", u32, value=1)))),
                    "after": core._ir_to_dict(x_u),
                    "status": "equivalent",
                }
            ]
        }
        c_inc = (
            "#include <stdint.h>\n"
            "uint32_t inc(uint32_t x) {\n"
            "    return x + 1U;\n"
            "}\n"
        )
        inc_out, inc_counts, inc_meta = polish_expressions_detailed(
            c_inc, "c", ruler_report=forged_unsound, require_smt=True
        )
        self.assertEqual(inc_out, c_inc)
        self.assertEqual(sum(inc_counts.values()), 0)
        self.assertGreaterEqual(inc_meta["rejected"], 1)

        # 3. Overflow-changing rule `(x + 1) - 1 -> x` on signed non-wrapping C `int32_t`
        #    must be REJECTED by Z3 because `INT32_MAX + 1` is signed overflow UB!
        i32 = core.IntegerType(32, True)
        x_s = core.Expr("parameter", i32, value="x")
        one_s = core.Expr("literal", i32, value=1)
        signed_overflow_rule = {
            "rules": [
                {
                    "before": core._ir_to_dict(core.Expr("sub", i32, (core.Expr("add", i32, (x_s, one_s)), one_s))),
                    "after": core._ir_to_dict(x_s),
                    "status": "equivalent",
                }
            ]
        }
        c_signed = (
            "#include <stdint.h>\n"
            "int32_t signed_roundtrip(int32_t x) {\n"
            "    return (x + 1) - 1;\n"
            "}\n"
        )
        signed_out, signed_counts, signed_meta = polish_expressions_detailed(
            c_signed, "c", ruler_report=signed_overflow_rule, require_smt=True
        )
        self.assertEqual(signed_out, c_signed)
        self.assertEqual(sum(signed_counts.values()), 0)
        self.assertGreaterEqual(signed_meta["rejected"], 1)

    def test_c_rust_and_csharp_safe_simplifications_and_volatile_guard(self):
        c_src = (
            "#include <stdint.h>\n"
            "// keep comment x + 0\n"
            "uint32_t clean(uint32_t x, int32_t s, volatile int32_t v) {\n"
            "    uint32_t m = ((x & 0xFFFFFFFFU) & 0xFFFFFFFFU);\n"
            "    uint32_t c = (uint32_t)(uint32_t)x;\n"
            "    int32_t id = s + 0;\n"
            "    int32_t z = s - s;\n"
            "    int32_t keep_vol = v - v;\n"
            "    int32_t keep_call = side(s) * 0;\n"
            "    int32_t keep_div = s / 1;\n"
            "    return m + c;\n"
            "}\n"
        )
        c_out, c_counts = polish_expressions(c_src, "c", require_smt=True)
        self.assertGreaterEqual(sum(c_counts.values()), 4)
        self.assertIn("// keep comment x + 0", c_out)
        self.assertIn("uint32_t m = x;", c_out)
        self.assertIn("uint32_t c = (uint32_t)x;", c_out)
        self.assertIn("int32_t id = s;", c_out)
        self.assertIn("int32_t z = 0;", c_out)
        self.assertIn("int32_t keep_vol = v - v;", c_out)
        self.assertIn("int32_t keep_call = side(s) * 0;", c_out)
        self.assertIn("int32_t keep_div = s / 1;", c_out)

        rs_src = (
            "fn f<'a>(label: &'a str, x: u32) -> u32 {\n"
            "    let a: u32 = x ^ 0;\n"
            "    let b: u32 = ((x as u32) as u32);\n"
            "    let _ = label;\n"
            "    return a + b;\n"
            "}\n"
        )
        rs_out, rs_counts = polish_expressions(rs_src, "rust", require_smt=True)
        self.assertGreaterEqual(sum(rs_counts.values()), 2)
        self.assertIn("label: &'a str", rs_out)
        self.assertIn("let a: u32 = x;", rs_out)
        self.assertIn("let b: u32 = (x as u32);", rs_out)

    def test_smt_unavailable_honors_require_smt_and_safe_fallback(self):
        src = "def f(x: int) -> int:\n    return x + 0\n"
        with patch.object(egraph_polish, "smt_verify", return_value={"status": "unavailable", "reason": "mocked"}):
            out_strict, counts_strict, meta_strict = polish_expressions_detailed(src, "python", require_smt=True)
            self.assertEqual(out_strict, src)
            self.assertEqual(sum(counts_strict.values()), 0)
            self.assertGreaterEqual(meta_strict["rejected"], 1)

            out_fb, counts_fb, meta_fb = polish_expressions_detailed(src, "python", require_smt=False)
            self.assertIn("return x\n", out_fb)
            self.assertEqual(counts_fb["egraph_identity"], 1)
            self.assertEqual(meta_fb["fallback_proved"], 1)


class PolishDirectoryEGraphTests(unittest.TestCase):
    def test_polish_directory_egraph_end_to_end_and_cli(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            root.mkdir()
            (root / "report.json").write_text(json.dumps({"target_language": "python"}), encoding="utf-8")
            (root / "app.py").write_text(
                "def calc(x: int) -> int:\n"
                "    pass\n"
                "    a = ((x & 0xFFFFFFFF) & 0xFFFFFFFF)\n"
                "    b = a + 0\n"
                "    return b * 1\n"
                "print(calc(123456))\n",
                encoding="utf-8",
            )
            ruler_path = Path(tmp) / "ruler.json"
            ruler_path.write_text(
                json.dumps(ruler.synthesize(32, max_expressions=32, max_rules=2, refinement_budget=0)),
                encoding="utf-8",
            )

            # Dry-run via CLI with --egraph --ruler-rules --json
            buf = io.StringIO()
            with patch("sys.stdout", buf):
                rc = polish_main([str(root), "--egraph", "--ruler-rules", str(ruler_path), "--dry-run", "--json"])
            self.assertEqual(rc, 0)
            cli_rep = json.loads(buf.getvalue())
            self.assertEqual(cli_rep["status"], "polished")
            self.assertFalse(cli_rep["published"])
            self.assertTrue(cli_rep["egraph"]["enabled"])
            self.assertGreaterEqual(cli_rep["egraph"]["smt_proved"], 1)

            # Real in-place polish gated by differential baseline vs candidate execution.
            cmd = f'"{sys.executable}" app.py'
            rep = polish_directory(
                root,
                egraph=True,
                ruler_rules=ruler_path,
                baseline_cmd=cmd,
                target_cmd=cmd,
                in_place=True,
            )
            self.assertEqual(rep["status"], "polished")
            self.assertTrue(rep["published"])
            self.assertFalse(rep["proof"])
            self.assertTrue(rep["gates"]["differential"]["passed"])
            self.assertEqual(rep["total_rewrites"], sum(rep["rewrites"].values()))
            self.assertGreaterEqual(rep["egraph"]["rewrites"], 3)
            updated = (root / "app.py").read_text(encoding="utf-8")
            self.assertNotIn("    pass\n", updated)
            self.assertNotIn("((x & 0xFFFFFFFF) & 0xFFFFFFFF)", updated)
            self.assertNotIn("a + 0", updated)
            self.assertNotIn("b * 1", updated)

    def test_polish_directory_egraph_reverts_when_test_gate_fails(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            root.mkdir()
            orig = "def f(x: int) -> int:\n    return (x + 0) * 1\nprint(f(7))\n"
            (root / "app.py").write_text(orig, encoding="utf-8")

            fail_cmd = f'"{sys.executable}" -c "import sys; sys.exit(1)"'
            rep = polish_directory(
                root,
                lang="python",
                egraph=True,
                test_cmd=fail_cmd,
                in_place=True,
            )
            self.assertEqual(rep["status"], "reverted")
            self.assertFalse(rep["published"])
            self.assertFalse(rep["gates"]["test"]["passed"])
            self.assertEqual((root / "app.py").read_text(encoding="utf-8"), orig)


class RouteOracleTests(unittest.TestCase):
    def test_resolve_routes_and_parse_seeds(self):
        for route in list_routes():
            self.assertEqual(resolve_compiler_route(route.name), route)
        self.assertEqual(resolve_compiler_route("py-migrate").name, "py-c")
        self.assertEqual(resolve_compiler_route("python-rust").name, "py-rust")
        with self.assertRaises(ValueError):
            resolve_compiler_route("nonexistent-route")

        self.assertEqual(parse_seed_spec("1:4"), [1, 2, 3, 4])
        self.assertEqual(parse_seed_spec("1:5:2"), [1, 3, 5])
        self.assertEqual(parse_seed_spec("2,4,9"), [2, 4, 9])
        self.assertEqual(parse_seed_spec("7"), [7])

    def test_route_oracle_live_c_rust_and_ts_python_zero_silent_mismatch(self):
        c_rust_rep = fuzz_route("c-rust", [1, 2, 3], trusted=True, timeout=60)
        self.assertEqual(c_rust_rep["route"], "c-rust")
        self.assertEqual(c_rust_rep["mode"], "compare-trusted")
        self.assertTrue(c_rust_rep["zero_silent_mismatch"], c_rust_rep)
        self.assertEqual(c_rust_rep["counts"]["silent_mismatch"], 0)
        self.assertEqual(c_rust_rep["counts"]["migrator_crash"], 0)
        self.assertGreaterEqual(c_rust_rep["counts"]["matched"], 1)

        ts_py_rep = fuzz_route("ts-python", [1, 2, 3, 4], trusted=True, timeout=60)
        self.assertEqual(ts_py_rep["route"], "ts-python")
        self.assertEqual(ts_py_rep["mode"], "compare-trusted")
        self.assertTrue(ts_py_rep["zero_silent_mismatch"], ts_py_rep)
        self.assertEqual(ts_py_rep["counts"]["silent_mismatch"], 0)
        self.assertEqual(ts_py_rep["counts"]["migrator_crash"], 0)
        self.assertGreaterEqual(ts_py_rep["counts"]["matched"], 2)
        # Auto generator covers both scalar (odd) and data (even) seeds for TypeScript.
        gens = {r["generator"] for r in ts_py_rep["results"]}
        self.assertEqual(gens, {"scalar", "data"})

    def test_route_oracle_cli_build_only_json_out(self):
        with TemporaryDirectory() as tmp:
            out_json = Path(tmp) / "oracle_report.json"
            rc = route_oracle_main([
                "--route", "c-python",
                "--seeds", "1:2",
                "--no-shrink",
                "--json-out", str(out_json),
            ])
            self.assertEqual(rc, 0)
            rep = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(rep["schema"], "route-oracle-v1")
            self.assertEqual(rep["route"], "c-python")
            self.assertEqual(rep["mode"], "build-only")
            self.assertFalse(rep["trusted"])
            self.assertEqual(rep["total_seeds"], 2)
            self.assertEqual(set(rep["counts"].keys()), set(OUTCOMES))
            self.assertTrue(rep["zero_silent_mismatch"])

    def test_route_oracle_shrinker_on_synthetic_failing_predicates(self):
        # 1. Scalar OracleProgram shrinking
        ro_c = RouteOracle("c-rust")
        prog = oracle.generate_program(5, "c", complexity=3)
        orig_c = oracle.render_program(prog, "c")
        minimized_c, steps_c = ro_c.shrink(prog, lambda src: "printf(" in src, max_steps=120)
        self.assertIn("printf(", minimized_c)
        self.assertGreater(steps_c, 0)
        self.assertLess(len(minimized_c.splitlines()), len(orig_c.splitlines()))

        # 2. DataProgram shrinking
        ro_ts = RouteOracle("ts-python", generator="data")
        dprog = oracle_data.generate(2, "typescript", size=6)
        orig_ts = oracle_data.render(dprog)
        minimized_ts, steps_ts = ro_ts.shrink(dprog, lambda src: "console.log(" in src, max_steps=120)
        self.assertIn("console.log(", minimized_ts)
        self.assertGreater(steps_ts, 0)
        self.assertLess(len(minimized_ts.splitlines()), len(orig_ts.splitlines()))

        # 3. Line-based ddmin shrinker on arbitrary source text
        raw_lines = "".join(f"line_{i} = {i}\n" for i in range(20)) + "TRIGGER = 1\n" + "".join(f"tail_{i} = {i}\n" for i in range(10))
        shrunk_raw, steps_raw = shrink_source_lines(raw_lines, lambda s: "TRIGGER = 1" in s)
        self.assertEqual(shrunk_raw.strip(), "TRIGGER = 1")
        self.assertGreater(steps_raw, 0)

    def test_route_oracle_triggers_shrinking_on_synthetic_silent_mismatch_and_build_error(self):
        from compiler_pipeline.routes import route_oracle as ro_mod

        def fake_invoke(route, src_path, out_dir, *, trusted, timeout):
            code = src_path.read_text(encoding="utf-8")
            if "printf(" in code:
                raise RouteError("stdout differ", ["diffs=['stdout'] expected={'exit': 0} actual={'exit': 0}"])
            return {"status": "compiled"}, "src/main.rs"

        with patch.object(ro_mod, "_invoke_route", side_effect=fake_invoke):
            rep = fuzz_route("c-rust", [1], trusted=True, shrink=True, max_shrink_steps=80)
        self.assertEqual(rep["counts"]["wrong_stdout"], 1)
        self.assertFalse(rep["zero_silent_mismatch"])
        self.assertEqual(len(rep["reproducers"]), 1)
        repro = rep["reproducers"][0]
        self.assertEqual(repro["status"], "wrong_stdout")
        self.assertIsNotNone(repro["shrunk_source"])
        self.assertIn("printf(", repro["shrunk_source"])
        self.assertLess(rep["results"][0]["shrunk_lines"], rep["results"][0]["source_lines"])

        # Also verify trap, build_error, clean_refusal, and migrator_crash classification.
        def fake_outcomes(route, src_path, out_dir, *, trusted, timeout):
            code = src_path.read_text(encoding="utf-8")
            if "TRAP_MARKER" in code:
                raise RouteError("outputs differ", ["actual={'exit': 70, 'stdout': ''}"])
            if "BUILD_MARKER" in code:
                raise RouteError("rustc compilation failed: syntax error")
            if "REFUSE_MARKER" in code:
                raise RouteError("unsupported feature")
            if "CRASH_MARKER" in code:
                raise RuntimeError("unexpected internal bug")
            return {"status": "compiled"}, "src/main.rs"

        ro = RouteOracle("c-rust", trusted=True, shrink=False)
        with patch.object(ro_mod, "_invoke_route", side_effect=fake_outcomes):
            self.assertEqual(ro.run_source("// TRAP_MARKER\n")["status"], "trap")
            self.assertEqual(ro.run_source("// BUILD_MARKER\n")["status"], "build_error")
            self.assertEqual(ro.run_source("// REFUSE_MARKER\n")["status"], "clean_refusal")
            self.assertEqual(ro.run_source("// CRASH_MARKER\n")["status"], "migrator_crash")
            self.assertEqual(ro.run_source("// OK\n")["status"], "matched")

    def test_route_oracle_classification_buckets_and_zero_silent_mismatch(self):
        import subprocess
        from compiler_pipeline.routes import route_oracle as ro_mod

        self.assertEqual(
            set(OUTCOMES),
            {
                "matched",
                "clean_refusal",
                "trap",
                "build_error",
                "wrong_stdout",
                "wrong_exit_code",
                "error_text_diff",
                "harness_error",
                "silent_mismatch",
                "migrator_crash",
            },
        )

        # Direct observation comparison buckets.
        self.assertEqual(ro_mod._compare_observations(0, "a\r\n", "", 0, "a\n", "")[0], "matched")
        self.assertEqual(ro_mod._compare_observations(1, "", "boom", 1, "", "boom")[0], "matched")
        self.assertEqual(ro_mod._compare_observations(0, "42\n", "", 70, "", "trap")[0], "trap")
        self.assertEqual(ro_mod._compare_observations(0, "42\n", "", 0, "43\n", "")[0], "wrong_stdout")
        self.assertEqual(ro_mod._compare_observations(0, "42\n", "", 1, "42\n", "")[0], "wrong_exit_code")
        self.assertEqual(ro_mod._compare_observations(1, "", "err", 0, "0\n", "")[0], "wrong_exit_code")
        self.assertEqual(ro_mod._compare_observations(0, "42\n", "w1", 0, "42\n", "w2")[0], "error_text_diff")
        self.assertEqual(ro_mod._compare_observations(1, "", "e1", 1, "", "e2")[0], "error_text_diff")
        self.assertEqual(ro_mod._compare_observations(1, "", "e1", 101, "", "e2")[0], "error_text_diff")
        for crash in (2, 139, -11, 0xC0000005):
            self.assertEqual(ro_mod._compare_observations(1, "", "e1", crash, "", "e2")[0], "wrong_exit_code")
        self.assertEqual(ro_mod._compare_observations(1, "", "e1", 70, "", "e2")[0], "trap")

        # Exception classification buckets.
        route = resolve_compiler_route("c-rust")
        cls = ro_mod._classify_route_exception
        self.assertEqual(cls(route, FileNotFoundError("javac missing")), "harness_error")
        self.assertEqual(cls(route, subprocess.TimeoutExpired(["gcc"], 15)), "harness_error")
        self.assertEqual(cls(route, RouteError("compilation of original java failed")), "harness_error")
        self.assertEqual(cls(route, RouteError("missing compiler for c")), "harness_error")
        self.assertEqual(
            cls(route, RouteError("outputs differ", ["diffs=['stderr'] expected={'exit': 0} actual={'exit': 0}"])),
            "error_text_diff",
        )
        self.assertEqual(
            cls(route, RouteError("outputs differ", ["diffs=['exit'] expected={'exit': 0} actual={'exit': 1}"])),
            "wrong_exit_code",
        )
        self.assertEqual(
            cls(route, RouteError("outputs differ", ["actual={'exit': 70, 'stdout': ''}"])),
            "trap",
        )
        self.assertEqual(
            cls(route, RouteError("outputs differ", ["generic mismatch"])),
            "silent_mismatch",
        )
        # Program output quoted in the details never decides the bucket.
        shown = "diffs=['stdout'] expected={'exit': 0, 'stdout': '%s'} actual={'exit': 0, 'stdout': 'x'}"
        for text in ("timeout=30", "timed out", "missing java", "3 mice trapped", "exit 70"):
            with self.subTest(output=text):
                self.assertEqual(cls(route, RouteError("JVM and Python differ (0/1 matched)", [shown % text])), "wrong_stdout")
        differ = "Rust and target outputs differ"
        self.assertEqual(cls(route, RouteError(differ, ["stderr: rust='a' target='b'"])), "error_text_diff")
        self.assertEqual(cls(route, RouteError(differ, ["stdout: rust='a' target='b'", "stderr: rust='a' target='b'"])), "wrong_stdout")
        self.assertEqual(cls(route, RouteError(differ, ["exit: rust=0 target=70", "stderr: rust='' target='b'"])), "trap")
        self.assertEqual(cls(route, RouteError("C and Rust differ in exit, stdout")), "wrong_exit_code")
        self.assertEqual(cls(route, RouteError("missing rustc for differential comparison")), "harness_error")
        self.assertEqual(cls(route, RouteError("rustc compilation failed")), "build_error")
        self.assertEqual(cls(route, RouteError("unsupported construct")), "clean_refusal")

        # java-csharp trusted observation path distinguishes harness_error/wrong_stdout/wrong_exit_code/error_text_diff/trap.
        ro_jc = RouteOracle("java-csharp", trusted=True, shrink=False)
        with patch.object(ro_mod, "_invoke_route", return_value=({"status": "compiled"}, None)):
            with patch.object(ro_mod, "observe_program", side_effect=RuntimeError("javac boom")):
                self.assertEqual(ro_jc.run_source("class Main {}")["status"], "harness_error")
            with patch.object(ro_mod, "observe_program", return_value=(0, "ok\n", "")):
                with patch.object(ro_mod, "observe_directory", return_value=("timeout", -1, "", "timed out")):
                    self.assertEqual(ro_jc.run_source("class Main {}")["status"], "harness_error")
                with patch.object(ro_mod, "observe_directory", return_value=("build_failed", -1, "", "missing C# compiler (csc or dotnet)")):
                    self.assertEqual(ro_jc.run_source("class Main {}")["status"], "harness_error")
                with patch.object(ro_mod, "observe_directory", return_value=("ok", 0, "bad\n", "")):
                    self.assertEqual(ro_jc.run_source("class Main {}")["status"], "wrong_stdout")
                with patch.object(ro_mod, "observe_directory", return_value=("ok", 2, "ok\n", "")):
                    self.assertEqual(ro_jc.run_source("class Main {}")["status"], "wrong_exit_code")
                with patch.object(ro_mod, "observe_directory", return_value=("ok", 0, "ok\n", "note")):
                    self.assertEqual(ro_jc.run_source("class Main {}")["status"], "error_text_diff")
                with patch.object(ro_mod, "observe_directory", return_value=("ok", 70, "", "trap")):
                    self.assertEqual(ro_jc.run_source("class Main {}")["status"], "trap")

        # zero_silent_mismatch must be False for wrong_stdout and wrong_exit_code, True for error_text_diff/harness_error.
        def fake_statuses(statuses):
            it = iter(statuses)

            def _run_seed(self_obj, seed, *, seed_dir=None):
                return {"seed": seed, "route": self_obj.route.name, "status": next(it), "detail": ""}

            return _run_seed

        for bad_bucket in ("wrong_stdout", "wrong_exit_code", "silent_mismatch"):
            with patch.object(RouteOracle, "run_seed", fake_statuses([bad_bucket])):
                rep = fuzz_route("c-rust", [1], shrink=False)
                self.assertFalse(rep["zero_silent_mismatch"], f"{bad_bucket} should fail zero_silent_mismatch")
                self.assertEqual(len(rep["reproducers"]), 1)

        with patch.object(RouteOracle, "run_seed", fake_statuses(["error_text_diff", "harness_error", "trap", "clean_refusal", "matched"])):
            rep_ok = fuzz_route("c-rust", [1, 2, 3, 4, 5], shrink=False)
            self.assertTrue(rep_ok["zero_silent_mismatch"])
            self.assertEqual(rep_ok["reproducers"], [])

        # CLI returns exit code 1 when wrong_stdout or wrong_exit_code occurs.
        with TemporaryDirectory() as tmp:
            out_json = Path(tmp) / "bad_stdout.json"
            with patch.object(RouteOracle, "run_seed", fake_statuses(["wrong_stdout"])):
                rc = route_oracle_main(["--route", "c-rust", "--seeds", "1", "--no-shrink", "--json-out", str(out_json)])
            self.assertEqual(rc, 1)

    def test_oracle_tools_utf8_everywhere(self):
        from compiler_pipeline import oracle_tools

        for lang in ("python", "java", "c"):
            env = oracle_tools._clean_env(lang)
            self.assertEqual(env.get("PYTHONUTF8"), "1")
            self.assertEqual(env.get("PYTHONIOENCODING"), "utf-8")

        self.assertEqual(oracle_tools._decode_text(b"ok\xff\r\nline2\r"), "ok\ufffd\nline2\n")

        if oracle_tools.available_toolchains()["java"]:
            with TemporaryDirectory() as tmp:
                _, build, _, run_cmd = oracle_tools._commands(Path(tmp), "java", code="public class Main {}")
                self.assertIn("-J-Dfile.encoding=UTF-8", build)
                self.assertIn("-encoding", build)
                self.assertIn("UTF-8", build)
                self.assertIn("-Dfile.encoding=UTF-8", run_cmd)
                self.assertIn("-Dstdout.encoding=UTF-8", run_cmd)
                self.assertIn("-Dstderr.encoding=UTF-8", run_cmd)

        rc, out, err = oracle_tools.observe_program("print('ßé²')\n", "python")
        self.assertEqual(rc, 0)
        self.assertEqual(out, "ßé²\n")
        self.assertEqual(err, "")


if __name__ == "__main__":
    unittest.main()
