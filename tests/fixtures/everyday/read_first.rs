fn take(v: &mut Vec<i32>) -> usize { v.clear(); v.push(9); return v.len(); }
fn inc(x: &mut i32) -> i32 { *x += 1; return *x; }
struct P { a: i32, v: Vec<i32> }
impl P { fn go(&mut self) -> i32 { self.a += 1; self.v.push(1); return self.a; } }
fn main() {
    let mut v = vec![1, 2, 3];
    println!("{} {}", v.len(), take(&mut v));
    let mut w = vec![5, 6, 7];
    let t = w.len() * 10 + take(&mut w);
    println!("{}", t);
    let mut x = 1;
    let y = x * 10 + inc(&mut x);
    println!("{} {}", x, y);
    let mut p = P { a: 1, v: vec![] };
    let z = p.a * 100 + p.go() + p.a + p.v.len() as i32;
    println!("{} {}", z, p.v.is_empty());
    let mut q = vec![4, 5];
    if q.len() == 2 && q.contains(&4) { let k = q.len() + q.pop().unwrap() as usize + q.len(); println!("{}", k); }
}
