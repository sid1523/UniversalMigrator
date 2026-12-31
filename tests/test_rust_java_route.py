"""Live differential and refusal tests for Rust 2021 -> Java 17 (`umig rust-java`)."""
from __future__ import annotations

import json
import re
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.flagship_cert import manifest_from_route_report
from compiler_pipeline.routes.javac_toolchain import find_jdk17
from compiler_pipeline.rust_java import RouteError, migrate
from compiler_pipeline.rust_java.cli import main as rust_java_main
from universal_migrator.schemas import validate_against_schema
from universal_migrator.strangle_exec import execute_strangle_plan
from universal_migrator.strangle_plan import build_strangle_plan

ROOT = Path(__file__).resolve().parents[1]
_FILE_LINE_RE = re.compile(r"^.+:\d+:")


def _has_rust_java() -> bool:
    if not shutil.which("rustc"):
        return False
    try:
        find_jdk17()
        return True
    except (RuntimeError, OSError):
        return False


HAS_RUST_JAVA = _has_rust_java()


@unittest.skipUnless(HAS_RUST_JAVA, "requires rustc and JDK 17+")
class RustJavaRouteTests(unittest.TestCase):
    def _run_diff(self, source: str, extra_files: dict[str, str] | None = None, *, expected_exit: int | None = None) -> dict[str, object]:
        with TemporaryDirectory(prefix="umig-rust-java-test-") as tmp:
            root = Path(tmp)
            entry = root / "main.rs"
            entry.write_text(source, encoding="utf-8")
            for rel, content in (extra_files or {}).items():
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
            out = root / "out"
            rep = migrate([entry], out, build=True, compare=True, trusted=True)
            self.assertEqual(validate_against_schema(rep, "rust-java-v1"), [])
            self.assertEqual(rep["status"], "tested-only")
            self.assertFalse(rep["proof"])
            self.assertTrue(rep["comparison"]["matched"])
            if expected_exit is not None:
                self.assertEqual(rep["comparison"]["exit"], expected_exit)
            self.assertTrue((out / "Main.java").is_file())
            self.assertTrue((out / "report.json").is_file())
            return rep

    def test_unseen_benchmarks_match_rustc(self):
        unseen = sorted((ROOT / "benchmarks" / "unseen").glob("*.rs"))
        self.assertEqual(len(unseen), 4)
        for path in unseen:
            with self.subTest(benchmark=path.name):
                self._run_diff(path.read_text(encoding="utf-8"))

    def test_new_rust_java_benchmarks_match_rustc(self):
        programs = sorted((ROOT / "benchmarks" / "rust_java_new").glob("*.rs"))
        self.assertEqual(len(programs), 10)
        for path in programs:
            with self.subTest(benchmark=path.name):
                want_exit = 101 if path.name == "10_panics_exit.rs" else 0
                self._run_diff(path.read_text(encoding="utf-8"), expected_exit=want_exit)

    def test_hashmap_order_dependent_iteration_is_refused_with_file_line(self):
        cases = {
            "entries": """
use std::collections::HashMap;
fn main() {
    let mut m: HashMap<String, i64> = HashMap::new();
    m.insert(String::from("a"), 1);
    m.insert(String::from("b"), 2);
    for (k, v) in &m {
        println!("{} {}", k, v);
    }
}
""",
            "keys": """
use std::collections::HashMap;
fn main() {
    let mut m: HashMap<String, i64> = HashMap::new();
    m.insert(String::from("a"), 1);
    m.insert(String::from("b"), 2);
    for k in m.keys() {
        println!("{}", k);
    }
}
""",
            "values": """
use std::collections::HashMap;
fn main() {
    let mut m: HashMap<String, i64> = HashMap::new();
    m.insert(String::from("a"), 1);
    m.insert(String::from("b"), 2);
    for v in m.values() {
        println!("{}", v);
    }
}
""",
            "keys_collect": """
use std::collections::HashMap;
fn main() {
    let mut m: HashMap<String, i64> = HashMap::new();
    m.insert(String::from("a"), 1);
    m.insert(String::from("b"), 2);
    let ks: Vec<String> = m.keys().cloned().collect();
    println!("{}", ks[0]);
}
""",
        }
        for name, src in cases.items():
            with self.subTest(case=name), TemporaryDirectory(prefix="umig-hm-") as tmp:
                p = Path(tmp) / f"{name}.rs"
                p.write_text(src, encoding="utf-8")
                out = Path(tmp) / "out"
                with self.assertRaises(RouteError) as ctx:
                    migrate([p], out, build=True, compare=False)
                self.assertRegex(str(ctx.exception), _FILE_LINE_RE)
                rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
                self.assertEqual(rep["status"], "rejected")

    def test_result_main_err_exits_one(self):
        code = """
fn fail() -> Result<(), String> {
    Err(String::from("nope"))
}
fn main() -> Result<(), String> {
    fail()?;
    Ok(())
}
"""
        self._run_diff(code, expected_exit=1)

    def test_multifile_mod_and_library_mode(self):
        main_src = """
mod math;
fn main() {
    println!("{}", math::add_scaled(3, 4, 10));
}
"""
        mod_src = """
pub fn add_scaled(a: i32, b: i32, k: i32) -> i32 {
    (a + b) * k
}
"""
        self._run_diff(main_src, extra_files={"math.rs": mod_src}, expected_exit=0)

        with TemporaryDirectory(prefix="umig-rust-java-lib-") as tmp:
            lib = Path(tmp) / "lib.rs"
            lib.write_text("pub fn triple(x: i32) -> i32 { x * 3 }\n", encoding="utf-8")
            out = Path(tmp) / "out_lib"
            rep = migrate([lib], out, build=True, library=True)
            self.assertEqual(validate_against_schema(rep, "rust-java-v1"), [])
            self.assertEqual(rep["status"], "compiled")
            self.assertFalse(rep["proof"])
            manifest = manifest_from_route_report("demo", rep, out)
            self.assertIn("Main.java", manifest["artifacts"])

    def test_source_error_reported(self):
        with TemporaryDirectory(prefix="umig-rust-java-err-") as tmp:
            bad = Path(tmp) / "bad.rs"
            bad.write_text('fn main() { let x: i32 = "oops"; }\n', encoding="utf-8")
            out = Path(tmp) / "out"
            with self.assertRaises(RouteError):
                migrate([bad], out, build=True)
            rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep["status"], "source_error")

    def test_cli_random_differential(self):
        self.assertEqual(rust_java_main(["--random", "0:5", "--trusted"]), 0)

    def test_strangle_plan_and_exec_cargo_to_java(self):
        with TemporaryDirectory(prefix="umig-rust-java-strangle-") as tmp:
            repo = Path(tmp) / "crate"
            (repo / "src").mkdir(parents=True)
            (repo / "Cargo.toml").write_text('[package]\nname = "demo"\nversion = "0.1.0"\nedition = "2021"\n', encoding="utf-8")
            (repo / "src/lib.rs").write_text("pub fn inc(x: i32) -> i32 { x + 1 }\n", encoding="utf-8")
            plan = build_strangle_plan(repo, target_language="java")
            self.assertTrue(plan["steps"])
            self.assertIn("umig rust-java", plan["steps"][0]["suggested_route"])
            out = Path(tmp) / "out_java"
            rep = execute_strangle_plan(repo, out, target_language="java")
            self.assertEqual(rep["status"], "completed", rep)
            self.assertEqual(rep["steps"][0]["status"], "migrated")


if __name__ == "__main__":
    unittest.main()
