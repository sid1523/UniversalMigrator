use std::collections::HashMap;
#[derive(Debug, Clone, PartialEq)]
enum Bad { Empty, Odd(i32) }
struct Bank { log: Vec<(String, i64)>, best: (i32, i32) }
impl Bank { fn add(&mut self, who: &str, n: i64) { self.log.push((who.to_string(), n)); } fn last(&self) -> Option<(String, i64)> { if self.log.is_empty() { None } else { let (a, b) = &self.log[self.log.len() - 1]; Some((a.clone(), *b)) } } }
fn split(s: &str) -> Result<(String, i32), Bad> {
    if s.is_empty() { return Err(Bad::Empty); }
    let n: i32 = s.len() as i32;
    if n % 2 == 1 { Err(Bad::Odd(n)) } else { Ok((s[..1].to_string(), n)) }
}
fn stats(v: &[i32]) -> (i32, i32, f64) { let (mut lo, mut hi) = (v[0], v[0]); let mut sum = 0; for &x in v { if x < lo { lo = x; } if x > hi { hi = x; } sum += x; } (lo, hi, sum as f64 / v.len() as f64) }
fn chain(s: &str) -> Result<i32, Bad> { let (first, n) = split(s)?; println!("first {}", first); let p = split("wxyz")?; Ok(n * 10 + p.1) }
fn nested() -> Result<((i32, i32), String), String> { Ok(((1, 2), "z".to_string())) }
fn pairs(n: i32) -> Vec<(i32, i32)> { let mut out = Vec::new(); for i in 0..n { out.push((i, i * i)); } out }
fn swap(p: (i32, i32)) -> (i32, i32) { (p.1, p.0) }
fn main() {
    for s in vec!["ab", "abc", "", "héé"] { match split(s) { Ok((a, n)) => println!("{} {}", a, n), Err(Bad::Empty) => println!("empty"), Err(Bad::Odd(k)) => println!("odd {}", k) } }
    match chain("qrst") { Ok(n) => println!("{}", n), Err(_) => println!("bad") }
    match chain("q") { Ok(n) => println!("{}", n), Err(_) => println!("bad") }
    if let Ok(((a, b), c)) = nested() { println!("{} {} {}", a, b, c); }
    let (lo, hi, mean) = stats(&[3, 1, 2, 10]); println!("{} {} {:.2}", lo, hi, mean);
    let mut b = Bank { log: Vec::new(), best: (0, 5) }; b.add("x", 3); b.add("y", 4); b.best.0 = 9; println!("{} {}", b.best.0, b.best.1);
    for (who, n) in &b.log { println!("{} {}", who, n); }
    if let Some((who, n)) = b.last() { println!("last {} {}", who, n); }
    let (mut x, mut y) = (1, 2); for _ in 0..5 { let (p, q) = (y, x + y); x = p; y = q; } println!("{} {}", x, y);
    let p = pairs(4); let mut t = 0; for (a, c) in &p { t += a * c; } println!("{} {} {}", t, p[3].1, p.len());
    let a = (1, 2); let mut c = swap(a); c.0 += 100; let d = c; c.1 = 7; println!("{} {} {} {} {} {}", a.0, a.1, c.0, c.1, d.0, d.1);
    let mut m: HashMap<String, i32> = HashMap::new(); for w in "to be or not to be".split_whitespace() { *m.entry(w.to_string()).or_insert(0) += 1; }
    let mut keys: Vec<String> = m.keys().cloned().collect(); keys.sort(); for k in &keys { println!("{} {}", k, m[k]); }
    let mut counts: Vec<i32> = m.values().cloned().collect(); counts.sort(); println!("{:?}", counts);
    let mut v = vec![5, 4, 3, 2, 1]; v[1..4].sort(); println!("{:?}", v); v[..2].reverse(); println!("{:?}", v);
    match (x > 3, keys.len()) { (true, 4) => println!("yes"), (true, _) => println!("some"), (false, _) => println!("no") }
}
