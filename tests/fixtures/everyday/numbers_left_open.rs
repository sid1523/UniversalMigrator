fn limits() { let v = vec![3, 1, 2]; let (min, max) = v.iter().fold((i32::MAX, i32::MIN), |(lo, hi), &x| (lo.min(x), hi.max(x))); println!("{} {}", min, max);
 let w = vec![5, 6]; let mut m = i32::MAX; for &x in &w { m = m.min(x); } println!("{}", m); }
struct P { a: i32, b: u8 }
fn pair(v: &[i32]) -> (i32, i32) { (v[0], v[1].max(7)) }
fn main() { limits(); let v = vec![3, 1, 2]; let p = P { a: v[0], b: 4 }; println!("{} {}", p.a, p.b); let w = vec![9, 8]; let t: (i32, i32) = (w[1], w[0].min(5)); println!("{:?} {:?}", t, pair(&v));
 let u = vec![1u8, 200]; println!("{}", u[1].max(3).min(150)); }
