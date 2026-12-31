use std::collections::BTreeMap;
trait Area { fn area(&self) -> f64; fn label(&self) -> String { format!("area {:.1}", self.area()) } }
struct Sq(f64);
struct Circle { r: f64 }
impl Area for Sq { fn area(&self) -> f64 { self.0 * self.0 } }
impl Area for Circle { fn area(&self) -> f64 { 3.0 * self.r * self.r } fn label(&self) -> String { "round".to_string() } }
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
enum Level { Low = 1, High = 5 }
#[derive(Debug, Clone, PartialEq)]
struct Conf { name: String, size: [i32; 3], level: Level }
#[derive(Debug, Clone, Default)]
struct Acc { id: u32, bal: i64 }
struct Bank { accs: Vec<Acc>, log: Vec<String> }
impl Bank {
    fn find(&self, id: u32) -> Option<usize> { self.accs.iter().position(|a| a.id == id) }
    fn pay(&mut self, from: u32, to: u32, n: i64) -> Result<(), String> {
        let a = self.find(from).ok_or(format!("no {}", from))?;
        let b = self.find(to).ok_or("no target".to_string())?;
        if self.accs[a].bal < n { return Err(format!("low {}", self.accs[a].bal)); }
        self.accs[a].bal -= n;
        self.accs[b].bal += n;
        self.log.push(format!("{}->{}:{}", from, to, n));
        Ok(())
    }
}
fn bump(xs: &mut Vec<i32>, by: i32) { for i in 0..xs.len() { xs[i] += by; } }
fn swap3(mut a: [i32; 3]) -> [i32; 3] { a[0] = 100; a }
fn sieve(n: usize) -> Vec<usize> {
    let mut is = vec![true; n + 1];
    let mut out = vec![];
    for i in 2..=n { if is[i] { out.push(i); let mut j = i * i; while j <= n { is[j] = false; j += i; } } }
    out
}
fn main() {
    println!("{} {}", Sq(2.0).label(), Circle { r: 1.0 }.label());
    let c = Conf { name: "x".to_string(), size: [1, 2, 3], level: Level::High };
    let mut d = Conf { name: "y".to_string(), ..c.clone() };
    d.size[1] = 9;
    println!("{:?} {:?} {} {}", c.size, d.size, c == d, c.clone() == c);
    println!("{} {}", Level::Low < Level::High, Level::High as i32);
    let mut b = Bank { accs: vec![Acc { id: 1, bal: 50 }, Acc { id: 2, bal: 0 }], log: Vec::new() };
    println!("{:?} {:?} {:?}", b.pay(1, 2, 30), b.pay(1, 2, 30), b.pay(7, 2, 1));
    println!("{:?} {}", b.accs, b.log.join(";"));
    let mut xs = vec![1, 2]; bump(&mut xs, 5); println!("{:?}", xs);
    let arr = [1, 2, 3]; let brr = swap3(arr); println!("{:?} {:?}", arr, brr);
    println!("{:?}", sieve(30));
    let mut m: BTreeMap<String, i32> = BTreeMap::new();
    m.insert("b".to_string(), 2); m.insert("a".to_string(), 1); m.insert("c".to_string(), 3);
    for (k, v) in &m { print!("{}={} ", k, v); }
    println!("{}", m.len()); for k in m.keys() { print!("{} ", k); }
    let mut st = vec![1, 2, 3]; let mut t = 0;
    while let Some(x) = st.pop() { if x == 2 { continue; } t += x; }
    println!("{}", t);
    'outer: for i in 0..5 { for j in 0..5 { if i * j == 6 { println!("{} {}", i, j); break 'outer; } } }
    'a: for i in 0..3 { let mut j = 0; while j < 3 { j += 1; if j == 2 { continue 'a; } print!("{}{} ", i, j); } }
    let mut k = 0; let sq = loop { k += 1; if k * k > 50 { break k * k; } }; println!("{}", sq);
    let add = |a: i32, b: i32| a + b;
    println!("{}", add(2, 3));
    let label = if t > 3 { "big" } else { "small" }; println!("{}", label);
    let bytes = "az".as_bytes(); println!("{} {}", bytes[0], (bytes[1] - b'a') as char as u32);
    let r: Result<i32, _> = "12x".parse::<i32>(); println!("{}", r.is_err());
    println!("{}", "7".parse::<i32>().unwrap() + 1);
    let words = vec!["b", "a"]; let mut w2 = words.clone(); w2.sort(); println!("{:?} {:?}", words, w2);
}
