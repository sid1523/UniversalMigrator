//! JavaScript values and operators for generated programs.
use std::cell::{Cell, OnceCell, RefCell};
use std::collections::HashMap;
use std::hash::{Hash, Hasher};
use std::io::{Read, Write};
use std::rc::{Rc, Weak};

/// Leaves to the label with the error when the operation throws.
#[macro_export]
macro_rules! tr {
    ($l:lifetime, $e:expr) => {
        match $e {
            Ok(v) => v,
            Err(e) => break $l e,
        }
    };
}

pub type Res = Result<Val, Val>;
pub type Code = fn(&Fun, &Val, &[Val]) -> Res;
pub type Slot = Rc<RefCell<Val>>;

#[derive(Clone)]
pub enum Val { Undef, Null, Hole, Bool(bool), Num(f64), Str(Rc<Str>), Obj(Rc<Obj>), Sym(Rc<Sym>), Big(Rc<Big>), Acc(Rc<Prop>) }
use Val::*;

pub struct Sym { text: Val }
#[derive(Clone)]
pub struct Prop { v: Val, set: Val, flags: u8 } // 1 writable, 2 enumerable, 4 configurable, 8 accessor
pub struct Fun { code: Code, pub env: Vec<Slot>, me: Weak<Obj> }
enum Kind { Plain, Arr, Fun(Fun), Proxy, Missing(Rc<Str>), Table(RefCell<Table>) }
#[derive(Default)]
struct Props { list: Vec<Option<(Val, Prop)>>, live: usize, index: Option<HashMap<Key, usize>> }
#[derive(Default)]
struct Table { keys: Vec<Val>, vals: Vec<Val>, index: HashMap<Key, usize> }
pub struct Obj {
    kind: Kind, callable: bool, fixed: Cell<bool>, ready: Cell<bool>, length_fixed: Cell<bool>, elt: Cell<u8>,
    proto: RefCell<Option<Rc<Obj>>>, props: RefCell<Props>, items: RefCell<Vec<Val>>, cls: RefCell<Val>, slot: RefCell<Val>,
}

/// UTF-16 text; a concatenation is only put together when something looks at it.
pub struct Str { len: usize, flat: OnceCell<Vec<u16>>, parts: RefCell<Option<(Rc<Str>, Rc<Str>)>> }
impl Str {
    fn new(d: Vec<u16>) -> Rc<Str> { let s = Str { len: d.len(), flat: OnceCell::new(), parts: RefCell::new(None) }; let _ = s.flat.set(d); Rc::new(s) }
    fn d(&self) -> &[u16] {
        self.flat.get_or_init(|| {
            let mut r = Vec::with_capacity(self.len);
            if let Some((a, b)) = self.parts.borrow_mut().take() {
                let mut todo = vec![b, a];
                while let Some(s) = todo.pop() {
                    if let Some(f) = s.flat.get() { r.extend_from_slice(f); continue; }
                    let p = s.parts.borrow().clone();
                    if let Some((x, y)) = p { todo.push(y); todo.push(x); }
                }
            }
            r
        })
    }
    fn is(&self, t: &str) -> bool { self.len == t.len() && self.d().iter().zip(t.bytes()).all(|(a, b)| *a == b as u16) }
    fn text(&self) -> String { String::from_utf16_lossy(self.d()) }
}
fn rstr(t: &str) -> Rc<Str> { Str::new(t.encode_utf16().collect()) }
pub fn text(t: &str) -> Val { Val::Str(rstr(t)) }
fn units(d: &[u16]) -> Val { Val::Str(Str::new(d.to_vec())) }
fn concat(a: &Rc<Str>, b: &Rc<Str>) -> Rc<Str> {
    if a.len == 0 { return b.clone(); }
    if b.len == 0 { return a.clone(); }
    if a.len + b.len < 64 { let mut d = a.d().to_vec(); d.extend_from_slice(b.d()); return Str::new(d); }
    Rc::new(Str { len: a.len + b.len, flat: OnceCell::new(), parts: RefCell::new(Some((a.clone(), b.clone()))) })
}
pub enum Lit { Utf8(&'static str), Units(&'static [u16]) }
pub fn pool(l: &[Lit]) -> Vec<Val> { l.iter().map(|x| match x { Lit::Utf8(s) => text(s), Lit::Units(u) => units(u) }).collect() }

#[derive(Clone)]
enum Key { Str(Rc<Str>), Num(u64), Bool(bool), Undef, Null, Ptr(usize), Big(Rc<Big>) }
impl Hash for Key {
    fn hash<H: Hasher>(&self, h: &mut H) { match self { Key::Str(s) => s.d().hash(h), Key::Num(n) => n.hash(h), Key::Bool(b) => b.hash(h), Key::Undef => 1u8.hash(h), Key::Null => 2u8.hash(h), Key::Ptr(p) => p.hash(h), Key::Big(b) => b.d.hash(h) } }
}
impl PartialEq for Key {
    fn eq(&self, o: &Key) -> bool { match (self, o) { (Key::Str(a), Key::Str(b)) => Rc::ptr_eq(a, b) || a.d() == b.d(), (Key::Num(a), Key::Num(b)) => a == b, (Key::Bool(a), Key::Bool(b)) => a == b, (Key::Ptr(a), Key::Ptr(b)) => a == b, (Key::Big(a), Key::Big(b)) => a.neg == b.neg && a.d == b.d, (Key::Undef, Key::Undef) | (Key::Null, Key::Null) => true, _ => false } }
}
impl Eq for Key {}
fn key(v: &Val) -> Key {
    match v { Val::Str(s) => Key::Str(s.clone()), Num(n) => Key::Num(if n.is_nan() { 1 } else { (n + 0.0).to_bits() }), Bool(b) => Key::Bool(*b), Null => Key::Null, Val::Obj(o) => Key::Ptr(Rc::as_ptr(o) as *const u8 as usize), Val::Sym(o) => Key::Ptr(Rc::as_ptr(o) as *const u8 as usize), Val::Big(b) => Key::Big(b.clone()), _ => Key::Undef }
}
fn same_key(a: &Val, b: &Val) -> bool { match (a, b) { (Val::Str(a), Val::Str(b)) => Rc::ptr_eq(a, b) || (a.len == b.len && a.d() == b.d()), (Val::Sym(a), Val::Sym(b)) => Rc::ptr_eq(a, b), _ => false } }

impl Props {
    fn find(&self, k: &Val) -> Option<usize> {
        if let Some(ix) = &self.index { return ix.get(&key(k)).copied(); }
        self.list.iter().position(|p| matches!(p, Some((q, _)) if same_key(q, k)))
    }
    fn get(&self, k: &Val) -> Option<&Prop> { self.find(k).and_then(|i| self.list[i].as_ref()).map(|p| &p.1) }
    fn get_mut(&mut self, k: &Val) -> Option<&mut Prop> { match self.find(k) { Some(i) => self.list[i].as_mut().map(|p| &mut p.1), None => None } }
    fn put(&mut self, k: &Val, p: Prop) {
        if let Some(i) = self.find(k) { self.list[i] = Some((k.clone(), p)); return; }
        if self.list.len() > 16 && self.live * 2 < self.list.len() { self.list.retain(|p| p.is_some()); self.index = None; }
        self.list.push(Some((k.clone(), p))); self.live += 1;
        if let Some(ix) = &mut self.index { ix.insert(key(k), self.list.len() - 1); } else if self.list.len() > 8 { self.index = Some(self.list.iter().enumerate().filter_map(|(i, p)| p.as_ref().map(|p| (key(&p.0), i))).collect()); }
    }
    fn drop(&mut self, k: &Val) { if let Some(i) = self.find(k) { self.list[i] = None; self.live -= 1; if let Some(ix) = &mut self.index { ix.remove(&key(k)); } } }
}

struct Rt { object: Rc<Obj>, function: Rc<Obj>, array: Rc<Obj>, global: Rc<Obj>, names: RefCell<HashMap<String, Val>>, wrap: RefCell<[Option<Rc<Obj>>; 5]>, prim: RefCell<Val>, has: RefCell<Val>, length: Val, name: Val, prototype: Val, c_object: Val, c_function: Val, c_array: Val, depth: Cell<usize>, out: RefCell<Vec<u8>>, ones: Vec<Val>, seed: Cell<u64>, start: std::time::Instant }
fn raw(kind: Kind, proto: Option<Rc<Obj>>, cls: Val) -> Obj { let callable = matches!(kind, Kind::Fun(_)); Obj { kind, callable, fixed: Cell::new(false), ready: Cell::new(false), length_fixed: Cell::new(false), elt: Cell::new(0), proto: RefCell::new(proto), props: RefCell::new(Props::default()), items: RefCell::new(Vec::new()), cls: RefCell::new(cls), slot: RefCell::new(Undef) } }
fn nothing(_: &Fun, _: &Val, _: &[Val]) -> Res { Ok(Undef) }
thread_local!(static RT: Rt = {
    let (o, f, a) = (text("Object"), text("Function"), text("Array"));
    let object = Rc::new(raw(Kind::Plain, None, o.clone()));
    let function = Rc::new_cyclic(|me| raw(Kind::Fun(Fun { code: nothing, env: vec![], me: me.clone() }), Some(object.clone()), f.clone()));
    function.ready.set(true);
    let array = Rc::new(raw(Kind::Arr, Some(object.clone()), a.clone()));
    let global = Rc::new(raw(Kind::Plain, Some(object.clone()), o.clone()));
    let seed = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_nanos() as u64).unwrap_or(1);
    let rt = Rt { object, function, array, global, names: RefCell::new(HashMap::new()), wrap: RefCell::new([None, None, None, None, None]), prim: RefCell::new(Undef), has: RefCell::new(Undef), length: text("length"), name: text("name"), prototype: text("prototype"), c_object: o, c_function: f, c_array: a, depth: Cell::new(0), out: RefCell::new(Vec::new()), ones: (0..256u16).map(|c| units(&[c])).collect(), seed: Cell::new(seed), start: std::time::Instant::now() };
    rt.function.props.borrow_mut().put(&rt.length, Prop { v: Num(0.0), set: Undef, flags: 4 });
    rt.function.props.borrow_mut().put(&rt.name, Prop { v: text(""), set: Undef, flags: 4 });
    rt
});
fn rt<T>(f: impl FnOnce(&Rt) -> T) -> T { RT.with(f) }
fn intrinsic(n: &str) -> Val { rt(|r| r.names.borrow().get(n).cloned().unwrap_or(Undef)) }
fn plain(proto: Option<Rc<Obj>>) -> Rc<Obj> { Rc::new(raw(Kind::Plain, proto, rt(|r| r.c_object.clone()))) }
fn array(v: Vec<Val>) -> Val { let o = rt(|r| raw(Kind::Arr, Some(r.array.clone()), r.c_array.clone())); *o.items.borrow_mut() = v; Val::Obj(Rc::new(o)) }
fn put_own(o: &Obj, k: &Val, v: Val, flags: u8) { o.props.borrow_mut().put(k, Prop { v, set: Undef, flags }); }

/* ---- cells, arguments, errors ---- */
pub fn cell(v: Val) -> Slot { Rc::new(RefCell::new(v)) }
pub fn cset(c: &Slot, v: Val) { let old = c.replace(v); drop(old); }
pub fn arg(a: &[Val], i: usize) -> Val { a.get(i).cloned().unwrap_or(Undef) }
pub fn upto(v: &Val, i: i32) -> bool { matches!(v, Num(n) if *n <= i as f64) }
pub fn callee(f: &Fun) -> Val { f.me.upgrade().map(Val::Obj).unwrap_or(Undef) }
fn flush() { rt(|r| { let mut b = r.out.borrow_mut(); let mut o = std::io::stdout().lock(); let _ = o.write_all(&b); let _ = o.flush(); b.clear(); }) }
fn stop(what: &str) -> ! { flush(); eprintln!("umig trap: {} has no counterpart in this program", what); std::process::exit(70) }
pub fn trap(what: &Val) -> Res { stop(&plain_text(what).trim_matches('"').to_string()) }
fn error<T>(kind: &str, message: &str) -> Result<T, Val> { Err(call(&intrinsic("error"), &Undef, &[text(kind), text(message)])?) }
fn type_error<T>(m: &str) -> Result<T, Val> { error("TypeError", m) }
fn missing_stop(o: &Obj) { if let Kind::Missing(n) = &o.kind { stop(&n.text()) } }
fn check(v: &Val) { if let Val::Obj(o) = v { missing_stop(o) } }

pub fn func(code: Code, name: Val, length: i32, env: Vec<Slot>) -> Val {
    let (p, c, l, n) = rt(|r| (r.function.clone(), r.c_function.clone(), r.length.clone(), r.name.clone()));
    let f = Rc::new_cyclic(|me| raw(Kind::Fun(Fun { code, env, me: me.clone() }), Some(p), c));
    put_own(&f, &l, Num(length as f64), 4); put_own(&f, &n, name, 4);
    Val::Obj(f)
}
pub fn obj() -> Val { Val::Obj(plain(Some(rt(|r| r.object.clone())))) }
pub fn arr(v: &[Val]) -> Val { array(v.to_vec()) }
pub fn arguments(a: &[Val]) -> Val {
    let o = plain(Some(rt(|r| r.object.clone())));
    for (i, v) in a.iter().enumerate() { put_own(&o, &index_key(i), v.clone(), 7); }
    put_own(&o, &rt(|r| r.length.clone()), Num(a.len() as f64), 5); put_own(&o, &intrinsic("@iterator"), intrinsic("argumentsIterator"), 5);
    *o.cls.borrow_mut() = text("Arguments"); Val::Obj(o)
}
pub fn push(a: &Val, v: &Val) -> Val { if let Val::Obj(o) = a { o.items.borrow_mut().push(v.clone()); } Undef }
pub fn missing(name: &Val) -> Val { let n = match name { Val::Str(s) => s.clone(), _ => rstr("?") }; Val::Obj(Rc::new(raw(Kind::Missing(n), None, rt(|r| r.c_object.clone())))) }
pub fn regex(s: &Val, f: &Val) -> Res { call(&intrinsic("regexp"), &Undef, &[s.clone(), f.clone()]) }
fn global_obj() -> Rc<Obj> { rt(|r| r.global.clone()) }
pub fn sloppy(v: &Val) -> Val { match v { Undef | Null => Val::Obj(global_obj()), _ => boxed(v) } }
fn wrapper(v: &Val) -> usize { match v { Val::Str(_) => 0, Num(_) => 1, Bool(_) => 2, Val::Sym(_) => 3, _ => 4 } }
fn proto_of(v: &Val) -> Rc<Obj> { rt(|r| r.wrap.borrow()[wrapper(v)].clone().unwrap_or(r.object.clone())) }
fn boxed(v: &Val) -> Val {
    match v { Val::Obj(_) => return v.clone(), Undef | Null => return obj(), _ => {} }
    let o = plain(Some(proto_of(v)));
    *o.slot.borrow_mut() = v.clone(); *o.cls.borrow_mut() = text(["String", "Number", "Boolean", "Symbol", "BigInt"][wrapper(v)]);
    if let Val::Str(s) = v { for (i, c) in s.d().iter().enumerate() { put_own(&o, &index_key(i), one(*c), 2); } put_own(&o, &rt(|r| r.length.clone()), Num(s.len as f64), 0); }
    Val::Obj(o)
}
fn one(c: u16) -> Val { if c < 256 { rt(|r| r.ones[c as usize].clone()) } else { units(&[c]) } }

/* ---- integers of any size: decimal places in groups of nine, lowest first ---- */
#[derive(Clone)]
pub struct Big { neg: bool, d: Vec<u32> }
const BASE: u64 = 1_000_000_000;
fn trim(mut b: Big) -> Big { while b.d.last() == Some(&0) { b.d.pop(); } if b.d.is_empty() { b.neg = false; } b }
fn big_int(v: i64) -> Big { let mut u = v.unsigned_abs(); let mut d = vec![]; while u > 0 { d.push((u % BASE) as u32); u /= BASE; } Big { neg: v < 0, d } }
fn mag(a: &Big, b: &Big) -> std::cmp::Ordering { a.d.len().cmp(&b.d.len()).then_with(|| a.d.iter().rev().cmp(b.d.iter().rev())) }
fn big_cmp(a: &Big, b: &Big) -> std::cmp::Ordering { match (a.neg, b.neg) { (true, false) => std::cmp::Ordering::Less, (false, true) => std::cmp::Ordering::Greater, (true, true) => mag(b, a), _ => mag(a, b) } }
fn neg(b: &Big) -> Big { Big { neg: !b.neg && !b.d.is_empty(), d: b.d.clone() } }
fn big_add(a: &Big, b: &Big) -> Big {
    if a.neg == b.neg { let mut d = vec![]; let mut c = 0u64; for i in 0..a.d.len().max(b.d.len()) { c += *a.d.get(i).unwrap_or(&0) as u64 + *b.d.get(i).unwrap_or(&0) as u64; d.push((c % BASE) as u32); c /= BASE; } if c > 0 { d.push(c as u32); } return trim(Big { neg: a.neg, d }); }
    let (x, y, n) = if mag(a, b) == std::cmp::Ordering::Less { (b, a, b.neg) } else { (a, b, a.neg) };
    let mut d = vec![]; let mut c = 0i64;
    for i in 0..x.d.len() { let mut v = x.d[i] as i64 - *y.d.get(i).unwrap_or(&0) as i64 + c; c = 0; if v < 0 { v += BASE as i64; c = -1; } d.push(v as u32); }
    trim(Big { neg: n, d })
}
fn big_mul(a: &Big, b: &Big) -> Big {
    let mut d = vec![0u32; a.d.len() + b.d.len() + 1];
    for (i, x) in a.d.iter().enumerate() { let mut c = 0u64; let mut j = 0; while j < b.d.len() || c > 0 { c += d[i + j] as u64 + *x as u64 * *b.d.get(j).unwrap_or(&0) as u64; d[i + j] = (c % BASE) as u32; c /= BASE; j += 1; } }
    trim(Big { neg: a.neg != b.neg, d })
}
fn big_div(a: &Big, b: &Big) -> (Big, Big) {
    let m = Big { neg: false, d: b.d.clone() }; let mut r = Big { neg: false, d: vec![] }; let mut q = vec![0u32; a.d.len()];
    for i in (0..a.d.len()).rev() {
        r.d.insert(0, a.d[i]); r = trim(r);
        let (mut lo, mut hi) = (0u64, BASE - 1);
        while lo < hi { let mid = (lo + hi + 1) / 2; if mag(&big_mul(&m, &big_int(mid as i64)), &r) != std::cmp::Ordering::Greater { lo = mid } else { hi = mid - 1 } }
        if lo > 0 { r = big_add(&r, &neg(&big_mul(&m, &big_int(lo as i64)))); }
        q[i] = lo as u32;
    }
    r.neg = a.neg; (trim(Big { neg: a.neg != b.neg, d: q }), trim(r))
}
fn big_pow(a: &Big, mut e: i64) -> Big { let (mut r, mut a) = (big_int(1), a.clone()); while e > 0 { if e & 1 == 1 { r = big_mul(&r, &a); } e >>= 1; if e > 0 { a = big_mul(&a, &a); } } r }
/// `a & b`, `a | b` and `a ^ b` (op 5, 6 and 7) on two's complement in 16-bit pieces.
fn big_words(a: &Big, n: usize) -> Vec<u32> {
    let (mut d, mut carry) = (a.d.clone(), 1);
    (0..n).map(|_| {
        let mut rest = 0u64; for x in d.iter_mut().rev() { let v = rest * BASE + *x as u64; *x = (v >> 16) as u32; rest = v & 0xffff; }
        let mut w = rest as u32; if a.neg { w = (w ^ 0xffff) + carry; carry = w >> 16; w &= 0xffff; } w
    }).collect()
}
fn big_bits(op: i32, a: &Big, b: &Big) -> Big {
    let n = a.d.len().max(b.d.len()) * 2 + 1;
    let mut w: Vec<u32> = big_words(a, n).iter().zip(big_words(b, n)).map(|(x, y)| match op { 5 => x & y, 6 => x | y, _ => x ^ y }).collect();
    let neg = w[n - 1] >> 15 == 1;
    if neg { let mut carry = 1; for x in w.iter_mut() { let v = (*x ^ 0xffff) + carry; carry = v >> 16; *x = v & 0xffff; } }
    let mut d: Vec<u32> = vec![];
    for x in w.iter().rev() { let mut c = *x as u64; for v in d.iter_mut() { c += (*v as u64) << 16; *v = (c % BASE) as u32; c /= BASE; } if c > 0 { d.push(c as u32); } }
    trim(Big { neg, d })
}
fn big_dec(a: &Big) -> String { let mut s = String::new(); if a.neg { s.push('-'); } match a.d.last() { None => s.push('0'), Some(t) => { s += &t.to_string(); for x in a.d.iter().rev().skip(1) { s += &format!("{:09}", x); } } } s }
fn big_num(a: &Big) -> f64 { big_dec(a).parse().unwrap_or(f64::NAN) }
fn big_text(s: &str, radix: u32) -> Option<Big> {
    let (n, t) = if radix == 10 && s.starts_with('-') { (true, &s[1..]) } else if radix == 10 && s.starts_with('+') { (false, &s[1..]) } else { (false, s) };
    if t.is_empty() { return None; }
    let (mut r, m) = (big_int(0), big_int(radix as i64));
    for c in t.chars() { r = big_add(&big_mul(&r, &m), &big_int(c.to_digit(radix)? as i64)); }
    r.neg = n; Some(trim(r))
}
fn big(b: Big) -> Val { Val::Big(Rc::new(b)) }
pub fn bigint(s: &Val) -> Res { Ok(match s { Val::Str(s) => big(big_text(&s.text(), 10).unwrap_or(big_int(0))), _ => Undef }) }
fn big_small(a: &Big) -> i64 { if a.d.len() > 1 { stop("a shift or power of a BigInt by a huge number") } let v = *a.d.first().unwrap_or(&0) as i64; if a.neg { -v } else { v } }

/* ---- conversions ---- */
fn is_space(c: u16) -> bool { matches!(c, 9..=13 | 32 | 0xa0 | 0xfeff | 0x1680 | 0x2000..=0x200a | 0x2028 | 0x2029 | 0x202f | 0x205f | 0x3000) }
fn trimmed(s: &Str) -> String { let d = s.d(); let a = d.iter().position(|c| !is_space(*c)).unwrap_or(d.len()); let b = d.iter().rposition(|c| !is_space(*c)).map(|i| i + 1).unwrap_or(a); String::from_utf16_lossy(&d[a..b]) }
fn radix_of(t: &str) -> u32 { match t.get(0..2) { Some("0x") | Some("0X") => 16, Some("0o") | Some("0O") => 8, Some("0b") | Some("0B") => 2, _ => 10 } }
fn parse(s: &Str) -> f64 {
    let t = trimmed(s);
    if t.is_empty() { return 0.0; }
    let r = radix_of(&t);
    if r != 10 { return big_text(&t[2..], r).map(|b| big_num(&b)).unwrap_or(f64::NAN); }
    match t.as_str() { "Infinity" | "+Infinity" => return f64::INFINITY, "-Infinity" => return f64::NEG_INFINITY, _ => {} }
    if t.bytes().all(|c| matches!(c, b'0'..=b'9' | b'.' | b'e' | b'E' | b'+' | b'-')) { t.parse().unwrap_or(f64::NAN) } else { f64::NAN }
}
fn num_text(d: f64) -> String {
    if d.is_nan() { return "NaN".into(); }
    if d.is_infinite() { return if d > 0.0 { "Infinity" } else { "-Infinity" }.into(); }
    if d.abs() < 1e15 && d == d.trunc() { return (d as i64).to_string(); }
    let s = format!("{:e}", d.abs()); let (m, e) = s.split_once('e').unwrap_or((&s, "0"));
    let digits: String = m.chars().filter(|c| *c != '.').collect(); let (k, n) = (digits.len() as i32, e.parse::<i32>().unwrap_or(0) + 1);
    let r = if k <= n && n <= 21 { digits + &"0".repeat((n - k) as usize) } else if 0 < n && n <= 21 { format!("{}.{}", &digits[..n as usize], &digits[n as usize..]) } else if -6 < n && n <= 0 { format!("0.{}{}", "0".repeat(-n as usize), digits) } else { let e = n - 1; format!("{}{}{}e{}{}", &digits[..1], if k > 1 { "." } else { "" }, &digits[1..], if e < 0 { "-" } else { "+" }, e.abs()) };
    if d < 0.0 { format!("-{}", r) } else { r }
}
pub fn truthy(v: &Val) -> bool { match v { Bool(b) => *b, Num(n) => !n.is_nan() && *n != 0.0, Val::Str(s) => s.len > 0, Val::Big(b) => !b.d.is_empty(), Val::Obj(o) => { missing_stop(o); true } Val::Sym(_) => true, _ => false } }
pub fn not(v: &Val) -> Val { Bool(!truthy(v)) }
pub fn nullish(v: &Val) -> Val { Bool(matches!(v, Undef | Null)) }
pub fn is_undef(v: &Val) -> Val { Bool(matches!(v, Undef)) }
pub fn type_of(v: &Val) -> Val { check(v); text(match v { Undef | Hole => "undefined", Bool(_) => "boolean", Num(_) => "number", Val::Str(_) => "string", Val::Sym(_) => "symbol", Val::Big(_) => "bigint", Val::Obj(o) if o.callable => "function", _ => "object" }) }
fn callable(v: &Val) -> bool { matches!(v, Val::Obj(o) if o.callable) }
fn to_prim(v: &Val, hint: &str) -> Res {
    let o = match v { Val::Obj(o) => o, _ => return Ok(v.clone()) };
    missing_stop(o);
    let f = get(v, &rt(|r| r.prim.borrow().clone()))?;
    if !matches!(f, Undef | Null) { let r = call(&f, v, &[text(hint)])?; return if matches!(r, Val::Obj(_)) { type_error("Cannot convert object to primitive value") } else { Ok(r) }; }
    for n in if hint == "string" { ["toString", "valueOf"] } else { ["valueOf", "toString"] } { let f = get(v, &text(n))?; if callable(&f) { let r = call(&f, v, &[])?; if !matches!(r, Val::Obj(_)) { return Ok(r); } } }
    type_error("Cannot convert object to primitive value")
}
fn to_num(v: &Val) -> Result<f64, Val> { Ok(match v { Num(n) => *n, Val::Str(s) => parse(s), Bool(b) => *b as i32 as f64, Null => 0.0, Val::Sym(_) => return type_error("Cannot convert a Symbol value to a number"), Val::Big(_) => return type_error("Cannot convert a BigInt value to a number"), Val::Obj(_) => return to_num(&to_prim(v, "number")?), _ => f64::NAN }) }
pub fn num(v: &Val) -> Res { Ok(Num(to_num(v)?)) }
fn to_str(v: &Val) -> Result<Rc<Str>, Val> { Ok(match v { Val::Str(s) => s.clone(), Num(n) => rstr(&num_text(*n)), Bool(b) => rstr(if *b { "true" } else { "false" }), Null => rstr("null"), Val::Big(b) => rstr(&big_dec(b)), Val::Sym(_) => return type_error("Cannot convert a Symbol value to a string"), Val::Obj(_) => return to_str(&to_prim(v, "string")?), _ => rstr("undefined") }) }
pub fn str(v: &Val) -> Res { Ok(Val::Str(to_str(v)?)) }
pub fn propkey(k: &Val) -> Res { match k { Val::Str(_) | Val::Sym(_) => Ok(k.clone()), Val::Obj(_) => propkey(&to_prim(k, "string")?), _ => str(k) } }
fn plain_text(v: &Val) -> String { match v { Val::Obj(_) => "object".into(), Val::Sym(_) => "Symbol()".into(), Val::Str(s) => format!("\"{}\"", s.text()), Num(n) => num_text(*n), Bool(b) => b.to_string(), Null => "null".into(), Val::Big(b) => big_dec(b), _ => "undefined".into() } }
fn describe(k: &Val) -> String { match k { Val::Sym(s) => format!("Symbol({})", if let Val::Str(t) = &s.text { t.text() } else { String::new() }), Val::Str(s) => s.text(), _ => plain_text(k) } }

/* ---- operators ---- */
fn mixed(a: &Val, b: &Val) -> Result<(), Val> { if matches!(a, Val::Big(_)) != matches!(b, Val::Big(_)) { return type_error("Cannot mix BigInt and other types, use explicit conversions"); } Ok(()) }
pub fn add(a: &Val, b: &Val) -> Res {
    if let (Num(x), Num(y)) = (a, b) { return Ok(Num(x + y)); }
    if let (Val::Str(x), Val::Str(y)) = (a, b) { return Ok(Val::Str(concat(x, y))); }
    let (a, b) = (to_prim(a, "default")?, to_prim(b, "default")?);
    if matches!(a, Val::Str(_)) || matches!(b, Val::Str(_)) { let x = to_str(&a)?; let y = to_str(&b)?; if x.len + y.len > 536870888 { return error("RangeError", "Invalid string length"); } return Ok(Val::Str(concat(&x, &y))); }
    if let (Val::Big(x), Val::Big(y)) = (&a, &b) { return Ok(big(big_add(x, y))); }
    mixed(&a, &b)?; Ok(Num(to_num(&a)? + to_num(&b)?))
}
fn numeric(v: &Val) -> Res { let v = to_prim(v, "number")?; if matches!(v, Val::Big(_)) { Ok(v) } else { num(&v) } }
fn int32(d: f64) -> i32 { if d >= -2147483648.0 && d <= 2147483647.0 { return d as i32; } if !d.is_finite() { return 0; } let m = d.trunc() % 4294967296.0; (if m < 0.0 { m + 4294967296.0 } else { m }) as u32 as i32 }
fn power(x: f64, y: f64) -> f64 { if !SYSTEM_MATH { crate::js_math::m_pow(x, y) } else if y.is_nan() || (x.abs() == 1.0 && y.is_infinite()) { f64::NAN } else { x.powf(y) } }
fn arith(op: u8, a: &Val, b: &Val) -> Res {
    let (a, b) = (numeric(a)?, numeric(b)?);
    mixed(&a, &b)?;
    if let (Val::Big(p), Val::Big(q)) = (&a, &b) {
        if (op == 2 || op == 3) && q.d.is_empty() { return error("RangeError", "Division by zero"); }
        return Ok(big(match op {
            0 => big_add(p, &neg(q)), 1 => big_mul(p, q), 2 => big_div(p, q).0, 3 => big_div(p, q).1,
            4 => { if q.neg { return error("RangeError", "Exponent must be non-negative"); } big_pow(p, big_small(q)) }
            8 | 9 => { let s = if op == 9 { -big_small(q) } else { big_small(q) }; if s >= 0 { big_mul(p, &big_pow(&big_int(2), s)) } else { let (d, r) = big_div(p, &big_pow(&big_int(2), -s)); if !r.d.is_empty() && p.neg { big_add(&d, &big_int(-1)) } else { d } } }
            10 => return type_error("BigInts have no unsigned right shift, use >> instead"), _ => big_bits(op as i32, p, q),
        }));
    }
    let (x, y) = (to_num(&a)?, to_num(&b)?); let (i, j) = (int32(x), int32(y));
    Ok(Num(match op { 0 => x - y, 1 => x * y, 2 => x / y, 3 => x % y, 4 => power(x, y), 5 => (i & j) as f64, 6 => (i | j) as f64, 7 => (i ^ j) as f64, 8 => i.wrapping_shl(j as u32 & 31) as f64, 9 => (i >> (j & 31)) as f64, _ => ((i as u32) >> (j & 31)) as f64 }))
}
pub fn sub(a: &Val, b: &Val) -> Res { if let (Num(x), Num(y)) = (a, b) { Ok(Num(x - y)) } else { arith(0, a, b) } }
pub fn mul(a: &Val, b: &Val) -> Res { if let (Num(x), Num(y)) = (a, b) { Ok(Num(x * y)) } else { arith(1, a, b) } }
pub fn div(a: &Val, b: &Val) -> Res { arith(2, a, b) }
pub fn rem(a: &Val, b: &Val) -> Res { arith(3, a, b) }
pub fn pow(a: &Val, b: &Val) -> Res { arith(4, a, b) }
pub fn band(a: &Val, b: &Val) -> Res { arith(5, a, b) }
pub fn bor(a: &Val, b: &Val) -> Res { arith(6, a, b) }
pub fn bxor(a: &Val, b: &Val) -> Res { arith(7, a, b) }
pub fn shl(a: &Val, b: &Val) -> Res { arith(8, a, b) }
pub fn shr(a: &Val, b: &Val) -> Res { arith(9, a, b) }
pub fn ushr(a: &Val, b: &Val) -> Res { arith(10, a, b) }
pub fn neg_(v: &Val) -> Res { Ok(match numeric(v)? { Val::Big(b) => big(neg(&b)), Num(n) => Num(-n), o => o }) }
pub fn bitnot(v: &Val) -> Res { Ok(match numeric(v)? { Val::Big(b) => big(big_add(&big_int(-1), &neg(&b))), Num(n) => Num(!int32(n) as f64), o => o }) }
pub fn inc(v: &Val) -> Res { Ok(match numeric(v)? { Val::Big(b) => big(big_add(&b, &big_int(1))), Num(n) => Num(n + 1.0), o => o }) }
pub fn dec(v: &Val) -> Res { Ok(match numeric(v)? { Val::Big(b) => big(big_add(&b, &big_int(-1))), Num(n) => Num(n - 1.0), o => o }) }
fn same(a: &Val, b: &Val) -> bool { match (a, b) { (Num(x), Num(y)) => x == y, (Bool(x), Bool(y)) => x == y, (Val::Str(x), Val::Str(y)) => Rc::ptr_eq(x, y) || (x.len == y.len && x.d() == y.d()), (Val::Big(x), Val::Big(y)) => x.neg == y.neg && x.d == y.d, (Val::Obj(x), Val::Obj(y)) => Rc::ptr_eq(x, y), (Val::Sym(x), Val::Sym(y)) => Rc::ptr_eq(x, y), (Undef, Undef) | (Null, Null) => true, _ => false } }
pub fn seq(a: &Val, b: &Val) -> Val { Bool(same(a, b)) }
pub fn sne(a: &Val, b: &Val) -> Val { Bool(!same(a, b)) }
/// The exact order of a BigInt and a number: as an f64, 2^53 + 1 would equal 2^53.
fn big_vs(a: &Big, y: f64) -> Option<std::cmp::Ordering> {
    if y.is_infinite() { return Some(if y > 0.0 { std::cmp::Ordering::Less } else { std::cmp::Ordering::Greater }); }
    if y.is_nan() || y.abs() < 9007199254740992.0 { return big_num(a).partial_cmp(&y); }
    big_text(&format!("{:.0}", y), 10).map(|b| big_cmp(a, &b))
}
fn loose(a: &Val, b: &Val) -> Result<bool, Val> {
    let (p, q) = (matches!(a, Undef | Null), matches!(b, Undef | Null));
    if p || q { check(a); check(b); return Ok(p && q); }
    if std::mem::discriminant(a) == std::mem::discriminant(b) { return Ok(same(a, b)); }
    if matches!(a, Val::Obj(_)) { return loose(&to_prim(a, "default")?, b); }
    if matches!(b, Val::Obj(_)) { return loose(a, &to_prim(b, "default")?); }
    if matches!(a, Val::Sym(_)) || matches!(b, Val::Sym(_)) { return Ok(false); }
    let same = Some(std::cmp::Ordering::Equal);
    if let Val::Big(x) = a { return Ok(big_vs(x, to_num(b)?) == same); }
    if let Val::Big(y) = b { return Ok(big_vs(y, to_num(a)?) == same); }
    Ok(to_num(a)? == to_num(b)?)
}
pub fn eq(a: &Val, b: &Val) -> Res { Ok(Bool(loose(a, b)?)) }
pub fn ne(a: &Val, b: &Val) -> Res { Ok(Bool(!loose(a, b)?)) }
fn order(a: &Val, b: &Val) -> Result<Option<std::cmp::Ordering>, Val> {
    if let (Num(x), Num(y)) = (a, b) { return Ok(x.partial_cmp(y)); }
    let (a, b) = (to_prim(a, "number")?, to_prim(b, "number")?);
    if let (Val::Str(x), Val::Str(y)) = (&a, &b) { return Ok(Some(x.d().cmp(y.d()))); }
    if let (Val::Big(x), Val::Big(y)) = (&a, &b) { return Ok(Some(big_cmp(x, y))); }
    if let Val::Big(x) = &a { return Ok(big_vs(x, to_num(&b)?)); }
    if let Val::Big(y) = &b { return Ok(big_vs(y, to_num(&a)?).map(|o| o.reverse())); }
    Ok(to_num(&a)?.partial_cmp(&to_num(&b)?))
}
pub fn lt(a: &Val, b: &Val) -> Res { Ok(Bool(order(a, b)? == Some(std::cmp::Ordering::Less))) }
pub fn gt(a: &Val, b: &Val) -> Res { Ok(Bool(order(a, b)? == Some(std::cmp::Ordering::Greater))) }
pub fn le(a: &Val, b: &Val) -> Res { Ok(Bool(matches!(order(a, b)?, Some(std::cmp::Ordering::Less | std::cmp::Ordering::Equal)))) }
pub fn ge(a: &Val, b: &Val) -> Res { Ok(Bool(matches!(order(a, b)?, Some(std::cmp::Ordering::Greater | std::cmp::Ordering::Equal)))) }
fn hook(name: &str, o: &Rc<Obj>, a: &Val, b: &Val, c: &Val) -> Res { call(&intrinsic("proxy"), &Undef, &[text(name), Val::Obj(o.clone()), a.clone(), b.clone(), c.clone()]) }
pub fn instance_of(v: &Val, c: &Val) -> Res {
    if !matches!(c, Val::Obj(_)) { return type_error("Right-hand side of 'instanceof' is not an object"); }
    check(c);
    let h = get(c, &rt(|r| r.has.borrow().clone()))?;
    if !matches!(h, Undef | Null) { return Ok(Bool(truthy(&call(&h, c, &[v.clone()])?))); }
    if !callable(c) { return type_error("Right-hand side of 'instanceof' is not callable"); }
    if !matches!(v, Val::Obj(_)) { return Ok(Bool(false)); }
    let p = get(c, &rt(|r| r.prototype.clone()))?;
    if !matches!(p, Val::Obj(_)) { return type_error(&format!("Function has non-object prototype '{}' in instanceof check", describe(&p))); }
    let mut o = n_proto(v)?;
    while matches!(o, Val::Obj(_)) { if same(&o, &p) { return Ok(Bool(true)); } o = n_proto(&o)?; }
    Ok(Bool(false))
}

/* ---- properties ---- */
fn index_key(i: usize) -> Val { text(&i.to_string()) }
fn index_of(k: &Val) -> Option<usize> {
    let s = match k { Val::Str(s) => s, _ => return None };
    if s.len == 0 || s.len > 9 { return None; }
    let d = s.d(); if d[0] == 48 && d.len() > 1 { return None; }
    let mut r = 0usize; for c in d { if !(48..58).contains(c) { return None; } r = r * 10 + (*c - 48) as usize; } Some(r)
}
fn is_key(k: &Val, t: &str) -> bool { matches!(k, Val::Str(s) if s.is(t)) }
fn own(o: &Rc<Obj>, k: &Val) -> Option<Prop> {
    if let Kind::Arr = o.kind {
        if let Some(i) = index_of(k) { return match o.items.borrow().get(i) { None | Some(Hole) => None, Some(Acc(p)) => Some((**p).clone()), Some(v) => Some(Prop { v: v.clone(), set: Undef, flags: if o.elt.get() > 0 { 3 } else { 7 } }) }; }
        if is_key(k, "length") { return Some(Prop { v: Num(o.items.borrow().len() as f64), set: Undef, flags: if o.elt.get() > 0 || o.length_fixed.get() { 0 } else { 1 } }); }
    }
    if let Kind::Fun(_) = o.kind { if !o.ready.get() && is_key(k, "prototype") { o.ready.set(true); let p = plain(Some(rt(|r| r.object.clone()))); put_own(&p, &text("constructor"), Val::Obj(o.clone()), 5); put_own(o, &rt(|r| r.prototype.clone()), Val::Obj(p), 1); } }
    o.props.borrow().get(k).cloned()
}
pub fn has_prop(k: &Val, v: &Val) -> Res {
    let mut o = match v { Val::Obj(o) => o.clone(), _ => return type_error(&format!("Cannot use 'in' operator to search for '{}' in a primitive", describe(k))) };
    let k = propkey(k)?;
    loop { missing_stop(&o); if let Kind::Proxy = o.kind { return Ok(Bool(truthy(&hook("has", &o, &k, &Undef, &Undef)?))); } if own(&o, &k).is_some() { return Ok(Bool(true)); } let p = o.proto.borrow().clone(); match p { Some(p) => o = p, None => return Ok(Bool(false)) } }
}
fn get_with(from: &Rc<Obj>, k: &Val, me: &Val) -> Res {
    let mut o = from.clone();
    loop {
        match &o.kind {
            Kind::Proxy => return hook("get", &o, k, me, &Undef),
            Kind::Missing(n) => return Ok(match k { Val::Str(s) if s.is("__esModule") => Bool(true), Val::Str(s) => missing(&text(&format!("{}.{}", n.text(), s.text()))), _ => Undef }),
            _ => {}
        }
        if let Some(p) = own(&o, k) { return if p.flags & 8 == 0 { Ok(p.v) } else if let Val::Obj(_) = p.v { call(&p.v, me, &[]) } else { Ok(Undef) }; }
        let p = o.proto.borrow().clone(); match p { Some(p) => o = p, None => return Ok(Undef) }
    }
}
pub fn get(o: &Val, k: &Val) -> Res {
    if let Num(n) = k { let i = *n as usize; if i as f64 == *n { match o { Val::Obj(x) => if let Kind::Arr = x.kind { match x.items.borrow().get(i) { None | Some(Hole) | Some(Acc(_)) => {} Some(v) => return Ok(v.clone()) } }, Val::Str(s) => if i < s.len { return Ok(one(s.d()[i])); }, _ => {} } } }
    if matches!(o, Undef | Null) { return type_error(&format!("Cannot read properties of {} (reading '{}')", plain_text(o), describe(&propkey(k)?))); }
    let k = propkey(k)?;
    match o {
        Val::Obj(x) => get_with(x, &k, o),
        Val::Str(s) => { if is_key(&k, "length") { return Ok(Num(s.len as f64)); } if let Some(i) = index_of(&k) { return Ok(if i < s.len { one(s.d()[i]) } else { Undef }); } get_with(&proto_of(o), &k, o) }
        _ => get_with(&proto_of(o), &k, o),
    }
}
fn coerce(elt: u8, v: &Val) -> Res { let d = to_num(v)?; let i = int32(d); Ok(Num(match elt { 1 => (i & 255) as f64, 2 => i as i8 as f64, 3 => if d.is_nan() { 0.0 } else { d.clamp(0.0, 255.0).round_ties_even() }, 4 => i as i16 as f64, 5 => (i & 65535) as f64, 6 => i as f64, 7 => i as u32 as f64, 8 => d as f32 as f64, _ => d })) }
fn create(o: &Rc<Obj>, k: &Val, v: &Val) -> Result<bool, Val> {
    if let Kind::Arr = o.kind {
        if let Some(i) = index_of(k) {
            if o.elt.get() > 0 { let v = coerce(o.elt.get(), v)?; if let Some(p) = o.items.borrow_mut().get_mut(i) { *p = v; } return Ok(true); }
            let n = o.items.borrow().len();
            if i >= n { if o.fixed.get() || o.length_fixed.get() { return Ok(false); } if i > n + 50_000_000 { stop("an array with a huge hole") } let mut a = o.items.borrow_mut(); a.resize(i, Hole); a.push(v.clone()); return Ok(true); }
            if o.fixed.get() && matches!(o.items.borrow()[i], Hole) { return Ok(false); }
            let old = std::mem::replace(&mut o.items.borrow_mut()[i], v.clone()); drop(old); return Ok(true);
        }
        if is_key(k, "length") { let d = to_num(v)?; if !(d >= 0.0) || d != d.floor() || d > 4294967295.0 { return error("RangeError", "Invalid array length"); } if d > 2e8 { stop("an array of a huge length") } if o.length_fixed.get() { return Ok(false); } let n = d as usize; let cut = { let mut a = o.items.borrow_mut(); if n < a.len() { a.split_off(n) } else { a.resize(n, Hole); vec![] } }; drop(cut); return Ok(true); }
    }
    if o.fixed.get() && o.props.borrow().find(k).is_none() { return Ok(false); }
    put_own(o, k, v.clone(), 7); Ok(true)
}
fn set_with(from: &Rc<Obj>, k: &Val, v: &Val, me: &Val) -> Result<bool, Val> {
    let mut o = from.clone();
    loop {
        if let Kind::Proxy = o.kind { return Ok(truthy(&hook("set", &o, k, v, me)?)); }
        missing_stop(&o);
        if let Some(p) = own(&o, k) {
            if p.flags & 8 != 0 { if !matches!(p.set, Val::Obj(_)) { return Ok(false); } call(&p.set, me, &[v.clone()])?; return Ok(true); }
            if p.flags & 1 == 0 { return Ok(false); }
            if let Val::Obj(m) = me { if Rc::ptr_eq(m, &o) { let old = o.props.borrow_mut().get_mut(k).map(|q| std::mem::replace(&mut q.v, v.clone())); if old.is_some() { return Ok(true); } } }
            break;
        }
        let p = o.proto.borrow().clone(); match p { Some(p) => o = p, None => break }
    }
    match me { Val::Obj(m) => create(m, k, v), _ => Ok(false) }
}
pub fn set(o: &Val, k: &Val, v: &Val) -> Res {
    if let (Val::Obj(x), Num(n)) = (o, k) { if let Kind::Arr = x.kind { let i = *n as usize; if i as f64 == *n && !x.length_fixed.get() && matches!(x.items.borrow().get(i), Some(q) if !matches!(q, Hole | Acc(_))) { let v = if x.elt.get() > 0 { coerce(x.elt.get(), v)? } else { v.clone() }; let old = std::mem::replace(&mut x.items.borrow_mut()[i], v); drop(old); return Ok(Undef); } } }
    if matches!(o, Undef | Null) { return type_error(&format!("Cannot set properties of {} (setting '{}')", plain_text(o), describe(&propkey(k)?))); }
    let k = propkey(k)?;
    if let Val::Obj(x) = o { if !set_with(x, &k, v, o)? { return type_error(&if own(x, &k).is_some() { format!("Cannot assign to read only property '{}' of object", describe(&k)) } else { format!("Cannot add property {}, object is not extensible", describe(&k)) }); } }
    Ok(Undef)
}
fn the(o: &Val) -> Rc<Obj> { match o { Val::Obj(o) => o.clone(), _ => panic!("the library expected an object") } }
fn calm_key(k: &Val) -> Val { propkey(k).unwrap_or_else(|_| text("undefined")) }
pub fn put(o: &Val, k: &Val, v: &Val) -> Val { put_own(&the(o), &calm_key(k), v.clone(), 7); Undef }
pub fn set_proto_lit(o: &Val, p: &Val) -> Res { match p { Val::Obj(p) => *the(o).proto.borrow_mut() = Some(p.clone()), Null => *the(o).proto.borrow_mut() = None, _ => {} } Ok(Undef) }
fn half(o: &Val, k: &Val, f: &Val, getter: bool) -> Val { let (o, k) = (the(o), calm_key(k)); let mut p = match o.props.borrow().get(&k) { Some(p) if p.flags & 8 != 0 => p.clone(), _ => Prop { v: Undef, set: Undef, flags: 14 } }; if getter { p.v = f.clone() } else { p.set = f.clone() } o.props.borrow_mut().put(&k, p); Undef }
pub fn def_get(o: &Val, k: &Val, f: &Val) -> Val { half(o, k, f, true) }
pub fn def_set(o: &Val, k: &Val, f: &Val) -> Val { half(o, k, f, false) }
fn remove_own(o: &Rc<Obj>, k: &Val) -> bool { match own(o, k) { None => true, Some(p) if p.flags & 4 == 0 => false, _ => { if let (Kind::Arr, Some(i)) = (&o.kind, index_of(k)) { o.items.borrow_mut()[i] = Hole; } else { o.props.borrow_mut().drop(k); } true } } }
pub fn del(o: &Val, k: &Val) -> Res {
    if matches!(o, Undef | Null) { return type_error("Cannot convert undefined or null to object"); }
    if let Val::Obj(x) = o { let k = propkey(k)?; if let Kind::Proxy = x.kind { return Ok(Bool(truthy(&hook("deleteProperty", x, &k, &Undef, &Undef)?))); } if !remove_own(x, &k) { return type_error(&format!("Cannot delete property '{}' of #<Object>", describe(&k))); } }
    Ok(Bool(true))
}
const UNMAPPED: &str = "@UNMAPPED@";
fn unmapped(n: &Val) -> bool { let n = describe(n); UNMAPPED.split(' ').any(|u| u == n) }
pub fn global(n: &Val) -> Res { let g = global_obj(); if let Some(p) = own(&g, n) { return if p.flags & 8 != 0 { get_with(&g, n, &Val::Obj(g.clone())) } else { Ok(p.v) }; } if unmapped(n) { return Ok(missing(n)); } error("ReferenceError", &format!("{} is not defined", describe(n))) }
pub fn global_or(n: &Val) -> Val { if own(&global_obj(), n).is_some() || unmapped(n) { global(n).unwrap_or(Undef) } else { Undef } }
pub fn set_global(n: &Val, v: &Val) -> Res { set(&Val::Obj(global_obj()), n, v) }
fn own_keys(o: &Rc<Obj>, mode: i32) -> Vec<Val> {
    missing_stop(o);
    let mut r = vec![];
    if let Kind::Arr = o.kind { if mode != 2 { for (i, v) in o.items.borrow().iter().enumerate() { match v { Hole => {} Acc(p) if mode == 0 && p.flags & 2 == 0 => {} _ => r.push(index_key(i)) } } if mode == 1 { r.push(rt(|r| r.length.clone())); } } }
    if mode == 1 { own(o, &rt(|r| r.prototype.clone())); }
    let props = o.props.borrow();
    let live = || props.list.iter().flatten().filter(|p| if mode == 2 { matches!(p.0, Val::Sym(_)) } else { matches!(p.0, Val::Str(_)) && (mode == 1 || p.1.flags & 2 != 0) }).map(|p| &p.0);
    let mut ints: Vec<(usize, Val)> = if mode == 2 { vec![] } else { live().filter_map(|k| index_of(k).map(|i| (i, k.clone()))).collect() };
    ints.sort_by_key(|p| p.0); r.extend(ints.into_iter().map(|p| p.1)); r.extend(live().filter(|k| mode == 2 || index_of(k).is_none()).cloned()); r
}
pub fn for_in(o: &Val) -> Res {
    let mut r = vec![]; if matches!(o, Undef | Null) { return Ok(array(r)); }
    let mut seen = std::collections::HashSet::new(); let mut p = boxed(o);
    while let Val::Obj(x) = p.clone() {
        missing_stop(&x);
        if let Kind::Proxy = x.kind { let k = call(&get(&global(&text("Object"))?, &text("keys"))?, &Undef, &[p.clone()])?; for k in the(&k).items.borrow().iter() { if seen.insert(key(k)) { r.push(k.clone()); } } break; }
        for k in own_keys(&x, 0) { if seen.insert(key(&k)) { r.push(k); } }
        if x.proto.borrow().is_some() { for k in own_keys(&x, 1) { seen.insert(key(&k)); } }
        p = n_proto(&p)?;
    }
    Ok(array(r))
}
pub fn for_next(keys: &Val, at: &Val) -> Val { at_index(keys, at) }
fn int(v: &Val) -> usize { if let Num(n) = v { *n as usize } else { 0 } }
fn at_index(a: &Val, i: &Val) -> Val { the(a).items.borrow().get(int(i)).cloned().unwrap_or(Undef) }

/* ---- calls ---- */
pub fn call(f: &Val, me: &Val, a: &[Val]) -> Res {
    if let Val::Obj(o) = f {
        if let Kind::Fun(c) = &o.kind {
            let depth = rt(|r| { let d = r.depth.get(); r.depth.set(d + 1); d });
            let r = if depth == 10400 { error("RangeError", "Maximum call stack size exceeded") } else { (c.code)(c, me, a) };
            rt(|r| r.depth.set(depth)); return r;
        }
        missing_stop(o);
        if o.callable { return hook("apply", o, me, &arr(a), &Undef); }
    }
    type_error(&format!("{} is not a function", plain_text(f)))
}
pub fn callm(o: &Val, k: &Val, a: &[Val]) -> Res { let f = get(o, k)?; check(&f); if !callable(&f) { return type_error(&format!("{} is not a function", describe(&propkey(k)?))); } call(&f, o, a) }
fn make(f: &Val, a: &[Val], target: &Val) -> Res {
    check(f);
    if !callable(f) { return type_error(&format!("{} is not a constructor", plain_text(f))); }
    if let Val::Obj(o) = f { if let Kind::Proxy = o.kind { let r = hook("construct", o, &arr(a), target, &Undef)?; return if matches!(r, Val::Obj(_)) { Ok(r) } else { type_error("proxy [[Construct]] must return an object") }; } }
    let p = match get(target, &rt(|r| r.prototype.clone()))? { Val::Obj(p) => p, _ => rt(|r| r.object.clone()) };
    let me = Val::Obj(plain(Some(p))); let r = call(f, &me, a)?; Ok(if matches!(r, Val::Obj(_)) { r } else { me })
}
pub fn construct(f: &Val, a: &[Val]) -> Res { make(f, a, f) }
fn dense(a: &Val) -> Vec<Val> { the(a).items.borrow().iter().map(|v| if let Hole = v { Undef } else { v.clone() }).collect() }

/* ---- what the library in prelude is built on ---- */
pub fn n_construct(f: &Val, a: &Val, t: &Val) -> Res { make(f, &dense(a), t) }
pub fn n_apply(f: &Val, me: &Val, a: &Val) -> Res { call(f, me, &dense(a)) }
pub fn n_global() -> Res { Ok(Val::Obj(global_obj())) }
pub fn n_object_proto() -> Res { Ok(Val::Obj(rt(|r| r.object.clone()))) }
pub fn n_function_proto() -> Res { Ok(Val::Obj(rt(|r| r.function.clone()))) }
pub fn n_array_proto() -> Res { Ok(Val::Obj(rt(|r| r.array.clone()))) }
pub fn n_missing(n: &Val) -> Res { Ok(missing(n)) }
pub fn n_trap(w: &Val) -> Res { trap(w) }
pub fn n_prop_key(k: &Val) -> Res { propkey(k) }
pub fn n_intrinsic(n: &Val, v: &Val) -> Res {
    let n = describe(n);
    rt(|r| { match n.as_str() { "@toPrimitive" => *r.prim.borrow_mut() = v.clone(), "@hasInstance" => *r.has.borrow_mut() = v.clone(), _ => if let (Some(i), Val::Obj(o)) = (["string", "number", "boolean", "symbol", "bigint"].iter().position(|x| *x == n), v) { r.wrap.borrow_mut()[i] = Some(o.clone()); } } r.names.borrow_mut().insert(n, v.clone()); });
    Ok(Undef)
}
pub fn n_box(v: &Val) -> Res { Ok(boxed(v)) }
pub fn n_prim(v: &Val, h: &Val) -> Res { to_prim(v, &describe(h)) }
pub fn n_obj_new(p: &Val) -> Res { Ok(Val::Obj(plain(if let Val::Obj(p) = p { Some(p.clone()) } else { None }))) }
pub fn n_proto(o: &Val) -> Res { let o = the(o); if let Kind::Proxy = o.kind { return hook("getPrototypeOf", &o, &Undef, &Undef, &Undef); } let p = o.proto.borrow().clone(); Ok(p.map(Val::Obj).unwrap_or(Null)) }
pub fn n_set_proto(o: &Val, p: &Val) -> Res { let o = the(o); let np = if let Val::Obj(p) = p { Some(p.clone()) } else { None }; let mut q = np.clone(); while let Some(x) = q { if Rc::ptr_eq(&x, &o) { return type_error("Cyclic __proto__ value"); } q = x.proto.borrow().clone(); } *o.proto.borrow_mut() = np; Ok(Undef) }
pub fn n_keys(o: &Val, m: &Val) -> Res { Ok(array(own_keys(&the(o), int(m) as i32))) }
pub fn n_get_own(o: &Val, k: &Val) -> Res { let o = the(o); missing_stop(&o); Ok(match own(&o, k) { None => Undef, Some(p) => { let acc = p.flags & 8 != 0; let mut v = vec![if acc { Undef } else { p.v.clone() }, Bool(!acc && p.flags & 1 != 0), Bool(p.flags & 2 != 0), Bool(p.flags & 4 != 0)]; if acc { v.push(p.v); v.push(p.set); } array(v) } }) }
fn define(o: &Val, k: &Val, p: Prop) -> Res {
    let o = the(o);
    if let Kind::Fun(_) = o.kind { if is_key(k, "prototype") { o.ready.set(true); } }
    if let Kind::Arr = o.kind {
        if let Some(i) = index_of(k) { let mut a = o.items.borrow_mut(); if i >= a.len() { a.resize(i + 1, Hole); } a[i] = if p.flags == 7 { p.v } else { Acc(Rc::new(p)) }; return Ok(Undef); }
        if is_key(k, "length") { let n = o.items.borrow().len() as f64; if to_num(&p.v)? != n { create(&o, k, &p.v)?; } if p.flags & 1 == 0 { o.length_fixed.set(true); } return Ok(Undef); }
    }
    o.props.borrow_mut().put(k, p); Ok(Undef)
}
pub fn n_define(o: &Val, k: &Val, v: &Val, f: &Val) -> Res { define(o, k, Prop { v: v.clone(), set: Undef, flags: int(f) as u8 }) }
pub fn n_define_acc(o: &Val, k: &Val, g: &Val, s: &Val, f: &Val) -> Res { define(o, k, Prop { v: g.clone(), set: s.clone(), flags: int(f) as u8 | 8 }) }
pub fn n_ext(o: &Val) -> Res { Ok(Bool(!the(o).fixed.get())) }
pub fn n_no_ext(o: &Val) -> Res { the(o).fixed.set(true); Ok(Undef) }
pub fn n_cls(o: &Val) -> Res { Ok(if let Val::Obj(o) = o { o.cls.borrow().clone() } else { text("") }) }
pub fn n_set_cls(o: &Val, s: &Val) -> Res { *the(o).cls.borrow_mut() = s.clone(); Ok(Undef) }
pub fn n_slot(o: &Val) -> Res { Ok(if let Val::Obj(o) = o { o.slot.borrow().clone() } else { Undef }) }
pub fn n_set_slot(o: &Val, v: &Val) -> Res { let old = the(o).slot.replace(v.clone()); drop(old); Ok(Undef) }
pub fn n_is_obj(v: &Val) -> Res { Ok(Bool(matches!(v, Val::Obj(_)))) }
pub fn n_is_arr(v: &Val) -> Res { Ok(Bool(matches!(v, Val::Obj(o) if matches!(o.kind, Kind::Arr) && o.elt.get() == 0))) }
pub fn n_elt(v: &Val) -> Res { Ok(Num(if let Val::Obj(o) = v { o.elt.get() as f64 } else { 0.0 })) }
pub fn n_typed(k: &Val, n: &Val) -> Res { let a = array(vec![Num(0.0); int(n)]); let o = the(&a); o.elt.set(int(k) as u8); *o.cls.borrow_mut() = text("Typed"); Ok(a) }
pub fn n_is_proxy(v: &Val) -> Res { Ok(Bool(matches!(v, Val::Obj(o) if matches!(o.kind, Kind::Proxy)))) }
pub fn n_proxy(s: &Val, c: &Val) -> Res { let c = truthy(c); let mut o = raw(Kind::Proxy, None, rt(|r| if c { r.c_function.clone() } else { r.c_object.clone() })); o.callable = c; *o.slot.borrow_mut() = s.clone(); Ok(Val::Obj(Rc::new(o))) }
pub fn n_get_with(o: &Val, k: &Val, me: &Val) -> Res { get_with(&the(o), k, me) }
pub fn n_set_with(o: &Val, k: &Val, v: &Val, me: &Val) -> Res { Ok(Bool(set_with(&the(o), k, v, me)?)) }
pub fn n_del(o: &Val, k: &Val) -> Res { let x = the(o); if let Kind::Proxy = x.kind { return del(o, k); } Ok(Bool(remove_own(&x, k))) }
pub fn n_slice(v: &Val, a: &Val, b: &Val) -> Res {
    let o = the(v); let (i, mut j) = (int(a), int(b));
    if let Kind::Arr = o.kind { let n = o.items.borrow().len(); j = j.min(n); if i >= j { return Ok(array(vec![])); } let part = o.items.borrow()[i..j].to_vec(); if !part.iter().any(|v| matches!(v, Acc(_))) { return Ok(array(part)); } }
    let mut r = vec![]; for x in i..j { r.push(get(v, &index_key(x))?); } Ok(array(r))
}
pub fn n_splice(v: &Val, at: &Val, del: &Val, items: &Val) -> Res {
    let o = the(v); if !matches!(o.kind, Kind::Arr) { stop("splice of an object that is not an array") }
    if o.fixed.get() || o.length_fixed.get() { return type_error("Cannot add/remove sealed array elements"); }
    let new = the(items).items.borrow().clone(); let mut a = o.items.borrow_mut(); let i = int(at); let d = int(del).min(a.len() - i);
    let gone: Vec<Val> = a.splice(i..i + d, new).collect(); Ok(array(gone))
}
fn s_of(v: &Val) -> Rc<Str> { match v { Val::Str(s) => s.clone(), _ => panic!("the library expected a string") } }
fn f(v: &Val) -> f64 { if let Num(n) = v { *n } else { f64::NAN } }
pub fn n_sub(s: &Val, a: &Val, b: &Val) -> Res { let s = s_of(s); let (i, j) = (int(a), int(b)); Ok(if j == i + 1 { one(s.d()[i]) } else if i >= j { text("") } else { units(&s.d()[i..j]) }) }
pub fn n_code(s: &Val, i: &Val) -> Res { Ok(Num(s_of(s).d()[int(i)] as f64)) }
pub fn n_index(s: &Val, t: &Val, i: &Val) -> Res { let (s, t, i) = (s_of(s), s_of(t), int(i)); let (d, e) = (s.d(), t.d()); if e.is_empty() { return Ok(Num(if i <= d.len() { i as f64 } else { -1.0 })); } if i >= d.len() { return Ok(Num(-1.0)); } Ok(Num(d[i..].windows(e.len()).position(|w| w == e).map(|p| (p + i) as f64).unwrap_or(-1.0))) }
pub fn n_from_codes(a: &Val) -> Res { let mut r = vec![]; for v in the(a).items.borrow().iter() { r.push(int32(to_num(v)?) as u16); } Ok(Val::Str(Str::new(r))) }
fn change_case(s: &Val, up: bool) -> Res {
    let s = s_of(s); let (mut r, mut run) = (Vec::with_capacity(s.len), String::new());
    let mut end = |run: &mut String, r: &mut Vec<u16>| { r.extend((if up { run.to_uppercase() } else { run.to_lowercase() }).encode_utf16()); run.clear(); };
    for c in char::decode_utf16(s.d().iter().copied()) { match c { Ok(c) => run.push(c), Err(e) => { end(&mut run, &mut r); r.push(e.unpaired_surrogate()); } } }
    end(&mut run, &mut r); Ok(Val::Str(Str::new(r)))
}
pub fn n_lower(s: &Val) -> Res { change_case(s, false) }
pub fn n_upper(s: &Val) -> Res { change_case(s, true) }
pub fn n_norm(s: &Val, form: &Val) -> Res { let top = if describe(form) == "NFC" { 0x300 } else { 0x80 }; if s_of(s).d().iter().any(|c| *c >= top) { stop("Unicode normalization") } Ok(s.clone()) }
pub fn n_join(a: &Val, sep: &Val) -> Res { let p = s_of(sep); let mut r = vec![]; for (i, v) in the(a).items.borrow().iter().enumerate() { if i > 0 { r.extend_from_slice(p.d()); } r.extend_from_slice(s_of(v).d()); } Ok(Val::Str(Str::new(r))) }
pub fn n_exact(x: &Val) -> Res { Ok(text(&format!("{:.60}", f(x)))) }
/// V8 computes these alike on every system; a Python program gets those of the C library, as CPython does.
const SYSTEM_MATH: bool = false;
fn v8_math(id: i64, x: f64) -> f64 { use crate::js_math::*; match id { 3 => m_cbrt(x), 4 => m_sin(x), 5 => m_cos(x), 6 => m_tan(x), 7 => m_asin(x), 8 => m_acos(x), 9 => m_atan(x), 10 => m_sinh(x), 11 => m_cosh(x), 12 => m_tanh(x), 13 => m_asinh(x), 14 => m_acosh(x), 15 => m_atanh(x), 16 => m_exp(x), 17 => m_expm1(x), 18 => m_log(x), 19 => m_log2(x), 20 => m_log10(x), 21 => m_log1p(x), _ => x } }
pub fn n_math(id: &Val, x: &Val) -> Res { let x = f(x); let k = int(id) as i64; if !SYSTEM_MATH && k > 2 && k < 22 { return Ok(Num(v8_math(k, x))); } Ok(Num(match int(id) { 0 => x.floor(), 1 => x.ceil(), 2 => x.sqrt(), 3 => x.cbrt(), 4 => x.sin(), 5 => x.cos(), 6 => x.tan(), 7 => x.asin(), 8 => x.acos(), 9 => x.atan(), 10 => x.sinh(), 11 => x.cosh(), 12 => x.tanh(), 13 => x.asinh(), 14 => x.acosh(), 15 => x.atanh(), 16 => x.exp(), 17 => x.exp_m1(), 18 => x.ln(), 19 => x.log2(), 20 => x.log10(), 21 => x.ln_1p(), _ => x as f32 as f64 })) }
pub fn n_atan2(a: &Val, b: &Val) -> Res { Ok(Num(if SYSTEM_MATH { f(a).atan2(f(b)) } else { crate::js_math::m_atan2(f(a), f(b)) })) }
pub fn n_pow(a: &Val, b: &Val) -> Res { Ok(Num(power(f(a), f(b)))) }
pub fn n_random() -> Res { let mut z = rt(|r| { let s = r.seed.get().wrapping_add(0x9e3779b97f4a7c15); r.seed.set(s); s }); z = (z ^ (z >> 30)).wrapping_mul(0xbf58476d1ce4e5b9); z = (z ^ (z >> 27)).wrapping_mul(0x94d049bb133111eb); z ^= z >> 31; Ok(Num((z >> 11) as f64 / 9007199254740992.0)) }
pub fn n_sym(t: &Val) -> Res { Ok(Val::Sym(Rc::new(Sym { text: t.clone() }))) }
pub fn n_sym_desc(s: &Val) -> Res { Ok(if let Val::Sym(s) = s { s.text.clone() } else { Undef }) }
pub fn n_big_num(v: &Val) -> Res { Ok(if let Val::Big(b) = v { Num(big_num(b)) } else { Undef }) }
pub fn n_big_str(v: &Val, radix: &Val) -> Res {
    let (b, x) = match v { Val::Big(b) => (b, int(radix)), _ => return Ok(Undef) };
    if x == 10 { return Ok(text(&big_dec(b))); }
    let (mut c, m, mut s) = (Big { neg: false, d: b.d.clone() }, big_int(x as i64), vec![]);
    while !c.d.is_empty() { let (q, r) = big_div(&c, &m); s.push(std::char::from_digit(*r.d.first().unwrap_or(&0), x as u32).unwrap_or('0')); c = q; }
    if s.is_empty() { s.push('0'); } if b.neg { s.push('-'); } Ok(text(&s.iter().rev().collect::<String>()))
}
pub fn n_big_from(v: &Val) -> Res {
    match v {
        Val::Big(_) => Ok(v.clone()), Bool(b) => Ok(big(big_int(*b as i64))),
        Num(n) => if *n != n.floor() || n.is_infinite() { error("RangeError", &format!("The number {} cannot be converted to a BigInt because it is not an integer", num_text(*n))) } else { Ok(big(big_text(&format!("{:.0}", n), 10).unwrap_or(big_int(0)))) },
        Val::Str(s) => { let t = trimmed(s); let r = radix_of(&t); match if t.is_empty() { Some(big_int(0)) } else { big_text(if r == 10 { &t } else { &t[2..] }, r) } { Some(b) => Ok(big(b)), None => error("SyntaxError", &format!("Cannot convert {} to a BigInt", s.text())) } }
        _ => type_error(&format!("Cannot convert {} to a BigInt", describe(v))),
    }
}
fn table<T>(m: &Val, f: impl FnOnce(&mut Table) -> T) -> T { match &the(m).kind { Kind::Table(t) => f(&mut t.borrow_mut()), _ => panic!("the library expected a table") } }
pub fn n_map() -> Res { Ok(Val::Obj(Rc::new(raw(Kind::Table(RefCell::new(Table::default())), None, rt(|r| r.c_object.clone()))))) }
pub fn n_map_get(m: &Val, k: &Val) -> Res { Ok(table(m, |t| t.index.get(&key(k)).map(|i| t.vals[*i].clone()).unwrap_or(Undef))) }
pub fn n_map_idx(m: &Val, k: &Val) -> Res { Ok(Num(table(m, |t| t.index.get(&key(k)).map(|i| *i as f64).unwrap_or(-1.0)))) }
pub fn n_map_set(m: &Val, k: &Val, v: &Val) -> Res { let old = table(m, |t| { if let Some(i) = t.index.get(&key(k)) { return Some(std::mem::replace(&mut t.vals[*i], v.clone())); } t.index.insert(key(k), t.keys.len()); t.keys.push(if let Num(n) = k { Num(n + 0.0) } else { k.clone() }); t.vals.push(v.clone()); None }); drop(old); Ok(Undef) }
pub fn n_map_del(m: &Val, k: &Val) -> Res { let old = table(m, |t| t.index.remove(&key(k)).map(|i| (std::mem::replace(&mut t.keys[i], Hole), std::mem::replace(&mut t.vals[i], Undef)))); Ok(Bool(old.is_some())) }
pub fn n_map_clear(m: &Val) -> Res { let old = table(m, |t| { t.index.clear(); let n = t.keys.len(); (std::mem::replace(&mut t.keys, vec![Hole; n]), std::mem::replace(&mut t.vals, vec![Undef; n])) }); drop(old); Ok(Undef) }
pub fn n_map_size(m: &Val) -> Res { Ok(Num(table(m, |t| t.index.len()) as f64)) }
pub fn n_map_end(m: &Val) -> Res { Ok(Num(table(m, |t| t.keys.len()) as f64)) }
pub fn n_map_live(m: &Val, i: &Val) -> Res { Ok(Bool(table(m, |t| !matches!(t.keys[int(i)], Hole)))) }
pub fn n_map_key(m: &Val, i: &Val) -> Res { Ok(table(m, |t| t.keys[int(i)].clone())) }
pub fn n_map_val(m: &Val, i: &Val) -> Res { Ok(table(m, |t| t.vals[int(i)].clone())) }

/* ---- the outside ---- */
pub fn n_write(fd: &Val, s: &Val) -> Res { let t = s_of(s).text(); if f(fd) == 1.0 { let full = rt(|r| { let mut o = r.out.borrow_mut(); o.extend_from_slice(t.as_bytes()); o.len() > 65536 }); if full { flush(); } } else { flush(); let _ = std::io::stderr().write_all(t.as_bytes()); } Ok(Undef) }
pub fn n_exit(c: &Val) -> Res { flush(); std::process::exit(f(c) as i32) }
fn bytes(d: Vec<u8>) -> Val { array(d.into_iter().map(|b| Num(b as f64)).collect()) }
pub fn n_read(p: &Val) -> Res { let p = s_of(p).text(); let mut d = vec![]; let r = if p.is_empty() { std::io::stdin().read_to_end(&mut d).map(|_| d) } else { std::fs::read(p) }; Ok(r.map(bytes).unwrap_or(Undef)) }
pub fn n_save(p: &Val, a: &Val) -> Res { let mut d = vec![]; for v in the(a).items.borrow().iter() { d.push(int32(to_num(v)?) as u8); } Ok(Bool(std::fs::write(s_of(p).text(), d).is_ok())) }
pub fn n_exists(p: &Val) -> Res { Ok(Bool(std::path::Path::new(&s_of(p).text()).exists())) }
pub fn n_env() -> Res { let o = obj(); for (k, v) in std::env::vars_os() { put(&o, &text(&k.to_string_lossy()), &text(&v.to_string_lossy())); } Ok(o) }
pub fn n_args() -> Res { let mut a = vec![text("native"), text("main")]; a.extend(std::env::args_os().skip(1).map(|x| text(&x.to_string_lossy()))); Ok(array(a)) }
pub fn n_platform() -> Res { Ok(text(if cfg!(windows) { "win32" } else if cfg!(target_os = "macos") { "darwin" } else { "linux" })) }
pub fn n_cwd() -> Res { Ok(text(&std::env::current_dir().map(|p| p.to_string_lossy().into_owned()).unwrap_or(".".into()))) }
pub fn n_now() -> Res { Ok(Num(std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_millis() as f64).unwrap_or(0.0))) }
pub fn n_perf() -> Res { Ok(Num(rt(|r| r.start.elapsed().as_secs_f64() * 1000.0))) }
pub fn n_sleep(ms: &Val) -> Res { flush(); std::thread::sleep(std::time::Duration::from_secs_f64((f(ms) / 1000.0).max(0.0))); Ok(Undef) }
fn utc() -> bool { matches!(std::env::var("TZ").as_deref(), Ok("UTC" | "GMT" | "Etc/UTC" | "UTC0")) }
pub fn n_tz(_: &Val) -> Res { if !utc() { stop("the local time zone (set TZ=UTC to use UTC)") } Ok(Num(0.0)) }
pub fn n_tz_name(_: &Val) -> Res { if !utc() { stop("the local time zone (set TZ=UTC to use UTC)") } Ok(text("Coordinated Universal Time")) }

/* ---- modules and start ---- */
pub fn require(id: &Val) -> Res { call(&intrinsic("require"), &Undef, &[id.clone()]) }
pub fn start(prelude: Val) { if let Err(e) = call(&prelude, &Undef, &[]) { eprintln!("the library did not start: {}", plain_text(&e)); std::process::exit(1) } }
pub fn module(id: &str, load: Val) { let _ = call(&intrinsic("defineModule"), &Undef, &[text(id), load]); }
pub fn run(id: &str) { let r = call(&intrinsic("main"), &Undef, &[text(id)]); flush(); if r.is_err() { std::process::exit(1) } }
