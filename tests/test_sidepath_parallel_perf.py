"""Tests for Track 5 side-path parallelism and duplicate-analysis elimination."""
from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from benchmarks.regression_holdout_v1 import runner as holdout_runner
from compiler_pipeline.routes import route_oracle as ro_mod
from compiler_pipeline.routes.route_oracle import RouteOracle, fuzz_route
from repository_engine import engine as repo_engine
from universal_migrator import strangle_exec
from universal_migrator.schemas import validate_against_schema
from universal_migrator.strangle_exec import execute_strangle_plan
from universal_migrator.strangle_plan import build_strangle_plan


def _strip_timing_fields(row: dict) -> dict:
    return {k: v for k, v in row.items() if k not in ("elapsed_s", "output_dir", "certificate_manifest", "cmake_shim", "binary")}


def _normalize_holdout_scorecard(card: dict) -> dict:
    return {
        "schema": card["schema"],
        "toolchains": card["toolchains"],
        "program_count": card["program_count"],
        "total_runs": card["total_runs"],
        "accepted_runs": card["accepted_runs"],
        "totals": card["totals"],
        "by_route": card["by_route"],
        "silent_mismatches": [_strip_timing_fields(r) for r in card["silent_mismatches"]],
        "results": [_strip_timing_fields(r) for r in card["results"]],
    }


def _normalize_markdown(md: str) -> str:
    out_lines: list[str] = []
    for line in md.splitlines():
        if line.startswith("- **Timestamp (UTC):**") or line.startswith("- **Elapsed:**"):
            continue
        if line.startswith("| `") and line.endswith(" |"):
            parts = line.split("|")
            if len(parts) >= 7:
                # Zero out the Time (s) column (index 5) so timing jitter doesn't affect comparison.
                parts[5] = " 0.00 "
                line = "|".join(parts)
        out_lines.append(line)
    return "\n".join(out_lines)


class StrangleParallelPerfTests(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory(prefix="umig-track5-strangle-")
        self.addCleanup(td.cleanup)
        self.base = Path(td.name)
        self.root = self.base / "repo"
        self.root.mkdir()

    def write(self, files: dict[str, str]) -> None:
        for rel, content in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

    def _write_four_component_cmake_dag(self) -> None:
        self.write({
            "CMakeLists.txt": (
                "cmake_minimum_required(VERSION 3.20)\n"
                "project(dagdemo C)\n"
                "add_library(lib_a STATIC lib_a.c)\n"
                "add_library(lib_b STATIC lib_b.c)\n"
                "add_library(lib_c STATIC lib_c.c)\n"
                "add_library(app STATIC app.c)\n"
                "target_link_libraries(app PUBLIC lib_a lib_b lib_c)\n"
            ),
            "lib_a.c": "int fa(int x) { return x + 1; }\n",
            "lib_b.c": "int fb(int x) { return x + 2; }\n",
            "lib_c.c": "int fc(int x) { return x + 3; }\n",
            "app.c": "int fapp(int x) { return x * 4; }\n",
        })

    def test_execute_strangle_plan_calls_analyze_exactly_once(self):
        self._write_four_component_cmake_dag()
        real_analyze = repo_engine.analyze

        with patch.object(repo_engine, "analyze", wraps=real_analyze) as mocked_analyze:
            dry_report = execute_strangle_plan(self.root, self.base / "out_dry", target_language="rust", dry_run=True)
            self.assertEqual(mocked_analyze.call_count, 1)
            self.assertEqual(dry_report["status"], "planned")
            self.assertEqual(validate_against_schema(dry_report, "strangle-execution-v1"), [])

        # Passing precomputed graph into build_strangle_plan avoids calling analyze again and produces identical plan.
        precomputed_graph = real_analyze(self.root)
        expected_plan = build_strangle_plan(self.root, target_language="rust")
        with patch.object(repo_engine, "analyze", wraps=real_analyze) as mocked_analyze:
            reused_plan = build_strangle_plan(self.root, target_language="rust", graph=precomputed_graph)
            self.assertEqual(mocked_analyze.call_count, 0)
        self.assertEqual(reused_plan, expected_plan)

        # Even with jobs=4 live execution (mocked handler), analyze is still invoked exactly once.
        def fake_handler(ctx: dict) -> dict:
            ctx["step_dir"].mkdir(parents=True, exist_ok=True)
            return {"status": "migrated", "verification": "compiled", "artifacts": []}

        with (
            patch.object(repo_engine, "analyze", wraps=real_analyze) as mocked_analyze,
            patch.dict(strangle_exec._ROUTE_HANDLERS, {("c", "rust"): fake_handler}),
        ):
            live_report = execute_strangle_plan(
                self.root, self.base / "out_live", target_language="rust", jobs=4
            )
            self.assertEqual(mocked_analyze.call_count, 1)
            self.assertEqual(live_report["status"], "completed")

    def test_strangle_exec_jobs4_parallel_waves_deterministic_order(self):
        self._write_four_component_cmake_dag()

        lock = threading.Lock()
        active = 0
        max_active = 0
        started_order: list[str] = []
        finished_set: set[str] = set()
        app_saw_deps_finished = False

        # Stagger sleeps so later-numbered wave-0 steps finish first; verify wave barrier & ordering.
        delays = {"lib_a": 0.12, "lib_b": 0.08, "lib_c": 0.02, "app": 0.01}

        def concurrent_handler(ctx: dict) -> dict:
            nonlocal active, max_active, app_saw_deps_finished
            slug = ctx["slug"]
            with lock:
                active += 1
                max_active = max(max_active, active)
                started_order.append(slug)
                if slug == "app":
                    app_saw_deps_finished = {"lib_a", "lib_b", "lib_c"}.issubset(finished_set)
            try:
                time.sleep(delays.get(slug, 0.01))
                ctx["step_dir"].mkdir(parents=True, exist_ok=True)
                return {"status": "migrated", "verification": "compiled", "artifacts": [f"{slug}.rs"]}
            finally:
                with lock:
                    active -= 1
                    finished_set.add(slug)

        with patch.dict(strangle_exec._ROUTE_HANDLERS, {("c", "rust"): concurrent_handler}):
            seq = execute_strangle_plan(self.root, self.base / "out_seq", target_language="rust", jobs=1)
            # Reset tracking metrics before parallel run.
            active = 0
            max_active = 0
            started_order.clear()
            finished_set.clear()
            app_saw_deps_finished = False
            par = execute_strangle_plan(self.root, self.base / "out_par", target_language="rust", jobs=4)

        self.assertEqual(validate_against_schema(seq, "strangle-execution-v1"), [])
        self.assertEqual(validate_against_schema(par, "strangle-execution-v1"), [])
        self.assertGreaterEqual(max_active, 2, "expected concurrent execution across independent wave-0 steps")
        self.assertTrue(app_saw_deps_finished, "dependent step 'app' must only start after all dependencies complete")

        self.assertEqual([s["step"] for s in par["steps"]], [1, 2, 3, 4])
        self.assertEqual(
            [_strip_timing_fields(s) for s in par["steps"]],
            [_strip_timing_fields(s) for s in seq["steps"]],
        )
        self.assertEqual(par["status"], seq["status"])

        # CLI --jobs 4 dry-run check.
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = strangle_exec.main([
                str(self.root), "--to", "rust", "-o", str(self.base / "out_cli"), "--dry-run", "--jobs", "4", "--json"
            ])
        self.assertEqual(rc, 0)
        cli_doc = json.loads(buf.getvalue())
        self.assertEqual(validate_against_schema(cli_doc, "strangle-execution-v1"), [])
        self.assertEqual([s["step"] for s in cli_doc["steps"]], [1, 2, 3, 4])

    def test_strangle_exec_jobs4_dependency_blocking_and_stop_on_failure(self):
        self.write({
            "CMakeLists.txt": (
                "cmake_minimum_required(VERSION 3.20)\n"
                "project(blockdemo C)\n"
                "add_library(bad_lib STATIC bad_lib.c)\n"
                "add_library(good_lib STATIC good_lib.c)\n"
                "add_library(bad_consumer STATIC bad_consumer.c)\n"
                "add_library(good_consumer STATIC good_consumer.c)\n"
                "target_link_libraries(bad_consumer PUBLIC bad_lib)\n"
                "target_link_libraries(good_consumer PUBLIC good_lib)\n"
            ),
            "bad_lib.c": "int bad(int x) { return x; }\n",
            "good_lib.c": "int good(int x) { return x; }\n",
            "bad_consumer.c": "int bc(int x) { return x; }\n",
            "good_consumer.c": "int gc(int x) { return x; }\n",
        })

        def partial_fail_handler(ctx: dict) -> dict:
            if ctx["slug"] == "bad_lib":
                raise ValueError("synthetic migration refusal in bad_lib")
            ctx["step_dir"].mkdir(parents=True, exist_ok=True)
            return {"status": "migrated", "verification": "compiled", "artifacts": []}

        with patch.dict(strangle_exec._ROUTE_HANDLERS, {("c", "rust"): partial_fail_handler}):
            seq = execute_strangle_plan(
                self.root, self.base / "out_nofail_seq", target_language="rust", stop_on_failure=False, jobs=1
            )
            par = execute_strangle_plan(
                self.root, self.base / "out_nofail_par", target_language="rust", stop_on_failure=False, jobs=4
            )
            stopped_par = execute_strangle_plan(
                self.root, self.base / "out_stop_par", target_language="rust", stop_on_failure=True, jobs=4
            )

        self.assertEqual(validate_against_schema(par, "strangle-execution-v1"), [])
        self.assertEqual(par["status"], "partial")
        self.assertEqual(
            [_strip_timing_fields(s) for s in par["steps"]],
            [_strip_timing_fields(s) for s in seq["steps"]],
        )
        by_name = {s["targets"][0].split("#")[-1]: s for s in par["steps"]}
        self.assertEqual(by_name["bad_lib"]["status"], "failed")
        self.assertEqual(by_name["good_lib"]["status"], "migrated")
        self.assertEqual(by_name["bad_consumer"]["status"], "blocked_by_dependency")
        self.assertEqual(by_name["good_consumer"]["status"], "migrated")

        # With stop_on_failure=True, wave-1 steps are either blocked_by_dependency or skipped after earlier failure.
        self.assertEqual(validate_against_schema(stopped_par, "strangle-execution-v1"), [])
        stopped_by_name = {s["targets"][0].split("#")[-1]: s for s in stopped_par["steps"]}
        self.assertEqual(stopped_by_name["bad_lib"]["status"], "failed")
        self.assertEqual(stopped_by_name["bad_consumer"]["status"], "blocked_by_dependency")
        self.assertEqual(stopped_by_name["good_consumer"]["status"], "skipped")
        self.assertEqual(stopped_by_name["good_consumer"]["reason"], "stopped after earlier failure")

    @unittest.skipUnless(shutil.which("rustc") and shutil.which("gcc"), "requires rustc and gcc")
    def test_strangle_exec_jobs4_real_c_to_rust_matches_jobs1(self):
        self.write({
            "CMakeLists.txt": (
                "cmake_minimum_required(VERSION 3.20)\n"
                "project(realpar C)\n"
                "add_library(alpha STATIC alpha.c)\n"
                "add_library(beta STATIC beta.c)\n"
                "add_library(gamma STATIC gamma.c)\n"
                "target_link_libraries(gamma PUBLIC alpha beta)\n"
            ),
            "alpha.c": "int add_a(int x) { return x + 10; }\n",
            "beta.c": "int add_b(int x) { return x + 20; }\n",
            "gamma.c": "int mul_g(int x) { return x * 3; }\n",
        })
        seq = execute_strangle_plan(self.root, self.base / "real_seq", target_language="rust", c_abi=False, jobs=1)
        par = execute_strangle_plan(self.root, self.base / "real_par", target_language="rust", c_abi=False, jobs=4)
        self.assertEqual(seq["status"], "completed")
        self.assertEqual(par["status"], "completed")
        self.assertEqual([s["step"] for s in par["steps"]], [1, 2, 3])
        self.assertEqual(
            [(s["step"], s["targets"], s["status"], s["verification"]) for s in par["steps"]],
            [(s["step"], s["targets"], s["status"], s["verification"]) for s in seq["steps"]],
        )


class RouteOracleParallelPerfTests(unittest.TestCase):
    def test_route_oracle_jobs3_live_matches_jobs1_zero_silent_mismatch(self):
        seeds = [1, 2, 3]
        seq = fuzz_route("c-python", seeds, trusted=False, shrink=False, timeout=60, jobs=1)
        par = fuzz_route("c-python", seeds, trusted=False, shrink=False, timeout=60, jobs=3)

        self.assertEqual(par["schema"], "route-oracle-v1")
        self.assertTrue(par["zero_silent_mismatch"], par)
        self.assertEqual(par["counts"]["silent_mismatch"], 0)
        self.assertEqual(par["counts"], seq["counts"])
        self.assertEqual(par["total_seeds"], seq["total_seeds"])
        self.assertEqual([r["seed"] for r in par["results"]], seeds)
        self.assertEqual(par["results"], seq["results"])
        self.assertEqual(par["reproducers"], seq["reproducers"])

    def test_route_oracle_jobs3_isolated_dirs_and_deterministic_order(self):
        seeds = [10, 20, 30, 20]
        lock = threading.Lock()
        active = 0
        max_active = 0
        seen_out_dirs: set[Path] = set()
        dir_collision = False

        def fake_invoke(route, src_path, out_dir, *, trusted, timeout):
            nonlocal active, max_active, dir_collision
            with lock:
                active += 1
                max_active = max(max_active, active)
                resolved = out_dir.resolve()
                if resolved in seen_out_dirs:
                    dir_collision = True
                seen_out_dirs.add(resolved)
            try:
                # Reverse-stagger delays so later seeds finish earlier.
                delay = 0.08 if "seed_10" in str(out_dir) else 0.02
                time.sleep(delay)
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / "marker.txt").write_text(str(out_dir), encoding="utf-8")
                return {"status": "compiled"}, "migrated.py"
            finally:
                with lock:
                    active -= 1

        with TemporaryDirectory(prefix="umig-track5-roracle-") as td:
            work_seq = Path(td) / "seq"
            work_par = Path(td) / "par"
            with patch.object(ro_mod, "_invoke_route", side_effect=fake_invoke):
                seq = RouteOracle("c-python", work_dir=work_seq, shrink=False, jobs=1).run_seeds(seeds)
                active = 0
                max_active = 0
                seen_out_dirs.clear()
                dir_collision = False
                par = RouteOracle("c-python", work_dir=work_par, shrink=False, jobs=3).run_seeds(seeds)

                # Also verify CLI --jobs 3 parsing & output.
                json_out = Path(td) / "cli_report.json"
                rc = ro_mod.main([
                    "--route", "c-python",
                    "--seeds", "10,20,30",
                    "--no-shrink",
                    "--jobs", "3",
                    "--json-out", str(json_out),
                ])
                self.assertEqual(rc, 0)
                cli_rep = json.loads(json_out.read_text(encoding="utf-8"))

        self.assertGreaterEqual(max_active, 2, "expected concurrent seed execution with jobs=3")
        self.assertFalse(dir_collision, "expected zero per-seed directory collisions even with duplicate seeds")
        self.assertEqual([r["seed"] for r in par["results"]], seeds)
        self.assertEqual(par["counts"], seq["counts"])
        self.assertEqual(par["results"], seq["results"])
        self.assertEqual([r["seed"] for r in cli_rep["results"]], [10, 20, 30])
        self.assertTrue(cli_rep["zero_silent_mismatch"])


class HoldoutRunnerParallelPerfTests(unittest.TestCase):
    def test_holdout_runner_jobs4_matches_jobs1_real_subset(self):
        with TemporaryDirectory(prefix="umig-track5-holdout-real-") as td:
            subset_root = Path(td)
            c_dir = subset_root / "c"
            c_dir.mkdir()
            for name in ("crc32_fnv.c", "rle_codec.c", "varint_codec.c"):
                shutil.copy2(holdout_runner.HOLDOUT_DIR / "c" / name, c_dir / name)

            seq = holdout_runner.run_holdout(
                root=subset_root,
                langs_filter={"c"},
                routes_filter={"c-python"},
                timeout=30,
                jobs=1,
            )
            par = holdout_runner.run_holdout(
                root=subset_root,
                langs_filter={"c"},
                routes_filter={"c-python"},
                timeout=30,
                jobs=4,
            )

        self.assertEqual(par["schema"], holdout_runner.SCHEMA)
        self.assertEqual(par["total_runs"], seq["total_runs"])
        self.assertEqual(_normalize_holdout_scorecard(par), _normalize_holdout_scorecard(seq))
        self.assertEqual(
            _normalize_markdown(holdout_runner.render_markdown(par)),
            _normalize_markdown(holdout_runner.render_markdown(seq)),
        )

    def test_holdout_runner_jobs4_concurrent_deterministic_order_and_cli(self):
        lock = threading.Lock()
        active = 0
        max_active = 0

        def fake_run_route_once(source, src, dst, *, route=None, filename=None, timeout=15):
            nonlocal active, max_active
            with lock:
                active += 1
                max_active = max(max_active, active)
            try:
                # Reverse-stagger delays based on filename so tasks finish out of order.
                delay = 0.08 if (filename or "").startswith("c") else 0.02
                time.sleep(delay)
                return {
                    "status": "matched",
                    "route": route,
                    "expected": [0, f"ok:{filename}\n", ""],
                    "actual": [0, f"ok:{filename}\n", ""],
                    "detail": f"synthetic match for {filename}->{dst}",
                }
            finally:
                with lock:
                    active -= 1

        fake_toolchains = {lang: True for lang in holdout_runner.LANGUAGE_ROUTES}
        with (
            patch.object(holdout_runner, "available_toolchains", return_value=fake_toolchains),
            patch.object(holdout_runner, "run_route_once", side_effect=fake_run_route_once),
        ):
            seq = holdout_runner.run_holdout(langs_filter={"c"}, timeout=20, jobs=1)
            active = 0
            max_active = 0
            par = holdout_runner.run_holdout(langs_filter={"c"}, timeout=20, jobs=4)

            with TemporaryDirectory(prefix="umig-track5-holdout-cli-") as td:
                json_out = Path(td) / "scorecard.json"
                md_out = Path(td) / "scorecard.md"
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = holdout_runner.main([
                        "--langs", "c",
                        "--jobs", "4",
                        "--json-out", str(json_out),
                        "--md-out", str(md_out),
                    ])
                self.assertEqual(rc, 0)
                cli_card = json.loads(json_out.read_text(encoding="utf-8"))
                cli_md = md_out.read_text(encoding="utf-8")

        self.assertGreaterEqual(max_active, 2, "expected concurrent execution across holdout tasks with jobs=4")
        self.assertEqual(par["total_runs"], 8)  # 4 C holdout files * 2 routes (c-rust, c-python)
        self.assertEqual(_normalize_holdout_scorecard(par), _normalize_holdout_scorecard(seq))
        self.assertEqual(_normalize_holdout_scorecard(cli_card), _normalize_holdout_scorecard(seq))
        self.assertEqual(_normalize_markdown(cli_md), _normalize_markdown(holdout_runner.render_markdown(seq)))


if __name__ == "__main__":
    unittest.main()
