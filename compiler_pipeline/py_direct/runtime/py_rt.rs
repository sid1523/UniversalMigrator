#![forbid(unsafe_code)]
#![allow(
    dead_code,
    unused_imports,
    unused_variables,
    unused_mut,
    unused_parens,
    non_snake_case,
    non_camel_case_types,
    unreachable_code,
    unreachable_patterns,
    clippy::all
)]

use std::cell::{Cell, RefCell};
use std::collections::{BTreeMap, VecDeque};
use std::io::{self, Read, Write};
use std::rc::Rc;

// ---- control flow & globals ----

#[derive(Clone, Debug)]
enum PyFlow<T> {
    Done,
    Return(T),
    Break,
    Continue,
}

thread_local! {
    static PY_OUT: RefCell<Vec<u8>> = RefCell::new(Vec::new());
    static PY_NEXT_ID: Cell<i64> = Cell::new(1);
    static PY_INPUT_BUF: RefCell<Option<String>> = RefCell::new(None);
}

fn py_next_obj_id() -> i64 {
    PY_NEXT_ID.with(|c| {
        let id = c.get();
        c.set(id.wrapping_add(1));
        if id == -1 { -2 } else { id }
    })
}

fn py_flush() {
    PY_OUT.with(|buf| {
        let mut b = buf.borrow_mut();
        if !b.is_empty() {
            let mut out = io::stdout().lock();
            let _ = out.write_all(&b);
            let _ = out.flush();
            b.clear();
        }
    });
}

fn py_put(text: &str) {
    let flush_now = PY_OUT.with(|buf| {
        let mut b = buf.borrow_mut();
        b.extend_from_slice(text.as_bytes());
        b.len() > 65536
    });
    if flush_now {
        py_flush();
    }
}

fn py_trap(why: &str) -> ! {
    py_flush();
    let _ = writeln!(io::stderr(), "migrated program stopped: {}", why);
    std::process::exit(70);
}

// ---- exceptions ----

#[derive(Clone, Debug)]
struct PyErr {
    kind: &'static str,
    msg: String,
    code: i32,
}

impl PyErr {
    fn new(kind: &'static str, msg: impl Into<String>) -> Self {
        Self { kind, msg: msg.into(), code: 1 }
    }
    fn exit_code(code: i32) -> Self {
        Self { kind: "SystemExit", msg: String::new(), code }
    }
    fn exit_msg(msg: String) -> Self {
        Self { kind: "SystemExit", msg, code: 1 }
    }
    fn is(&self, target: &str) -> bool {
        py_err_is(self.kind, target)
    }
    fn str_val(&self) -> String {
        self.msg.clone()
    }
    fn repr_val(&self) -> String {
        if self.msg.is_empty() {
            format!("{}()", self.kind)
        } else if self.is("KeyError") {
            format!("{}({})", self.kind, self.msg)
        } else {
            format!("{}({})", self.kind, py_text_repr(&self.msg))
        }
    }
}

impl PyEq for PyErr {
    fn py_eq(&self, other: &Self) -> Result<bool, PyErr> {
        Ok(self.kind == other.kind && self.msg == other.msg && self.code == other.code)
    }
}

impl PyHash for PyErr {
    fn py_hash(&self) -> Result<i64, PyErr> {
        let mut h = py_fnv1a_bytes(self.kind.as_bytes());
        h = (h as u64).wrapping_mul(1000003).wrapping_add(py_fnv1a_bytes(self.msg.as_bytes()) as u64) as i64;
        Ok(py_fix_hash(h))
    }
}

impl PyRepr for PyErr {
    fn py_repr(&self) -> Result<String, PyErr> {
        Ok(self.repr_val())
    }
}

impl PyStr for PyErr {
    fn py_str(&self) -> Result<String, PyErr> {
        Ok(self.str_val())
    }
}

impl PyTruth for PyErr {
    fn py_truth(&self) -> Result<bool, PyErr> {
        Ok(true)
    }
}

fn py_error_message(e: &PyErr) -> String {
    e.msg.clone()
}

fn py_error_str(e: &PyErr) -> String {
    e.str_val()
}

fn py_error_repr(e: &PyErr) -> String {
    e.repr_val()
}

fn py_set_message(e: &mut PyErr, text: String) {
    e.msg = text;
}

fn py_class_name_err(e: &PyErr) -> String {
    e.kind.to_string()
}

fn py_sys_exit(code: i64) -> Result<(), PyErr> {
    let byte = (code as u8) as i32;
    Err(PyErr::exit_code(byte))
}

fn py_sys_exit_message(text: String) -> Result<(), PyErr> {
    Err(PyErr::exit_msg(text))
}

fn py_run<F: FnOnce() -> Result<(), PyErr>>(main_fn: F) {
    let exit_code = match main_fn() {
        Ok(()) => 0,
        Err(err) => {
            py_flush();
            if err.is("SystemExit") {
                if !err.msg.is_empty() {
                    let _ = writeln!(io::stderr(), "{}", err.msg);
                }
                err.code
            } else {
                let text = err.str_val();
                if text.is_empty() {
                    let _ = writeln!(io::stderr(), "Traceback (most recent call last):\n{}", err.kind);
                } else {
                    let _ = writeln!(io::stderr(), "Traceback (most recent call last):\n{}: {}", err.kind, text);
                }
                1
            }
        }
    };
    py_flush();
    std::process::exit(exit_code);
}

fn py_bound<T: Clone>(slot: &Option<T>, name: &str) -> Result<T, PyErr> {
    match slot {
        Some(v) => Ok(v.clone()),
        None => Err(PyErr::new(
            "UnboundLocalError",
            format!("cannot access local variable '{}' where it is not associated with a value", name),
        )),
    }
}

fn py_unwrap<T>(opt: Option<T>) -> T {
    match opt {
        Some(v) => v,
        None => py_trap("None was used as a value"),
    }
}

fn py_or_else<T>(opt: Option<T>, other: T) -> T {
    match opt {
        Some(v) => v,
        None => other,
    }
}

fn py_is_some<T>(opt: &Option<T>) -> bool {
    opt.is_some()
}

// ---- mutable cells ----

type PyCell<T> = Rc<RefCell<T>>;

fn py_cell<T>(val: T) -> PyCell<T> {
    Rc::new(RefCell::new(val))
}

// ---- io & sys ----

fn py_print(parts: &[String]) {
    let mut s = parts.join(" ");
    s.push('\n');
    py_put(&s);
}

fn py_print_with(parts: &[String], sep: &str, end: &str, error: bool) {
    let mut text = parts.join(sep);
    text.push_str(end);
    if error {
        let _ = io::stderr().write_all(text.as_bytes());
    } else {
        py_put(&text);
    }
}

fn py_print_all<T: PyStr + 'static>(items: PyIter<T>, sep: &str, end: &str, error: bool) -> Result<(), PyErr> {
    let mut parts: Vec<String> = Vec::new();
    while let Some(step) = items.py_next_raw() {
        parts.push(step?.py_str()?);
    }
    py_print_with(&parts, sep, end, error);
    Ok(())
}

fn py_write(text: &str, error: bool) -> i64 {
    if error {
        let _ = io::stderr().write_all(text.as_bytes());
    } else {
        py_put(text);
    }
    text.chars().count() as i64
}

fn py_argv() -> PyList<String> {
    PyList::from_vec(std::env::args().collect())
}

fn py_input(prompt: &str) -> Result<String, PyErr> {
    py_put(prompt);
    py_flush();
    PY_INPUT_BUF.with(|cell| {
        let mut opt = cell.borrow_mut();
        if opt.is_none() {
            let mut s = String::new();
            let _ = io::stdin().read_to_string(&mut s);
            *opt = Some(s.replace("\r\n", "\n"));
        }
        let buf = opt.as_mut().unwrap();
        if buf.is_empty() {
            return Err(PyErr::new("EOFError", "EOF when reading a line"));
        }
        if let Some(idx) = buf.find('\n') {
            let line = buf[..idx].to_string();
            buf.drain(..=idx);
            Ok(line)
        } else {
            let line = buf.clone();
            buf.clear();
            Ok(line)
        }
    })
}

// ---- core Python value traits ----

trait PyEq {
    fn py_eq(&self, other: &Self) -> Result<bool, PyErr>;
    fn py_item_eq(&self, other: &Self) -> Result<bool, PyErr> {
        self.py_eq(other)
    }
}

trait PyOrd: PyEq {
    fn py_lt(&self, other: &Self) -> Result<bool, PyErr>;
    fn py_le(&self, other: &Self) -> Result<bool, PyErr> {
        Ok(self.py_lt(other)? || self.py_eq(other)?)
    }
    fn py_gt(&self, other: &Self) -> Result<bool, PyErr> {
        other.py_lt(self)
    }
    fn py_ge(&self, other: &Self) -> Result<bool, PyErr> {
        Ok(other.py_lt(self)? || self.py_eq(other)?)
    }
}

trait PyHash {
    fn py_hash(&self) -> Result<i64, PyErr>;
}

trait PyRepr {
    fn py_repr(&self) -> Result<String, PyErr>;
    fn py_as_i64(&self) -> Option<i64> {
        None
    }
}

trait PyStr: PyRepr {
    fn py_str(&self) -> Result<String, PyErr> {
        self.py_repr()
    }
}

trait PyTruth {
    fn py_truth(&self) -> Result<bool, PyErr>;
}

trait PyLen {
    fn py_len(&self) -> i64;
}

trait PyIntoIter<T> {
    fn py_into_iter(&self) -> PyIter<T>;
}

trait PyCounterZero: Sized {
    fn py_counter_zero() -> Option<Self> {
        None
    }
}

impl PyCounterZero for i64 {
    fn py_counter_zero() -> Option<Self> {
        Some(0)
    }
}
impl PyCounterZero for f64 {}
impl PyCounterZero for bool {}
impl PyCounterZero for PyNum {}
impl PyCounterZero for String {}
impl PyCounterZero for PyBytes {}
impl PyCounterZero for () {}
impl<T> PyCounterZero for Option<T> {}
impl<T> PyCounterZero for PyList<T> {}
impl<T> PyCounterZero for PyDeque<T> {}
impl<T> PyCounterZero for PySet<T> {}
impl<K, V> PyCounterZero for PyDict<K, V> {}
impl<T> PyCounterZero for PyVTuple<T> {}
impl<T> PyCounterZero for PyIter<T> {}
impl<T: ?Sized> PyCounterZero for Rc<T> {}

fn py_fix_hash(h: i64) -> i64 {
    if h == -1 { -2 } else { h }
}

fn py_fnv1a_bytes(bytes: &[u8]) -> i64 {
    let mut h: u64 = 14695981039346656037;
    for &b in bytes {
        h = (h ^ (b as u64)).wrapping_mul(1099511628211);
    }
    py_fix_hash(h as i64)
}

fn py_eq<T: PyEq>(a: &T, b: &T) -> Result<bool, PyErr> {
    a.py_eq(b)
}
fn py_item_eq<T: PyEq>(a: &T, b: &T) -> Result<bool, PyErr> {
    a.py_item_eq(b)
}
fn py_lt<T: PyOrd>(a: &T, b: &T) -> Result<bool, PyErr> {
    a.py_lt(b)
}
fn py_le<T: PyOrd>(a: &T, b: &T) -> Result<bool, PyErr> {
    a.py_le(b)
}
fn py_gt<T: PyOrd>(a: &T, b: &T) -> Result<bool, PyErr> {
    a.py_gt(b)
}
fn py_ge<T: PyOrd>(a: &T, b: &T) -> Result<bool, PyErr> {
    a.py_ge(b)
}
fn py_hash<T: PyHash>(x: &T) -> Result<i64, PyErr> {
    x.py_hash()
}
fn py_repr<T: PyRepr>(x: &T) -> Result<String, PyErr> {
    x.py_repr()
}
fn py_str<T: PyStr>(x: &T) -> Result<String, PyErr> {
    x.py_str()
}
fn py_truth<T: PyTruth>(x: &T) -> Result<bool, PyErr> {
    x.py_truth()
}
fn py_len<T: PyLen>(x: &T) -> i64 {
    x.py_len()
}
fn py_always<T>(_x: &T) -> bool {
    true
}

// ---- primitive trait impls ----

impl PyEq for () {
    fn py_eq(&self, _other: &Self) -> Result<bool, PyErr> { Ok(true) }
}
impl PyOrd for () {
    fn py_lt(&self, _other: &Self) -> Result<bool, PyErr> { Ok(false) }
}
impl PyHash for () {
    fn py_hash(&self) -> Result<i64, PyErr> { Ok(0) }
}
impl PyRepr for () {
    fn py_repr(&self) -> Result<String, PyErr> { Ok("None".to_string()) }
}
impl PyStr for () {}
impl PyTruth for () {
    fn py_truth(&self) -> Result<bool, PyErr> { Ok(false) }
}

impl PyEq for bool {
    fn py_eq(&self, other: &Self) -> Result<bool, PyErr> { Ok(self == other) }
}
impl PyOrd for bool {
    fn py_lt(&self, other: &Self) -> Result<bool, PyErr> { Ok(!*self && *other) }
}
impl PyHash for bool {
    fn py_hash(&self) -> Result<i64, PyErr> { Ok(if *self { 1 } else { 0 }) }
}
impl PyRepr for bool {
    fn py_repr(&self) -> Result<String, PyErr> { Ok(if *self { "True" } else { "False" }.to_string()) }
}
impl PyStr for bool {}
impl PyTruth for bool {
    fn py_truth(&self) -> Result<bool, PyErr> { Ok(*self) }
}

impl PyEq for i64 {
    fn py_eq(&self, other: &Self) -> Result<bool, PyErr> { Ok(self == other) }
}
impl PyOrd for i64 {
    fn py_lt(&self, other: &Self) -> Result<bool, PyErr> { Ok(self < other) }
}
impl PyHash for i64 {
    fn py_hash(&self) -> Result<i64, PyErr> { Ok(py_fix_hash(*self)) }
}
impl PyRepr for i64 {
    fn py_repr(&self) -> Result<String, PyErr> { Ok(self.to_string()) }
    fn py_as_i64(&self) -> Option<i64> { Some(*self) }
}
impl PyStr for i64 {}
impl PyTruth for i64 {
    fn py_truth(&self) -> Result<bool, PyErr> { Ok(*self != 0) }
}

impl PyEq for f64 {
    fn py_eq(&self, other: &Self) -> Result<bool, PyErr> { Ok(*self == *other) }
    fn py_item_eq(&self, other: &Self) -> Result<bool, PyErr> {
        Ok(*self == *other || (self.is_nan() && other.is_nan()))
    }
}
impl PyOrd for f64 {
    fn py_lt(&self, other: &Self) -> Result<bool, PyErr> { Ok(*self < *other) }
}
impl PyHash for f64 {
    fn py_hash(&self) -> Result<i64, PyErr> {
        if self.is_nan() {
            return Ok(0);
        }
        if self.is_finite() && self.fract() == 0.0 && *self >= (i64::MIN as f64) && *self < (i64::MAX as f64) {
            return Ok(py_fix_hash(*self as i64));
        }
        let bits = if *self == 0.0 { 0u64 } else { self.to_bits() };
        Ok(py_fix_hash(bits as i64))
    }
}
impl PyRepr for f64 {
    fn py_repr(&self) -> Result<String, PyErr> { Ok(py_float_repr(*self)) }
}
impl PyStr for f64 {}
impl PyTruth for f64 {
    fn py_truth(&self) -> Result<bool, PyErr> { Ok(*self != 0.0) }
}

impl PyEq for String {
    fn py_eq(&self, other: &Self) -> Result<bool, PyErr> { Ok(self == other) }
}
impl PyOrd for String {
    fn py_lt(&self, other: &Self) -> Result<bool, PyErr> { Ok(self < other) }
}
impl PyHash for String {
    fn py_hash(&self) -> Result<i64, PyErr> { Ok(py_fnv1a_bytes(self.as_bytes())) }
}
impl PyRepr for String {
    fn py_repr(&self) -> Result<String, PyErr> { Ok(py_text_repr(self)) }
}
impl PyStr for String {
    fn py_str(&self) -> Result<String, PyErr> { Ok(self.clone()) }
}
impl PyTruth for String {
    fn py_truth(&self) -> Result<bool, PyErr> { Ok(!self.is_empty()) }
}
impl PyLen for String {
    fn py_len(&self) -> i64 { self.chars().count() as i64 }
}
impl PyIntoIter<String> for String {
    fn py_into_iter(&self) -> PyIter<String> {
        let chars: Vec<String> = self.chars().map(|c| c.to_string()).collect();
        PyIter::from_vec(chars)
    }
}

impl<T: PyEq> PyEq for Option<T> {
    fn py_eq(&self, other: &Self) -> Result<bool, PyErr> {
        match (self, other) {
            (None, None) => Ok(true),
            (Some(a), Some(b)) => a.py_eq(b),
            _ => Ok(false),
        }
    }
    fn py_item_eq(&self, other: &Self) -> Result<bool, PyErr> {
        match (self, other) {
            (None, None) => Ok(true),
            (Some(a), Some(b)) => a.py_item_eq(b),
            _ => Ok(false),
        }
    }
}
impl<T: PyHash> PyHash for Option<T> {
    fn py_hash(&self) -> Result<i64, PyErr> {
        match self {
            None => Ok(0),
            Some(v) => v.py_hash(),
        }
    }
}
impl<T: PyRepr> PyRepr for Option<T> {
    fn py_repr(&self) -> Result<String, PyErr> {
        match self {
            None => Ok("None".to_string()),
            Some(v) => v.py_repr(),
        }
    }
}
impl<T: PyStr> PyStr for Option<T> {
    fn py_str(&self) -> Result<String, PyErr> {
        match self {
            None => Ok("None".to_string()),
            Some(v) => v.py_str(),
        }
    }
}
impl<T: PyTruth> PyTruth for Option<T> {
    fn py_truth(&self) -> Result<bool, PyErr> {
        match self {
            None => Ok(false),
            Some(v) => v.py_truth(),
        }
    }
}

// ---- PyNum (int or float union) ----

#[derive(Clone, Copy, Debug)]
enum PyNum {
    Int(i64),
    Float(f64),
}

fn py_cmp_int_float(i: i64, f: f64) -> std::cmp::Ordering {
    if f.is_nan() {
        return std::cmp::Ordering::Equal; // never used for lt/gt
    }
    if f.is_infinite() {
        return if f > 0.0 { std::cmp::Ordering::Less } else { std::cmp::Ordering::Greater };
    }
    let f_trunc = f.trunc();
    // Exact comparison using i128 when in range
    const TWO_POW_63: f64 = 9223372036854775808.0;
    if f < -TWO_POW_63 {
        return std::cmp::Ordering::Greater;
    }
    if f >= TWO_POW_63 {
        return std::cmp::Ordering::Less;
    }
    let fi = f_trunc as i64;
    match i.cmp(&fi) {
        std::cmp::Ordering::Equal => {
            let frac = f.fract();
            if frac > 0.0 {
                std::cmp::Ordering::Less
            } else if frac < 0.0 {
                std::cmp::Ordering::Greater
            } else {
                std::cmp::Ordering::Equal
            }
        }
        ord => ord,
    }
}

impl PyEq for PyNum {
    fn py_eq(&self, other: &Self) -> Result<bool, PyErr> {
        Ok(match (*self, *other) {
            (PyNum::Int(a), PyNum::Int(b)) => a == b,
            (PyNum::Float(a), PyNum::Float(b)) => a == b,
            (PyNum::Int(a), PyNum::Float(b)) => !b.is_nan() && py_cmp_int_float(a, b) == std::cmp::Ordering::Equal,
            (PyNum::Float(a), PyNum::Int(b)) => !a.is_nan() && py_cmp_int_float(b, a) == std::cmp::Ordering::Equal,
        })
    }
    fn py_item_eq(&self, other: &Self) -> Result<bool, PyErr> {
        match (*self, *other) {
            (PyNum::Float(a), PyNum::Float(b)) if a.is_nan() && b.is_nan() => Ok(true),
            _ => self.py_eq(other),
        }
    }
}
impl PyOrd for PyNum {
    fn py_lt(&self, other: &Self) -> Result<bool, PyErr> {
        Ok(match (*self, *other) {
            (PyNum::Int(a), PyNum::Int(b)) => a < b,
            (PyNum::Float(a), PyNum::Float(b)) => a < b,
            (PyNum::Int(a), PyNum::Float(b)) => !b.is_nan() && py_cmp_int_float(a, b) == std::cmp::Ordering::Less,
            (PyNum::Float(a), PyNum::Int(b)) => !a.is_nan() && py_cmp_int_float(b, a) == std::cmp::Ordering::Greater,
        })
    }
}
impl PyHash for PyNum {
    fn py_hash(&self) -> Result<i64, PyErr> {
        match *self {
            PyNum::Int(i) => i.py_hash(),
            PyNum::Float(f) => f.py_hash(),
        }
    }
}
impl PyRepr for PyNum {
    fn py_repr(&self) -> Result<String, PyErr> {
        match *self {
            PyNum::Int(i) => i.py_repr(),
            PyNum::Float(f) => f.py_repr(),
        }
    }
}
impl PyStr for PyNum {}
impl PyTruth for PyNum {
    fn py_truth(&self) -> Result<bool, PyErr> {
        Ok(match *self {
            PyNum::Int(i) => i != 0,
            PyNum::Float(f) => f != 0.0,
        })
    }
}

fn py_int_as_float(x: i64) -> f64 { x as f64 }
fn py_int_as_num(x: i64) -> PyNum { PyNum::Int(x) }
fn py_float_as_num(x: f64) -> PyNum { PyNum::Float(x) }
fn py_bool_as_int(x: bool) -> i64 { if x { 1 } else { 0 } }
fn py_bool_as_float(x: bool) -> f64 { if x { 1.0 } else { 0.0 } }
fn py_bool_as_num(x: bool) -> PyNum { PyNum::Int(if x { 1 } else { 0 }) }
fn py_num_as_int(x: PyNum) -> i64 {
    match x {
        PyNum::Int(i) => i,
        PyNum::Float(_) => py_trap("a float was used as an int"),
    }
}
fn py_num_as_float(x: PyNum) -> f64 {
    match x {
        PyNum::Int(i) => i as f64,
        PyNum::Float(f) => f,
    }
}
fn py_num_as_num(x: PyNum) -> PyNum { x }

fn py_int_add(a: i64, b: i64) -> i64 {
    a.checked_add(b).unwrap_or_else(|| py_trap("integer overflow"))
}
fn py_int_sub(a: i64, b: i64) -> i64 {
    a.checked_sub(b).unwrap_or_else(|| py_trap("integer overflow"))
}
fn py_int_mul(a: i64, b: i64) -> i64 {
    a.checked_mul(b).unwrap_or_else(|| py_trap("integer overflow"))
}
fn py_int_neg(a: i64) -> i64 {
    a.checked_neg().unwrap_or_else(|| py_trap("integer overflow"))
}
fn py_int_abs(a: i64) -> i64 {
    a.checked_abs().unwrap_or_else(|| py_trap("integer overflow"))
}
fn py_int_and(a: i64, b: i64) -> i64 { a & b }
fn py_int_or(a: i64, b: i64) -> i64 { a | b }
fn py_int_xor(a: i64, b: i64) -> i64 { a ^ b }
fn py_int_invert(a: i64) -> i64 { !a }
fn py_bool_and(a: bool, b: bool) -> bool { a && b }
fn py_bool_or(a: bool, b: bool) -> bool { a || b }
fn py_bool_xor(a: bool, b: bool) -> bool { a != b }

fn py_int_floordiv(a: i64, b: i64) -> Result<i64, PyErr> {
    if b == 0 {
        return Err(PyErr::new("ZeroDivisionError", "integer division or modulo by zero"));
    }
    if a == i64::MIN && b == -1 {
        py_trap("integer overflow");
    }
    let q = a / b;
    let r = a % b;
    Ok(if r != 0 && (a < 0) != (b < 0) { q - 1 } else { q })
}
fn py_int_mod(a: i64, b: i64) -> Result<i64, PyErr> {
    if b == 0 {
        return Err(PyErr::new("ZeroDivisionError", "integer modulo by zero"));
    }
    if a == i64::MIN && b == -1 {
        return Ok(0);
    }
    let r = a % b;
    Ok(if r != 0 && (r < 0) != (b < 0) { r + b } else { r })
}
fn py_int_truediv(a: i64, b: i64) -> Result<f64, PyErr> {
    if b == 0 {
        return Err(PyErr::new("ZeroDivisionError", "division by zero"));
    }
    const LIMIT: i64 = 9007199254740992;
    if a > LIMIT || a < -LIMIT || b > LIMIT || b < -LIMIT {
        py_trap("division of ints beyond 2**53");
    }
    Ok((a as f64) / (b as f64))
}
fn py_int_pow(mut a: i64, mut b: i64) -> i64 {
    if b < 0 {
        py_trap("a negative exponent makes a float");
    }
    if b == 0 {
        return 1;
    }
    if a == 1 {
        return 1;
    }
    if a == -1 {
        return if (b & 1) == 0 { 1 } else { -1 };
    }
    if a == 0 {
        return 0;
    }
    let mut res: i64 = 1;
    loop {
        if (b & 1) != 0 {
            res = res.checked_mul(a).unwrap_or_else(|| py_trap("integer overflow"));
        }
        b >>= 1;
        if b == 0 {
            break;
        }
        a = a.checked_mul(a).unwrap_or_else(|| py_trap("integer overflow"));
    }
    res
}
fn py_int_lshift(a: i64, b: i64) -> Result<i64, PyErr> {
    if b < 0 {
        return Err(PyErr::new("ValueError", "negative shift count"));
    }
    if a == 0 {
        return Ok(0);
    }
    if b >= 64 {
        py_trap("integer overflow");
    }
    let wide = (a as i128) << (b as u32);
    Ok(i64::try_from(wide).unwrap_or_else(|_| py_trap("integer overflow")))
}
fn py_int_rshift(a: i64, b: i64) -> Result<i64, PyErr> {
    if b < 0 {
        return Err(PyErr::new("ValueError", "negative shift count"));
    }
    if b >= 63 {
        return Ok(if a < 0 { -1 } else { 0 });
    }
    Ok(a >> (b as u32))
}
fn py_pow_mod(a: i64, b: i64, m: i64) -> Result<i64, PyErr> {
    if b < 0 {
        py_trap("a modular inverse");
    }
    if m == 0 {
        return Err(PyErr::new("ValueError", "pow() 3rd argument cannot be 0"));
    }
    let m128 = m as i128;
    let mod128 = |x: i128| -> i128 {
        let r = x % m128;
        if r != 0 && (r < 0) != (m128 < 0) { r + m128 } else { r }
    };
    let mut r: i128 = 1;
    let mut base: i128 = mod128(a as i128);
    let mut exp = b;
    while exp > 0 {
        if (exp & 1) != 0 {
            r = mod128(r * base);
        }
        exp >>= 1;
        if exp > 0 {
            base = mod128(base * base);
        }
    }
    Ok(mod128(r) as i64)
}

fn py_float_add(a: f64, b: f64) -> f64 { a + b }
fn py_float_sub(a: f64, b: f64) -> f64 { a - b }
fn py_float_mul(a: f64, b: f64) -> f64 { a * b }
fn py_float_neg(a: f64) -> f64 { -a }
fn py_float_abs(a: f64) -> f64 { a.abs() }
fn py_float_truediv(a: f64, b: f64) -> Result<f64, PyErr> {
    if b == 0.0 {
        return Err(PyErr::new("ZeroDivisionError", "float division by zero"));
    }
    Ok(a / b)
}
fn py_float_mod(a: f64, b: f64) -> Result<f64, PyErr> {
    if b == 0.0 {
        return Err(PyErr::new("ZeroDivisionError", "float modulo by zero"));
    }
    let mut r = a % b;
    if r != 0.0 {
        if (b < 0.0) != (r < 0.0) {
            r += b;
        }
    } else {
        r = if b < 0.0 { -0.0 } else { 0.0 };
    }
    Ok(r)
}
fn py_float_floordiv(a: f64, b: f64) -> Result<f64, PyErr> {
    if b == 0.0 {
        return Err(PyErr::new("ZeroDivisionError", "float floor division by zero"));
    }
    let r = a % b;
    let mut d = (a - r) / b;
    if r != 0.0 && (b < 0.0) != (r < 0.0) {
        d -= 1.0;
    }
    if d == 0.0 {
        let q = a / b;
        return Ok(if q < 0.0 || q.is_sign_negative() { -0.0 } else { 0.0 });
    }
    let f = d.floor();
    Ok(if d - f > 0.5 { f + 1.0 } else { f })
}
fn py_float_pow(a: f64, b: f64) -> Result<f64, PyErr> {
    if a == 0.0 && b < 0.0 {
        return Err(PyErr::new("ZeroDivisionError", "0.0 cannot be raised to a negative power"));
    }
    if a < 0.0 && a.is_finite() && b.is_finite() && b.fract() != 0.0 {
        py_trap("a complex result");
    }
    if a == 1.0 || (a == -1.0 && b.is_infinite()) {
        return Ok(1.0);
    }
    let r = a.powf(b);
    if !r.is_finite() && a.is_finite() && b.is_finite() {
        return Err(PyErr::new("OverflowError", "(34, 'Numerical result out of range')"));
    }
    Ok(r)
}

fn py_num_add(a: PyNum, b: PyNum) -> PyNum {
    match (a, b) {
        (PyNum::Int(x), PyNum::Int(y)) => PyNum::Int(py_int_add(x, y)),
        _ => PyNum::Float(py_num_as_float(a) + py_num_as_float(b)),
    }
}
fn py_num_sub(a: PyNum, b: PyNum) -> PyNum {
    match (a, b) {
        (PyNum::Int(x), PyNum::Int(y)) => PyNum::Int(py_int_sub(x, y)),
        _ => PyNum::Float(py_num_as_float(a) - py_num_as_float(b)),
    }
}
fn py_num_mul(a: PyNum, b: PyNum) -> PyNum {
    match (a, b) {
        (PyNum::Int(x), PyNum::Int(y)) => PyNum::Int(py_int_mul(x, y)),
        _ => PyNum::Float(py_num_as_float(a) * py_num_as_float(b)),
    }
}
fn py_num_truediv(a: PyNum, b: PyNum) -> Result<f64, PyErr> {
    match (a, b) {
        (PyNum::Int(x), PyNum::Int(y)) => py_int_truediv(x, y),
        _ => py_float_truediv(py_num_as_float(a), py_num_as_float(b)),
    }
}
fn py_num_floordiv(a: PyNum, b: PyNum) -> Result<PyNum, PyErr> {
    match (a, b) {
        (PyNum::Int(x), PyNum::Int(y)) => Ok(PyNum::Int(py_int_floordiv(x, y)?)),
        _ => Ok(PyNum::Float(py_float_floordiv(py_num_as_float(a), py_num_as_float(b))?)),
    }
}
fn py_num_mod(a: PyNum, b: PyNum) -> Result<PyNum, PyErr> {
    match (a, b) {
        (PyNum::Int(x), PyNum::Int(y)) => Ok(PyNum::Int(py_int_mod(x, y)?)),
        _ => Ok(PyNum::Float(py_float_mod(py_num_as_float(a), py_num_as_float(b))?)),
    }
}
fn py_num_neg(a: PyNum) -> PyNum {
    match a {
        PyNum::Int(x) => PyNum::Int(py_int_neg(x)),
        PyNum::Float(x) => PyNum::Float(-x),
    }
}
fn py_num_abs(a: PyNum) -> PyNum {
    match a {
        PyNum::Int(x) => PyNum::Int(py_int_abs(x)),
        PyNum::Float(x) => PyNum::Float(x.abs()),
    }
}
fn py_float_to_int(x: f64) -> Result<i64, PyErr> {
    if x.is_nan() {
        return Err(PyErr::new("ValueError", "cannot convert float NaN to integer"));
    }
    if !x.is_finite() {
        return Err(PyErr::new("OverflowError", "cannot convert float infinity to integer"));
    }
    let t = x.trunc();
    if t < (i64::MIN as f64) || t >= 9223372036854775808.0 {
        py_trap("integer overflow");
    }
    Ok(t as i64)
}
fn py_num_to_int(x: PyNum) -> Result<i64, PyErr> {
    match x {
        PyNum::Int(i) => Ok(i),
        PyNum::Float(f) => py_float_to_int(f),
    }
}

// ---- exact decimal arithmetic (for round / format / repr) ----

#[derive(Clone, Debug, PartialEq, Eq)]
struct PyBigU {
    // base 1_000_000_000 little-endian limbs
    limbs: Vec<u32>,
}

const PY_BASE: u64 = 1_000_000_000;

impl PyBigU {
    fn from_u64(mut n: u64) -> Self {
        let mut limbs = Vec::new();
        while n > 0 {
            limbs.push((n % PY_BASE) as u32);
            n /= PY_BASE;
        }
        Self { limbs }
    }
    fn is_zero(&self) -> bool {
        self.limbs.is_empty()
    }
    fn trim(&mut self) {
        while self.limbs.last() == Some(&0) {
            self.limbs.pop();
        }
    }
    fn mul_small(&mut self, m: u32) {
        if m == 0 || self.limbs.is_empty() {
            self.limbs.clear();
            return;
        }
        let mut carry: u64 = 0;
        let m64 = m as u64;
        for limb in self.limbs.iter_mut() {
            let prod = (*limb as u64) * m64 + carry;
            *limb = (prod % PY_BASE) as u32;
            carry = prod / PY_BASE;
        }
        while carry > 0 {
            self.limbs.push((carry % PY_BASE) as u32);
            carry /= PY_BASE;
        }
    }
    fn mul_pow2(&mut self, mut p: u32) {
        while p >= 30 {
            self.mul_small(1 << 30);
            p -= 30;
        }
        if p > 0 {
            self.mul_small(1 << p);
        }
    }
    fn mul_pow10(&mut self, mut p: u32) {
        while p >= 9 {
            self.mul_small(1_000_000_000);
            p -= 9;
        }
        let mut m: u32 = 1;
        while p > 0 {
            m *= 10;
            p -= 1;
        }
        if m > 1 {
            self.mul_small(m);
        }
    }
    fn cmp_big(&self, other: &Self) -> std::cmp::Ordering {
        match self.limbs.len().cmp(&other.limbs.len()) {
            std::cmp::Ordering::Equal => {
                for (a, b) in self.limbs.iter().rev().zip(other.limbs.iter().rev()) {
                    if a != b {
                        return a.cmp(b);
                    }
                }
                std::cmp::Ordering::Equal
            }
            ord => ord,
        }
    }
    fn add_one(&mut self) {
        let mut carry: u64 = 1;
        for limb in self.limbs.iter_mut() {
            let s = (*limb as u64) + carry;
            *limb = (s % PY_BASE) as u32;
            carry = s / PY_BASE;
            if carry == 0 {
                return;
            }
        }
        if carry > 0 {
            self.limbs.push(carry as u32);
        }
    }
    fn is_odd(&self) -> bool {
        self.limbs.first().map(|l| (l & 1) == 1).unwrap_or(false)
    }
    fn sub_shifted(&mut self, other: &Self, shift_limbs: usize) {
        let mut borrow: i64 = 0;
        for i in 0..other.limbs.len() {
            let idx = i + shift_limbs;
            let cur = self.limbs[idx] as i64 - other.limbs[i] as i64 - borrow;
            if cur < 0 {
                self.limbs[idx] = (cur + PY_BASE as i64) as u32;
                borrow = 1;
            } else {
                self.limbs[idx] = cur as u32;
                borrow = 0;
            }
        }
        let mut idx = other.limbs.len() + shift_limbs;
        while borrow > 0 {
            let cur = self.limbs[idx] as i64 - borrow;
            if cur < 0 {
                self.limbs[idx] = (cur + PY_BASE as i64) as u32;
                borrow = 1;
            } else {
                self.limbs[idx] = cur as u32;
                borrow = 0;
            }
            idx += 1;
        }
        self.trim();
    }
    fn div_rem(&self, d: &Self) -> (Self, Self) {
        if d.is_zero() {
            py_trap("division by zero");
        }
        let mut rem = self.clone();
        if rem.cmp_big(d) == std::cmp::Ordering::Less {
            return (Self::from_u64(0), rem);
        }
        if d.limbs.len() == 1 {
            let dv = d.limbs[0] as u64;
            let mut q = vec![0u32; self.limbs.len()];
            let mut carry: u64 = 0;
            for i in (0..self.limbs.len()).rev() {
                let cur = carry * PY_BASE + (self.limbs[i] as u64);
                q[i] = (cur / dv) as u32;
                carry = cur % dv;
            }
            let mut qb = Self { limbs: q };
            qb.trim();
            return (qb, Self::from_u64(carry));
        }
        let n = d.limbs.len();
        let top = d.limbs[n - 1] as u64;
        let max_shift = rem.limbs.len() - n;
        let mut q = vec![0u32; max_shift + 1];
        for s in (0..=max_shift).rev() {
            if rem.limbs.len() < n + s {
                continue;
            }
            let hi = if rem.limbs.len() > n + s { rem.limbs[n + s] as u64 } else { 0 };
            let lo = rem.limbs[n + s - 1] as u64;
            let mut est = (hi * PY_BASE + lo) / top;
            if est >= PY_BASE {
                est = PY_BASE - 1;
            }
            let mut trial = d.clone();
            trial.mul_small(est as u32);
            while est > 0 && py_cmp_shifted(&rem, &trial, s) == std::cmp::Ordering::Less {
                est -= 1;
                trial = d.clone();
                trial.mul_small(est as u32);
            }
            if est > 0 {
                rem.sub_shifted(&trial, s);
            }
            while py_cmp_shifted(&rem, d, s) != std::cmp::Ordering::Less {
                rem.sub_shifted(d, s);
                est += 1;
            }
            q[s] = est as u32;
        }
        let mut qb = Self { limbs: q };
        qb.trim();
        (qb, rem)
    }
    fn to_dec(&self) -> String {
        if self.limbs.is_empty() {
            return "0".to_string();
        }
        let mut s = format!("{}", self.limbs[self.limbs.len() - 1]);
        for &limb in self.limbs.iter().rev().skip(1) {
            s.push_str(&format!("{:09}", limb));
        }
        s
    }
}

fn py_cmp_shifted(a: &PyBigU, b: &PyBigU, shift: usize) -> std::cmp::Ordering {
    if b.is_zero() {
        return if a.is_zero() { std::cmp::Ordering::Equal } else { std::cmp::Ordering::Greater };
    }
    let blen = b.limbs.len() + shift;
    match a.limbs.len().cmp(&blen) {
        std::cmp::Ordering::Equal => {
            for i in (0..b.limbs.len()).rev() {
                let av = a.limbs[i + shift];
                let bv = b.limbs[i];
                if av != bv {
                    return av.cmp(&bv);
                }
            }
            for i in (0..shift).rev() {
                if a.limbs[i] != 0 {
                    return std::cmp::Ordering::Greater;
                }
            }
            std::cmp::Ordering::Equal
        }
        ord => ord,
    }
}

fn py_f64_exact(x: f64) -> (PyBigU, PyBigU) {
    let bits = x.abs().to_bits();
    let exp_bits = ((bits >> 52) & 0x7ff) as i32;
    let frac = bits & ((1u64 << 52) - 1);
    let (mant, exp2) = if exp_bits == 0 {
        (frac, -1074)
    } else {
        (frac | (1u64 << 52), exp_bits - 1075)
    };
    let mut num = PyBigU::from_u64(mant);
    let mut den = PyBigU::from_u64(1);
    if exp2 >= 0 {
        num.mul_pow2(exp2 as u32);
    } else {
        den.mul_pow2((-exp2) as u32);
    }
    (num, den)
}

fn py_round_div_even(num: &PyBigU, den: &PyBigU) -> PyBigU {
    let (mut q, mut r) = num.div_rem(den);
    r.mul_small(2);
    match r.cmp_big(den) {
        std::cmp::Ordering::Greater => q.add_one(),
        std::cmp::Ordering::Equal if q.is_odd() => q.add_one(),
        _ => {}
    }
    q
}

fn py_fixed_digits(x: f64, digits: usize) -> String {
    if x.abs() >= 1e300 && digits > 0 {
        let mut s = py_fixed_digits(x, 0);
        s.push('.');
        s.extend(std::iter::repeat('0').take(digits));
        return s;
    }
    let negative = x.is_sign_negative();
    let (mut num, den) = py_f64_exact(x);
    num.mul_pow10(digits as u32);
    let q = py_round_div_even(&num, &den);
    let mut text = q.to_dec();
    while text.len() < digits + 1 {
        text.insert(0, '0');
    }
    let mut out = if negative { "-".to_string() } else { String::new() };
    if digits == 0 {
        out.push_str(&text);
    } else {
        let split = text.len() - digits;
        out.push_str(&text[..split]);
        out.push('.');
        out.push_str(&text[split..]);
    }
    out
}

fn py_round_int(x: f64) -> Result<i64, PyErr> {
    py_float_to_int(x)?;
    let text = py_fixed_digits(x, 0);
    Ok(text.parse::<i64>().unwrap_or_else(|_| py_trap("integer overflow")))
}

fn py_round_to(x: f64, digits: i64) -> f64 {
    if !x.is_finite() || digits > 323 {
        return x;
    }
    let neg = x.is_sign_negative();
    if digits < 0 {
        let (num, mut den) = py_f64_exact(x);
        let shift = (-digits) as u32;
        if shift > 308 {
            return if neg { -0.0 } else { 0.0 };
        }
        den.mul_pow10(shift);
        let mut q = py_round_div_even(&num, &den);
        q.mul_pow10(shift);
        let val = q.to_dec().parse::<f64>().unwrap_or(f64::INFINITY);
        return if neg { -val } else { val };
    }
    let text = py_fixed_digits(x, digits as usize);
    let val = text.parse::<f64>().unwrap_or(0.0);
    if neg { -val.abs() } else { val.abs() }
}

fn py_float_repr(x: f64) -> String {
    if x.is_nan() {
        return "nan".to_string();
    }
    if x.is_infinite() {
        return if x > 0.0 { "inf" } else { "-inf" }.to_string();
    }
    if x == 0.0 {
        return if x.is_sign_negative() { "-0.0" } else { "0.0" }.to_string();
    }
    let neg = x.is_sign_negative();
    let raw = format!("{:?}", x.abs());
    let (mant, exp) = if let Some(pos) = raw.find(|c| c == 'e' || c == 'E') {
        let m = &raw[..pos];
        let e: i32 = raw[pos + 1..].parse().unwrap_or(0);
        (m.to_string(), e)
    } else {
        (raw, 0)
    };
    let mut digits = String::new();
    let mut dot_pos: Option<usize> = None;
    for ch in mant.chars() {
        if ch == '.' {
            dot_pos = Some(digits.len());
        } else {
            digits.push(ch);
        }
    }
    let orig_dot = dot_pos.unwrap_or(digits.len()) as i32;
    let first_nz = digits.find(|c| c != '0').unwrap_or(0);
    let sig = digits[first_nz..].trim_end_matches('0');
    let power = orig_dot - (first_nz as i32) - 1 + exp;
    let mut out = if neg { "-".to_string() } else { String::new() };
    if power < -4 || power >= 16 {
        let mut chars = sig.chars();
        out.push(chars.next().unwrap_or('0'));
        let rest: String = chars.collect();
        if !rest.is_empty() {
            out.push('.');
            out.push_str(&rest);
        }
        let sign = if power < 0 { '-' } else { '+' };
        out.push_str(&format!("e{}{:02}", sign, power.abs()));
    } else if power < 0 {
        out.push_str("0.");
        out.extend(std::iter::repeat('0').take((-power - 1) as usize));
        out.push_str(sig);
    } else {
        let int_len = (power + 1) as usize;
        if sig.len() <= int_len {
            out.push_str(sig);
            out.extend(std::iter::repeat('0').take(int_len - sig.len()));
            out.push_str(".0");
        } else {
            out.push_str(&sig[..int_len]);
            out.push('.');
            out.push_str(&sig[int_len..]);
        }
    }
    out
}

fn py_scientific(x: f64, digits: usize) -> String {
    let neg = x.is_sign_negative();
    if x == 0.0 {
        let mut s = if neg { "-0".to_string() } else { "0".to_string() };
        if digits > 0 {
            s.push('.');
            s.extend(std::iter::repeat('0').take(digits));
        }
        s.push_str("e+00");
        return s;
    }
    let (num, den) = py_f64_exact(x);
    let mut power = x.abs().log10().floor() as i32;
    let at = |e: i32| -> String {
        let up = (digits as i32) - e;
        let mut a = num.clone();
        let mut b = den.clone();
        if up > 0 {
            a.mul_pow10(up as u32);
        } else if up < 0 {
            b.mul_pow10((-up) as u32);
        }
        py_round_div_even(&a, &b).to_dec()
    };
    let mut text = at(power);
    while text.len() > digits + 1 {
        power += 1;
        text = at(power);
    }
    while text.len() < digits + 1 {
        power -= 1;
        text = at(power);
    }
    let mut out = if neg { "-".to_string() } else { String::new() };
    let mut chars = text.chars();
    out.push(chars.next().unwrap_or('0'));
    if digits > 0 {
        out.push('.');
        out.push_str(chars.as_str());
    }
    let sign = if power < 0 { '-' } else { '+' };
    out.push_str(&format!("e{}{:02}", sign, power.abs()));
    out
}

fn py_general(x: f64, precision: usize, sharp: bool) -> String {
    let p = if precision == 0 { 1 } else { precision };
    if x == 0.0 {
        return if x.is_sign_negative() { "-0" } else { "0" }.to_string();
    }
    let sci = py_scientific(x, p - 1);
    let (m, e) = sci.split_once('e').unwrap();
    let power: i32 = e.parse().unwrap_or(0);
    let trim = |t: String| -> String {
        if t.contains('.') && !sharp {
            t.trim_end_matches('0').trim_end_matches('.').to_string()
        } else {
            t
        }
    };
    if power < -4 || power >= (p as i32) {
        let sign = if power < 0 { '-' } else { '+' };
        format!("{}e{}{:02}", trim(m.to_string()), sign, power.abs())
    } else {
        let dec = ((p as i32) - 1 - power).max(0) as usize;
        trim(py_fixed_digits(x, dec))
    }
}

fn py_group_digits(digits: &str, mark: char, every: usize) -> String {
    let mut out = String::with_capacity(digits.len() + digits.len() / every);
    let n = digits.len();
    for (i, ch) in digits.chars().enumerate() {
        if i > 0 && (n - i) % every == 0 {
            out.push(mark);
        }
        out.push(ch);
    }
    out
}

struct PyFmtSpec {
    fill: Option<char>,
    align: Option<char>,
    sign: char,
    sharp: bool,
    zero: bool,
    width: usize,
    group: Option<char>,
    precision: Option<usize>,
    kind: Option<char>,
}

fn py_parse_fmt(spec: &str) -> Result<PyFmtSpec, PyErr> {
    let chars: Vec<char> = spec.chars().collect();
    let mut i = 0;
    let is_align = |c: char| matches!(c, '<' | '>' | '=' | '^');
    let mut fill = None;
    let mut align = None;
    if chars.len() >= 2 && is_align(chars[1]) {
        fill = Some(chars[0]);
        align = Some(chars[1]);
        i = 2;
    } else if !chars.is_empty() && is_align(chars[0]) {
        align = Some(chars[0]);
        i = 1;
    }
    let mut sign = '-';
    if i < chars.len() && matches!(chars[i], '-' | '+' | ' ') {
        sign = chars[i];
        i += 1;
    }
    let mut sharp = false;
    if i < chars.len() && chars[i] == '#' {
        sharp = true;
        i += 1;
    }
    let mut zero = false;
    if i < chars.len() && chars[i] == '0' {
        zero = true;
        i += 1;
    }
    let w_start = i;
    while i < chars.len() && chars[i].is_ascii_digit() {
        i += 1;
    }
    let width: usize = if i > w_start {
        chars[w_start..i].iter().collect::<String>().parse().unwrap_or(0)
    } else {
        0
    };
    let mut group = None;
    if i < chars.len() && matches!(chars[i], ',' | '_') {
        group = Some(chars[i]);
        i += 1;
    }
    let mut precision = None;
    if i < chars.len() && chars[i] == '.' {
        i += 1;
        let p_start = i;
        while i < chars.len() && chars[i].is_ascii_digit() {
            i += 1;
        }
        if i == p_start {
            py_trap(&format!("format {}", spec));
        }
        precision = Some(chars[p_start..i].iter().collect::<String>().parse().unwrap_or(0));
    }
    let mut kind = None;
    if i < chars.len() && (chars[i].is_ascii_alphabetic() || chars[i] == '%') {
        kind = Some(chars[i]);
        i += 1;
    }
    if i != chars.len() {
        py_trap(&format!("format {}", spec));
    }
    Ok(PyFmtSpec { fill, align, sign, sharp, zero, width, group, precision, kind })
}

fn py_apply_align(prefix: &str, text: &str, width: usize, fill: char, align: char) -> String {
    let text_len = text.chars().count();
    let pref_len = prefix.chars().count();
    if pref_len + text_len >= width {
        return format!("{}{}", prefix, text);
    }
    let room = width - pref_len - text_len;
    let pad = |n: usize| -> String { std::iter::repeat(fill).take(n).collect() };
    match align {
        '=' => format!("{}{}{}", prefix, pad(room), text),
        '<' => format!("{}{}{}", prefix, text, pad(room)),
        '>' => format!("{}{}{}", pad(room), prefix, text),
        _ => {
            let left = room / 2;
            format!("{}{}{}{}", pad(left), prefix, text, pad(room - left))
        }
    }
}

fn py_format_str_val(value: &str, spec: &str) -> Result<String, PyErr> {
    if spec.is_empty() {
        return Ok(value.to_string());
    }
    let s = py_parse_fmt(spec)?;
    if (s.kind.is_some() && s.kind != Some('s')) || s.sign != '-' || s.group.is_some() || s.align == Some('=') {
        let k = s.kind.map(|c| c.to_string()).unwrap_or_default();
        return Err(PyErr::new("ValueError", format!("Unknown format code '{}' for object of type 'str'", k)));
    }
    let text = match s.precision {
        Some(p) => value.chars().take(p).collect::<String>(),
        None => value.to_string(),
    };
    let fill = if s.zero && s.fill.is_none() { '0' } else { s.fill.unwrap_or(' ') };
    let align = s.align.unwrap_or('<');
    Ok(py_apply_align("", &text, s.width, fill, align))
}

fn py_format_int_val(value: i64, spec: &str) -> Result<String, PyErr> {
    if spec.is_empty() {
        return Ok(value.to_string());
    }
    let s = py_parse_fmt(spec)?;
    if matches!(s.kind, Some('e' | 'E' | 'f' | 'F' | 'g' | 'G' | '%')) {
        return py_format_float_val(value as f64, spec);
    }
    if s.precision.is_some() {
        return Err(PyErr::new("ValueError", "Precision not allowed in integer format specifier"));
    }
    let mut neg = value < 0;
    let abs_u = value.unsigned_abs();
    let mut prefix = String::new();
    let mut sign = s.sign;
    let mut align = s.align;
    let mut text = if s.kind == Some('c') {
        neg = false;
        sign = '-';
        if align.is_none() { align = Some('<'); }
        py_chr(value)?
    } else {
        let k = s.kind.unwrap_or('d');
        let (base, mut t) = match k {
            'd' | 'n' => (10, abs_u.to_string()),
            'x' => (16, format!("{:x}", abs_u)),
            'X' => (16, format!("{:X}", abs_u)),
            'b' => (2, format!("{:b}", abs_u)),
            'o' => (8, format!("{:o}", abs_u)),
            other => {
                return Err(PyErr::new("ValueError", format!("Unknown format code '{}' for object of type 'int'", other)));
            }
        };
        if let Some(mark) = s.group {
            t = py_group_digits(&t, mark, if base == 10 { 3 } else { 4 });
        }
        if s.sharp && base != 10 {
            prefix.push('0');
            prefix.push(k);
        }
        t
    };
    let sign_str = if neg { "-" } else if sign == '-' { "" } else if sign == '+' { "+" } else { " " };
    let full_prefix = format!("{}{}", sign_str, prefix);
    let mut fill = s.fill.unwrap_or(' ');
    if s.zero && align.is_none() {
        align = Some('=');
        fill = s.fill.unwrap_or('0');
    }
    let final_align = align.unwrap_or('>');
    if final_align == '=' && fill == '0' && s.group.is_some() && full_prefix.len() + text.len() < s.width {
        let mark = s.group.unwrap();
        let step = if matches!(s.kind, Some('x' | 'X' | 'b' | 'o')) { 4 } else { 3 };
        let mut raw: String = text.chars().filter(|&c| c != mark).collect();
        while full_prefix.len() + py_group_digits(&raw, mark, step).len() < s.width {
            raw.insert(0, '0');
        }
        text = py_group_digits(&raw, mark, step);
    }
    Ok(py_apply_align(&full_prefix, &text, s.width, fill, final_align))
}

fn py_format_float_val(value: f64, spec: &str) -> Result<String, PyErr> {
    if spec.is_empty() {
        return Ok(py_float_repr(value));
    }
    let s = py_parse_fmt(spec)?;
    let neg = value.is_sign_negative();
    let x = value.abs();
    let k = s.kind.unwrap_or('\0');
    if !matches!(k, '\0' | 'e' | 'E' | 'f' | 'F' | 'g' | 'G' | 'n' | '%') {
        return Err(PyErr::new("ValueError", format!("Unknown format code '{}' for object of type 'float'", k)));
    }
    let mut text = if !x.is_finite() {
        let base = if x.is_nan() { "nan" } else { "inf" };
        if k == '%' { format!("{}%", base) } else { base.to_string() }
    } else if matches!(k, 'f' | 'F') {
        py_fixed_digits(x, s.precision.unwrap_or(6))
    } else if k == '%' {
        format!("{}%", py_fixed_digits(x * 100.0, s.precision.unwrap_or(6)))
    } else if matches!(k, 'e' | 'E') {
        py_scientific(x, s.precision.unwrap_or(6))
    } else if k != '\0' {
        py_general(x, s.precision.unwrap_or(6), s.sharp)
    } else if let Some(p) = s.precision {
        let mut t = py_general(x, p, false);
        if !t.contains('.') && !t.contains('e') {
            t.push_str(".0");
        }
        t
    } else {
        py_float_repr(x)
    };
    if matches!(k, 'E' | 'F' | 'G') {
        text = text.to_uppercase();
    }
    if let Some(mark) = s.group {
        let at = text.find(|c| c == '.' || c == 'e' || c == 'E' || c == '%').unwrap_or(text.len());
        text = format!("{}{}", py_group_digits(&text[..at], mark, 3), &text[at..]);
    }
    let sign_str = if neg { "-" } else if s.sign == '-' { "" } else if s.sign == '+' { "+" } else { " " };
    let mut fill = s.fill.unwrap_or(' ');
    let mut align = s.align;
    if s.zero && align.is_none() {
        align = Some('=');
        fill = s.fill.unwrap_or('0');
    }
    let final_align = align.unwrap_or('>');
    if final_align == '=' && fill == '0' && s.group.is_some() && sign_str.len() + text.len() < s.width {
        let mark = s.group.unwrap();
        let at = text.find(|c| c == '.' || c == 'e' || c == 'E' || c == '%').unwrap_or(text.len());
        let mut whole: String = text[..at].chars().filter(|&c| c != mark).collect();
        let rest = &text[at..];
        while sign_str.len() + py_group_digits(&whole, mark, 3).len() + rest.len() < s.width {
            whole.insert(0, '0');
        }
        text = format!("{}{}", py_group_digits(&whole, mark, 3), rest);
    }
    Ok(py_apply_align(sign_str, &text, s.width, fill, final_align))
}

trait PyFormat {
    fn py_format(&self, spec: &str) -> Result<String, PyErr>;
}
impl PyFormat for String {
    fn py_format(&self, spec: &str) -> Result<String, PyErr> { py_format_str_val(self, spec) }
}
impl PyFormat for i64 {
    fn py_format(&self, spec: &str) -> Result<String, PyErr> { py_format_int_val(*self, spec) }
}
impl PyFormat for f64 {
    fn py_format(&self, spec: &str) -> Result<String, PyErr> { py_format_float_val(*self, spec) }
}
impl PyFormat for bool {
    fn py_format(&self, spec: &str) -> Result<String, PyErr> {
        if spec.is_empty() {
            Ok(if *self { "True" } else { "False" }.to_string())
        } else {
            py_format_int_val(if *self { 1 } else { 0 }, spec)
        }
    }
}
impl PyFormat for PyNum {
    fn py_format(&self, spec: &str) -> Result<String, PyErr> {
        match *self {
            PyNum::Int(i) => py_format_int_val(i, spec),
            PyNum::Float(f) => py_format_float_val(f, spec),
        }
    }
}

fn py_format<T: PyFormat>(val: &T, spec: &str) -> Result<String, PyErr> {
    val.py_format(spec)
}

// ---- int / str conversions ----

fn py_bin(n: i64) -> String {
    if n < 0 { format!("-0b{:b}", n.unsigned_abs()) } else { format!("0b{:b}", n.unsigned_abs()) }
}
fn py_hex(n: i64) -> String {
    if n < 0 { format!("-0x{:x}", n.unsigned_abs()) } else { format!("0x{:x}", n.unsigned_abs()) }
}
fn py_oct(n: i64) -> String {
    if n < 0 { format!("-0o{:o}", n.unsigned_abs()) } else { format!("0o{:o}", n.unsigned_abs()) }
}
fn py_ord(s: &str) -> Result<i64, PyErr> {
    let mut it = s.chars();
    match (it.next(), it.next()) {
        (Some(c), None) => Ok(c as i64),
        _ => Err(PyErr::new(
            "TypeError",
            format!("ord() expected a character, but string of length {} found", s.chars().count()),
        )),
    }
}
fn py_chr(n: i64) -> Result<String, PyErr> {
    if n < 0 || n > 0x10ffff {
        return Err(PyErr::new("ValueError", "chr() arg not in range(0x110000)"));
    }
    if (0xd800..0xe000).contains(&n) {
        py_trap("a lone surrogate");
    }
    Ok(char::from_u32(n as u32).unwrap().to_string())
}

fn py_str_to_int(s: &str, base: i64) -> Result<i64, PyErr> {
    let wrong = || PyErr::new("ValueError", format!("invalid literal for int() with base {}: {}", base, py_text_repr(s)));
    if base != 0 && !(2..=36).contains(&base) {
        return Err(PyErr::new("ValueError", "int() base must be >= 2 and <= 36, or 0"));
    }
    let stripped = py_str_strip(s, None);
    let mut text = stripped.to_ascii_lowercase();
    let mut neg = false;
    if let Some(rest) = text.strip_prefix('-') {
        neg = true;
        text = rest.to_string();
    } else if let Some(rest) = text.strip_prefix('+') {
        text = rest.to_string();
    }
    let mut b = base;
    if let Some(prefix) = text.get(..2) {
        let mark = match prefix {
            "0x" => Some(16),
            "0o" => Some(8),
            "0b" => Some(2),
            _ => None,
        };
        if let Some(m) = mark {
            if b == m || b == 0 {
                b = m;
                text = text[2..].strip_prefix('_').unwrap_or(&text[2..]).to_string();
            }
        }
    }
    if b == 0 {
        b = 10;
        if text.starts_with('0') && text.chars().any(|c| ('1'..='9').contains(&c)) {
            return Err(wrong());
        }
    }
    if text.is_empty() || text.starts_with('_') || text.ends_with('_') || text.contains("__") {
        return Err(wrong());
    }
    if !text.is_ascii() {
        py_trap("digits that are not ASCII");
    }
    let mut acc: i128 = 0;
    let b128 = b as i128;
    for ch in text.chars() {
        if ch == '_' { continue; }
        let d = ch.to_digit(b as u32).ok_or_else(wrong)? as i128;
        acc = acc * b128 + d;
        if (!neg && acc > i64::MAX as i128) || (neg && -acc < i64::MIN as i128) {
            py_trap("integer overflow");
        }
    }
    Ok(if neg { (-acc) as i64 } else { acc as i64 })
}

fn py_str_to_float(s: &str) -> Result<f64, PyErr> {
    let text = py_str_strip(s, None).to_ascii_lowercase();
    let (sign, word) = if let Some(r) = text.strip_prefix('-') {
        (-1.0, r)
    } else if let Some(r) = text.strip_prefix('+') {
        (1.0, r)
    } else {
        (1.0, text.as_str())
    };
    if word == "inf" || word == "infinity" {
        return Ok(sign * f64::INFINITY);
    }
    if word == "nan" {
        return Ok(f64::NAN);
    }
    let cleaned = word.replace('_', "");
    if cleaned.is_empty() || word.starts_with('_') || word.ends_with('_') || word.contains("__") {
        return Err(PyErr::new("ValueError", format!("could not convert string to float: {}", py_text_repr(s))));
    }
    cleaned.parse::<f64>().map(|v| sign * v).map_err(|_| {
        PyErr::new("ValueError", format!("could not convert string to float: {}", py_text_repr(s)))
    })
}

// Whether repr() shows a character as it is. Characters outside both tables stop the program: their class depends on the Unicode version.
fn py_shown(n: u32) -> bool {
    const SHOWN: &[(u32, u32)] = &[(0xA1, 0xAC), (0xAE, 0x377), (0x37A, 0x37F), (0x384, 0x38A), (0x38E, 0x3A1), (0x3A3, 0x52F), (0x5D0, 0x5EA), (0x620, 0x6DC), (0x904, 0x939), (0x1E00, 0x1F15), (0x2010, 0x2027), (0x2030, 0x205E), (0x20A0, 0x20BF), (0x2100, 0x218B), (0x2190, 0x2426), (0x2460, 0x2B73), (0x3001, 0x303F), (0x3041, 0x3096), (0x3099, 0x30FF), (0x4E00, 0x9FFC), (0xAC00, 0xD7A3), (0xFF01, 0xFFBE), (0x1D400, 0x1D454), (0x1F300, 0x1F6D7), (0x1F900, 0x1F978), (0x1F980, 0x1F9CB), (0x20000, 0x2A6DD)];
    const ESCAPED: &[(u32, u32)] = &[(0x80, 0xA0), (0xAD, 0xAD), (0x2000, 0x200F), (0x2028, 0x202F), (0x205F, 0x206F), (0x3000, 0x3000), (0xE000, 0xF8FF), (0xFEFF, 0xFEFF)];
    let within = |table: &[(u32, u32)]| table.iter().any(|r| r.0 <= n && n <= r.1);
    within(SHOWN) || !within(ESCAPED) && py_trap("the repr of this character")
}
fn py_text_repr(s: &str) -> String {
    let quote = if s.contains('\'') && !s.contains('"') { '"' } else { '\'' };
    let mut out = String::with_capacity(s.len() + 2);
    out.push(quote);
    for c in s.chars() {
        let n = c as u32;
        if c == quote || c == '\\' {
            out.push('\\');
            out.push(c);
        } else if c == '\n' {
            out.push_str("\\n");
        } else if c == '\r' {
            out.push_str("\\r");
        } else if c == '\t' {
            out.push_str("\\t");
        } else if n < 32 || n == 127 {
            out.push_str(&format!("\\x{:02x}", n));
        } else if n < 127 || py_shown(n) {
            out.push(c);
        } else if n < 256 {
            out.push_str(&format!("\\x{:02x}", n));
        } else if n < 65536 {
            out.push_str(&format!("\\u{:04x}", n));
        } else {
            out.push_str(&format!("\\U{:08x}", n));
        }
    }
    out.push(quote);
    out
}

// ---- PyBytes ----

#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
struct PyBytes(Rc<Vec<u8>>);

impl PyBytes {
    fn from_vec(v: Vec<u8>) -> Self { Self(Rc::new(v)) }
    fn as_slice(&self) -> &[u8] { self.0.as_slice() }
}
impl PyEq for PyBytes {
    fn py_eq(&self, other: &Self) -> Result<bool, PyErr> { Ok(self.0 == other.0) }
}
impl PyOrd for PyBytes {
    fn py_lt(&self, other: &Self) -> Result<bool, PyErr> { Ok(self.0 < other.0) }
}
impl PyHash for PyBytes {
    fn py_hash(&self) -> Result<i64, PyErr> { Ok(py_fnv1a_bytes(&self.0)) }
}
impl PyRepr for PyBytes {
    fn py_repr(&self) -> Result<String, PyErr> { Ok(py_bytes_repr(self)) }
}
impl PyStr for PyBytes {}
impl PyTruth for PyBytes {
    fn py_truth(&self) -> Result<bool, PyErr> { Ok(!self.0.is_empty()) }
}
impl PyLen for PyBytes {
    fn py_len(&self) -> i64 { self.0.len() as i64 }
}
impl PyIntoIter<i64> for PyBytes {
    fn py_into_iter(&self) -> PyIter<i64> {
        PyIter::from_vec(self.0.iter().map(|&b| b as i64).collect())
    }
}

fn py_bytes_repr(b: &PyBytes) -> String {
    let quote = if b.0.contains(&b'\'') && !b.0.contains(&b'"') { '"' } else { '\'' };
    let mut out = String::from("b");
    out.push(quote);
    for &n in b.0.iter() {
        let c = n as char;
        if c == quote || c == '\\' {
            out.push('\\');
            out.push(c);
        } else if n == b'\n' {
            out.push_str("\\n");
        } else if n == b'\r' {
            out.push_str("\\r");
        } else if n == b'\t' {
            out.push_str("\\t");
        } else if !(32..=126).contains(&n) {
            out.push_str(&format!("\\x{:02x}", n));
        } else {
            out.push(c);
        }
    }
    out.push(quote);
    out
}

fn py_byte(n: i64) -> Result<u8, PyErr> {
    if !(0..=255).contains(&n) {
        return Err(PyErr::new("ValueError", "byte must be in range(0, 256)"));
    }
    Ok(n as u8)
}

fn py_bytes_zero(n: i64) -> Result<PyBytes, PyErr> {
    if n < 0 {
        return Err(PyErr::new("ValueError", "negative count"));
    }
    Ok(PyBytes::from_vec(vec![0u8; n as usize]))
}

fn py_bytes_from(it: PyIter<i64>) -> Result<PyBytes, PyErr> {
    let mut out = Vec::new();
    while let Some(step) = it.py_next_raw() {
        let n = step?;
        if !(0..=255).contains(&n) {
            return Err(PyErr::new("ValueError", "bytes must be in range(0, 256)"));
        }
        out.push(n as u8);
    }
    Ok(PyBytes::from_vec(out))
}

fn py_bytes_get(b: &PyBytes, i: i64) -> Result<i64, PyErr> {
    let idx = py_at(i, b.0.len(), "index out of range")?;
    Ok(b.0[idx] as i64)
}
fn py_bytes_slice(b: &PyBytes, a: Option<i64>, c: Option<i64>, step: Option<i64>) -> Result<PyBytes, PyErr> {
    Ok(PyBytes::from_vec(py_sliced(&b.0, a, c, step)?))
}
fn py_bytes_concat(a: &PyBytes, b: &PyBytes) -> PyBytes {
    let mut out = Vec::with_capacity(a.0.len() + b.0.len());
    out.extend_from_slice(&a.0);
    out.extend_from_slice(&b.0);
    PyBytes::from_vec(out)
}
fn py_bytes_repeat(b: &PyBytes, n: i64) -> PyBytes {
    if n <= 0 {
        return PyBytes::from_vec(Vec::new());
    }
    let mut out = Vec::with_capacity(b.0.len().saturating_mul(n as usize));
    for _ in 0..n {
        out.extend_from_slice(&b.0);
    }
    PyBytes::from_vec(out)
}
fn py_bytes_hex(b: &PyBytes) -> String {
    let mut out = String::with_capacity(b.0.len() * 2);
    for &byte in b.0.iter() {
        out.push_str(&format!("{:02x}", byte));
    }
    out
}
fn py_str_encode_utf8(s: &str) -> PyBytes {
    PyBytes::from_vec(s.as_bytes().to_vec())
}
fn py_str_encode_ascii(s: &str) -> PyBytes {
    if !s.is_ascii() {
        py_trap("text that ascii cannot hold");
    }
    PyBytes::from_vec(s.as_bytes().to_vec())
}
fn py_str_encode_latin1(s: &str) -> PyBytes {
    let mut out = Vec::with_capacity(s.len());
    for c in s.chars() {
        let n = c as u32;
        if n >= 256 {
            py_trap("text that latin-1 cannot hold");
        }
        out.push(n as u8);
    }
    PyBytes::from_vec(out)
}
fn py_bytes_decode_utf8(b: &PyBytes) -> String {
    String::from_utf8(b.0.to_vec()).unwrap_or_else(|_| py_trap("bytes that are not UTF-8"))
}
fn py_bytes_decode_ascii(b: &PyBytes) -> String {
    if b.0.iter().any(|&x| x > 127) {
        py_trap("bytes that are not ascii");
    }
    String::from_utf8(b.0.to_vec()).unwrap()
}
fn py_bytes_decode_latin1(b: &PyBytes) -> String {
    b.0.iter().map(|&x| x as char).collect()
}

fn py_bytearray_zero(n: i64) -> Result<PyList<i64>, PyErr> {
    if n < 0 {
        return Err(PyErr::new("ValueError", "negative count"));
    }
    Ok(PyList::from_vec(vec![0i64; n as usize]))
}
fn py_bytearray_from(it: PyIter<i64>) -> Result<PyList<i64>, PyErr> {
    let mut out = Vec::new();
    while let Some(step) = it.py_next_raw() {
        out.push(py_byte(step?)? as i64);
    }
    Ok(PyList::from_vec(out))
}
fn py_bytearray_append(xs: &PyList<i64>, n: i64) -> Result<(), PyErr> {
    let b = py_byte(n)? as i64;
    xs.0.borrow_mut().push(b);
    Ok(())
}
fn py_bytearray_extend(xs: &PyList<i64>, it: PyIter<i64>) -> Result<(), PyErr> {
    let mut vals = Vec::new();
    while let Some(step) = it.py_next_raw() {
        vals.push(py_byte(step?)? as i64);
    }
    xs.0.borrow_mut().extend(vals);
    Ok(())
}
fn py_bytearray_set(xs: &PyList<i64>, i: i64, n: i64) -> Result<(), PyErr> {
    let b = py_byte(n)? as i64;
    py_list_set(xs, i, b)
}

// ---- slicing & indexing helpers ----

fn py_at(index: i64, size: usize, what: &str) -> Result<usize, PyErr> {
    let sz = size as i64;
    let i = if index < 0 { index.saturating_add(sz) } else { index };
    if i < 0 || i >= sz {
        return Err(PyErr::new("IndexError", what));
    }
    Ok(i as usize)
}

fn py_cut(size: usize, start: Option<i64>, stop: Option<i64>, step: Option<i64>) -> Result<(i64, i64, i64), PyErr> {
    let by = step.unwrap_or(1);
    if by == 0 {
        return Err(PyErr::new("ValueError", "slice step cannot be zero"));
    }
    let sz = size as i64;
    let fix = |v: Option<i64>, other: i64| -> i64 {
        match v {
            None => other,
            Some(mut i) => {
                if i < 0 {
                    i = i.saturating_add(sz);
                }
                if by > 0 { i.clamp(0, sz) } else { i.clamp(-1, sz - 1) }
            }
        }
    };
    let a = fix(start, if by > 0 { 0 } else { sz - 1 });
    let b = fix(stop, if by > 0 { sz } else { -1 });
    Ok((a, b, by))
}

fn py_sliced<T: Clone>(xs: &[T], start: Option<i64>, stop: Option<i64>, step: Option<i64>) -> Result<Vec<T>, PyErr> {
    let (a, b, by) = py_cut(xs.len(), start, stop, step)?;
    if by == 1 {
        let end = b.max(a) as usize;
        return Ok(xs[a as usize..end].to_vec());
    }
    let mut out = Vec::new();
    let mut i = a;
    while if by > 0 { i < b } else { i > b } {
        out.push(xs[i as usize].clone());
        match i.checked_add(by) {
            Some(n) => i = n,
            None => break,
        }
    }
    Ok(out)
}

// ---- PyList ----

struct PyList<T>(Rc<RefCell<Vec<T>>>);

impl<T> Clone for PyList<T> {
    fn clone(&self) -> Self { Self(Rc::clone(&self.0)) }
}
impl<T> PyList<T> {
    fn new() -> Self { Self(Rc::new(RefCell::new(Vec::new()))) }
    fn from_vec(v: Vec<T>) -> Self { Self(Rc::new(RefCell::new(v))) }
}
impl<T: PyEq + Clone> PyEq for PyList<T> {
    fn py_eq(&self, other: &Self) -> Result<bool, PyErr> {
        if Rc::ptr_eq(&self.0, &other.0) {
            return Ok(true);
        }
        let a = self.0.borrow().clone();
        let b = other.0.borrow().clone();
        if a.len() != b.len() {
            return Ok(false);
        }
        for (x, y) in a.iter().zip(b.iter()) {
            if !x.py_item_eq(y)? {
                return Ok(false);
            }
        }
        Ok(true)
    }
}
impl<T: PyOrd + Clone> PyOrd for PyList<T> {
    fn py_lt(&self, other: &Self) -> Result<bool, PyErr> {
        let a = self.0.borrow().clone();
        let b = other.0.borrow().clone();
        for (x, y) in a.iter().zip(b.iter()) {
            if !x.py_eq(y)? {
                return x.py_lt(y);
            }
        }
        Ok(a.len() < b.len())
    }
}
impl<T: PyRepr + Clone> PyRepr for PyList<T> {
    fn py_repr(&self) -> Result<String, PyErr> {
        let items = self.0.borrow().clone();
        let mut parts = Vec::with_capacity(items.len());
        for x in items.iter() {
            parts.push(x.py_repr()?);
        }
        Ok(format!("[{}]", parts.join(", ")))
    }
}
impl<T: PyRepr + Clone> PyStr for PyList<T> {}
impl<T> PyTruth for PyList<T> {
    fn py_truth(&self) -> Result<bool, PyErr> { Ok(!self.0.borrow().is_empty()) }
}
impl<T> PyLen for PyList<T> {
    fn py_len(&self) -> i64 { self.0.borrow().len() as i64 }
}
impl<T: Clone + 'static> PyIntoIter<T> for PyList<T> {
    fn py_into_iter(&self) -> PyIter<T> {
        let list = self.clone();
        let idx = Cell::new(0usize);
        PyIter::from_fn(move || {
            let i = idx.get();
            let v = list.0.borrow();
            if i >= v.len() {
                None
            } else {
                idx.set(i + 1);
                Some(Ok(v[i].clone()))
            }
        })
    }
}

fn py_list_get<T: Clone>(xs: &PyList<T>, i: i64) -> Result<T, PyErr> {
    let v = xs.0.borrow();
    let idx = py_at(i, v.len(), "list index out of range")?;
    Ok(v[idx].clone())
}
fn py_list_set<T>(xs: &PyList<T>, i: i64, x: T) -> Result<(), PyErr> {
    let mut v = xs.0.borrow_mut();
    let idx = py_at(i, v.len(), "list assignment index out of range")?;
    v[idx] = x;
    Ok(())
}
fn py_list_del<T>(xs: &PyList<T>, i: i64) -> Result<T, PyErr> {
    let mut v = xs.0.borrow_mut();
    let idx = py_at(i, v.len(), "list assignment index out of range")?;
    Ok(v.remove(idx))
}
fn py_list_slice<T: Clone>(xs: &PyList<T>, a: Option<i64>, b: Option<i64>, c: Option<i64>) -> Result<PyList<T>, PyErr> {
    let v = xs.0.borrow();
    Ok(PyList::from_vec(py_sliced(&v, a, b, c)?))
}
fn py_list_set_slice<T: Clone + 'static>(xs: &PyList<T>, a: Option<i64>, b: Option<i64>, it: PyIter<T>) -> Result<(), PyErr> {
    let all = it.collect_all()?;
    let mut v = xs.0.borrow_mut();
    let (x, y, _) = py_cut(v.len(), a, b, None)?;
    let start = x as usize;
    let end = y.max(x) as usize;
    v.splice(start..end, all);
    Ok(())
}
fn py_list_from<T: Clone + 'static>(it: PyIter<T>) -> Result<PyList<T>, PyErr> {
    Ok(PyList::from_vec(it.collect_all()?))
}
fn py_list_append<T>(xs: &PyList<T>, x: T) {
    xs.0.borrow_mut().push(x);
}
fn py_list_extend<T: Clone + 'static>(xs: &PyList<T>, it: PyIter<T>) -> Result<(), PyErr> {
    let all = it.collect_all()?;
    xs.0.borrow_mut().extend(all);
    Ok(())
}
fn py_list_insert<T>(xs: &PyList<T>, i: i64, x: T) {
    let mut v = xs.0.borrow_mut();
    let len = v.len() as i64;
    let at = if i < 0 { (i.saturating_add(len)).max(0) } else { i.min(len) } as usize;
    v.insert(at, x);
}
fn py_list_pop<T>(xs: &PyList<T>, i: Option<i64>) -> Result<T, PyErr> {
    let mut v = xs.0.borrow_mut();
    if v.is_empty() {
        return Err(PyErr::new("IndexError", "pop from empty list"));
    }
    match i {
        None => Ok(v.pop().unwrap()),
        Some(idx) => {
            let at = py_at(idx, v.len(), "pop index out of range")?;
            Ok(v.remove(at))
        }
    }
}
fn py_list_index<T: PyEq + PyRepr + Clone>(xs: &PyList<T>, x: &T, a: Option<i64>, b: Option<i64>) -> Result<i64, PyErr> {
    let v = xs.0.borrow().clone();
    let (from, to, _) = py_cut(v.len(), a, b, None)?;
    for i in (from as usize)..(to.max(from) as usize) {
        if v[i].py_item_eq(x)? {
            return Ok(i as i64);
        }
    }
    Err(PyErr::new("ValueError", format!("{} is not in list", x.py_repr()?)))
}
fn py_list_remove<T: PyEq + Clone>(xs: &PyList<T>, x: &T) -> Result<(), PyErr> {
    let v = xs.0.borrow().clone();
    for (i, y) in v.iter().enumerate() {
        if y.py_item_eq(x)? {
            xs.0.borrow_mut().remove(i);
            return Ok(());
        }
    }
    Err(PyErr::new("ValueError", "list.remove(x): x not in list"))
}
fn py_list_count<T: PyEq + Clone>(xs: &PyList<T>, x: &T) -> Result<i64, PyErr> {
    let v = xs.0.borrow().clone();
    let mut n = 0i64;
    for y in v.iter() {
        if y.py_item_eq(x)? {
            n += 1;
        }
    }
    Ok(n)
}
fn py_list_contains<T: PyEq + Clone>(xs: &PyList<T>, x: &T) -> Result<bool, PyErr> {
    let v = xs.0.borrow().clone();
    for y in v.iter() {
        if y.py_item_eq(x)? {
            return Ok(true);
        }
    }
    Ok(false)
}
fn py_list_reverse<T>(xs: &PyList<T>) {
    xs.0.borrow_mut().reverse();
}
fn py_list_clear<T>(xs: &PyList<T>) {
    xs.0.borrow_mut().clear();
}
fn py_list_copy<T: Clone>(xs: &PyList<T>) -> PyList<T> {
    PyList::from_vec(xs.0.borrow().clone())
}
fn py_list_concat<T: Clone>(a: &PyList<T>, b: &PyList<T>) -> PyList<T> {
    let mut out = a.0.borrow().clone();
    out.extend(b.0.borrow().iter().cloned());
    PyList::from_vec(out)
}
fn py_list_repeat<T: Clone>(xs: &PyList<T>, n: i64) -> PyList<T> {
    if n <= 0 {
        return PyList::new();
    }
    let src = xs.0.borrow();
    let mut out = Vec::with_capacity(src.len().saturating_mul(n as usize));
    for _ in 0..n {
        out.extend(src.iter().cloned());
    }
    PyList::from_vec(out)
}

// ---- PyVTuple (variable-length tuple) ----

struct PyVTuple<T>(Rc<Vec<T>>);

impl<T> Clone for PyVTuple<T> {
    fn clone(&self) -> Self { Self(Rc::clone(&self.0)) }
}
impl<T> PyVTuple<T> {
    fn from_vec(v: Vec<T>) -> Self { Self(Rc::new(v)) }
}
impl<T: PyEq> PyEq for PyVTuple<T> {
    fn py_eq(&self, other: &Self) -> Result<bool, PyErr> {
        if Rc::ptr_eq(&self.0, &other.0) {
            return Ok(true);
        }
        if self.0.len() != other.0.len() {
            return Ok(false);
        }
        for (a, b) in self.0.iter().zip(other.0.iter()) {
            if !a.py_item_eq(b)? {
                return Ok(false);
            }
        }
        Ok(true)
    }
}
impl<T: PyOrd> PyOrd for PyVTuple<T> {
    fn py_lt(&self, other: &Self) -> Result<bool, PyErr> {
        for (a, b) in self.0.iter().zip(other.0.iter()) {
            if !a.py_eq(b)? {
                return a.py_lt(b);
            }
        }
        Ok(self.0.len() < other.0.len())
    }
}
impl<T: PyHash> PyHash for PyVTuple<T> {
    fn py_hash(&self) -> Result<i64, PyErr> {
        let mut h: u64 = 0x345678;
        for item in self.0.iter() {
            h = (h ^ (item.py_hash()? as u64)).wrapping_mul(1000003);
        }
        Ok(py_fix_hash((h ^ (self.0.len() as u64)) as i64))
    }
}
impl<T: PyRepr> PyRepr for PyVTuple<T> {
    fn py_repr(&self) -> Result<String, PyErr> {
        let mut parts = Vec::with_capacity(self.0.len());
        for x in self.0.iter() {
            parts.push(x.py_repr()?);
        }
        if parts.len() == 1 {
            Ok(format!("({},)", parts[0]))
        } else {
            Ok(format!("({})", parts.join(", ")))
        }
    }
}
impl<T: PyRepr> PyStr for PyVTuple<T> {}
impl<T> PyTruth for PyVTuple<T> {
    fn py_truth(&self) -> Result<bool, PyErr> { Ok(!self.0.is_empty()) }
}
impl<T> PyLen for PyVTuple<T> {
    fn py_len(&self) -> i64 { self.0.len() as i64 }
}
impl<T: Clone + 'static> PyIntoIter<T> for PyVTuple<T> {
    fn py_into_iter(&self) -> PyIter<T> {
        let t = self.clone();
        let idx = Cell::new(0usize);
        PyIter::from_fn(move || {
            let i = idx.get();
            if i >= t.0.len() {
                None
            } else {
                idx.set(i + 1);
                Some(Ok(t.0[i].clone()))
            }
        })
    }
}

fn py_vtuple_from<T: Clone + 'static>(it: PyIter<T>) -> Result<PyVTuple<T>, PyErr> {
    Ok(PyVTuple::from_vec(it.collect_all()?))
}
fn py_vtuple_get<T: Clone>(t: &PyVTuple<T>, i: i64) -> Result<T, PyErr> {
    let idx = py_at(i, t.0.len(), "tuple index out of range")?;
    Ok(t.0[idx].clone())
}
fn py_vtuple_slice<T: Clone>(t: &PyVTuple<T>, a: Option<i64>, b: Option<i64>, c: Option<i64>) -> Result<PyVTuple<T>, PyErr> {
    Ok(PyVTuple::from_vec(py_sliced(&t.0, a, b, c)?))
}
fn py_vtuple_index<T: PyEq>(t: &PyVTuple<T>, x: &T) -> Result<i64, PyErr> {
    for (i, y) in t.0.iter().enumerate() {
        if y.py_item_eq(x)? {
            return Ok(i as i64);
        }
    }
    Err(PyErr::new("ValueError", "tuple.index(x): x not in tuple"))
}
fn py_vtuple_count<T: PyEq>(t: &PyVTuple<T>, x: &T) -> Result<i64, PyErr> {
    let mut n = 0i64;
    for y in t.0.iter() {
        if y.py_item_eq(x)? {
            n += 1;
        }
    }
    Ok(n)
}
fn py_vtuple_contains<T: PyEq>(t: &PyVTuple<T>, x: &T) -> Result<bool, PyErr> {
    for y in t.0.iter() {
        if y.py_item_eq(x)? {
            return Ok(true);
        }
    }
    Ok(false)
}
fn py_vtuple_concat<T: Clone>(a: &PyVTuple<T>, b: &PyVTuple<T>) -> PyVTuple<T> {
    let mut out = Vec::with_capacity(a.0.len() + b.0.len());
    out.extend(a.0.iter().cloned());
    out.extend(b.0.iter().cloned());
    PyVTuple::from_vec(out)
}
fn py_vtuple_repeat<T: Clone>(t: &PyVTuple<T>, n: i64) -> PyVTuple<T> {
    if n <= 0 {
        return PyVTuple::from_vec(Vec::new());
    }
    let mut out = Vec::with_capacity(t.0.len().saturating_mul(n as usize));
    for _ in 0..n {
        out.extend(t.0.iter().cloned());
    }
    PyVTuple::from_vec(out)
}

// ---- fixed tuple impls (arity 1..=12) ----

macro_rules! impl_tuple {
    (1 => $T0:ident) => {
        impl<$T0: PyEq> PyEq for ($T0,) {
            fn py_eq(&self, o: &Self) -> Result<bool, PyErr> { self.0.py_item_eq(&o.0) }
        }
        impl<$T0: PyOrd> PyOrd for ($T0,) {
            fn py_lt(&self, o: &Self) -> Result<bool, PyErr> {
                if !self.0.py_eq(&o.0)? { return self.0.py_lt(&o.0); }
                Ok(false)
            }
        }
        impl<$T0: PyHash> PyHash for ($T0,) {
            fn py_hash(&self) -> Result<i64, PyErr> {
                let mut h: u64 = 0x345678;
                h = (h ^ (self.0.py_hash()? as u64)).wrapping_mul(1000003);
                Ok(py_fix_hash((h ^ 1) as i64))
            }
        }
        impl<$T0: PyRepr> PyRepr for ($T0,) {
            fn py_repr(&self) -> Result<String, PyErr> { Ok(format!("({},)", self.0.py_repr()?)) }
        }
        impl<$T0: PyRepr> PyStr for ($T0,) {}
        impl<$T0> PyTruth for ($T0,) {
            fn py_truth(&self) -> Result<bool, PyErr> { Ok(true) }
        }
        impl<$T0> PyCounterZero for ($T0,) {}
    };
    ($n:expr => $($T:ident $i:tt),+) => {
        impl<$($T: PyEq),+> PyEq for ($($T),+) {
            fn py_eq(&self, o: &Self) -> Result<bool, PyErr> {
                $(if !self.$i.py_item_eq(&o.$i)? { return Ok(false); })+
                Ok(true)
            }
        }
        impl<$($T: PyOrd),+> PyOrd for ($($T),+) {
            fn py_lt(&self, o: &Self) -> Result<bool, PyErr> {
                $(if !self.$i.py_eq(&o.$i)? { return self.$i.py_lt(&o.$i); })+
                Ok(false)
            }
        }
        impl<$($T: PyHash),+> PyHash for ($($T),+) {
            fn py_hash(&self) -> Result<i64, PyErr> {
                let mut h: u64 = 0x345678;
                $(h = (h ^ (self.$i.py_hash()? as u64)).wrapping_mul(1000003);)+
                Ok(py_fix_hash((h ^ ($n as u64)) as i64))
            }
        }
        impl<$($T: PyRepr),+> PyRepr for ($($T),+) {
            fn py_repr(&self) -> Result<String, PyErr> {
                let parts = vec![$(self.$i.py_repr()?),+];
                Ok(format!("({})", parts.join(", ")))
            }
        }
        impl<$($T: PyRepr),+> PyStr for ($($T),+) {}
        impl<$($T),+> PyTruth for ($($T),+) {
            fn py_truth(&self) -> Result<bool, PyErr> { Ok(true) }
        }
        impl<$($T),+> PyCounterZero for ($($T),+) {}
    };
}

impl_tuple!(1 => T0);
impl_tuple!(2 => T0 0, T1 1);
impl_tuple!(3 => T0 0, T1 1, T2 2);
impl_tuple!(4 => T0 0, T1 1, T2 2, T3 3);
impl_tuple!(5 => T0 0, T1 1, T2 2, T3 3, T4 4);
impl_tuple!(6 => T0 0, T1 1, T2 2, T3 3, T4 4, T5 5);
impl_tuple!(7 => T0 0, T1 1, T2 2, T3 3, T4 4, T5 5, T6 6);
impl_tuple!(8 => T0 0, T1 1, T2 2, T3 3, T4 4, T5 5, T6 6, T7 7);
impl_tuple!(9 => T0 0, T1 1, T2 2, T3 3, T4 4, T5 5, T6 6, T7 7, T8 8);
impl_tuple!(10 => T0 0, T1 1, T2 2, T3 3, T4 4, T5 5, T6 6, T7 7, T8 8, T9 9);
impl_tuple!(11 => T0 0, T1 1, T2 2, T3 3, T4 4, T5 5, T6 6, T7 7, T8 8, T9 9, T10 10);
impl_tuple!(12 => T0 0, T1 1, T2 2, T3 3, T4 4, T5 5, T6 6, T7 7, T8 8, T9 9, T10 10, T11 11);

// ---- PyDeque ----

struct PyDeque<T>(Rc<RefCell<VecDeque<T>>>);

impl<T> Clone for PyDeque<T> {
    fn clone(&self) -> Self { Self(Rc::clone(&self.0)) }
}
impl<T> PyDeque<T> {
    fn new() -> Self { Self(Rc::new(RefCell::new(VecDeque::new()))) }
}
impl<T: PyEq + Clone> PyEq for PyDeque<T> {
    fn py_eq(&self, other: &Self) -> Result<bool, PyErr> {
        if Rc::ptr_eq(&self.0, &other.0) { return Ok(true); }
        let a: Vec<T> = self.0.borrow().iter().cloned().collect();
        let b: Vec<T> = other.0.borrow().iter().cloned().collect();
        if a.len() != b.len() { return Ok(false); }
        for (x, y) in a.iter().zip(b.iter()) {
            if !x.py_item_eq(y)? { return Ok(false); }
        }
        Ok(true)
    }
}
impl<T: PyRepr + Clone> PyRepr for PyDeque<T> {
    fn py_repr(&self) -> Result<String, PyErr> {
        let items: Vec<T> = self.0.borrow().iter().cloned().collect();
        let mut parts = Vec::with_capacity(items.len());
        for x in items.iter() { parts.push(x.py_repr()?); }
        Ok(format!("deque([{}])", parts.join(", ")))
    }
}
impl<T: PyRepr + Clone> PyStr for PyDeque<T> {}
impl<T> PyTruth for PyDeque<T> {
    fn py_truth(&self) -> Result<bool, PyErr> { Ok(!self.0.borrow().is_empty()) }
}
impl<T> PyLen for PyDeque<T> {
    fn py_len(&self) -> i64 { self.0.borrow().len() as i64 }
}
impl<T: Clone + 'static> PyIntoIter<T> for PyDeque<T> {
    fn py_into_iter(&self) -> PyIter<T> {
        let d = self.clone();
        let start_len = d.0.borrow().len();
        let idx = Cell::new(0usize);
        PyIter::from_fn(move || {
            let v = d.0.borrow();
            if v.len() != start_len {
                return Some(Err(PyErr::new("RuntimeError", "deque mutated during iteration")));
            }
            let i = idx.get();
            if i >= start_len {
                None
            } else {
                idx.set(i + 1);
                Some(Ok(v[i].clone()))
            }
        })
    }
}

fn py_deque_from<T: Clone + 'static>(it: PyIter<T>) -> Result<PyDeque<T>, PyErr> {
    Ok(PyDeque(Rc::new(RefCell::new(it.collect_all()?.into()))))
}
fn py_deque_get<T: Clone>(d: &PyDeque<T>, i: i64) -> Result<T, PyErr> {
    let v = d.0.borrow();
    let idx = py_at(i, v.len(), "deque index out of range")?;
    Ok(v[idx].clone())
}
fn py_deque_set<T>(d: &PyDeque<T>, i: i64, x: T) -> Result<(), PyErr> {
    let mut v = d.0.borrow_mut();
    let idx = py_at(i, v.len(), "deque index out of range")?;
    v[idx] = x;
    Ok(())
}
fn py_deque_append<T>(d: &PyDeque<T>, x: T) { d.0.borrow_mut().push_back(x); }
fn py_deque_appendleft<T>(d: &PyDeque<T>, x: T) { d.0.borrow_mut().push_front(x); }
fn py_deque_pop<T>(d: &PyDeque<T>) -> Result<T, PyErr> {
    d.0.borrow_mut().pop_back().ok_or_else(|| PyErr::new("IndexError", "pop from an empty deque"))
}
fn py_deque_popleft<T>(d: &PyDeque<T>) -> Result<T, PyErr> {
    d.0.borrow_mut().pop_front().ok_or_else(|| PyErr::new("IndexError", "pop from an empty deque"))
}
fn py_deque_extend<T: Clone + 'static>(d: &PyDeque<T>, it: PyIter<T>) -> Result<(), PyErr> {
    let all = it.collect_all()?;
    d.0.borrow_mut().extend(all);
    Ok(())
}
fn py_deque_extendleft<T: Clone + 'static>(d: &PyDeque<T>, it: PyIter<T>) -> Result<(), PyErr> {
    let all = it.collect_all()?;
    let mut v = d.0.borrow_mut();
    for x in all { v.push_front(x); }
    Ok(())
}
fn py_deque_clear<T>(d: &PyDeque<T>) { d.0.borrow_mut().clear(); }
fn py_deque_copy<T: Clone>(d: &PyDeque<T>) -> PyDeque<T> {
    PyDeque(Rc::new(RefCell::new(d.0.borrow().clone())))
}
fn py_deque_reverse<T>(d: &PyDeque<T>) {
    let mut v = d.0.borrow_mut();
    let mut rev: VecDeque<T> = v.drain(..).rev().collect();
    std::mem::swap(&mut *v, &mut rev);
}
fn py_deque_rotate<T>(d: &PyDeque<T>, n: Option<i64>) {
    let mut v = d.0.borrow_mut();
    let len = v.len();
    if len == 0 { return; }
    let by = (n.unwrap_or(1).rem_euclid(len as i64)) as usize;
    v.rotate_right(by);
}
fn py_deque_count<T: PyEq + Clone>(d: &PyDeque<T>, x: &T) -> Result<i64, PyErr> {
    let all: Vec<T> = d.0.borrow().iter().cloned().collect();
    let mut n = 0i64;
    for y in all.iter() { if y.py_item_eq(x)? { n += 1; } }
    Ok(n)
}
fn py_deque_contains<T: PyEq + Clone>(d: &PyDeque<T>, x: &T) -> Result<bool, PyErr> {
    let all: Vec<T> = d.0.borrow().iter().cloned().collect();
    for y in all.iter() { if y.py_item_eq(x)? { return Ok(true); } }
    Ok(false)
}

// ---- PyDict & Counter (insertion-ordered, deterministic BTreeMap hash index) ----

struct PyDictInner<K, V> {
    entries: Vec<Option<(K, V)>>,
    buckets: BTreeMap<i64, Vec<usize>>,
    len: usize,
    factory: Option<Rc<dyn Fn() -> Result<V, PyErr>>>,
    counter: bool,
}

impl<K, V> PyDictInner<K, V> {
    fn new(counter: bool) -> Self {
        Self { entries: Vec::new(), buckets: BTreeMap::new(), len: 0, factory: None, counter }
    }
}

struct PyDict<K, V>(Rc<RefCell<PyDictInner<K, V>>>);

impl<K, V> Clone for PyDict<K, V> {
    fn clone(&self) -> Self { Self(Rc::clone(&self.0)) }
}

impl<K, V> PyDict<K, V> {
    fn new() -> Self { Self(Rc::new(RefCell::new(PyDictInner::new(false)))) }
    fn new_counter() -> Self { Self(Rc::new(RefCell::new(PyDictInner::new(true)))) }
}

impl<K: PyEq + PyHash + Clone, V: Clone> PyDict<K, V> {
    fn find_slot(&self, key: &K) -> Result<(i64, Option<usize>), PyErr> {
        let h = key.py_hash()?;
        let idxs = self.0.borrow().buckets.get(&h).cloned().unwrap_or_default();
        for idx in idxs {
            let entry_key = self.0.borrow().entries[idx].as_ref().map(|(k, _)| k.clone());
            if let Some(ek) = entry_key {
                if ek.py_item_eq(key)? {
                    return Ok((h, Some(idx)));
                }
            }
        }
        Ok((h, None))
    }
    fn put(&self, key: K, val: V) -> Result<(), PyErr> {
        let (h, slot) = self.find_slot(&key)?;
        let mut inner = self.0.borrow_mut();
        if let Some(idx) = slot {
            if let Some(entry) = inner.entries[idx].as_mut() {
                entry.1 = val;
            }
        } else {
            let idx = inner.entries.len();
            inner.entries.push(Some((key, val)));
            inner.buckets.entry(h).or_default().push(idx);
            inner.len += 1;
        }
        Ok(())
    }
    fn remove_slot(&self, key: &K) -> Result<Option<(K, V)>, PyErr> {
        let (h, slot) = self.find_slot(key)?;
        if let Some(idx) = slot {
            let mut inner = self.0.borrow_mut();
            let removed = inner.entries[idx].take();
            if let Some(list) = inner.buckets.get_mut(&h) {
                list.retain(|&i| i != idx);
                if list.is_empty() {
                    inner.buckets.remove(&h);
                }
            }
            if removed.is_some() {
                inner.len -= 1;
            }
            return Ok(removed);
        }
        Ok(None)
    }
    fn from_pairs(pairs: Vec<(K, V)>) -> Result<Self, PyErr> {
        let d = Self::new();
        for (k, v) in pairs { d.put(k, v)?; }
        Ok(d)
    }
    fn entries_snapshot(&self) -> Vec<(K, V)> {
        self.0.borrow().entries.iter().filter_map(|e| e.clone()).collect()
    }
}

impl<K: PyEq + PyHash + Clone, V: PyEq + Clone> PyEq for PyDict<K, V> {
    fn py_eq(&self, other: &Self) -> Result<bool, PyErr> {
        if Rc::ptr_eq(&self.0, &other.0) { return Ok(true); }
        if self.0.borrow().len != other.0.borrow().len { return Ok(false); }
        let items = self.entries_snapshot();
        for (k, v) in items.iter() {
            let (_, slot) = other.find_slot(k)?;
            match slot {
                None => return Ok(false),
                Some(idx) => {
                    let ov = other.0.borrow().entries[idx].as_ref().unwrap().1.clone();
                    if !v.py_item_eq(&ov)? { return Ok(false); }
                }
            }
        }
        Ok(true)
    }
}

impl<K: PyRepr + Clone, V: PyRepr + Clone> PyRepr for PyDict<K, V> {
    fn py_repr(&self) -> Result<String, PyErr> {
        let (has_factory, is_counter) = {
            let inner = self.0.borrow();
            (inner.factory.is_some(), inner.counter)
        };
        if has_factory {
            py_trap("the text of a defaultdict");
        }
        let mut rows: Vec<(K, V)> = self.0.borrow().entries.iter().filter_map(|e| e.clone()).collect();
        if is_counter {
            if rows.is_empty() {
                return Ok("Counter()".to_string());
            }
            rows.sort_by(|a, b| {
                let av = a.1.py_as_i64().unwrap_or(0);
                let bv = b.1.py_as_i64().unwrap_or(0);
                bv.cmp(&av)
            });
        }
        let mut parts = Vec::with_capacity(rows.len());
        for (k, v) in rows.iter() {
            parts.push(format!("{}: {}", k.py_repr()?, v.py_repr()?));
        }
        let body = format!("{{{}}}", parts.join(", "));
        Ok(if is_counter { format!("Counter({})", body) } else { body })
    }
}
impl<K: PyRepr + Clone, V: PyRepr + Clone> PyStr for PyDict<K, V> {}
impl<K, V> PyTruth for PyDict<K, V> {
    fn py_truth(&self) -> Result<bool, PyErr> { Ok(self.0.borrow().len != 0) }
}
impl<K, V> PyLen for PyDict<K, V> {
    fn py_len(&self) -> i64 { self.0.borrow().len as i64 }
}
impl<K: PyEq + PyHash + Clone + 'static, V: Clone + 'static> PyIntoIter<K> for PyDict<K, V> {
    fn py_into_iter(&self) -> PyIter<K> {
        py_dict_keys(self)
    }
}

fn py_dict_keys<K: Clone + 'static, V: 'static>(d: &PyDict<K, V>) -> PyIter<K> {
    let dict = d.clone();
    let start_len = dict.0.borrow().len;
    let idx = Cell::new(0usize);
    PyIter::from_fn(move || {
        let inner = dict.0.borrow();
        if inner.len != start_len {
            return Some(Err(PyErr::new("RuntimeError", "dictionary changed size during iteration")));
        }
        let mut i = idx.get();
        while i < inner.entries.len() {
            if let Some((k, _)) = &inner.entries[i] {
                idx.set(i + 1);
                return Some(Ok(k.clone()));
            }
            i += 1;
        }
        idx.set(i);
        None
    })
}
fn py_dict_values<K: 'static, V: Clone + 'static>(d: &PyDict<K, V>) -> PyIter<V> {
    let dict = d.clone();
    let start_len = dict.0.borrow().len;
    let idx = Cell::new(0usize);
    PyIter::from_fn(move || {
        let inner = dict.0.borrow();
        if inner.len != start_len {
            return Some(Err(PyErr::new("RuntimeError", "dictionary changed size during iteration")));
        }
        let mut i = idx.get();
        while i < inner.entries.len() {
            if let Some((_, v)) = &inner.entries[i] {
                idx.set(i + 1);
                return Some(Ok(v.clone()));
            }
            i += 1;
        }
        idx.set(i);
        None
    })
}
fn py_dict_items<K: Clone + 'static, V: Clone + 'static>(d: &PyDict<K, V>) -> PyIter<(K, V)> {
    let dict = d.clone();
    let start_len = dict.0.borrow().len;
    let idx = Cell::new(0usize);
    PyIter::from_fn(move || {
        let inner = dict.0.borrow();
        if inner.len != start_len {
            return Some(Err(PyErr::new("RuntimeError", "dictionary changed size during iteration")));
        }
        let mut i = idx.get();
        while i < inner.entries.len() {
            if let Some((k, v)) = &inner.entries[i] {
                idx.set(i + 1);
                return Some(Ok((k.clone(), v.clone())));
            }
            i += 1;
        }
        idx.set(i);
        None
    })
}

fn py_dict_from<K: PyEq + PyHash + Clone + 'static, V: Clone + 'static>(it: PyIter<(K, V)>) -> Result<PyDict<K, V>, PyErr> {
    let d = PyDict::new();
    for (k, v) in it.collect_all()? { d.put(k, v)?; }
    Ok(d)
}
fn py_dict_plain<K: PyEq + PyHash + Clone, V: Clone>(other: &PyDict<K, V>) -> Result<PyDict<K, V>, PyErr> {
    let d = PyDict::new();
    for (k, v) in other.entries_snapshot() { d.put(k, v)?; }
    Ok(d)
}
fn py_dict_copy<K: PyEq + PyHash + Clone, V: Clone>(other: &PyDict<K, V>) -> Result<PyDict<K, V>, PyErr> {
    let d = py_dict_plain(other)?;
    let (fac, ctr) = {
        let inner = other.0.borrow();
        (inner.factory.clone(), inner.counter)
    };
    let mut di = d.0.borrow_mut();
    di.factory = fac;
    di.counter = ctr;
    drop(di);
    Ok(d)
}
fn py_defaultdict<K, V>(factory: Rc<dyn Fn() -> Result<V, PyErr>>) -> PyDict<K, V> {
    let d = PyDict::new();
    d.0.borrow_mut().factory = Some(factory);
    d
}
fn py_dict_get<K: PyEq + PyHash + PyRepr + Clone, V: Clone + PyCounterZero>(d: &PyDict<K, V>, key: &K) -> Result<V, PyErr> {
    let (_, slot) = d.find_slot(key)?;
    if let Some(idx) = slot {
        return Ok(d.0.borrow().entries[idx].as_ref().unwrap().1.clone());
    }
    let (is_ctr, fac) = {
        let inner = d.0.borrow();
        (inner.counter, inner.factory.clone())
    };
    if is_ctr {
        if let Some(z) = V::py_counter_zero() {
            return Ok(z);
        }
    }
    if let Some(f) = fac {
        let made = f()?;
        d.put(key.clone(), made.clone())?;
        return Ok(made);
    }
    Err(PyErr::new("KeyError", key.py_repr()?))
}
fn py_dict_set<K: PyEq + PyHash + Clone, V: Clone>(d: &PyDict<K, V>, key: K, val: V) -> Result<(), PyErr> {
    d.put(key, val)
}
fn py_dict_find<K: PyEq + PyHash + Clone, V: Clone>(d: &PyDict<K, V>, key: &K) -> Result<Option<V>, PyErr> {
    let (_, slot) = d.find_slot(key)?;
    Ok(slot.map(|idx| d.0.borrow().entries[idx].as_ref().unwrap().1.clone()))
}
fn py_dict_find_opt<K: PyEq + PyHash + Clone, V: Clone>(d: &PyDict<K, Option<V>>, key: &K) -> Result<Option<V>, PyErr> {
    let (_, slot) = d.find_slot(key)?;
    Ok(slot.and_then(|idx| d.0.borrow().entries[idx].as_ref().unwrap().1.clone()))
}
fn py_dict_get_or<K: PyEq + PyHash + Clone, V: Clone>(d: &PyDict<K, V>, key: &K, other: V) -> Result<V, PyErr> {
    let (_, slot) = d.find_slot(key)?;
    Ok(match slot {
        Some(idx) => d.0.borrow().entries[idx].as_ref().unwrap().1.clone(),
        None => other,
    })
}
fn py_dict_contains<K: PyEq + PyHash + Clone, V: Clone>(d: &PyDict<K, V>, key: &K) -> Result<bool, PyErr> {
    Ok(d.find_slot(key)?.1.is_some())
}
fn py_dict_del<K: PyEq + PyHash + PyRepr + Clone, V: Clone>(d: &PyDict<K, V>, key: &K) -> Result<(), PyErr> {
    let removed = d.remove_slot(key)?;
    if removed.is_none() && !d.0.borrow().counter {
        return Err(PyErr::new("KeyError", key.py_repr()?));
    }
    Ok(())
}
fn py_dict_pop<K: PyEq + PyHash + PyRepr + Clone, V: Clone>(d: &PyDict<K, V>, key: &K) -> Result<V, PyErr> {
    match d.remove_slot(key)? {
        Some((_, v)) => Ok(v),
        None => Err(PyErr::new("KeyError", key.py_repr()?)),
    }
}
fn py_dict_pop_default<K: PyEq + PyHash + Clone, V: Clone>(d: &PyDict<K, V>, key: &K, other: V) -> Result<V, PyErr> {
    Ok(match d.remove_slot(key)? {
        Some((_, v)) => v,
        None => other,
    })
}
fn py_dict_pop_opt<K: PyEq + PyHash + Clone, V: Clone>(d: &PyDict<K, V>, key: &K) -> Result<Option<V>, PyErr> {
    Ok(d.remove_slot(key)?.map(|(_, v)| v))
}
fn py_dict_popitem<K: PyEq + PyHash + Clone, V: Clone>(d: &PyDict<K, V>) -> Result<(K, V), PyErr> {
    let last_key = {
        let inner = d.0.borrow();
        inner.entries.iter().rev().find_map(|e| e.as_ref().map(|(k, _)| k.clone()))
    };
    match last_key {
        Some(k) => Ok(d.remove_slot(&k)?.unwrap()),
        None => Err(PyErr::new("KeyError", "'popitem(): dictionary is empty'")),
    }
}
fn py_dict_setdefault<K: PyEq + PyHash + Clone, V: Clone>(d: &PyDict<K, V>, key: K, val: V) -> Result<V, PyErr> {
    let (_, slot) = d.find_slot(&key)?;
    if let Some(idx) = slot {
        return Ok(d.0.borrow().entries[idx].as_ref().unwrap().1.clone());
    }
    d.put(key, val.clone())?;
    Ok(val)
}
fn py_dict_update<K: PyEq + PyHash + Clone, V: Clone>(d: &PyDict<K, V>, other: &PyDict<K, V>) -> Result<(), PyErr> {
    for (k, v) in other.entries_snapshot() { d.put(k, v)?; }
    Ok(())
}
fn py_dict_or<K: PyEq + PyHash + Clone, V: Clone>(a: &PyDict<K, V>, b: &PyDict<K, V>) -> Result<PyDict<K, V>, PyErr> {
    let d = py_dict_copy(a)?;
    py_dict_update(&d, b)?;
    Ok(d)
}
fn py_dict_clear<K, V>(d: &PyDict<K, V>) {
    let mut inner = d.0.borrow_mut();
    inner.entries.clear();
    inner.buckets.clear();
    inner.len = 0;
}

// ---- Counter helpers (PyDict<K, i64> with counter=true) ----

fn py_counter_from<K: PyEq + PyHash + Clone + 'static>(it: PyIter<K>) -> Result<PyDict<K, i64>, PyErr> {
    let d = PyDict::new_counter();
    py_counter_update(&d, it)?;
    Ok(d)
}
fn py_counter_update<K: PyEq + PyHash + Clone + 'static>(d: &PyDict<K, i64>, it: PyIter<K>) -> Result<(), PyErr> {
    for x in it.collect_all()? {
        let (_, slot) = d.find_slot(&x)?;
        if let Some(idx) = slot {
            let mut inner = d.0.borrow_mut();
            if let Some(entry) = inner.entries[idx].as_mut() {
                entry.1 = py_int_add(entry.1, 1);
            }
        } else {
            d.put(x, 1)?;
        }
    }
    Ok(())
}
fn py_counter_total<K: Clone>(d: &PyDict<K, i64>) -> i64 {
    let mut total = 0i64;
    for (_, v) in d.0.borrow().entries.iter().filter_map(|e| e.as_ref()) {
        total = py_int_add(total, *v);
    }
    total
}
fn py_counter_most_common<K: Clone>(d: &PyDict<K, i64>, count: Option<i64>) -> PyList<(K, i64)> {
    let mut rows: Vec<(K, i64)> = d.0.borrow().entries.iter().filter_map(|e| e.clone()).collect();
    rows.sort_by(|a, b| b.1.cmp(&a.1));
    if let Some(n) = count {
        rows.truncate(n.max(0) as usize);
    }
    PyList::from_vec(rows)
}
fn py_counter_add<K: PyEq + PyHash + Clone>(a: &PyDict<K, i64>, b: &PyDict<K, i64>) -> Result<PyDict<K, i64>, PyErr> {
    let out = PyDict::new_counter();
    for (k, v) in a.entries_snapshot() {
        let bv = py_dict_find(b, &k)?.unwrap_or(0);
        let n = py_int_add(v, bv);
        if n > 0 { out.put(k, n)?; }
    }
    for (k, v) in b.entries_snapshot() {
        if !py_dict_contains(a, &k)? && v > 0 {
            out.put(k, v)?;
        }
    }
    Ok(out)
}
fn py_counter_sub<K: PyEq + PyHash + Clone>(a: &PyDict<K, i64>, b: &PyDict<K, i64>) -> Result<PyDict<K, i64>, PyErr> {
    let out = PyDict::new_counter();
    for (k, v) in a.entries_snapshot() {
        let bv = py_dict_find(b, &k)?.unwrap_or(0);
        let n = py_int_sub(v, bv);
        if n > 0 { out.put(k, n)?; }
    }
    for (k, v) in b.entries_snapshot() {
        if !py_dict_contains(a, &k)? && v < 0 {
            out.put(k, py_int_neg(v))?;
        }
    }
    Ok(out)
}

// ---- PySet (backed by PyDict<T, ()> for deterministic order) ----

struct PySet<T>(PyDict<T, ()>);

impl<T> Clone for PySet<T> {
    fn clone(&self) -> Self { Self(self.0.clone()) }
}
impl<T> PySet<T> {
    fn new() -> Self { Self(PyDict::new()) }
}
impl<T: PyEq + PyHash + Clone> PySet<T> {
    fn from_vec(items: Vec<T>) -> Result<Self, PyErr> {
        let s = Self::new();
        for x in items { s.0.put(x, ())?; }
        Ok(s)
    }
    fn snapshot(&self) -> Vec<T> {
        self.0.0.borrow().entries.iter().filter_map(|e| e.as_ref().map(|(k, _)| k.clone())).collect()
    }
}
impl<T: PyEq + PyHash + Clone> PyEq for PySet<T> {
    fn py_eq(&self, other: &Self) -> Result<bool, PyErr> {
        if Rc::ptr_eq(&self.0.0, &other.0.0) { return Ok(true); }
        if self.0.0.borrow().len != other.0.0.borrow().len { return Ok(false); }
        py_set_issubset(self, other)
    }
}
impl<T: PyEq + PyHash + Clone> PyOrd for PySet<T> {
    fn py_lt(&self, other: &Self) -> Result<bool, PyErr> {
        py_set_lt(self, other)
    }
}
impl<T: PyRepr + PyEq + PyHash + Clone> PyRepr for PySet<T> {
    fn py_repr(&self) -> Result<String, PyErr> {
        let items = self.snapshot();
        if items.is_empty() {
            Ok("set()".to_string())
        } else if items.len() == 1 {
            Ok(format!("{{{}}}", items[0].py_repr()?))
        } else {
            py_trap("the printed order of a set");
        }
    }
}
impl<T: PyRepr + PyEq + PyHash + Clone> PyStr for PySet<T> {}
impl<T> PyTruth for PySet<T> {
    fn py_truth(&self) -> Result<bool, PyErr> { Ok(self.0.0.borrow().len != 0) }
}
impl<T> PyLen for PySet<T> {
    fn py_len(&self) -> i64 { self.0.0.borrow().len as i64 }
}
impl<T: PyEq + PyHash + Clone + 'static> PyIntoIter<T> for PySet<T> {
    fn py_into_iter(&self) -> PyIter<T> {
        py_dict_keys(&self.0)
    }
}

fn py_set_from<T: PyEq + PyHash + Clone + 'static>(it: PyIter<T>) -> Result<PySet<T>, PyErr> {
    PySet::from_vec(it.collect_all()?)
}
fn py_set_add<T: PyEq + PyHash + Clone>(s: &PySet<T>, x: T) -> Result<(), PyErr> {
    s.0.put(x, ())
}
fn py_set_discard<T: PyEq + PyHash + Clone>(s: &PySet<T>, x: &T) -> Result<(), PyErr> {
    let _ = s.0.remove_slot(x)?;
    Ok(())
}
fn py_set_remove<T: PyEq + PyHash + PyRepr + Clone>(s: &PySet<T>, x: &T) -> Result<(), PyErr> {
    if s.0.remove_slot(x)?.is_none() {
        return Err(PyErr::new("KeyError", x.py_repr()?));
    }
    Ok(())
}
fn py_set_contains<T: PyEq + PyHash + Clone>(s: &PySet<T>, x: &T) -> Result<bool, PyErr> {
    py_dict_contains(&s.0, x)
}
fn py_set_clear<T>(s: &PySet<T>) { py_dict_clear(&s.0); }
fn py_set_copy<T: PyEq + PyHash + Clone>(s: &PySet<T>) -> Result<PySet<T>, PyErr> {
    PySet::from_vec(s.snapshot())
}
fn py_set_update<T: PyEq + PyHash + Clone + 'static>(s: &PySet<T>, it: PyIter<T>) -> Result<(), PyErr> {
    for x in it.collect_all()? { py_set_add(s, x)?; }
    Ok(())
}
fn py_set_union<T: PyEq + PyHash + Clone + 'static>(s: &PySet<T>, it: PyIter<T>) -> Result<PySet<T>, PyErr> {
    let out = py_set_copy(s)?;
    py_set_update(&out, it)?;
    Ok(out)
}
fn py_set_intersection<T: PyEq + PyHash + Clone + 'static>(s: &PySet<T>, it: PyIter<T>) -> Result<PySet<T>, PyErr> {
    let out = PySet::new();
    for x in it.collect_all()? {
        if py_set_contains(s, &x)? { py_set_add(&out, x)?; }
    }
    Ok(out)
}
fn py_set_difference<T: PyEq + PyHash + Clone + 'static>(s: &PySet<T>, it: PyIter<T>) -> Result<PySet<T>, PyErr> {
    let out = py_set_copy(s)?;
    for x in it.collect_all()? { py_set_discard(&out, &x)?; }
    Ok(out)
}
fn py_set_or<T: PyEq + PyHash + Clone + 'static>(a: &PySet<T>, b: &PySet<T>) -> Result<PySet<T>, PyErr> {
    py_set_union(a, b.py_into_iter())
}
fn py_set_and<T: PyEq + PyHash + Clone + 'static>(a: &PySet<T>, b: &PySet<T>) -> Result<PySet<T>, PyErr> {
    py_set_intersection(a, b.py_into_iter())
}
fn py_set_sub<T: PyEq + PyHash + Clone + 'static>(a: &PySet<T>, b: &PySet<T>) -> Result<PySet<T>, PyErr> {
    py_set_difference(a, b.py_into_iter())
}
fn py_set_xor<T: PyEq + PyHash + Clone + 'static>(a: &PySet<T>, b: &PySet<T>) -> Result<PySet<T>, PyErr> {
    let left = py_set_sub(a, b)?;
    let right = py_set_sub(b, a)?;
    py_set_or(&left, &right)
}
fn py_set_iand<T: PyEq + PyHash + Clone>(a: &PySet<T>, b: &PySet<T>) -> Result<(), PyErr> {
    for x in a.snapshot() {
        if !py_set_contains(b, &x)? { py_set_discard(a, &x)?; }
    }
    Ok(())
}
fn py_set_isub<T: PyEq + PyHash + Clone>(a: &PySet<T>, b: &PySet<T>) -> Result<(), PyErr> {
    for x in b.snapshot() { py_set_discard(a, &x)?; }
    Ok(())
}
fn py_set_ixor<T: PyEq + PyHash + Clone>(a: &PySet<T>, b: &PySet<T>) -> Result<(), PyErr> {
    for x in b.snapshot() {
        if py_set_contains(a, &x)? { py_set_discard(a, &x)?; } else { py_set_add(a, x)?; }
    }
    Ok(())
}
fn py_set_issubset<T: PyEq + PyHash + Clone>(a: &PySet<T>, b: &PySet<T>) -> Result<bool, PyErr> {
    for x in a.snapshot() {
        if !py_set_contains(b, &x)? { return Ok(false); }
    }
    Ok(true)
}
fn py_set_issuperset<T: PyEq + PyHash + Clone>(a: &PySet<T>, b: &PySet<T>) -> Result<bool, PyErr> {
    py_set_issubset(b, a)
}
fn py_set_isdisjoint<T: PyEq + PyHash + Clone>(a: &PySet<T>, b: &PySet<T>) -> Result<bool, PyErr> {
    for x in a.snapshot() {
        if py_set_contains(b, &x)? { return Ok(false); }
    }
    Ok(true)
}
fn py_set_le<T: PyEq + PyHash + Clone>(a: &PySet<T>, b: &PySet<T>) -> Result<bool, PyErr> {
    py_set_issubset(a, b)
}
fn py_set_ge<T: PyEq + PyHash + Clone>(a: &PySet<T>, b: &PySet<T>) -> Result<bool, PyErr> {
    py_set_issubset(b, a)
}
fn py_set_lt<T: PyEq + PyHash + Clone>(a: &PySet<T>, b: &PySet<T>) -> Result<bool, PyErr> {
    Ok(a.py_len() < b.py_len() && py_set_issubset(a, b)?)
}
fn py_set_gt<T: PyEq + PyHash + Clone>(a: &PySet<T>, b: &PySet<T>) -> Result<bool, PyErr> {
    py_set_lt(b, a)
}

// ---- PyIter ----

struct PyIter<T>(Rc<RefCell<Box<dyn FnMut() -> Option<Result<T, PyErr>>>>>);

impl<T> Clone for PyIter<T> {
    fn clone(&self) -> Self { Self(Rc::clone(&self.0)) }
}
impl<T: 'static> PyIter<T> {
    fn from_fn<F: FnMut() -> Option<Result<T, PyErr>> + 'static>(f: F) -> Self {
        Self(Rc::new(RefCell::new(Box::new(f))))
    }
    fn from_vec(v: Vec<T>) -> Self {
        let mut it = v.into_iter();
        Self::from_fn(move || it.next().map(Ok))
    }
    fn py_next_raw(&self) -> Option<Result<T, PyErr>> {
        let mut f = self.0.borrow_mut();
        f()
    }
    fn collect_all(&self) -> Result<Vec<T>, PyErr> {
        let mut out = Vec::new();
        while let Some(step) = self.py_next_raw() {
            out.push(step?);
        }
        Ok(out)
    }
}
impl<T: Clone + 'static> PyIntoIter<T> for PyIter<T> {
    fn py_into_iter(&self) -> PyIter<T> { self.clone() }
}

fn py_iter<T, S: PyIntoIter<T>>(src: &S) -> PyIter<T> {
    src.py_into_iter()
}
fn py_iter_any_order<T, S: PyIntoIter<T>>(src: &S) -> PyIter<T> {
    src.py_into_iter()
}
fn py_next<T: 'static>(it: &PyIter<T>) -> Result<T, PyErr> {
    match it.py_next_raw() {
        Some(r) => r,
        None => Err(PyErr::new("StopIteration", "")),
    }
}
fn py_next_opt<T: 'static>(it: &PyIter<T>) -> Result<Option<T>, PyErr> {
    match it.py_next_raw() {
        Some(Ok(v)) => Ok(Some(v)),
        Some(Err(e)) => Err(e),
        None => Ok(None),
    }
}
fn py_iter_contains<T: PyEq + 'static>(it: &PyIter<T>, x: &T) -> Result<bool, PyErr> {
    while let Some(step) = it.py_next_raw() {
        if step?.py_item_eq(x)? {
            return Ok(true);
        }
    }
    Ok(false)
}
fn py_range(start: i64, stop: i64, step: i64) -> PyIter<i64> {
    if step == 0 {
        let done = Cell::new(false);
        return PyIter::from_fn(move || {
            if done.get() { None } else {
                done.set(true);
                Some(Err(PyErr::new("ValueError", "range() arg 3 must not be zero")))
            }
        });
    }
    let next = Cell::new(Some(start));
    PyIter::from_fn(move || {
        let cur = next.get()?;
        if if step > 0 { cur >= stop } else { cur <= stop } {
            next.set(None);
            return None;
        }
        next.set(cur.checked_add(step));
        Some(Ok(cur))
    })
}
fn py_enumerate<T: 'static>(it: PyIter<T>, start: i64) -> PyIter<(i64, T)> {
    let idx = Cell::new(start);
    PyIter::from_fn(move || {
        match it.py_next_raw() {
            Some(Ok(v)) => {
                let i = idx.get();
                idx.set(i.wrapping_add(1));
                Some(Ok((i, v)))
            }
            Some(Err(e)) => Some(Err(e)),
            None => None,
        }
    })
}
fn py_zip2<A: 'static, B: 'static>(a: PyIter<A>, b: PyIter<B>) -> PyIter<(A, B)> {
    PyIter::from_fn(move || {
        let x = match a.py_next_raw()? { Ok(v) => v, Err(e) => return Some(Err(e)) };
        let y = match b.py_next_raw()? { Ok(v) => v, Err(e) => return Some(Err(e)) };
        Some(Ok((x, y)))
    })
}
fn py_zip3<A: 'static, B: 'static, C: 'static>(a: PyIter<A>, b: PyIter<B>, c: PyIter<C>) -> PyIter<(A, B, C)> {
    PyIter::from_fn(move || {
        let x = match a.py_next_raw()? { Ok(v) => v, Err(e) => return Some(Err(e)) };
        let y = match b.py_next_raw()? { Ok(v) => v, Err(e) => return Some(Err(e)) };
        let z = match c.py_next_raw()? { Ok(v) => v, Err(e) => return Some(Err(e)) };
        Some(Ok((x, y, z)))
    })
}
fn py_zip_rows<T: Clone + 'static>(rows: PyIter<PyList<T>>) -> PyIter<PyVTuple<T>> {
    let mut cache: Option<Vec<Vec<T>>> = None;
    let idx = Cell::new(0usize);
    PyIter::from_fn(move || {
        if cache.is_none() {
            let collected = match rows.collect_all() {
                Ok(v) => v,
                Err(e) => return Some(Err(e)),
            };
            cache = Some(collected.into_iter().map(|r| r.0.borrow().clone()).collect());
        }
        let all = cache.as_ref().unwrap();
        let min_len = all.iter().map(|r| r.len()).min().unwrap_or(0);
        let i = idx.get();
        if i >= min_len {
            None
        } else {
            idx.set(i + 1);
            Some(Ok(PyVTuple::from_vec(all.iter().map(|r| r[i].clone()).collect())))
        }
    })
}
fn py_map<A: 'static, B: 'static>(f: Rc<dyn Fn(A) -> Result<B, PyErr>>, it: PyIter<A>) -> PyIter<B> {
    PyIter::from_fn(move || match it.py_next_raw()? {
        Ok(x) => Some(f(x)),
        Err(e) => Some(Err(e)),
    })
}
fn py_filter<A: Clone + 'static>(f: Rc<dyn Fn(A) -> Result<bool, PyErr>>, it: PyIter<A>) -> PyIter<A> {
    PyIter::from_fn(move || {
        while let Some(step) = it.py_next_raw() {
            let x = match step { Ok(v) => v, Err(e) => return Some(Err(e)) };
            match f(x.clone()) {
                Ok(true) => return Some(Ok(x)),
                Ok(false) => continue,
                Err(e) => return Some(Err(e)),
            }
        }
        None
    })
}
fn py_reversed<T: Clone + 'static>(it: PyIter<T>) -> PyIter<T> {
    let mut cache: Option<Vec<T>> = None;
    PyIter::from_fn(move || {
        if cache.is_none() {
            match it.collect_all() {
                Ok(v) => cache = Some(v),
                Err(e) => return Some(Err(e)),
            }
        }
        cache.as_mut().unwrap().pop().map(Ok)
    })
}
fn py_unpack<T: Clone + 'static>(it: PyIter<T>, count: i64, more: bool) -> Result<PyList<T>, PyErr> {
    let all = it.collect_all()?;
    let n = count as usize;
    if all.len() < n {
        return Err(PyErr::new(
            "ValueError",
            format!("not enough values to unpack (expected {}{}, got {})", if more { "at least " } else { "" }, n, all.len()),
        ));
    }
    if all.len() > n && !more {
        return Err(PyErr::new("ValueError", format!("too many values to unpack (expected {})", n)));
    }
    Ok(PyList::from_vec(all))
}

// ---- sorting, min, max, sum ----

fn py_sort_plain<T: PyOrd + Clone>(mut xs: Vec<T>, back: bool) -> Result<Vec<T>, PyErr> {
    if back { xs.reverse(); }
    let mut err: Option<PyErr> = None;
    xs.sort_by(|a, b| {
        if err.is_some() { return std::cmp::Ordering::Equal; }
        match a.py_lt(b) {
            Ok(true) => std::cmp::Ordering::Less,
            Ok(false) => match b.py_lt(a) {
                Ok(true) => std::cmp::Ordering::Greater,
                Ok(false) => std::cmp::Ordering::Equal,
                Err(e) => { err = Some(e); std::cmp::Ordering::Equal }
            },
            Err(e) => { err = Some(e); std::cmp::Ordering::Equal }
        }
    });
    if let Some(e) = err { return Err(e); }
    if back { xs.reverse(); }
    Ok(xs)
}

fn py_sort_by_key<T: Clone, K: PyOrd>(xs: Vec<T>, key: Rc<dyn Fn(T) -> Result<K, PyErr>>, back: bool) -> Result<Vec<T>, PyErr> {
    let mut rows: Vec<(K, T)> = Vec::with_capacity(xs.len());
    for x in xs {
        let k = key(x.clone())?;
        rows.push((k, x));
    }
    if back { rows.reverse(); }
    let mut err: Option<PyErr> = None;
    rows.sort_by(|a, b| {
        if err.is_some() { return std::cmp::Ordering::Equal; }
        match a.0.py_lt(&b.0) {
            Ok(true) => std::cmp::Ordering::Less,
            Ok(false) => match b.0.py_lt(&a.0) {
                Ok(true) => std::cmp::Ordering::Greater,
                Ok(false) => std::cmp::Ordering::Equal,
                Err(e) => { err = Some(e); std::cmp::Ordering::Equal }
            },
            Err(e) => { err = Some(e); std::cmp::Ordering::Equal }
        }
    });
    if let Some(e) = err { return Err(e); }
    if back { rows.reverse(); }
    Ok(rows.into_iter().map(|(_, v)| v).collect())
}

fn py_sorted<T: PyOrd + Clone + 'static>(it: PyIter<T>, back: bool) -> Result<PyList<T>, PyErr> {
    Ok(PyList::from_vec(py_sort_plain(it.collect_all()?, back)?))
}
fn py_sorted_by<T: Clone + 'static, K: PyOrd>(it: PyIter<T>, key: Rc<dyn Fn(T) -> Result<K, PyErr>>, back: bool) -> Result<PyList<T>, PyErr> {
    Ok(PyList::from_vec(py_sort_by_key(it.collect_all()?, key, back)?))
}
fn py_list_sort<T: PyOrd + Clone>(xs: &PyList<T>, back: bool) -> Result<(), PyErr> {
    let sorted = py_sort_plain(xs.0.borrow().clone(), back)?;
    *xs.0.borrow_mut() = sorted;
    Ok(())
}
fn py_list_sort_by<T: Clone, K: PyOrd>(xs: &PyList<T>, key: Rc<dyn Fn(T) -> Result<K, PyErr>>, back: bool) -> Result<(), PyErr> {
    let sorted = py_sort_by_key(xs.0.borrow().clone(), key, back)?;
    *xs.0.borrow_mut() = sorted;
    Ok(())
}

fn py_min<T: PyOrd + Clone + 'static>(it: PyIter<T>) -> Result<T, PyErr> {
    py_min_opt(it)?.ok_or_else(|| PyErr::new("ValueError", "min() iterable argument is empty"))
}
fn py_max<T: PyOrd + Clone + 'static>(it: PyIter<T>) -> Result<T, PyErr> {
    py_max_opt(it)?.ok_or_else(|| PyErr::new("ValueError", "max() iterable argument is empty"))
}
fn py_min_opt<T: PyOrd + Clone + 'static>(it: PyIter<T>) -> Result<Option<T>, PyErr> {
    let mut best: Option<T> = None;
    while let Some(step) = it.py_next_raw() {
        let x = step?;
        match &best {
            None => best = Some(x),
            Some(b) if x.py_lt(b)? => best = Some(x),
            _ => {}
        }
    }
    Ok(best)
}
fn py_max_opt<T: PyOrd + Clone + 'static>(it: PyIter<T>) -> Result<Option<T>, PyErr> {
    let mut best: Option<T> = None;
    while let Some(step) = it.py_next_raw() {
        let x = step?;
        match &best {
            None => best = Some(x),
            Some(b) if b.py_lt(&x)? => best = Some(x),
            _ => {}
        }
    }
    Ok(best)
}
fn py_min_by<T: Clone + 'static, K: PyOrd>(it: PyIter<T>, key: Rc<dyn Fn(T) -> Result<K, PyErr>>) -> Result<T, PyErr> {
    py_min_opt_by(it, key)?.ok_or_else(|| PyErr::new("ValueError", "min() iterable argument is empty"))
}
fn py_max_by<T: Clone + 'static, K: PyOrd>(it: PyIter<T>, key: Rc<dyn Fn(T) -> Result<K, PyErr>>) -> Result<T, PyErr> {
    py_max_opt_by(it, key)?.ok_or_else(|| PyErr::new("ValueError", "max() iterable argument is empty"))
}
fn py_min_opt_by<T: Clone + 'static, K: PyOrd>(it: PyIter<T>, key: Rc<dyn Fn(T) -> Result<K, PyErr>>) -> Result<Option<T>, PyErr> {
    let mut best: Option<(K, T)> = None;
    while let Some(step) = it.py_next_raw() {
        let x = step?;
        let k = key(x.clone())?;
        match &best {
            None => best = Some((k, x)),
            Some((bk, _)) if k.py_lt(bk)? => best = Some((k, x)),
            _ => {}
        }
    }
    Ok(best.map(|(_, v)| v))
}
fn py_max_opt_by<T: Clone + 'static, K: PyOrd>(it: PyIter<T>, key: Rc<dyn Fn(T) -> Result<K, PyErr>>) -> Result<Option<T>, PyErr> {
    let mut best: Option<(K, T)> = None;
    while let Some(step) = it.py_next_raw() {
        let x = step?;
        let k = key(x.clone())?;
        match &best {
            None => best = Some((k, x)),
            Some((bk, _)) if bk.py_lt(&k)? => best = Some((k, x)),
            _ => {}
        }
    }
    Ok(best.map(|(_, v)| v))
}

fn py_sum_int(it: PyIter<i64>, mut start: i64) -> Result<i64, PyErr> {
    while let Some(step) = it.py_next_raw() {
        start = py_int_add(start, step?);
    }
    Ok(start)
}
fn py_sum_bool(it: PyIter<bool>, mut start: i64) -> Result<i64, PyErr> {
    while let Some(step) = it.py_next_raw() {
        if step? { start = py_int_add(start, 1); }
    }
    Ok(start)
}
fn py_sum_float(it: PyIter<f64>, start: f64) -> Result<f64, PyErr> {
    let mut total = start;
    let mut lost = 0.0f64;
    while let Some(step) = it.py_next_raw() {
        let v = step?;
        let t = total + v;
        lost += if total.abs() >= v.abs() { (total - t) + v } else { (v - t) + total };
        total = t;
    }
    Ok(if lost != 0.0 && lost.is_finite() { total + lost } else { total })
}
// The sum of no floats is the int it starts from.
fn py_sum_real(it: PyIter<f64>, start: PyNum) -> Result<PyNum, PyErr> {
    let first = match it.py_next_raw() { Some(step) => step?, None => return Ok(start) };
    let begin = match start { PyNum::Int(i) => i as f64, PyNum::Float(f) => f };
    let mut total = begin + first;
    let mut lost = if begin.abs() >= first.abs() { (begin - total) + first } else { (first - total) + begin };
    while let Some(step) = it.py_next_raw() {
        let v = step?;
        let t = total + v;
        lost += if total.abs() >= v.abs() { (total - t) + v } else { (v - t) + total };
        total = t;
    }
    Ok(PyNum::Float(if lost != 0.0 && lost.is_finite() { total + lost } else { total }))
}
fn py_sum_num(it: PyIter<PyNum>, start: PyNum) -> Result<PyNum, PyErr> {
    let mut whole: i64 = match start { PyNum::Int(i) => i, PyNum::Float(_) => 0 };
    let mut total: f64 = match start { PyNum::Int(_) => 0.0, PyNum::Float(f) => f };
    let mut real = matches!(start, PyNum::Float(_));
    let mut lost = 0.0f64;
    while let Some(step) = it.py_next_raw() {
        let x = step?;
        if !real {
            if let PyNum::Int(i) = x {
                whole = py_int_add(whole, i);
                continue;
            }
            real = true;
            total = whole as f64;
        }
        let v = py_num_as_float(x);
        let t = total + v;
        if matches!(x, PyNum::Float(_)) {
            lost += if total.abs() >= v.abs() { (total - t) + v } else { (v - t) + total };
        }
        total = t;
    }
    if real {
        Ok(PyNum::Float(if lost != 0.0 && lost.is_finite() { total + lost } else { total }))
    } else {
        Ok(PyNum::Int(whole))
    }
}

// ---- enum helpers ----

fn py_enum_by_value<T: PyEq + PyRepr + Clone, V: PyEq + PyRepr>(members: &PyList<T>, get_val: fn(&T) -> V, value: &V, name: &str) -> Result<T, PyErr> {
    for m in members.0.borrow().iter() {
        if get_val(m).py_eq(value)? {
            return Ok(m.clone());
        }
    }
    Err(PyErr::new("ValueError", format!("{} is not a valid {}", value.py_repr()?, name)))
}
fn py_enum_by_name<T: Clone>(members: &PyList<T>, get_name: fn(&T) -> String, key: &str) -> Result<T, PyErr> {
    for m in members.0.borrow().iter() {
        if get_name(m) == key {
            return Ok(m.clone());
        }
    }
    Err(PyErr::new("KeyError", py_text_repr(key)))
}

// ---- string methods ----

fn py_is_py_space(c: char) -> bool {
    matches!(
        c,
        '\t'..='\r' | '\x1c'..='\x20' | '\u{0085}' | '\u{00a0}' | '\u{1680}'
        | '\u{2000}'..='\u{200a}' | '\u{2028}' | '\u{2029}' | '\u{202f}' | '\u{205f}' | '\u{3000}'
    )
}

fn py_str_get(s: &str, i: i64) -> Result<String, PyErr> {
    let cs: Vec<char> = s.chars().collect();
    let idx = py_at(i, cs.len(), "string index out of range")?;
    Ok(cs[idx].to_string())
}
fn py_str_slice(s: &str, a: Option<i64>, b: Option<i64>, c: Option<i64>) -> Result<String, PyErr> {
    let cs: Vec<char> = s.chars().collect();
    Ok(py_sliced(&cs, a, b, c)?.into_iter().collect())
}
fn py_str_repeat(s: &str, n: i64) -> String {
    if n <= 0 { String::new() } else { s.repeat(n as usize) }
}
fn py_str_contains(s: &str, sub: &str) -> bool { s.contains(sub) }
fn py_str_lstrip(s: &str, chars: Option<&str>) -> String {
    match chars {
        None => s.trim_start_matches(py_is_py_space).to_string(),
        Some(cs) => {
            let set: Vec<char> = cs.chars().collect();
            s.trim_start_matches(|c| set.contains(&c)).to_string()
        }
    }
}
fn py_str_rstrip(s: &str, chars: Option<&str>) -> String {
    match chars {
        None => s.trim_end_matches(py_is_py_space).to_string(),
        Some(cs) => {
            let set: Vec<char> = cs.chars().collect();
            s.trim_end_matches(|c| set.contains(&c)).to_string()
        }
    }
}
fn py_str_strip(s: &str, chars: Option<&str>) -> String {
    py_str_rstrip(&py_str_lstrip(s, chars), chars)
}
fn py_str_split(s: &str, sep: Option<&str>, most: Option<i64>) -> Result<PyList<String>, PyErr> {
    let limit = match most {
        None => usize::MAX,
        Some(n) if n < 0 => usize::MAX,
        Some(n) => n as usize,
    };
    let mut out = Vec::new();
    match sep {
        None => {
            let mut rest = s.trim_start_matches(py_is_py_space);
            let mut left = limit;
            while !rest.is_empty() {
                let at = if left > 0 { rest.find(py_is_py_space) } else { None };
                match at {
                    None => {
                        let tail = if left > 0 { rest } else { rest.trim_end_matches(py_is_py_space) };
                        out.push(tail.to_string());
                        break;
                    }
                    Some(i) => {
                        out.push(rest[..i].to_string());
                        left -= 1;
                        rest = rest[i..].trim_start_matches(py_is_py_space);
                    }
                }
            }
        }
        Some("") => return Err(PyErr::new("ValueError", "empty separator")),
        Some(sp) => {
            let mut at = 0usize;
            let mut left = limit;
            while left > 0 {
                match s[at..].find(sp) {
                    None => break,
                    Some(rel) => {
                        out.push(s[at..at + rel].to_string());
                        at = at + rel + sp.len();
                        left -= 1;
                    }
                }
            }
            out.push(s[at..].to_string());
        }
    }
    Ok(PyList::from_vec(out))
}
fn py_str_rsplit(s: &str, sep: Option<&str>, most: Option<i64>) -> Result<PyList<String>, PyErr> {
    if most.is_none() || most.unwrap() < 0 {
        return py_str_split(s, sep, None);
    }
    let limit = most.unwrap() as usize;
    match sep {
        None => {
            let mut out = Vec::new();
            let mut rest = s.trim_end_matches(py_is_py_space);
            let mut left = limit;
            while !rest.is_empty() {
                let at = if left > 0 { rest.rfind(py_is_py_space) } else { None };
                match at {
                    None => {
                        let head = if left > 0 { rest } else { rest.trim_start_matches(py_is_py_space) };
                        out.push(head.to_string());
                        break;
                    }
                    Some(i) => {
                        let ch_len = rest[i..].chars().next().unwrap().len_utf8();
                        out.push(rest[i + ch_len..].to_string());
                        left -= 1;
                        rest = rest[..i].trim_end_matches(py_is_py_space);
                    }
                }
            }
            out.reverse();
            Ok(PyList::from_vec(out))
        }
        Some("") => Err(PyErr::new("ValueError", "empty separator")),
        Some(sp) => {
            let mut out = Vec::new();
            let mut end = s.len();
            let mut left = limit;
            while left > 0 {
                match s[..end].rfind(sp) {
                    None => break,
                    Some(i) => {
                        out.push(s[i + sp.len()..end].to_string());
                        end = i;
                        left -= 1;
                    }
                }
            }
            out.push(s[..end].to_string());
            out.reverse();
            Ok(PyList::from_vec(out))
        }
    }
}
fn py_str_splitlines(s: &str) -> PyList<String> {
    let mut out = Vec::new();
    let chars: Vec<char> = s.chars().collect();
    let mut start = 0usize;
    let mut i = 0usize;
    while i < chars.len() {
        let c = chars[i];
        let is_brk = matches!(c, '\n' | '\r' | '\x0b' | '\x0c' | '\x1c'..='\x1e' | '\u{0085}' | '\u{2028}' | '\u{2029}');
        if is_brk {
            out.push(chars[start..i].iter().collect());
            if c == '\r' && i + 1 < chars.len() && chars[i + 1] == '\n' {
                i += 2;
            } else {
                i += 1;
            }
            start = i;
        } else {
            i += 1;
        }
    }
    if start < chars.len() {
        out.push(chars[start..].iter().collect());
    }
    PyList::from_vec(out)
}
fn py_str_join(sep: &str, it: PyIter<String>) -> Result<String, PyErr> {
    Ok(it.collect_all()?.join(sep))
}
fn py_str_replace(s: &str, old: &str, new: &str, most: Option<i64>) -> String {
    let limit = match most {
        None => usize::MAX,
        Some(n) if n < 0 => usize::MAX,
        Some(n) => n as usize,
    };
    if old.is_empty() {
        let mut out = String::new();
        let mut left = limit;
        for c in s.chars() {
            if left > 0 { out.push_str(new); left -= 1; }
            out.push(c);
        }
        if left > 0 { out.push_str(new); }
        return out;
    }
    if limit == usize::MAX {
        return s.replace(old, new);
    }
    s.replacen(old, new, limit)
}
fn py_found(s: &str, sub: &str, a: Option<i64>, b: Option<i64>, last: bool) -> Result<i64, PyErr> {
    let cs: Vec<char> = s.chars().collect();
    let size = cs.len();
    let (from, to, _) = py_cut(size, a, b, None)?;
    if let Some(av) = a {
        if av > size as i64 {
            return Ok(-1);
        }
    }
    if to < from {
        return Ok(-1);
    }
    let part: String = cs[from as usize..to as usize].iter().collect();
    let pos = if last { part.rfind(sub) } else { part.find(sub) };
    match pos {
        None => Ok(-1),
        Some(byte_idx) => Ok(from + part[..byte_idx].chars().count() as i64),
    }
}
fn py_str_find(s: &str, sub: &str, a: Option<i64>, b: Option<i64>) -> Result<i64, PyErr> { py_found(s, sub, a, b, false) }
fn py_str_rfind(s: &str, sub: &str, a: Option<i64>, b: Option<i64>) -> Result<i64, PyErr> { py_found(s, sub, a, b, true) }
fn py_str_index(s: &str, sub: &str, a: Option<i64>, b: Option<i64>) -> Result<i64, PyErr> {
    let i = py_found(s, sub, a, b, false)?;
    if i < 0 { Err(PyErr::new("ValueError", "substring not found")) } else { Ok(i) }
}
fn py_str_rindex(s: &str, sub: &str, a: Option<i64>, b: Option<i64>) -> Result<i64, PyErr> {
    let i = py_found(s, sub, a, b, true)?;
    if i < 0 { Err(PyErr::new("ValueError", "substring not found")) } else { Ok(i) }
}
fn py_str_count(s: &str, sub: &str, a: Option<i64>, b: Option<i64>) -> Result<i64, PyErr> {
    let cs: Vec<char> = s.chars().collect();
    let size = cs.len();
    let (from, to, _) = py_cut(size, a, b, None)?;
    if let Some(av) = a {
        if av > size as i64 {
            return Ok(0);
        }
    }
    if to < from {
        return Ok(0);
    }
    let part: String = cs[from as usize..to as usize].iter().collect();
    if sub.is_empty() {
        return Ok((to - from) + 1);
    }
    Ok(part.matches(sub).count() as i64)
}
fn py_str_startswith(s: &str, sub: &str, a: Option<i64>) -> Result<bool, PyErr> {
    match a {
        None => Ok(s.starts_with(sub)),
        Some(start) => {
            if start > s.chars().count() as i64 {
                return Ok(false);
            }
            let slice = py_str_slice(s, Some(start), None, None)?;
            Ok(slice.starts_with(sub))
        }
    }
}
fn py_str_endswith(s: &str, sub: &str) -> bool { s.ends_with(sub) }
fn py_str_removeprefix(s: &str, sub: &str) -> String { s.strip_prefix(sub).unwrap_or(s).to_string() }
fn py_str_removesuffix(s: &str, sub: &str) -> String {
    if sub.is_empty() { s.to_string() } else { s.strip_suffix(sub).unwrap_or(s).to_string() }
}
fn py_str_partition(s: &str, sep: &str) -> Result<(String, String, String), PyErr> {
    if sep.is_empty() {
        return Err(PyErr::new("ValueError", "empty separator"));
    }
    match s.find(sep) {
        None => Ok((s.to_string(), String::new(), String::new())),
        Some(i) => Ok((s[..i].to_string(), sep.to_string(), s[i + sep.len()..].to_string())),
    }
}
fn py_str_rpartition(s: &str, sep: &str) -> Result<(String, String, String), PyErr> {
    if sep.is_empty() {
        return Err(PyErr::new("ValueError", "empty separator"));
    }
    match s.rfind(sep) {
        None => Ok((String::new(), String::new(), s.to_string())),
        Some(i) => Ok((s[..i].to_string(), sep.to_string(), s[i + sep.len()..].to_string())),
    }
}
fn py_str_upper(s: &str) -> String { s.to_uppercase() }
fn py_str_lower(s: &str) -> String { s.to_lowercase() }
fn py_str_casefold(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        if c == 'ß' {
            out.push_str("ss");
        } else {
            for lc in c.to_lowercase() { out.push(lc); }
        }
    }
    out
}
fn py_str_swapcase(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        if c.is_uppercase() {
            for lc in c.to_lowercase() { out.push(lc); }
        } else if c.is_lowercase() {
            for uc in c.to_uppercase() { out.push(uc); }
        } else {
            out.push(c);
        }
    }
    out
}
fn py_str_capitalize(s: &str) -> String {
    let mut it = s.chars();
    match it.next() {
        None => String::new(),
        Some(first) => {
            let mut out: String = first.to_uppercase().collect();
            for c in it {
                for lc in c.to_lowercase() { out.push(lc); }
            }
            out
        }
    }
}
fn py_str_title(s: &str) -> String {
    if s.chars().any(|c| c == '\u{df}' || c as u32 > 0xff) { py_trap("this text method on text that is not ASCII"); }
    let mut out = String::with_capacity(s.len());
    let mut prev_cased = false;
    for c in s.chars() {
        if c.is_alphabetic() {
            if prev_cased {
                for lc in c.to_lowercase() { out.push(lc); }
            } else {
                for uc in c.to_uppercase() { out.push(uc); }
            }
            prev_cased = true;
        } else {
            out.push(c);
            prev_cased = false;
        }
    }
    out
}
fn py_str_isdigit(s: &str) -> bool {
    if s.is_empty() { return false; }
    if s.chars().all(|c| c.is_ascii_digit()) { return true; }
    if s.chars().all(|c| c.is_numeric()) {
        py_trap("digits that are not ASCII");
    }
    false
}
fn py_str_isdecimal(s: &str) -> bool {
    !s.is_empty() && s.chars().all(|c| c.is_ascii_digit())
}
fn py_str_isnumeric(s: &str) -> bool {
    if s.is_empty() { return false; }
    if s.chars().all(|c| c.is_ascii_digit()) { return true; }
    if s.chars().all(|c| c.is_numeric()) {
        py_trap("digits that are not ASCII");
    }
    false
}
fn py_str_isalpha(s: &str) -> bool { !s.is_empty() && s.chars().all(|c| c.is_alphabetic()) }
fn py_str_isalnum(s: &str) -> bool { !s.is_empty() && s.chars().all(|c| c.is_alphanumeric()) }
fn py_str_isspace(s: &str) -> bool { !s.is_empty() && s.chars().all(py_is_py_space) }
fn py_str_isupper(s: &str) -> bool {
    let mut has_cased = false;
    for c in s.chars() {
        if c.is_lowercase() { return false; }
        if c.is_uppercase() { has_cased = true; }
    }
    has_cased
}
fn py_str_islower(s: &str) -> bool {
    let mut has_cased = false;
    for c in s.chars() {
        if c.is_uppercase() { return false; }
        if c.is_lowercase() { has_cased = true; }
    }
    has_cased
}
fn py_pad(s: &str, width: i64, fill: Option<&str>) -> Result<(usize, char), PyErr> {
    let fc = match fill {
        None => ' ',
        Some(f) => {
            let mut it = f.chars();
            match (it.next(), it.next()) {
                (Some(c), None) => c,
                _ => return Err(PyErr::new("TypeError", "The fill character must be exactly one character long")),
            }
        }
    };
    let len = s.chars().count() as i64;
    let n = (width - len).max(0) as usize;
    Ok((n, fc))
}
fn py_str_ljust(s: &str, width: i64, fill: Option<&str>) -> Result<String, PyErr> {
    let (n, c) = py_pad(s, width, fill)?;
    let mut out = s.to_string();
    out.extend(std::iter::repeat(c).take(n));
    Ok(out)
}
fn py_str_rjust(s: &str, width: i64, fill: Option<&str>) -> Result<String, PyErr> {
    let (n, c) = py_pad(s, width, fill)?;
    let mut out: String = std::iter::repeat(c).take(n).collect();
    out.push_str(s);
    Ok(out)
}
fn py_str_center(s: &str, width: i64, fill: Option<&str>) -> Result<String, PyErr> {
    let (n, c) = py_pad(s, width, fill)?;
    let left = n / 2 + (n & (width.max(0) as usize) & 1);
    let mut out: String = std::iter::repeat(c).take(left).collect();
    out.push_str(s);
    out.extend(std::iter::repeat(c).take(n - left));
    Ok(out)
}
fn py_str_zfill(s: &str, width: i64) -> String {
    let len = s.chars().count() as i64;
    let n = (width - len).max(0) as usize;
    let (sign, rest) = if let Some(r) = s.strip_prefix('+') {
        ("+", r)
    } else if let Some(r) = s.strip_prefix('-') {
        ("-", r)
    } else {
        ("", s)
    };
    let mut out = sign.to_string();
    out.extend(std::iter::repeat('0').take(n));
    out.push_str(rest);
    out
}
fn py_str_expandtabs(s: &str, size: Option<i64>) -> String {
    let every = size.unwrap_or(8);
    let mut out = String::new();
    let mut at: i64 = 0;
    for c in s.chars() {
        if c == '\t' {
            let n = if every > 0 { every - (at % every) } else { 0 };
            out.extend(std::iter::repeat(' ').take(n as usize));
            at += n;
        } else {
            out.push(c);
            at = if c == '\n' || c == '\r' { 0 } else { at + 1 };
        }
    }
    out
}

// ---- math module ----

fn py_domain(x: f64, bad: bool) -> Result<f64, PyErr> {
    if bad { Err(PyErr::new("ValueError", "math domain error")) } else { Ok(x) }
}
fn py_math_sqrt(x: f64) -> Result<f64, PyErr> { py_domain(x.sqrt(), x < 0.0) }
fn py_math_exp(x: f64) -> Result<f64, PyErr> {
    let r = x.exp();
    if r.is_infinite() && x.is_finite() {
        Err(PyErr::new("OverflowError", "math range error"))
    } else {
        Ok(r)
    }
}
fn py_math_log(x: f64, base: Option<f64>) -> Result<f64, PyErr> {
    py_domain(0.0, x <= 0.0)?;
    match base {
        None => Ok(x.ln()),
        Some(b) => {
            py_domain(0.0, b <= 0.0)?;
            py_float_truediv(x.ln(), b.ln())
        }
    }
}
fn py_math_log2(x: f64) -> Result<f64, PyErr> { py_domain(x.log2(), x <= 0.0) }
fn py_math_log10(x: f64) -> Result<f64, PyErr> { py_domain(x.log10(), x <= 0.0) }
fn py_math_log1p(x: f64) -> Result<f64, PyErr> { py_domain(x.ln_1p(), x <= -1.0) }
fn py_math_expm1(x: f64) -> f64 { x.exp_m1() }
fn py_math_sin(x: f64) -> Result<f64, PyErr> { py_domain(x.sin(), x.is_infinite()) }
fn py_math_cos(x: f64) -> Result<f64, PyErr> { py_domain(x.cos(), x.is_infinite()) }
fn py_math_tan(x: f64) -> Result<f64, PyErr> { py_domain(x.tan(), x.is_infinite()) }
fn py_math_asin(x: f64) -> Result<f64, PyErr> { py_domain(x.asin(), x.abs() > 1.0) }
fn py_math_acos(x: f64) -> Result<f64, PyErr> { py_domain(x.acos(), x.abs() > 1.0) }
fn py_math_atan(x: f64) -> f64 { x.atan() }
fn py_math_sinh(x: f64) -> f64 { x.sinh() }
fn py_math_cosh(x: f64) -> f64 { x.cosh() }
fn py_math_tanh(x: f64) -> f64 { x.tanh() }
fn py_math_degrees(x: f64) -> f64 { x.to_degrees() }
fn py_math_radians(x: f64) -> f64 { x.to_radians() }
fn py_math_fabs(x: f64) -> f64 { x.abs() }
fn py_math_pow(a: f64, b: f64) -> Result<f64, PyErr> {
    py_domain(0.0, (a == 0.0 && b < 0.0) || (a < 0.0 && a.is_finite() && b.is_finite() && b.fract() != 0.0))?;
    Ok(if a == 1.0 { 1.0 } else { a.powf(b) })
}
fn py_math_atan2(a: f64, b: f64) -> f64 { a.atan2(b) }
fn py_math_hypot(a: f64, b: f64) -> f64 { a.hypot(b) }
fn py_math_fmod(a: f64, b: f64) -> Result<f64, PyErr> {
    py_domain(a % b, b == 0.0 || a.is_infinite())
}
fn py_math_copysign(a: f64, b: f64) -> f64 { a.copysign(b) }
fn py_math_floor(x: f64) -> Result<i64, PyErr> { py_float_to_int(x.floor()) }
fn py_math_ceil(x: f64) -> Result<i64, PyErr> { py_float_to_int(x.ceil()) }
fn py_math_trunc(x: f64) -> Result<i64, PyErr> { py_float_to_int(x.trunc()) }
fn py_math_isqrt(n: i64) -> Result<i64, PyErr> {
    if n < 0 {
        return Err(PyErr::new("ValueError", "isqrt() argument must be nonnegative"));
    }
    if n < 2 { return Ok(n); }
    let bits = 64 - n.leading_zeros();
    let mut x = 1u128 << ((bits + 1) / 2);
    let n128 = n as u128;
    loop {
        let y = (x + n128 / x) >> 1;
        if y >= x { return Ok(x as i64); }
        x = y;
    }
}
fn py_math_gcd(mut a: i64, mut b: i64) -> i64 {
    a = py_int_abs(a);
    b = py_int_abs(b);
    while b != 0 {
        let t = a % b;
        a = b;
        b = t;
    }
    a
}
fn py_math_lcm(a: i64, b: i64) -> i64 {
    if a == 0 || b == 0 { 0 } else { py_int_abs(py_int_mul(a / py_math_gcd(a, b), b)) }
}
fn py_math_factorial(n: i64) -> Result<i64, PyErr> {
    if n < 0 {
        return Err(PyErr::new("ValueError", "factorial() not defined for negative values"));
    }
    let mut r = 1i64;
    for i in 2..=n { r = py_int_mul(r, i); }
    Ok(r)
}
fn py_math_perm(n: i64, k: i64) -> Result<i64, PyErr> {
    if n < 0 || k < 0 {
        return Err(PyErr::new("ValueError", format!("{} must be a non-negative integer", if n < 0 { "n" } else { "k" })));
    }
    if k > n { return Ok(0); }
    let mut r = 1i64;
    for i in 0..k { r = py_int_mul(r, n - i); }
    Ok(r)
}
fn py_math_comb(n: i64, k: i64) -> Result<i64, PyErr> {
    if n < 0 || k < 0 {
        return Err(PyErr::new("ValueError", format!("{} must be a non-negative integer", if n < 0 { "n" } else { "k" })));
    }
    if k > n { return Ok(0); }
    let k = k.min(n - k);
    let mut r: i128 = 1;
    for i in 1..=k {
        let mut a = (n - k + i) as i128;
        let mut b = i as i128;
        let mut g1 = a;
        let mut g2 = b;
        while g2 != 0 { let t = g1 % g2; g1 = g2; g2 = t; }
        a /= g1;
        b /= g1;
        r /= b;
        r = r.checked_mul(a).unwrap_or_else(|| py_trap("integer overflow"));
    }
    Ok(i64::try_from(r).unwrap_or_else(|_| py_trap("integer overflow")))
}
fn py_math_isnan(x: f64) -> bool { x.is_nan() }
fn py_math_isinf(x: f64) -> bool { x.is_infinite() }
fn py_math_isfinite(x: f64) -> bool { x.is_finite() }
fn py_math_isclose(a: f64, b: f64) -> bool {
    a == b || (a.is_finite() && b.is_finite() && (a - b).abs() <= 1e-9 * a.abs().max(b.abs()))
}

// ---- re (deterministic backtracking engine, zero unsafe, zero crates) ----

#[derive(Clone, Debug)]
struct PyMatch {
    groups: Vec<Option<String>>,
    starts: Vec<i64>,
    ends: Vec<i64>,
    names: BTreeMap<String, usize>,
}

impl PyMatch {
    fn group(&self, idx: i64) -> Result<String, PyErr> {
        if idx < 0 || (idx as usize) >= self.groups.len() {
            return Err(PyErr::new("IndexError", "no such group"));
        }
        Ok(self.groups[idx as usize].clone().unwrap_or_default())
    }
    fn group_opt(&self, idx: i64) -> Result<Option<String>, PyErr> {
        if idx < 0 || (idx as usize) >= self.groups.len() {
            return Err(PyErr::new("IndexError", "no such group"));
        }
        Ok(self.groups[idx as usize].clone())
    }
    fn group_name(&self, name: &str) -> Result<String, PyErr> {
        let &idx = self.names.get(name).ok_or_else(|| PyErr::new("IndexError", "no such group"))?;
        self.group(idx as i64)
    }
    fn group_name_opt(&self, name: &str) -> Result<Option<String>, PyErr> {
        let &idx = self.names.get(name).ok_or_else(|| PyErr::new("IndexError", "no such group"))?;
        self.group_opt(idx as i64)
    }
    fn groups(&self, def: &str) -> PyVTuple<String> {
        let v: Vec<String> = self.groups.iter().skip(1).map(|g| g.clone().unwrap_or_else(|| def.to_string())).collect();
        PyVTuple(Rc::new(v))
    }
    fn groupdict(&self, def: &str) -> PyDict<String, String> {
        let d = PyDict::<String, String>::new();
        for (k, &idx) in &self.names {
            let val = self.groups.get(idx).and_then(|o| o.clone()).unwrap_or_else(|| def.to_string());
            let _ = py_dict_set(&d, k.clone(), val);
        }
        d
    }
    fn start(&self, idx: i64) -> Result<i64, PyErr> {
        if idx < 0 || (idx as usize) >= self.starts.len() {
            return Err(PyErr::new("IndexError", "no such group"));
        }
        Ok(self.starts[idx as usize])
    }
    fn end(&self, idx: i64) -> Result<i64, PyErr> {
        if idx < 0 || (idx as usize) >= self.ends.len() {
            return Err(PyErr::new("IndexError", "no such group"));
        }
        Ok(self.ends[idx as usize])
    }
    fn span(&self, idx: i64) -> Result<(i64, i64), PyErr> {
        Ok((self.start(idx)?, self.end(idx)?))
    }
}

#[derive(Clone, Debug)]
enum ReClassItem {
    Single(char),
    Range(char, char),
    Digit,
    NonDigit,
    Word,
    NonWord,
    Space,
    NonSpace,
}

#[derive(Clone, Debug)]
enum ReAtom {
    Lit(char),
    Dot,
    Start,
    End,
    StrStart,
    StrEnd,
    WordBound(bool),
    Class { negated: bool, items: Vec<ReClassItem> },
    Group { index: usize, alts: Vec<Vec<ReNode>> },
}

#[derive(Clone, Debug)]
struct ReNode {
    atom: ReAtom,
    min: usize,
    max: Option<usize>,
    lazy: bool,
}

#[derive(Clone, Debug)]
struct PyPattern {
    pattern: String,
    flags: i64,
    alts: Vec<Vec<ReNode>>,
    num_groups: usize,
    names: BTreeMap<String, usize>,
}

fn re_is_word(c: char) -> bool {
    c.is_ascii_alphanumeric() || c == '_'
}

fn re_match_class_item(item: &ReClassItem, c: char, icase: bool) -> bool {
    let eq = |a: char, b: char| if icase { a.to_ascii_lowercase() == b.to_ascii_lowercase() } else { a == b };
    match *item {
        ReClassItem::Single(x) => eq(x, c),
        ReClassItem::Range(a, b) => {
            if icase {
                let lc = c.to_ascii_lowercase();
                (a.to_ascii_lowercase() <= lc && lc <= b.to_ascii_lowercase())
                    || (a <= c && c <= b)
            } else {
                a <= c && c <= b
            }
        }
        ReClassItem::Digit => c.is_ascii_digit(),
        ReClassItem::NonDigit => !c.is_ascii_digit(),
        ReClassItem::Word => re_is_word(c),
        ReClassItem::NonWord => !re_is_word(c),
        ReClassItem::Space => c.is_ascii_whitespace(),
        ReClassItem::NonSpace => !c.is_ascii_whitespace(),
    }
}

struct ReParser {
    chars: Vec<char>,
    pos: usize,
    flags: i64,
    groups: usize,
    names: BTreeMap<String, usize>,
}

impl ReParser {
    fn peek(&self) -> Option<char> {
        self.chars.get(self.pos).copied()
    }
    fn next_ch(&mut self) -> Option<char> {
        let c = self.peek()?;
        self.pos += 1;
        Some(c)
    }
    fn parse_alts(&mut self, stop_paren: bool) -> Result<Vec<Vec<ReNode>>, PyErr> {
        let mut alts = Vec::new();
        loop {
            let seq = self.parse_seq(stop_paren)?;
            alts.push(seq);
            if self.peek() == Some('|') {
                self.pos += 1;
            } else {
                break;
            }
        }
        if stop_paren {
            if self.next_ch() != Some(')') {
                return Err(PyErr::new("ValueError", "missing ')' in regex"));
            }
        } else if self.pos < self.chars.len() {
            return Err(PyErr::new("ValueError", "unbalanced ')' in regex"));
        }
        Ok(alts)
    }
    fn parse_seq(&mut self, stop_paren: bool) -> Result<Vec<ReNode>, PyErr> {
        let mut nodes = Vec::new();
        while let Some(c) = self.peek() {
            if c == '|' || (stop_paren && c == ')') {
                break;
            }
            if !stop_paren && c == ')' {
                break;
            }
            let atom = self.parse_atom()?;
            let (min, max, lazy) = self.parse_quant()?;
            nodes.push(ReNode { atom, min, max, lazy });
        }
        Ok(nodes)
    }
    fn parse_atom(&mut self) -> Result<ReAtom, PyErr> {
        let c = self.next_ch().ok_or_else(|| PyErr::new("ValueError", "unexpected end of regex"))?;
        match c {
            '.' => Ok(ReAtom::Dot),
            '^' => Ok(ReAtom::Start),
            '$' => Ok(ReAtom::End),
            '\\' => self.parse_escape(),
            '[' => self.parse_class(),
            '(' => self.parse_group(),
            '*' | '+' | '?' => Err(PyErr::new("ValueError", "nothing to repeat")),
            other => Ok(ReAtom::Lit(other)),
        }
    }
    fn parse_escape(&mut self) -> Result<ReAtom, PyErr> {
        let c = self.next_ch().ok_or_else(|| PyErr::new("ValueError", "bad escape at end of pattern"))?;
        Ok(match c {
            'd' => ReAtom::Class { negated: false, items: vec![ReClassItem::Digit] },
            'D' => ReAtom::Class { negated: false, items: vec![ReClassItem::NonDigit] },
            'w' => ReAtom::Class { negated: false, items: vec![ReClassItem::Word] },
            'W' => ReAtom::Class { negated: false, items: vec![ReClassItem::NonWord] },
            's' => ReAtom::Class { negated: false, items: vec![ReClassItem::Space] },
            'S' => ReAtom::Class { negated: false, items: vec![ReClassItem::NonSpace] },
            'A' => ReAtom::StrStart,
            'Z' => ReAtom::StrEnd,
            'b' => ReAtom::WordBound(false),
            'B' => ReAtom::WordBound(true),
            'n' => ReAtom::Lit('\n'),
            'r' => ReAtom::Lit('\r'),
            't' => ReAtom::Lit('\t'),
            'f' => ReAtom::Lit('\x0c'),
            'v' => ReAtom::Lit('\x0b'),
            other => ReAtom::Lit(other),
        })
    }
    fn parse_class_ch(&mut self) -> Result<ReClassItem, PyErr> {
        let c = self.next_ch().ok_or_else(|| PyErr::new("ValueError", "unterminated character set"))?;
        if c == '\\' {
            let e = self.next_ch().ok_or_else(|| PyErr::new("ValueError", "bad escape"))?;
            return Ok(match e {
                'd' => ReClassItem::Digit,
                'D' => ReClassItem::NonDigit,
                'w' => ReClassItem::Word,
                'W' => ReClassItem::NonWord,
                's' => ReClassItem::Space,
                'S' => ReClassItem::NonSpace,
                'n' => ReClassItem::Single('\n'),
                'r' => ReClassItem::Single('\r'),
                't' => ReClassItem::Single('\t'),
                other => ReClassItem::Single(other),
            });
        }
        Ok(ReClassItem::Single(c))
    }
    fn parse_class(&mut self) -> Result<ReAtom, PyErr> {
        let mut negated = false;
        if self.peek() == Some('^') {
            negated = true;
            self.pos += 1;
        }
        let mut items = Vec::new();
        let mut first = true;
        while let Some(c) = self.peek() {
            if c == ']' && !first {
                self.pos += 1;
                return Ok(ReAtom::Class { negated, items });
            }
            first = false;
            let item = self.parse_class_ch()?;
            if let ReClassItem::Single(lo) = item {
                if self.peek() == Some('-') && self.chars.get(self.pos + 1).copied() != Some(']') {
                    self.pos += 1;
                    let hi_item = self.parse_class_ch()?;
                    if let ReClassItem::Single(hi) = hi_item {
                        items.push(ReClassItem::Range(lo, hi));
                        continue;
                    }
                    items.push(item);
                    items.push(ReClassItem::Single('-'));
                    items.push(hi_item);
                    continue;
                }
            }
            items.push(item);
        }
        Err(PyErr::new("ValueError", "unterminated character set"))
    }
    fn parse_group(&mut self) -> Result<ReAtom, PyErr> {
        if self.peek() == Some('?') {
            self.pos += 1;
            let q = self.next_ch().ok_or_else(|| PyErr::new("ValueError", "unexpected end of pattern"))?;
            if q == ':' {
                let alts = self.parse_alts(true)?;
                return Ok(ReAtom::Group { index: usize::MAX, alts });
            }
            if q == 'P' && self.next_ch() == Some('<') {
                let mut name = String::new();
                while let Some(ch) = self.next_ch() {
                    if ch == '>' {
                        break;
                    }
                    name.push(ch);
                }
                if name.is_empty() {
                    return Err(PyErr::new("ValueError", "missing group name"));
                }
                self.groups += 1;
                let idx = self.groups;
                self.names.insert(name, idx);
                let alts = self.parse_alts(true)?;
                return Ok(ReAtom::Group { index: idx, alts });
            }
            return Err(PyErr::new("ValueError", "unsupported regex group syntax"));
        }
        self.groups += 1;
        let idx = self.groups;
        let alts = self.parse_alts(true)?;
        Ok(ReAtom::Group { index: idx, alts })
    }
    fn parse_quant(&mut self) -> Result<(usize, Option<usize>, bool), PyErr> {
        let (min, max) = match self.peek() {
            Some('*') => { self.pos += 1; (0, None) }
            Some('+') => { self.pos += 1; (1, None) }
            Some('?') => { self.pos += 1; (0, Some(1)) }
            Some('{') => {
                let save = self.pos;
                self.pos += 1;
                let mut lo_s = String::new();
                while let Some(c) = self.peek() {
                    if c.is_ascii_digit() { lo_s.push(c); self.pos += 1; } else { break; }
                }
                if lo_s.is_empty() { self.pos = save; (1, Some(1)) }
                else {
                    let lo: usize = lo_s.parse().unwrap_or(0);
                    if self.peek() == Some('}') {
                        self.pos += 1; (lo, Some(lo))
                    } else if self.peek() == Some(',') {
                        self.pos += 1;
                        let mut hi_s = String::new();
                        while let Some(c) = self.peek() {
                            if c.is_ascii_digit() { hi_s.push(c); self.pos += 1; } else { break; }
                        }
                        if self.peek() == Some('}') {
                            self.pos += 1;
                            let hi = if hi_s.is_empty() { None } else { Some(hi_s.parse().unwrap_or(lo)) };
                            (lo, hi)
                        } else { self.pos = save; (1, Some(1)) }
                    } else { self.pos = save; (1, Some(1)) }
                }
            }
            _ => return Ok((1, Some(1), false)),
        };
        let lazy = if self.peek() == Some('?') { self.pos += 1; true } else { false };
        Ok((min, max, lazy))
    }
}

fn re_strip_verbose(pattern: &str) -> String {
    let chars: Vec<char> = pattern.chars().collect();
    let mut out = String::new();
    let mut i = 0;
    let mut in_class = false;
    while i < chars.len() {
        let c = chars[i];
        if c == '\\' && i + 1 < chars.len() {
            out.push(c);
            out.push(chars[i + 1]);
            i += 2;
            continue;
        }
        if c == '[' && !in_class { in_class = true; out.push(c); i += 1; continue; }
        if c == ']' && in_class { in_class = false; out.push(c); i += 1; continue; }
        if !in_class {
            if c == '#' {
                while i < chars.len() && chars[i] != '\n' { i += 1; }
                continue;
            }
            if c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\x0c' || c == '\x0b' {
                i += 1;
                continue;
            }
        }
        out.push(c);
        i += 1;
    }
    out
}

#[derive(Clone)]
struct ReState {
    starts: Vec<Option<usize>>,
    ends: Vec<Option<usize>>,
}

struct ReEngine<'a> {
    chars: &'a [char],
    flags: i64,
    steps: usize,
    limit: usize,
}

impl<'a> ReEngine<'a> {
    fn icase(&self) -> bool { (self.flags & 2) != 0 }
    fn multiline(&self) -> bool { (self.flags & 8) != 0 }
    fn dotall(&self) -> bool { (self.flags & 16) != 0 }

    fn tick(&mut self) -> Result<(), PyErr> {
        self.steps += 1;
        if self.steps > self.limit {
            return Err(PyErr::new("RuntimeError", "regex step limit exceeded"));
        }
        Ok(())
    }

    fn match_single_atom(&mut self, atom: &ReAtom, pos: usize, state: &ReState) -> Result<Vec<(usize, ReState)>, PyErr> {
        self.tick()?;
        match atom {
            ReAtom::Lit(x) => {
                if let Some(&c) = self.chars.get(pos) {
                    let ok = if self.icase() { x.to_ascii_lowercase() == c.to_ascii_lowercase() } else { *x == c };
                    if ok { return Ok(vec![(pos + 1, state.clone())]); }
                }
                Ok(vec![])
            }
            ReAtom::Dot => {
                if let Some(&c) = self.chars.get(pos) {
                    if self.dotall() || c != '\n' { return Ok(vec![(pos + 1, state.clone())]); }
                }
                Ok(vec![])
            }
            ReAtom::Start => {
                let ok = pos == 0 || (self.multiline() && pos > 0 && self.chars[pos - 1] == '\n');
                Ok(if ok { vec![(pos, state.clone())] } else { vec![] })
            }
            ReAtom::End => {
                let ok = pos == self.chars.len() || (self.multiline() && self.chars.get(pos) == Some(&'\n'));
                Ok(if ok { vec![(pos, state.clone())] } else { vec![] })
            }
            ReAtom::StrStart => Ok(if pos == 0 { vec![(pos, state.clone())] } else { vec![] }),
            ReAtom::StrEnd => Ok(if pos == self.chars.len() { vec![(pos, state.clone())] } else { vec![] }),
            ReAtom::WordBound(neg) => {
                let prev = pos > 0 && re_is_word(self.chars[pos - 1]);
                let curr = pos < self.chars.len() && re_is_word(self.chars[pos]);
                let is_b = prev != curr;
                Ok(if is_b != *neg { vec![(pos, state.clone())] } else { vec![] })
            }
            ReAtom::Class { negated, items } => {
                if let Some(&c) = self.chars.get(pos) {
                    let hit = items.iter().any(|it| re_match_class_item(it, c, self.icase()));
                    if hit != *negated { return Ok(vec![(pos + 1, state.clone())]); }
                }
                Ok(vec![])
            }
            ReAtom::Group { index, alts } => {
                let mut results = Vec::new();
                for alt in alts {
                    let mut sub = state.clone();
                    if *index != usize::MAX && *index < sub.starts.len() {
                        sub.starts[*index] = Some(pos);
                    }
                    let outs = self.match_seq(alt, 0, pos, &sub)?;
                    for (end_pos, mut end_state) in outs {
                        if *index != usize::MAX && *index < end_state.ends.len() {
                            end_state.ends[*index] = Some(end_pos);
                        }
                        results.push((end_pos, end_state));
                    }
                }
                Ok(results)
            }
        }
    }

    fn match_seq(&mut self, seq: &[ReNode], idx: usize, pos: usize, state: &ReState) -> Result<Vec<(usize, ReState)>, PyErr> {
        self.tick()?;
        if idx >= seq.len() {
            return Ok(vec![(pos, state.clone())]);
        }
        let node = &seq[idx];
        if node.min == 1 && node.max == Some(1) {
            let mut results = Vec::new();
            for (next_pos, next_st) in self.match_single_atom(&node.atom, pos, state)? {
                results.extend(self.match_seq(seq, idx + 1, next_pos, &next_st)?);
            }
            return Ok(results);
        }
        let mut results = Vec::new();
        self.match_rep(seq, idx, pos, 0, state, &mut results)?;
        Ok(results)
    }

    fn match_rep(&mut self, seq: &[ReNode], idx: usize, pos: usize, count: usize, state: &ReState, out: &mut Vec<(usize, ReState)>) -> Result<(), PyErr> {
        let node = &seq[idx];
        let can_more = match node.max { Some(m) => count < m, None => true };
        let can_stop = count >= node.min;
        if node.lazy && can_stop {
            out.extend(self.match_seq(seq, idx + 1, pos, state)?);
        }
        if can_more {
            let steps = self.match_single_atom(&node.atom, pos, state)?;
            for (next_pos, next_st) in steps {
                if next_pos == pos && count >= node.min {
                    continue;
                }
                self.match_rep(seq, idx, next_pos, count + 1, &next_st, out)?;
            }
        }
        if !node.lazy && can_stop {
            out.extend(self.match_seq(seq, idx + 1, pos, state)?);
        }
        Ok(())
    }
}

impl PyPattern {
    fn run_at(&self, chars: &[char], start_pos: usize, full: bool) -> Result<Option<PyMatch>, PyErr> {
        let mut engine = ReEngine { chars, flags: self.flags, steps: 0, limit: 200_000 };
        let mut init = ReState {
            starts: vec![None; self.num_groups + 1],
            ends: vec![None; self.num_groups + 1],
        };
        init.starts[0] = Some(start_pos);
        for alt in &self.alts {
            let outs = engine.match_seq(alt, 0, start_pos, &init)?;
            for (end_pos, mut st) in outs {
                if full && end_pos != chars.len() {
                    continue;
                }
                st.ends[0] = Some(end_pos);
                let mut groups = Vec::with_capacity(self.num_groups + 1);
                let mut starts = Vec::with_capacity(self.num_groups + 1);
                let mut ends = Vec::with_capacity(self.num_groups + 1);
                for g in 0..=self.num_groups {
                    if let (Some(a), Some(b)) = (st.starts[g], st.ends[g]) {
                        let s: String = chars[a..b].iter().collect();
                        groups.push(Some(s));
                        starts.push(a as i64);
                        ends.push(b as i64);
                    } else {
                        groups.push(None);
                        starts.push(-1);
                        ends.push(-1);
                    }
                }
                return Ok(Some(PyMatch { groups, starts, ends, names: self.names.clone() }));
            }
        }
        Ok(None)
    }

    fn match_str(&self, s: &str) -> Result<Option<PyMatch>, PyErr> {
        let chars: Vec<char> = s.chars().collect();
        self.run_at(&chars, 0, false)
    }
    fn fullmatch_str(&self, s: &str) -> Result<Option<PyMatch>, PyErr> {
        let chars: Vec<char> = s.chars().collect();
        self.run_at(&chars, 0, true)
    }
    fn search_str(&self, s: &str) -> Result<Option<PyMatch>, PyErr> {
        let chars: Vec<char> = s.chars().collect();
        for i in 0..=chars.len() {
            if let Some(m) = self.run_at(&chars, i, false)? {
                return Ok(Some(m));
            }
        }
        Ok(None)
    }
    fn findall_str(&self, s: &str) -> Result<PyList<String>, PyErr> {
        let chars: Vec<char> = s.chars().collect();
        let mut out = Vec::new();
        let mut pos = 0;
        while pos <= chars.len() {
            let mut found = None;
            for i in pos..=chars.len() {
                if let Some(m) = self.run_at(&chars, i, false)? {
                    found = Some(m);
                    break;
                }
            }
            if let Some(m) = found {
                let s0 = m.starts[0] as usize;
                let e0 = m.ends[0] as usize;
                if self.num_groups >= 1 {
                    out.push(m.groups[1].clone().unwrap_or_default());
                } else {
                    out.push(m.groups[0].clone().unwrap_or_default());
                }
                pos = if e0 == s0 { e0 + 1 } else { e0 };
            } else {
                break;
            }
        }
        Ok(PyList::from_vec(out))
    }
    fn sub_str(&self, repl: &str, s: &str, count: i64) -> Result<String, PyErr> {
        let chars: Vec<char> = s.chars().collect();
        let mut out = String::new();
        let mut pos = 0;
        let mut done = 0i64;
        while pos <= chars.len() && (count <= 0 || done < count) {
            let mut found = None;
            for i in pos..=chars.len() {
                if let Some(m) = self.run_at(&chars, i, false)? {
                    found = Some(m);
                    break;
                }
            }
            if let Some(m) = found {
                let s0 = m.starts[0] as usize;
                let e0 = m.ends[0] as usize;
                for &c in &chars[pos..s0] { out.push(c); }
                out.push_str(repl);
                done += 1;
                if e0 == s0 {
                    if let Some(&c) = chars.get(e0) { out.push(c); }
                    pos = e0 + 1;
                } else {
                    pos = e0;
                }
            } else {
                break;
            }
        }
        if pos < chars.len() {
            for &c in &chars[pos..] { out.push(c); }
        }
        Ok(out)
    }
    fn split_str(&self, s: &str, maxsplit: i64) -> Result<PyList<String>, PyErr> {
        let chars: Vec<char> = s.chars().collect();
        let mut out = Vec::new();
        let mut pos = 0;
        let mut done = 0i64;
        while pos <= chars.len() && (maxsplit <= 0 || done < maxsplit) {
            let mut found = None;
            for i in pos..=chars.len() {
                if let Some(m) = self.run_at(&chars, i, false)? {
                    found = Some(m);
                    break;
                }
            }
            if let Some(m) = found {
                let s0 = m.starts[0] as usize;
                let e0 = m.ends[0] as usize;
                out.push(chars[pos..s0].iter().collect());
                done += 1;
                pos = if e0 == s0 { e0 + 1 } else { e0 };
            } else {
                break;
            }
        }
        out.push(if pos < chars.len() { chars[pos..].iter().collect() } else { String::new() });
        Ok(PyList::from_vec(out))
    }
}

fn py_re_compile(pattern: &str, flags: i64) -> Result<PyPattern, PyErr> {
    let cleaned = if (flags & 64) != 0 { re_strip_verbose(pattern) } else { pattern.to_string() };
    let mut parser = ReParser { chars: cleaned.chars().collect(), pos: 0, flags, groups: 0, names: BTreeMap::new() };
    let alts = parser.parse_alts(false)?;
    Ok(PyPattern { pattern: pattern.to_string(), flags, alts, num_groups: parser.groups, names: parser.names })
}
fn py_re_match(pattern: &str, s: &str, flags: i64) -> Result<Option<PyMatch>, PyErr> { py_re_compile(pattern, flags)?.match_str(s) }
fn py_re_search(pattern: &str, s: &str, flags: i64) -> Result<Option<PyMatch>, PyErr> { py_re_compile(pattern, flags)?.search_str(s) }
fn py_re_fullmatch(pattern: &str, s: &str, flags: i64) -> Result<Option<PyMatch>, PyErr> { py_re_compile(pattern, flags)?.fullmatch_str(s) }
fn py_re_findall(pattern: &str, s: &str, flags: i64) -> Result<PyList<String>, PyErr> { py_re_compile(pattern, flags)?.findall_str(s) }
fn py_re_sub(pattern: &str, repl: &str, s: &str, count: i64, flags: i64) -> Result<String, PyErr> { py_re_compile(pattern, flags)?.sub_str(repl, s, count) }
fn py_re_split(pattern: &str, s: &str, maxsplit: i64, flags: i64) -> Result<PyList<String>, PyErr> { py_re_compile(pattern, flags)?.split_str(s, maxsplit) }

// ---- json.loads (strict recursive-descent parser) ----

struct JsonReader {
    chars: Vec<char>,
    pos: usize,
}

impl JsonReader {
    fn skip_ws(&mut self) {
        while let Some(&c) = self.chars.get(self.pos) {
            if c == ' ' || c == '\t' || c == '\n' || c == '\r' { self.pos += 1; } else { break; }
        }
    }
    fn parse_str(&mut self) -> Result<String, PyErr> {
        self.skip_ws();
        if self.chars.get(self.pos) != Some(&'"') {
            return Err(PyErr::new("ValueError", "expected JSON string"));
        }
        self.pos += 1;
        let mut out = String::new();
        while let Some(&c) = self.chars.get(self.pos) {
            self.pos += 1;
            if c == '"' { return Ok(out); }
            if c == '\\' {
                let esc = *self.chars.get(self.pos).ok_or_else(|| PyErr::new("ValueError", "unterminated escape"))?;
                self.pos += 1;
                match esc {
                    '"' => out.push('"'),
                    '\\' => out.push('\\'),
                    '/' => out.push('/'),
                    'b' => out.push('\x08'),
                    'f' => out.push('\x0c'),
                    'n' => out.push('\n'),
                    'r' => out.push('\r'),
                    't' => out.push('\t'),
                    'u' => {
                        let code = self.read_hex4()?;
                        if (0xD800..=0xDBFF).contains(&code) {
                            if self.chars.get(self.pos) != Some(&'\\') || self.chars.get(self.pos + 1) != Some(&'u') {
                                return Err(PyErr::new("ValueError", "unpaired high surrogate"));
                            }
                            self.pos += 2;
                            let low = self.read_hex4()?;
                            let full = 0x10000 + (((code as u32) - 0xD800) << 10) + ((low as u32) - 0xDC00);
                            out.push(char::from_u32(full).ok_or_else(|| PyErr::new("ValueError", "bad unicode scalar"))?);
                        } else {
                            out.push(char::from_u32(code as u32).ok_or_else(|| PyErr::new("ValueError", "bad unicode escape"))?);
                        }
                    }
                    _ => return Err(PyErr::new("ValueError", "invalid JSON escape")),
                }
            } else {
                out.push(c);
            }
        }
        Err(PyErr::new("ValueError", "unterminated JSON string"))
    }
    fn read_hex4(&mut self) -> Result<u16, PyErr> {
        let mut val = 0u16;
        for _ in 0..4 {
            let c = *self.chars.get(self.pos).ok_or_else(|| PyErr::new("ValueError", "short unicode escape"))?;
            self.pos += 1;
            let d = c.to_digit(16).ok_or_else(|| PyErr::new("ValueError", "invalid hex digit"))? as u16;
            val = (val << 4) | d;
        }
        Ok(val)
    }
    fn parse_int(&mut self) -> Result<i64, PyErr> {
        self.skip_ws();
        let start = self.pos;
        if self.chars.get(self.pos) == Some(&'-') { self.pos += 1; }
        while let Some(&c) = self.chars.get(self.pos) {
            if c.is_ascii_digit() { self.pos += 1; } else { break; }
        }
        let s: String = self.chars[start..self.pos].iter().collect();
        s.parse::<i64>().map_err(|_| PyErr::new("ValueError", "expected JSON integer"))
    }
    fn finish(&mut self) -> Result<(), PyErr> {
        self.skip_ws();
        if self.pos != self.chars.len() {
            return Err(PyErr::new("ValueError", "extra data after JSON value"));
        }
        Ok(())
    }
}

fn py_json_loads_str(s: &str) -> Result<String, PyErr> {
    let mut r = JsonReader { chars: s.chars().collect(), pos: 0 };
    let v = r.parse_str()?;
    r.finish()?;
    Ok(v)
}
fn py_json_loads_list_str(s: &str) -> Result<PyList<String>, PyErr> {
    let mut r = JsonReader { chars: s.chars().collect(), pos: 0 };
    r.skip_ws();
    if r.chars.get(r.pos) != Some(&'[') { return Err(PyErr::new("ValueError", "expected JSON array")); }
    r.pos += 1;
    let mut out = Vec::new();
    r.skip_ws();
    if r.chars.get(r.pos) == Some(&']') { r.pos += 1; r.finish()?; return Ok(PyList::from_vec(out)); }
    loop {
        out.push(r.parse_str()?);
        r.skip_ws();
        match r.chars.get(r.pos) {
            Some(&',') => r.pos += 1,
            Some(&']') => { r.pos += 1; break; }
            _ => return Err(PyErr::new("ValueError", "malformed JSON array")),
        }
    }
    r.finish()?;
    Ok(PyList::from_vec(out))
}
fn py_json_loads_list_int(s: &str) -> Result<PyList<i64>, PyErr> {
    let mut r = JsonReader { chars: s.chars().collect(), pos: 0 };
    r.skip_ws();
    if r.chars.get(r.pos) != Some(&'[') { return Err(PyErr::new("ValueError", "expected JSON array")); }
    r.pos += 1;
    let mut out = Vec::new();
    r.skip_ws();
    if r.chars.get(r.pos) == Some(&']') { r.pos += 1; r.finish()?; return Ok(PyList::from_vec(out)); }
    loop {
        out.push(r.parse_int()?);
        r.skip_ws();
        match r.chars.get(r.pos) {
            Some(&',') => r.pos += 1,
            Some(&']') => { r.pos += 1; break; }
            _ => return Err(PyErr::new("ValueError", "malformed JSON array")),
        }
    }
    r.finish()?;
    Ok(PyList::from_vec(out))
}
fn py_json_loads_dict_str(s: &str) -> Result<PyDict<String, String>, PyErr> {
    let mut r = JsonReader { chars: s.chars().collect(), pos: 0 };
    r.skip_ws();
    if r.chars.get(r.pos) != Some(&'{') { return Err(PyErr::new("ValueError", "expected JSON object")); }
    r.pos += 1;
    let out = PyDict::<String, String>::new();
    r.skip_ws();
    if r.chars.get(r.pos) == Some(&'}') { r.pos += 1; r.finish()?; return Ok(out); }
    loop {
        let k = r.parse_str()?;
        r.skip_ws();
        if r.chars.get(r.pos) != Some(&':') { return Err(PyErr::new("ValueError", "expected ':' in JSON object")); }
        r.pos += 1;
        let v = r.parse_str()?;
        let _ = py_dict_set(&out, k, v);
        r.skip_ws();
        match r.chars.get(r.pos) {
            Some(&',') => r.pos += 1,
            Some(&'}') => { r.pos += 1; break; }
            _ => return Err(PyErr::new("ValueError", "malformed JSON object")),
        }
    }
    r.finish()?;
    Ok(out)
}
fn py_json_loads_dict_int(s: &str) -> Result<PyDict<String, i64>, PyErr> {
    let mut r = JsonReader { chars: s.chars().collect(), pos: 0 };
    r.skip_ws();
    if r.chars.get(r.pos) != Some(&'{') { return Err(PyErr::new("ValueError", "expected JSON object")); }
    r.pos += 1;
    let out = PyDict::<String, i64>::new();
    r.skip_ws();
    if r.chars.get(r.pos) == Some(&'}') { r.pos += 1; r.finish()?; return Ok(out); }
    loop {
        let k = r.parse_str()?;
        r.skip_ws();
        if r.chars.get(r.pos) != Some(&':') { return Err(PyErr::new("ValueError", "expected ':' in JSON object")); }
        r.pos += 1;
        let v = r.parse_int()?;
        let _ = py_dict_set(&out, k, v);
        r.skip_ws();
        match r.chars.get(r.pos) {
            Some(&',') => r.pos += 1,
            Some(&'}') => { r.pos += 1; break; }
            _ => return Err(PyErr::new("ValueError", "malformed JSON object")),
        }
    }
    r.finish()?;
    Ok(out)
}
