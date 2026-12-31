"""Live differential tests for compiler-backed Rust -> C11 (`umig rust-c`) and C++17 (`umig rust-cpp`)."""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.routes.conformance import load_probe_cases
from compiler_pipeline.rust_c import RouteError, migrate
from compiler_pipeline.rust_c.cli import main as rust_c_main
from compiler_pipeline.rust_c.cli_cpp import main as rust_cpp_main
from universal_migrator.schemas import validate_against_schema
from universal_migrator.strangle_exec import execute_strangle_plan
from universal_migrator.strangle_plan import build_strangle_plan

HAS_RUST_C = bool(shutil.which("rustc") and (shutil.which("gcc") or shutil.which("clang")))
HAS_RUST_CPP = bool(shutil.which("rustc") and (shutil.which("g++") or shutil.which("clang++")))
_RUST_PROBES = load_probe_cases("rust")


def _run_diff_case(
    test_case: unittest.TestCase,
    source: str,
    target: str,
    extra_files: dict[str, str] | None = None,
) -> dict[str, object]:
    with TemporaryDirectory(prefix=f"umig-rust-test-{target}-") as tmp:
        root = Path(tmp)
        src = root / "main.rs"
        src.write_text(source, encoding="utf-8")
        for rel, content in (extra_files or {}).items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        out = root / "out"
        rep = migrate([src], out, target=target, build=True, compare=True, trusted=True)
        schema = "rust-c-v1" if target == "c" else "rust-cpp-v1"
        test_case.assertEqual(validate_against_schema(rep, schema), [])
        test_case.assertEqual(rep["status"], "tested-only")
        test_case.assertFalse(rep["proof"])
        test_case.assertTrue(rep["comparison"]["matched"])
        test_case.assertTrue((out / "report.json").is_file())
        test_case.assertTrue((out / "CMakeLists.txt").is_file())
        return rep


class _RustTargetTestMixin:
    """Shared dual-target test methods inherited by C and C++ TestCase subclasses."""

    TARGET: str = ""

    def _run_diff(self, source: str, extra_files: dict[str, str] | None = None) -> dict[str, object]:
        return _run_diff_case(self, source, self.TARGET, extra_files=extra_files)

    def test_shifts_and_products_of_small_integers(self):
        self._run_diff(r'''
fn shr8(a: i8, s: u32) -> i8 { a >> s }
fn shr16(a: i16, s: u32) -> i16 { a >> s }
fn mul16(a: i16, b: i16) -> i16 { a * b }
fn main() {
    let bytes: [i8; 6] = [-128, -127, -2, -1, 1, 127];
    let shorts: [i16; 6] = [-32768, -32767, -2, -1, 1, 32767];
    for s in 0..8u32 {
        for a in bytes { println!("{} {}", shr8(a, s), a.wrapping_shr(s + 8)); }
    }
    for s in 0..16u32 {
        for a in shorts { println!("{} {}", shr16(a, s), a.wrapping_shr(s + 16)); }
    }
    println!("{} {}", mul16(-1, -1), mul16(-181, 181));
    let x: u16 = 65535; let y: i16 = -32768; let z: i8 = -128;
    let (a, b): (i32, i64) = (-2147483648, -9223372036854775808);
    let (c, d) = (-128i8, -9223372036854775808i64);
    println!("{} {} {} {} {}", z, a, b, c, d);
    println!("{} {}", x.wrapping_mul(x), y.wrapping_mul(y));
    println!("{} {}", x.wrapping_pow(3), y.saturating_mul(y));
}
''')

    def test_integer_literals_take_the_type_their_use_gives_them(self):
        self._run_diff(r'''
fn half(x: i64) -> i64 { x / 2 }
fn pick(b: bool) -> u64 { if b { 3 } else { 4_000_000_000 } }
struct P { a: i64, b: u8 }
fn total(xs: &[i64]) -> i64 { let mut t = 0; for x in xs { t += x; } t }
fn main() {
    let big: i64 = 3_000_000_000;
    let mut s = 0;
    s += big;
    s += big;
    println!("{}", s);
    let mut i = 0;
    while i < big { i += 1_500_000_000; }
    println!("{}", i);
    let mut n = 1;
    for _ in 0..40 { n = n * 2; }
    println!("{}", half(n));
    let m = 2_000_000_000;
    println!("{}", half(m + m));
    let k = 5;
    let v: Vec<i64> = vec![k * 1_000_000_000, 7];
    println!("{} {}", v[0], total(&v));
    let q = 1 << 40;
    println!("{}", half(q));
    let p = P { a: 1 << 35, b: 200 };
    println!("{} {}", p.a * 2, p.b);
    println!("{}", (if big > 0 { -20 } else { -2147483648i64 }) * 1_000_000_000 % 7);
    let w: i64 = 0 >> 63;
    println!("{}", w + (1 << 33));
    println!("{}", pick(false) + 1);
    let a = 1; let b = 2;
    let c: i64 = a + 3_000_000_000;
    println!("{} {}", c, b);
    let z = big.max(1) + 2;
    println!("{}", z.pow(2) / 3);
    println!("{}", -5 / 2 * 3 + 7 % 4);
    let mut arr = [0; 3];
    arr[1] = big;
    println!("{}", arr[1] + arr[0]);
    println!("{}", (big as i32).wrapping_add(1));
    println!("{}", !0 & big);
    match big { 3_000_000_000 => println!("yes"), _ => println!("no") }
}
''')

    def test_trim_removes_every_unicode_space(self):
        self._run_diff(r'''
fn main() {
    for s in ["\u{a0} x y\u{3000}\n", "\u{2003}\u{85}", "é \t", "", "à"] {
        let t = String::from(s);
        println!("[{}] [{}] [{}]", t.trim(), t.trim_start(), t.trim_end());
    }
    println!("{}", String::from("abZ").to_uppercase());
}
''')

    def test_nul_characters_and_methods_on_statement_blocks(self):
        code = """
fn pick(a: i32) -> i32 {
    if a > 1 { 1 } else { 2 }.max(5);
    match a { 0 => 10, _ => 20 }.min(15)
}
fn main() {
    println!("{}", pick(3));
    let s = "a\\0b";
    println!("{} {}", s.len(), "x\\01y".len());
    println!("{}", s == "a\\0c");
    println!("[{}] a\\0z", s);
    let t = String::from("q\\0");
    println!("{}", t.len());
}
"""
        self._run_diff(code)

    def test_checked_wrapping_saturating_and_bitwise_intrinsics(self):
        code = """
fn main() {
    let a: u8 = 250;
    let b: u8 = 10;
    println!("{} {} {} {}", a.wrapping_add(b), b.wrapping_sub(a), a.saturating_add(b), b.saturating_sub(a));
    println!("{} {} {} {}", (1u8).leading_zeros(), (0u32).trailing_zeros(), (0xDEADBEEFu32).count_ones(), (0x12345678u32).swap_bytes());
    println!("{} {}", (1u8).rotate_left(3), (0x80u8).rotate_right(2));
    let f_nan: f64 = f64::NAN;
    let f_big: f64 = 1e30;
    let f_neg: f64 = -10.5;
    println!("{} {} {}", f_nan as i32, f_big as u8, f_neg as u32);
    println!("{}", (-7i32) / 3);
    println!("{}", (-7i32) % 3);
}
"""
        self._run_diff(code)

    def test_structs_impl_traits_enums_and_match(self):
        code = """
struct Point {
    x: i32,
    y: i32,
}
trait Metric {
    fn manhattan(&self) -> i32;
}
impl Point {
    fn new(x: i32, y: i32) -> Point {
        Point { x, y }
    }
    fn shift(&mut self, dx: i32, dy: i32) {
        self.x += dx;
        self.y += dy;
    }
}
impl Metric for Point {
    fn manhattan(&self) -> i32 {
        self.x.abs() + self.y.abs()
    }
}
enum Shape {
    Unit,
    Circle(i32),
    Rect { w: i32, h: i32 },
}
fn area(s: Shape) -> i32 {
    match s {
        Shape::Unit => 0,
        Shape::Circle(r) => r * r * 3,
        Shape::Rect { w, h } => w * h,
    }
}
fn classify(n: i32) -> i32 {
    match n {
        0 => 10,
        1 | 2 => 20,
        3..=5 => 30,
        _ => 40,
    }
}
fn main() {
    let mut p = Point::new(3, -4);
    println!("{}", p.manhattan());
    p.shift(2, 10);
    println!("{} {}", p.x, p.y);
    let q = Point { x: 9, ..p };
    println!("{} {}", q.x, q.y);
    println!("{} {} {}", area(Shape::Unit), area(Shape::Circle(4)), area(Shape::Rect { w: 5, h: 6 }));
    println!("{} {} {} {}", classify(0), classify(2), classify(4), classify(9));
}
"""
        self._run_diff(code)

    def test_collections_strings_option_result_and_loops(self):
        code = """
use std::collections::HashMap;

fn parse_sum(a: &str, b: &str) -> Result<i64, std::num::ParseIntError> {
    let x: i64 = a.parse::<i64>()?;
    let y: i64 = b.parse::<i64>()?;
    Ok(x + y)
}

fn main() {
    let mut v = vec![5i64, 1, 4, 2, 3];
    v.push(0);
    v.sort();
    v.reverse();
    let mut total: i64 = 0;
    for i in 0..v.len() {
        total += v[i];
    }
    println!("{} {}", v.len(), total);

    let s = String::from("  Hello, World!  ");
    println!("{} {} {}", s.trim(), s.trim().to_uppercase(), s.trim().contains("World"));

    let mut m: HashMap<String, i64> = HashMap::new();
    m.insert(String::from("k"), 42);
    println!("{} {}", m.get("k").copied().unwrap_or(-1), m.get("miss").copied().unwrap_or(-1));

    let opt: Option<i32> = Some(7);
    if let Some(val) = opt {
        println!("{}", val * 2);
    }

    let r = parse_sum("19", "23").unwrap();
    println!("{} {}", r, parse_sum("bad", "1").is_err());
    println!("{:x} {:b}", 255u32, 13u32);
}
"""
        self._run_diff(code)

    def test_multifile_mod(self):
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
        self._run_diff(main_src, extra_files={"math.rs": mod_src})

    def test_library_mode(self):
        with TemporaryDirectory(prefix=f"umig-rust-lib-{self.TARGET}-") as tmp:
            lib = Path(tmp) / "lib.rs"
            lib.write_text("pub fn triple(x: i32) -> i32 { x * 3 }\n", encoding="utf-8")
            out = Path(tmp) / f"out_{self.TARGET}"
            rep = migrate([lib], out, target=self.TARGET, build=True, compare=False)
            self.assertEqual(rep["status"], "compiled")
            self.assertFalse(rep["proof"])

    def test_cli_random_differential(self):
        if self.TARGET == "c":
            self.assertEqual(rust_c_main(["--target", "c", "--random", "0:5", "--trusted"]), 0)
        else:
            self.assertEqual(rust_cpp_main(["--random", "0:5", "--trusted"]), 0)

    def test_strangle_plan_and_exec_cargo(self):
        with TemporaryDirectory(prefix=f"umig-rust-strangle-{self.TARGET}-") as tmp:
            repo = Path(tmp) / "crate"
            (repo / "src").mkdir(parents=True)
            (repo / "Cargo.toml").write_text('[package]\nname = "demo"\nversion = "0.1.0"\nedition = "2021"\n', encoding="utf-8")
            (repo / "src/lib.rs").write_text("pub fn inc(x: i32) -> i32 { x + 1 }\n", encoding="utf-8")
            plan = build_strangle_plan(repo, target_language=self.TARGET)
            self.assertTrue(plan["steps"])
            self.assertIn(f"umig rust-{self.TARGET}", plan["steps"][0]["suggested_route"])
            out = Path(tmp) / f"out_{self.TARGET}"
            rep = execute_strangle_plan(repo, out, target_language=self.TARGET)
            self.assertEqual(rep["status"], "completed", rep)
            self.assertEqual(rep["steps"][0]["status"], "migrated")

    def test_endian_bytes_euclid_checked_float_nan_and_match_guards(self):
        code = """
fn classify_guarded(x: i32) -> i32 {
    match x {
        n if n < 0 => -1,
        n if n % 2 == 0 => 2,
        n if n > 100 => 100,
        _ => 1,
    }
}
fn main() {
    let le = (0x12345678u32).to_le_bytes();
    let be = (0x12345678u32).to_be_bytes();
    println!("{} {} {} {}", le[0], le[3], u32::from_le_bytes(le), u32::from_be_bytes(be));
    let bits = (3.5f64).to_bits();
    println!("{} {}", bits, f64::from_bits(bits));
    println!("{} {} {} {}", (-7i32).div_euclid(3), (-7i32).rem_euclid(3), (-7i32).div_euclid(-3), (-7i32).rem_euclid(-3));
    println!("{} {} {} {} {}", (-5i32).abs_diff(3), (-9i32).signum(), (16u32).is_power_of_two(), (13u32).next_power_of_two(), (32u32).ilog2());
    println!("{} {} {} {}", (2i32.checked_add(3)).unwrap(), (i32::MAX.checked_add(1)).is_none(), (10u8).saturating_pow(4), (-7i32).wrapping_abs());
    let nan = f64::NAN;
    println!("{} {} {} {} {}", nan.min(3.5), nan.max(3.5), nan.is_nan(), (-0.0f64).is_sign_negative(), (3.0f64).hypot(4.0));
    println!("{} {} {} {}", classify_guarded(-5), classify_guarded(4), classify_guarded(101), classify_guarded(7));

    let mut v = vec![10i64; 3];
    v.push(20);
    v.resize(5, 99);
    v.dedup();
    let mut popped: i64 = 0;
    while let Some(x) = v.pop() {
        popped += x;
    }
    println!("{} {}", v.len(), popped);

    let s = String::from("  alpha,beta,gamma  ");
    let parts: Vec<&str> = s.trim().split(",").collect();
    println!("{} {} {}", parts.len(), parts.join("-"), String::from("  hi  ").trim_start());
}
"""
        self._run_diff(code)

    def test_char_byte_literals_and_unseen_closure_parse(self):
        from compiler_pipeline.rust_c.parser import parse_rust

        inv_path = Path(__file__).resolve().parents[1] / "benchmarks" / "unseen" / "inv.rs"
        parse_rust(inv_path.read_text(encoding="utf-8"), str(inv_path))
        code = """
fn main() {
    let c: char = 'A';
    let b: u8 = b'Z';
    let nl: char = '\\n';
    println!("{} {} {}", c, b, nl == '\\n');
}
"""
        self._run_diff(code)

    def test_mut_ref_params_padded_hex_vec_mutation_and_for_ref_pat(self):
        code = """
#[derive(Clone)]
struct Item { val: u64, tag: i32 }

fn bump(a: &mut u64, b: &mut u64) {
    *a = a.wrapping_add(*b);
    *b = b.rotate_left(13) ^ *a;
}

fn fill_slice(out: &mut [u64], n: usize) {
    for i in 0..n {
        out[i] = (i as u64) * 3u64;
    }
}

fn main() {
    let mut x: u64 = 0x0001u64;
    let mut y: u64 = 0x002au64;
    bump(&mut x, &mut y);
    println!("x={:016x} y={:016X} d={:05}", x, y, 42);

    let mut buf = [0u8; 4];
    for i in 0..4 {
        buf[i] = (i as u8) + 10u8;
    }
    let mut sum: u64 = 0;
    for &b in &buf {
        sum += b as u64;
    }
    println!("sum={}", sum);

    let mut out = [0u64; 4];
    fill_slice(&mut out, 4);
    println!("out={} {}", out[1], out[3]);

    let mut items: Vec<Item> = Vec::new();
    items.push(Item { val: 7, tag: 1 });
    items.push(Item { val: 9, tag: 2 });
    println!("items={} {}", items.len(), items[1].val);
}
"""
        self._run_diff(code)

    def test_self_return_user_insert_and_early_return_in_loop(self):
        code = """
struct Bag {
    items: Vec<i64>,
}
impl Bag {
    fn new() -> Self {
        Bag { items: Vec::new() }
    }
    fn insert(&mut self, v: i64) {
        self.items.push(v);
    }
    fn has(&self, target: i64) -> bool {
        for &x in &self.items {
            if x == target {
                return true;
            }
        }
        false
    }
}
fn main() {
    let mut b = Bag::new();
    b.insert(10);
    b.insert(20);
    println!("{} {}", b.has(10), b.has(99));
}
"""
        self._run_diff(code)

    def test_string_comparisons_and_minmax(self):
        code = """
fn pick_str(label: &str) -> String {
    println!("eval:{}", label);
    String::from(label)
}

fn cmp_all(a: &str, b: &str) {
    println!("{} {} {} {} {} {}", a == b, a != b, a < b, a <= b, a > b, a >= b);
}

fn main() {
    cmp_all("alpha", "beta");
    cmp_all("beta", "alpha");
    cmp_all("ab", "abc");
    cmp_all("abc", "ab");
    cmp_all("same", "same");
    cmp_all("", "a");
    cmp_all("z", "é");
    cmp_all("α", "β");

    let s1 = String::from("pear");
    let s2 = String::from("apple");
    println!("{} {} {} {} {} {}", s1 == s2, s1 != s2, s1 < s2, s1 <= s2, s1 > s2, s1 >= s2);
    println!("{} {}", s1.as_str() < "zebra", s2.as_str() >= "apple");

    let a: &str = "cat";
    let b: &str = "car";
    println!("{} {} {} {}", a.min(b), a.max(b), b.min(a), b.max(a));
    println!("{} {} {} {}", "ab".min("abc"), "ab".max("abc"), "eq".min("eq"), "eq".max("eq"));
    println!("{} {}", s1.min(s2), String::from("foo").max(String::from("bar")));

    let m = pick_str("zebra").min(pick_str("ant"));
    let x = pick_str("ant").max(pick_str("zebra"));
    println!("{} {}", m, x);

    let joined = String::from("he") + "llo";
    println!("{} {}", joined.as_str() < "world", joined.min(String::from("help")));
}
"""
        self._run_diff(code)


def _make_probe_test(probe_path: Path):
    def _test(self):
        self._run_diff(probe_path.read_text(encoding="utf-8"))

    _test.__name__ = f"test_validation_probe_{probe_path.stem}"
    return _test


for _probe in _RUST_PROBES:
    setattr(_RustTargetTestMixin, f"test_validation_probe_{_probe.stem}", _make_probe_test(_probe))


@unittest.skipUnless(HAS_RUST_C, "requires rustc and gcc/clang")
class RustCTargetTests(_RustTargetTestMixin, unittest.TestCase):
    TARGET = "c"


@unittest.skipUnless(HAS_RUST_CPP, "requires rustc and g++/clang++")
class RustCppTargetTests(_RustTargetTestMixin, unittest.TestCase):
    TARGET = "cpp"


@unittest.skipUnless(HAS_RUST_C or HAS_RUST_CPP, "requires rustc and gcc/g++")
class RustCRouteTests(unittest.TestCase):
    def test_validation_probes_available(self):
        self.assertGreaterEqual(len(_RUST_PROBES), 3)

    def test_negative_source_error_contract(self):
        with TemporaryDirectory(prefix="umig-rust-neg-src-") as tmp:
            root = Path(tmp)
            bad = root / "bad.rs"
            bad.write_text("fn main() { let x: i32 = \"oops\"; }\n", encoding="utf-8")
            out_bad = root / "out_bad"
            with self.assertRaises(RouteError):
                migrate([bad], out_bad, target="c", build=True)
            rep_bad = json.loads((out_bad / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep_bad["status"], "source_error")

    def test_negative_source_error_contract_with_compare(self):
        with TemporaryDirectory(prefix="umig-rust-neg-src-cmp-") as tmp:
            root = Path(tmp)
            bad = root / "bad.rs"
            bad.write_text("fn main() { let x: i32 = \"oops\"; }\n", encoding="utf-8")
            out_bad = root / "out_bad"
            with self.assertRaises(RouteError):
                migrate([bad], out_bad, target="c", build=True, compare=True, trusted=True)
            rep_bad = json.loads((out_bad / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep_bad["status"], "source_error")

    def test_negative_unsafe_rejected_with_file_line(self):
        with TemporaryDirectory(prefix="umig-rust-neg-unsafe-") as tmp:
            root = Path(tmp)
            uns = root / "uns.rs"
            uns.write_text("fn main() {\n    unsafe { }\n}\n", encoding="utf-8")
            out_uns = root / "out_uns"
            with self.assertRaises(RouteError) as ctx:
                migrate([uns], out_uns, target="cpp", build=True)
            self.assertIn(":2:", str(ctx.exception))
            self.assertIn("unsafe", str(ctx.exception))

    def test_negative_unmapped_stdlib_trap_exits_70(self):
        with TemporaryDirectory(prefix="umig-rust-neg-trap-") as tmp:
            root = Path(tmp)
            trp = root / "trp.rs"
            trp.write_text('fn main() { let _ = std::env::var("HOME"); }\n', encoding="utf-8")
            out_trp = root / "out_trp"
            rep_trp = migrate([trp], out_trp, target="cpp", build=True, compare=False)
            self.assertIn("std::env::var", rep_trp["traps"])
            if HAS_RUST_CPP:
                exe = root / "trap_bin.exe"
                subprocess.run(
                    ["g++", "-std=c++17", "-O0", f"-I{out_trp / 'include'}", str(out_trp / "src/migrated.cpp"), "-o", str(exe)],
                    check=True, capture_output=True, timeout=60,
                )
                proc = subprocess.run([str(exe)], capture_output=True, text=True, timeout=15)
                self.assertEqual(proc.returncode, 70)

    @unittest.skipUnless(HAS_RUST_CPP, "requires rustc and g++/clang++")
    def test_cpp_as_bytes_slice_sort_by_key_and_result_vec(self):
        code = """
#[derive(Clone)]
struct Pair { key: i32, weight: u64 }

fn scan_digits(s: &str) -> Result<Vec<i64>, String> {
    let bytes = s.as_bytes();
    let mut i: usize = 0;
    let mut out = Vec::new();
    while i < bytes.len() {
        if bytes[i].is_ascii_digit() {
            let start = i;
            while i < bytes.len() && bytes[i].is_ascii_digit() {
                i += 1;
            }
            let text = std::str::from_utf8(&bytes[start..i]).unwrap();
            let n: i64 = text.parse().map_err(|_| "bad int".to_string())?;
            out.push(n);
        } else {
            i += 1;
        }
    }
    Ok(out)
}

fn main() {
    let nums = scan_digits("a12 b345 c6").unwrap();
    println!("n={} sum={}", nums.len(), nums[0] + nums[1] + nums[2]);
    let mut ps = Vec::new();
    ps.push(Pair { key: 2, weight: 30 });
    ps.push(Pair { key: 1, weight: 10 });
    ps.push(Pair { key: 3, weight: 10 });
    ps.sort_by_key(|p| (p.weight, p.key));
    println!("first={} second={}", ps[0].key, ps[1].key);
}
"""
        _run_diff_case(self, code, "cpp")

    @unittest.skipUnless(HAS_RUST_CPP, "requires g++")
    def test_cpp_unmapped_method_traps_compile_and_exit_70(self):
        code = """
fn main() {
    let s = "\\u{00a0}ab\\u{00a0}";
    println!("{} {}", s.len(), (2.5_f64).round_ties_even());
}
"""
        with TemporaryDirectory(prefix="umig-rust-cpp-trap-") as tmp:
            root = Path(tmp)
            src = root / "main.rs"
            src.write_text(code, encoding="utf-8")
            out = root / "out"
            rep = migrate([src], out, target="cpp", build=True, compare=False)
            self.assertIn("method:round_ties_even", rep["traps"])
            exe = out / "build" / ("migrated.exe" if (out / "build" / "migrated.exe").is_file() else "migrated")
            if not exe.is_file():
                # Build with g++ directly if cmake/ninja wasn't invoked by migrate(build=True).
                cxx = shutil.which("g++") or shutil.which("clang++")
                exe = root / "prog.exe"
                subprocess.run([cxx, "-std=c++17", "-O0", f"-I{out / 'include'}", str(out / "src" / "migrated.cpp"), "-o", str(exe)], check=True)
            res = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
            self.assertEqual(res.returncode, 70)
            self.assertIn("umig trap", res.stderr)


if __name__ == "__main__":
    unittest.main()
