#[derive(Debug, Clone, PartialEq, PartialOrd)]
enum V { A, B(i32), C { x: Vec<i32>, y: Option<Box<V>> } }
fn main() {
    let a: Option<Vec<i32>> = Some(vec![1, 2]);
    let mut b = a.clone();
    if let Some(v) = &mut b { v.push(3); }
    println!("{:?} {:?}", a, b);
    let c: Option<i32> = Some(4);
    let mut d = c;
    println!("{:?}", d.take());
    println!("{:?} {:?}", c, d);
    println!("{:?} {:?}", d.replace(7), d);
    let mut e = c;
    if let Some(x) = &mut e { *x += 1; }
    if let Some(x) = e.as_mut() { *x += 1; }
    println!("{:?} {:?}", c, e);
    let v = V::C { x: vec![1], y: Some(Box::new(V::B(2))) };
    let mut w = v.clone();
    println!("{}", v == w);
    if let V::C { x, .. } = &mut w { x.push(9); }
    println!("{} {:?} {:?} {}", v == w, v, w, v < w);
    println!("{} {}", V::A < V::B(1), V::B(3) < V::B(2));
}
