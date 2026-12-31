"""Observed source oracles from the December 2026 UIR review, including negative cases."""
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from test_uir_projects import NODE, TSC, run
from universal_migrator.stdlib_registry import translate_call
from universal_migrator.uir.pipeline import main, migrate_source, migrate_repository
from universal_migrator.uir.check import check_target


class StabilityTests(unittest.TestCase):
    def test_correction_opt_in_is_cache_isolated(self):
        source = "def twice(n: int): return n * 2\nprint(tiwce(21))"
        migrate_source(source, "python", "python", allow_corrections=True)
        with self.assertRaisesRegex(ValueError, "did you mean 'twice'"):
            migrate_source(source, "python", "python")

    def test_prepublication_rejection(self):
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "sample.cpp"
            src.write_text("struct X { int n; ~X() { n = 0; } }; int main() { X x; }")
            out, report = Path(tmp) / "out.py", Path(tmp) / "report.json"
            out.write_text("original")
            self.assertEqual(main([str(src), "--to", "python", "--force", "--check",
                                   "-o", str(out), "--report", str(report)]), 2)
            self.assertEqual(out.read_text(), "original")
            self.assertFalse(report.exists())

    def test_header_provenance_across_modes(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            root = base / "src"
            root.mkdir()
            header = root / "value.h"
            (root / "wrapper.h").write_text('#include "value.h"')
            src = root / "a.c"
            src.write_text('#include "wrapper.h"\nint value(void){return VAL;}')
            expected = {f.as_posix() for f in (src, header, root / "wrapper.h")}
            snapshots = []
            for value in (1, 2):
                header.write_text(f"#define VAL {value}")
                for inputs in ([str(src)], [str(root), "--entry", "a.c"]):
                    report = base / "report.json"
                    self.assertEqual(main([*inputs, "--to", "python", "--force", "--library", "--check",
                                           "-o", str(base / "out.py"), "--report", str(report)]), 0)
                    data = json.loads(report.read_text())
                    self.assertEqual(set(data["source_digests"]), expected)
                    snapshots.append((data["source_digests"], data["output_digest"]))
                rep = migrate_repository(root, base / str(value), "c", "python", files=[src])
                self.assertEqual(rep["source_digests"], snapshots[-1][0])
            self.assertEqual(snapshots[0], snapshots[1])
            self.assertEqual(snapshots[2], snapshots[3])
            for i in (0, 1):
                self.assertNotEqual(snapshots[0][i], snapshots[2][i])

    def test_sequence_bounds_writes_and_nested_mutation(self):
        src = (
            "def change(xs: list[int]) -> None:\n    xs[-2] = 9\n"
            "def outer(xs: list[int]) -> None:\n    change(xs)\n"
            "xs = [1, 2, 3]\nouter(xs)\nprint(xs[1])\nprint(xs[::-2][0])\n"
            "print(1.0 // 0.1)\nprint(-7.5 % 3.0)\n"
            "print(len(xs[:-1:-1]))\nprint(round(-2.5))\nprint(round(3.5))\n"
            "s = 'a\\U0001f600x'\nprint(ord(s[::-1][1]))\n"
        )
        for dst, tool in (("cpp", shutil.which("g++")), ("javascript", NODE), ("typescript", NODE and TSC)):
            with self.subTest(target=dst), TemporaryDirectory() as tmp:
                code = migrate_source(src, "python", dst)
                if tool:
                    proc = run(code, dst, Path(tmp))
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(proc.stdout, "9\n3\n9.0\n1.5\n0\n-2\n4\n128512\n")

    def test_postfix_in_condition_runs_once_per_iteration(self):
        src = '#include <stdio.h>\nint main(){int n=3;while(n--){printf("%d\\n",n);}return 0;}'
        with TemporaryDirectory() as tmp:
            proc = run(migrate_source(src, "c", "python"), "python", Path(tmp))
            self.assertEqual(proc.stdout, "2\n1\n0\n", proc.stderr)
            read = '#include <stdio.h>\nint read(char *p){return *p++;}\nint main(){printf("%d\\n",read("A"));return 0;}'
            proc = run(migrate_source(read, "c", "python"), "python", Path(tmp))
            self.assertEqual(proc.stdout, "65\n", proc.stderr)

    def test_dynamic_placeholders_rejected(self):
        with self.assertRaisesRegex(ValueError, "unresolved"):
            migrate_source("print(missing(1))", "python", "cpp")

    def test_mapping_dialects(self):
        if shutil.which("g++"):
            expr = translate_call("python", "cpp", "bitwise.popcount", {"x": "42ULL"})
            code = "#include <bitset>\nint main(){return " + expr["target_expression"] + ";}"
            check_target(code, "cpp")
        if shutil.which("javac"):
            expr = translate_call("python", "java", "math.f64.clamp", {"x": "1.0", "lo": "0.0", "hi": "2.0"})
            code = "class Main {double value = " + expr["target_expression"] + ";}"
            check_target(code, "java")

    def test_observed_program_catalog_integrity(self):
        ids = [case["id"] for case in _OBSERVED_CASES]
        self.assertEqual(len(ids), len(set(ids)), "duplicate stability case id")
        self.assertGreaterEqual(len(ids), 46)


def _run_observed_case(self, case):
    for optimize in (False, True):
        with self.subTest(case=case["id"], optimize=optimize):
            src, dst = case["src"], case["dst"]
            if src == "javascript" and not (NODE and TSC):
                self.skipTest("Node and TypeScript required")
            if case["reject"]:
                with self.assertRaises(ValueError) as ctx:
                    migrate_source(case["source"], src, dst, optimize=optimize, use_cache=False)
                self.assertIn(case["reject"], str(ctx.exception))
                continue
            code = migrate_source(case["source"], src, dst, optimize=optimize, use_cache=False)
            if (dst == "cpp" and not shutil.which("g++")) or (dst == "javascript" and not NODE):
                self.skipTest(f"{dst} toolchain unavailable")
            with TemporaryDirectory() as tmp:
                proc = run(code, dst, Path(tmp))
                self.assertEqual([proc.returncode, proc.stdout, proc.stderr], case["expected"])


_OBSERVED_CASES = json.loads(
    (Path(__file__).resolve().parents[1] / "validation" / "uir-stability.json").read_text(encoding="utf8")
)


def _make_observed_test(case):
    def _test(self):
        _run_observed_case(self, case)

    safe_id = "".join(ch if ch.isalnum() else "_" for ch in case["id"]).strip("_")
    _test.__name__ = f"test_observed_{safe_id}"
    return _test


for _idx, _case in enumerate(_OBSERVED_CASES):
    _method = _make_observed_test(_case)
    if hasattr(StabilityTests, _method.__name__):
        _method.__name__ = f"{_method.__name__}_{_idx}"
    setattr(StabilityTests, _method.__name__, _method)
