"""Permanent regression tests for Phase 1 differential fuzz findings.

Covers:
- ts-python `Math.trunc` sign of zero (-0), NaN, Infinity, -Infinity (seed 159)
- rust-c / rust-cpp statement termination before parenthesized/unary tail
  expressions after `while`, `if`, and block statements (seeds 19, 99, 103, 105, 109)
- rust-c / rust-cpp `(a..b).step_by(k)` / `(a..=b).step_by(k)` loops, including
  `continue`, `break`, and exit-70 trap on `step_by(0)` (seed 5)
- rust-c / rust-cpp `HashMap::values()` / `.keys()` iteration in `for` loops
  (seeds 44, 256)
- rust-cpp nested `if`-expression lambda return type propagation (seed 10)
"""
from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.routes.contract import TRAP_EXIT_CODE
from compiler_pipeline.rust_c import migrate as rust_migrate
from compiler_pipeline.ts_python import migrate as ts_migrate
from universal_migrator.uir.frontends.ecma import typescript_path


def _has_node_ts() -> bool:
    if not shutil.which("node"):
        return False
    try:
        typescript_path()
        return True
    except ValueError:
        return False


HAS_NODE_TS = _has_node_ts()
HAS_RUST_C = bool(shutil.which("rustc") and (shutil.which("gcc") or shutil.which("clang")))
HAS_RUST_CPP = bool(shutil.which("rustc") and (shutil.which("g++") or shutil.which("clang++")))


@unittest.skipUnless(HAS_NODE_TS, "Node.js + TypeScript required")
class TsPythonFuzzRegressionTests(unittest.TestCase):
    def _diff(self, source: str) -> None:
        with TemporaryDirectory(prefix="umig-fuzz-tsp-") as tmp:
            root = Path(tmp)
            src = root / "repro.ts"
            src.write_text(source, encoding="utf-8")
            out = root / "out"
            rep = ts_migrate([src], out, entry=src, compare=True, trusted=True)
            self.assertEqual(rep["status"], "tested-only")
            self.assertTrue(rep["comparison"]["matched"])

    def test_math_trunc_signed_zero_nan_and_infinities(self):
        # Seed 159: Math.trunc(2 / -3) must print -0 (not 0),
        # and NaN / Infinity / -Infinity must not raise ValueError / OverflowError.
        self._diff(
            """
            console.log(Math.trunc(2 / -3));
            console.log(Math.trunc(-0));
            console.log(Math.trunc(0));
            console.log(Math.trunc(-0.99));
            console.log(Math.trunc(-1.0));
            console.log(Math.trunc(-1.9));
            console.log(Math.trunc(3.7));
            console.log(Math.trunc(0 / 0));
            console.log(Math.trunc(1 / 0));
            console.log(Math.trunc(-1 / 0));
            console.log(Object.is(Math.trunc(2 / -3), -0));
            console.log(Object.is(Math.trunc(0.5), -0));
            """
        )


class _RustFuzzRegressionMixin:
    TARGET: str = ""

    def _diff(self, source: str) -> None:
        with TemporaryDirectory(prefix=f"umig-fuzz-rust-{self.TARGET}-") as tmp:
            root = Path(tmp)
            src = root / "main.rs"
            src.write_text(source, encoding="utf-8")
            out = root / "out"
            rep = rust_migrate([src], out, target=self.TARGET, build=True, compare=True, trusted=True)
            self.assertEqual(rep["status"], "tested-only")
            self.assertTrue(rep["comparison"]["matched"])

    def test_while_if_block_followed_by_paren_or_unary_tail(self):
        # Seeds 19, 99, 103, 105, 109.
        self._diff(
            """
#![allow(unused_variables, unused_mut, dead_code, unused_parens)]
fn after_while(mut p2: i64) -> i64 {
    let mut w3: i64 = 0;
    while w3 < 3 {
        w3 += 1;
        break;
    }
    (-1)
}

fn after_if(mut p6: i64, mut p7: i64) -> i64 {
    if p6 < 0 { let mut v9: i64 = p6; } else { let mut v10: i64 = p7; }
    (-27)
}

fn after_if_paren_if(mut p6: i64, mut p7: i64) -> i64 {
    if p6 > p7 {
        let mut v8: i64 = p6;
    }
    (if p6 < p7 { (-27) } else { p7 })
}

fn after_block(mut p: i64) -> i64 {
    { let mut t: i64 = p + 1; }
    (p - 34)
}

fn after_if_unary_minus(mut p: i64) -> i64 {
    if p == 0 {
        let mut t: i64 = 1;
    }
    -p
}

fn main() {
    println!("{}", after_while(5));
    println!("{}", after_if(-3, 9));
    println!("{}", after_if_paren_if(-17, 31));
    println!("{}", after_if_paren_if(10, 4));
    println!("{}", after_block(40));
    println!("{}", after_if_unary_minus(7));
}
"""
        )

    def test_range_step_by_exclusive_inclusive_and_continue(self):
        # Seed 5 plus inclusive / multi-step / empty / continue / break cases.
        self._diff(
            """
fn main() {
    let mut s: i64 = 0;
    for i in (2..3).step_by(1) {
        s += i;
    }
    println!("{}", s);

    let mut acc: i64 = 0;
    for i in (0..10).step_by(3) {
        if i == 3 {
            continue;
        }
        acc = acc * 100 + i;
    }
    println!("{}", acc);

    let mut inc: i64 = 0;
    for i in (0..=6).step_by(2) {
        inc += i;
    }
    println!("{}", inc);

    let mut empty: i64 = 0;
    for i in (5..2).step_by(2) {
        empty += i;
    }
    println!("{}", empty);

    let mut neg: i64 = 0;
    for i in (-5..=5).step_by(4) {
        neg += i;
    }
    println!("{}", neg);

    let mut brk: i64 = 0;
    for i in (0..100).step_by(7) {
        if i > 20 {
            break;
        }
        brk += i;
    }
    println!("{}", brk);
}
"""
        )

    def test_range_step_by_zero_traps_exit_70(self):
        from compiler_pipeline.rust_c import _build_native

        source = """
fn main() {
    let step: usize = 0;
    let mut s: i64 = 0;
    for i in (0..5).step_by(step) {
        s += i;
    }
    println!("{}", s);
}
"""
        with TemporaryDirectory(prefix=f"umig-fuzz-step0-{self.TARGET}-") as tmp:
            root = Path(tmp)
            src = root / "main.rs"
            src.write_text(source, encoding="utf-8")
            out = root / "out"
            rep = rust_migrate([src], out, target=self.TARGET, build=True, compare=False, trusted=True)
            self.assertEqual(rep["status"], "compiled")
            _compiler, bin_path = _build_native(out, self.TARGET, is_lib=False)
            self.assertIsNotNone(bin_path)
            proc = subprocess.run([str(bin_path)], capture_output=True, text=True, timeout=15)
            self.assertEqual(proc.returncode, TRAP_EXIT_CODE)

    def test_hashmap_values_and_keys_in_for_loops(self):
        # Seeds 44 and 256.
        self._diff(
            """
#![allow(unused)]
use std::collections::HashMap;
fn main() {
    let mut table: HashMap<String, i64> = HashMap::new();
    let mut empty_sum: i64 = 0;
    for _mv in table.values() {
        empty_sum += *_mv;
    }
    println!("{}", empty_sum);

    table.insert(String::from("a"), 10);
    table.insert(String::from("b"), 25);
    table.insert(String::from("c"), -5);

    let mut val_sum: i64 = 0;
    for v in table.values() {
        val_sum += *v;
    }
    println!("{}", val_sum);

    let mut key_len_sum: i64 = 0;
    for k in table.keys() {
        key_len_sum += k.len() as i64;
    }
    println!("{}", key_len_sum);
}
"""
        )

    def test_nested_if_expr_type_in_mismatched_return_fn(self):
        # Seed 10: enclosing fn returns bool, nested if-expression produces String.
        self._diff(
            """
#![allow(unused)]
fn f0(mut p00: bool, mut p01: bool) -> bool {
    let mut v0: String = String::from("x y");
    v0 = (if p01 { (if p00 { String::from("Z") } else { v0.clone() }) } else { v0.clone().trim().to_string() });
    println!("{}", v0);
    return p00;
}

fn main() {
    println!("{}", f0(true, true));
    println!("{}", f0(false, true));
    println!("{}", f0(true, false));
}
"""
        )


@unittest.skipUnless(HAS_RUST_C, "rustc + gcc/clang required")
class RustCFuzzRegressionTests(_RustFuzzRegressionMixin, unittest.TestCase):
    TARGET = "c"


@unittest.skipUnless(HAS_RUST_CPP, "rustc + g++/clang++ required")
class RustCppFuzzRegressionTests(_RustFuzzRegressionMixin, unittest.TestCase):
    TARGET = "cpp"


if __name__ == "__main__":
    unittest.main()
