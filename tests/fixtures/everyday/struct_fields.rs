#[derive(Debug, Clone, Default, PartialEq)] struct P { a: i32, b: String, c: Option<i32>, d: Vec<i32> }
#[derive(Debug, Clone, Copy, Default)] struct Q { x: f64, y: u8 }
#[derive(Debug, Default)] struct Big { p: P, q: Q, ok: bool, c: char }
#[derive(Debug)] enum E { R { w: i32, h: i32 }, N }
struct C { n: i32 }
impl C { fn next(&mut self) -> i32 { self.n += 1; self.n } fn both(&mut self) -> Q { Q { y: self.next() as u8, x: self.next() as f64 } } }
fn say(n: i32) -> i32 { println!("say {}", n); n }
fn main() {
    let p = P { b: "z".to_string(), a: 2, d: vec![1], c: None };
    println!("{:?}", p);
    let q = P { c: Some(4), ..p.clone() };
    println!("{:?} {}", q, p == q);
    let r = P { a: 9, ..Default::default() };
    println!("{:?}", r);
    let mut s = P { a: 1, ..q };
    s.d.push(5);
    println!("{:?}", s);
    println!("{:?}", Big::default());
    let mut b: Big = Default::default();
    b.p.a = 3; b.q.y = 7;
    println!("{:?}", b);
    let mut c = C { n: 0 };
    println!("{:?}", c.both());
    let e = E::R { h: 1, w: 2 };
    if let E::R { h, w } = &e { println!("{} {}", h, w); }
    println!("{:?} {:?}", e, E::N);
    let u = P { d: vec![say(1)], a: say(2), b: say(3).to_string(), c: Some(say(4)) };
    println!("{:?}", u);
    let k = Q { x: 1.5, y: 1 };
    let mut l = Q { y: 2, ..k };
    l.x = 4.0;
    println!("{:?} {:?}", k, l);
}
