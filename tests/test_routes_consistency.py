"""Consistency tests for route registry, matrix, conformance, CLI, and chained pivots."""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from compiler_pipeline.routes import (
    COMPILER_ROUTES,
    CompilerRoute,
    FROZEN_LANGUAGES,
    RouteError,
    _index_routes,
    describe_route,
    find_pivot_candidates,
    get_route,
    prefer_compiler_route,
    route_matrix,
)
from compiler_pipeline.routes import chained as chained_mod
from compiler_pipeline.routes.chained import explain_chained_route, migrate_chained
from compiler_pipeline.routes.conformance import (
    classify_probe_outcome,
    find_tool,
    probe_matrix_summary,
)
from universal_migrator import strangle_exec


def _extract_strangle_to_choices() -> tuple[str, ...]:
    """Read the ``--to`` choices registered by ``strangle_exec.main``."""
    captured: list[tuple[str, ...]] = []
    orig_add = argparse.ArgumentParser.add_argument

    def spy_add(self, *args, **kwargs):
        if "--to" in args and "choices" in kwargs:
            captured.append(tuple(kwargs["choices"]))
        return orig_add(self, *args, **kwargs)

    with patch.object(argparse.ArgumentParser, "add_argument", spy_add):
        with redirect_stdout(io.StringIO()):
            try:
                strangle_exec.main(["--help"])
            except SystemExit:
                pass
    assert captured, "could not locate --to choices in strangle_exec.main"
    return captured[0]


class RouteRegistryConsistencyTests(unittest.TestCase):
    def test_no_duplicate_source_target_pairs(self):
        seen: dict[tuple[str, str], str] = {}
        for route in COMPILER_ROUTES:
            pair = (route.source.lower(), route.target.lower())
            self.assertNotIn(
                pair,
                seen,
                f"duplicate route for {pair}: {seen.get(pair)!r} vs {route.name!r}",
            )
            seen[pair] = route.name
            found = get_route(route.source, route.target)
            self.assertIsNotNone(found)
            self.assertEqual(found.name, route.name)

    def test_index_routes_rejects_duplicates(self):
        dup = (
            CompilerRoute("a", "python", "java", "cmd-a", "fe", "compiler-backed", "s", "m", "d"),
            CompilerRoute("b", "python", "java", "cmd-b", "fe", "compiler-backed", "s", "m", "d"),
        )
        with self.assertRaisesRegex(ValueError, "duplicate compiler route"):
            _index_routes(dup)

    def test_python_java_canonical_and_c_python_metadata(self):
        self.assertEqual(prefer_compiler_route("python", "java"), "umig python-java")
        py_java = get_route("python", "java")
        self.assertIsNotNone(py_java)
        self.assertEqual(py_java.name, "python-java")

        c_py = get_route("c", "python")
        self.assertIsNotNone(c_py)
        self.assertIn("data_model=host", c_py.frontend)
        self.assertIn("LLP64", c_py.frontend)
        self.assertIn("LP64", c_py.frontend)
        self.assertNotIn("assumed sizeof(long)=8", c_py.frontend)

    def test_route_matrix_accounts_for_all_56_directed_pairs(self):
        matrix = route_matrix()
        n = len(FROZEN_LANGUAGES)
        self.assertEqual(n, 8)
        self.assertEqual(matrix["total_directed_pairs"], n * (n - 1))
        self.assertEqual(
            matrix["direct_count"] + matrix["chained_count"] + matrix["unreachable_count"],
            56,
        )
        self.assertEqual(matrix["direct_count"], len(COMPILER_ROUTES))
        # No pair should appear in both direct and chained_only.
        self.assertFalse(set(matrix["direct"]) & set(matrix["chained_only"]))
        self.assertIn("rust", find_pivot_candidates("c", "cpp"))
        self.assertIn("python", find_pivot_candidates("c", "java"))
        info_direct = describe_route("c", "cpp")
        self.assertTrue(info_direct["direct_available"])
        self.assertEqual(info_direct["direct"]["name"], "c-cpp")
        self.assertTrue(info_direct["pivot_candidates"])
        info_chained = describe_route("c", "java")
        self.assertEqual(info_chained["direct"]["tier"], "composed")
        self.assertTrue(info_chained["pivot_candidates"])
        self.assertEqual(find_pivot_candidates("c", "c"), [])

    def test_strangle_cli_to_choices_cover_all_route_handler_targets(self):
        choices = set(_extract_strangle_to_choices())
        handler_targets = {target for (_src, target) in strangle_exec._ROUTE_HANDLERS}
        self.assertEqual(choices, handler_targets)
        self.assertEqual(tuple(sorted(choices)), strangle_exec.list_reachable_targets())
        self.assertIn("javascript", choices)
        self.assertIn("typescript", choices)

    def test_strangle_python_rust_uses_pyo3_bridge(self):
        handler = strangle_exec._ROUTE_HANDLERS[("python", "rust")]
        self.assertIs(handler, strangle_exec._handle_python_rust)
        doc = handler.__doc__ or ""
        self.assertIn("pyo3", doc.lower())
        self.assertIn("py-migrate --to rust", doc)

    def test_strangle_exec_surfaces_pivot_hint_without_auto_chaining(self):
        hint = strangle_exec._suggest_pivot_hint(["c"], "javascript")
        self.assertIsNotNone(hint)
        self.assertIn("python", hint)
        self.assertIn("not executed automatically", hint)

    def test_conformance_probe_classifier_and_summary(self):
        self.assertEqual(classify_probe_outcome(0, "42\n", 0, "42\r\n"), "matched")
        self.assertEqual(classify_probe_outcome(0, "42\n", 70, ""), "trap")
        self.assertEqual(classify_probe_outcome(0, "42\n", 70, "99\n"), "divergent_trap")
        self.assertEqual(classify_probe_outcome(1, "", 1, ""), "both_failed")
        self.assertEqual(classify_probe_outcome(0, "hello\n", 1, "", may_trap=True), "documented_stop")
        self.assertEqual(classify_probe_outcome(0, "42\n", 0, "43\n"), "silent_mismatch")

        summ = probe_matrix_summary([
            {"source": "c", "target": "rust", "verdict": "matched"},
            {"source": "c", "target": "python", "verdict": "trap"},
            {"source": "python", "target": "c", "verdict": "refused"},
        ])
        self.assertTrue(summ["zero_silent_mismatch"])
        self.assertEqual(summ["silent_failures"], 0)
        self.assertEqual(summ["total_runs"], 3)
        self.assertEqual(summ["counts"], {"matched": 1, "refused": 1, "trap": 1})

        bad = probe_matrix_summary([{"source": "c", "target": "rust", "verdict": "silent_mismatch"}])
        self.assertFalse(bad["zero_silent_mismatch"])
        self.assertEqual(bad["silent_failures"], 1)


class ChainedPivotTests(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory(prefix="umig-chained-test-")
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)

    def test_explain_and_cli_plan(self):
        plan = explain_chained_route("c", "rust", "cpp")
        self.assertTrue(plan["valid"])
        self.assertFalse(plan["proof"])
        self.assertTrue(plan["direct_route_available"])
        self.assertEqual(plan["direct_route"]["command"], "umig c-cpp")
        self.assertEqual(len(plan["hops"]), 2)
        self.assertEqual(plan["hops"][0]["route"], "c-rust")
        self.assertEqual(plan["hops"][1]["route"], "rust-cpp")

        non_direct = explain_chained_route("c", "python", "java")
        self.assertTrue(non_direct["valid"])
        self.assertTrue(non_direct["direct_route_available"])

        bypass = explain_chained_route("c", "python", "rust")
        self.assertTrue(bypass["valid"])
        self.assertTrue(bypass["direct_route_available"])
        self.assertEqual(bypass["direct_route"]["command"], "umig c-rust")

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = chained_mod.main(["--from", "c", "--to", "cpp", "--auto-pivot", "--plan"])
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertTrue(parsed["valid"])
        self.assertFalse(parsed["proof"])
        self.assertIn(parsed["pivot"], find_pivot_candidates("c", "cpp"))

    def test_invalid_hops_and_arguments_refuse_cleanly(self):
        src = self.root / "app.c"
        src.write_text("int main(void) { return 0; }\n", encoding="utf-8")

        with self.assertRaisesRegex(RouteError, "source and pivot"):
            migrate_chained(src, self.root / "o1", source="c", pivot="c", target="rust")
        with self.assertRaisesRegex(RouteError, "pivot and target"):
            migrate_chained(src, self.root / "o2", source="c", pivot="rust", target="rust")
        with self.assertRaisesRegex(RouteError, "source and target"):
            migrate_chained(src, self.root / "o3", source="c", pivot="rust", target="c")
        with self.assertRaisesRegex(RouteError, "hop 1"):
            migrate_chained(src, self.root / "o4", source="rust", pivot="csharp", target="java")
        with self.assertRaisesRegex(RouteError, "hop 2"):
            migrate_chained(src, self.root / "o5", source="c", pivot="rust", target="python")
        with self.assertRaisesRegex(RouteError, "--trusted"):
            migrate_chained(src, self.root / "o6", source="c", pivot="python", target="java", compare=True, trusted=False)
        with self.assertRaisesRegex(RouteError, "--trusted"):
            migrate_chained(
                src,
                self.root / "o7",
                source="c",
                pivot="python",
                target="java",
                compare_runs=[{"args": ("1",)}],
                trusted=False,
            )
        with self.assertRaisesRegex(RouteError, "not a library"):
            migrate_chained(
                src,
                self.root / "o8",
                source="c",
                pivot="rust",
                target="cpp",
                compare=True,
                trusted=True,
                library=True,
            )

    def test_refusal_propagation_names_failing_hop(self):
        src = self.root / "bad.c"
        src.write_text('#include <stdio.h>\nint main(void) { printf("1\\n"); return 0; }\n', encoding="utf-8")

        def fail_hop1(route, sources, out_dir, *, hop_num, library=False):
            raise RouteError(f"chained migration failed at hop {hop_num} ({route.source} -> {route.target}): boom")

        with patch("compiler_pipeline.routes.chained._invoke_route", side_effect=fail_hop1):
            with self.assertRaisesRegex(RouteError, r"hop 1 \(c -> python\)"):
                migrate_chained(src, self.root / "out1", source="c", pivot="python", target="java")

        def fail_hop2(route, sources, out_dir, *, hop_num, library=False):
            if hop_num == 1:
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / "migrated.py").write_text("print(1)\n", encoding="utf-8")
                return {"status": "compiled", "files": ["migrated.py"], "traps": {}}
            raise RouteError(f"chained migration failed at hop {hop_num} ({route.source} -> {route.target}): nope")

        with patch("compiler_pipeline.routes.chained._invoke_route", side_effect=fail_hop2):
            with self.assertRaisesRegex(RouteError, r"hop 2 \(python -> java\)"):
                migrate_chained(src, self.root / "out2", source="c", pivot="python", target="java")

    def test_multi_run_compare_and_provenance_digests(self):
        src = self.root / "echo.py"
        src.write_text(
            "import sys\n"
            "data = sys.stdin.read().strip()\n"
            "print(','.join(sys.argv[1:]) + '|' + data)\n",
            encoding="utf-8",
        )

        # Valid distinct triple using c -> python -> rust with stubbed hops and real python runner for stdin/args.
        out = self.root / "prov_out"

        def fake_invoke_distinct(route, sources, out_dir, *, hop_num, library=False):
            out_dir.mkdir(parents=True, exist_ok=True)
            if hop_num == 1:
                (out_dir / "migrated.py").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
                return {"status": "compiled", "files": ["migrated.py"], "traps": {}}
            (out_dir / "src").mkdir(parents=True, exist_ok=True)
            (out_dir / "src" / "main.rs").write_text("fn main() {}\n", encoding="utf-8")
            return {"status": "compiled", "files": ["src/main.rs"], "traps": {}}

        with (
            patch("compiler_pipeline.routes.chained._invoke_route", side_effect=fake_invoke_distinct),
            patch("compiler_pipeline.routes.chained._build_hop2_runner", return_value=("cpython", [sys.executable, str(src)])),
            patch("compiler_pipeline.routes.chained._prepare_original_runner", return_value=[sys.executable, str(src)]),
        ):
            rep = migrate_chained(
                src,
                out,
                source="c",
                pivot="python",
                target="rust",
                compare_runs=[
                    {"args": ("a", "b"), "stdin": "hi\n"},
                    {"args": ("x",), "stdin": b"yo\n"},
                ],
                trusted=True,
            )
        self.assertTrue(rep["chained"])
        self.assertEqual(rep["pivot"], "python")
        self.assertFalse(rep["proof"])
        self.assertTrue(rep["direct_route_available"])
        self.assertEqual(rep["direct_route"], "umig c-rust")
        self.assertEqual(rep["status"], "tested-only")
        self.assertEqual(rep["comparison"]["matched_runs"], 2)
        self.assertEqual(rep["comparison"]["runs"], 2)
        prov = rep["provenance"]
        self.assertIn("echo.py", prov["source_sha256"])
        self.assertIn("migrated.py", prov["pivot_sha256"])
        self.assertIn("src/main.rs", prov["output_sha256"])

    def test_live_chained_c_rust_cpp_library_end_to_end(self):
        if not (find_tool("gcc") and find_tool("rustc") and find_tool("g++")):
            self.skipTest("requires gcc, rustc, and g++")
        src = self.root / "math.c"
        src.write_text(
            "int add(int a, int b) { return a + b; }\n"
            "int mul(int a, int b) { return a * b; }\n",
            encoding="utf-8",
        )
        out = self.root / "c_rust_cpp"
        rep = migrate_chained(
            src,
            out,
            source="c",
            pivot="rust",
            target="cpp",
            compare=False,
            trusted=False,
            library=True,
        )
        self.assertTrue(rep["chained"])
        self.assertEqual(rep["pivot"], "rust")
        self.assertFalse(rep["proof"])
        self.assertTrue(rep["direct_route_available"])
        self.assertEqual(rep["source_language"], "c")
        self.assertEqual(rep["target_language"], "cpp")
        self.assertEqual(rep["status"], "compiled")
        self.assertEqual(len(rep["hops"]), 2)
        self.assertEqual(rep["hops"][0]["route"], "c-rust")
        self.assertEqual(rep["hops"][1]["route"], "rust-cpp")
        self.assertTrue((out / "src" / "migrated.cpp").is_file())
        self.assertTrue((out / "include" / "migrated.hpp").is_file())
        self.assertIn("math.c", rep["provenance"]["source_sha256"])
        self.assertIn("src/lib.rs", rep["provenance"]["pivot_sha256"])
        self.assertIn("src/migrated.cpp", rep["provenance"]["output_sha256"])

        saved = json.loads((out / "report.json").read_text(encoding="utf-8"))
        self.assertTrue(saved["chained"])
        self.assertEqual(saved["pivot"], "rust")
        self.assertFalse(saved["proof"])

        driver = self.root / "driver.cpp"
        driver.write_text(
            '#include <iostream>\n'
            '#include "migrated.hpp"\n'
            'int main() { std::cout << add(19, 23) << " " << mul(6, 7) << "\\n"; return 0; }\n',
            encoding="utf-8",
        )
        exe = self.root / "driver.exe"
        subprocess.run(
            ["g++", "-std=c++17", "-O1", f"-I{out / 'include'}", str(out / "src" / "migrated.cpp"), str(driver), "-o", str(exe)],
            check=True,
            capture_output=True,
            timeout=60,
        )
        proc = subprocess.run([str(exe)], check=True, capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.stdout.replace("\r\n", "\n"), "42 42\n")

    def test_live_chained_c_rust_cpp_program_traps_honestly(self):
        if not (find_tool("gcc") and find_tool("rustc") and find_tool("g++")):
            self.skipTest("requires gcc, rustc, and g++")
        src = self.root / "hello.c"
        src.write_text(
            '#include <stdio.h>\n'
            'static int add(int a, int b) { return a + b; }\n'
            'int main(void) { printf("%d\\n", add(19, 23)); return 0; }\n',
            encoding="utf-8",
        )
        out = self.root / "c_rust_cpp_prog"
        with self.assertRaisesRegex(RouteError, r"trapped=true \(exit 70\)"):
            migrate_chained(
                src,
                out,
                source="c",
                pivot="rust",
                target="cpp",
                compare=True,
                trusted=True,
            )

    def test_live_chained_ts_python_java_refuses_cleanly_at_hop2(self):
        if not (find_tool("node") and find_tool("javac") and find_tool("java")):
            self.skipTest("requires node, javac, and java")
        from compiler_pipeline.routes.node_toolchain import find_typescript

        try:
            find_typescript()
        except Exception:
            self.skipTest("TypeScript compiler unavailable")
        src = self.root / "app.ts"
        src.write_text(
            "function add(a: number, b: number): number { return a + b; }\n"
            "console.log(add(19, 23));\n",
            encoding="utf-8",
        )
        out = self.root / "ts_py_java"
        try:
            rep = migrate_chained(
                src,
                out,
                source="typescript",
                pivot="python",
                target="java",
                compare=True,
                trusted=True,
            )
        except RouteError as exc:
            self.assertIn("hop 2 (python -> java", str(exc))
            return
        self.assertTrue(rep["chained"])
        self.assertEqual(rep["pivot"], "python")
        self.assertFalse(rep["proof"])
        self.assertEqual(rep["status"], "tested-only")
        self.assertTrue(rep["comparison"]["matched"])


if __name__ == "__main__":
    unittest.main()
