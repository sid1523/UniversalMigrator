use std::fmt;
use std::fmt::Write as _;
#[derive(Debug, Clone, Copy, PartialEq)]
enum Color { Red, Green }
#[derive(Debug, Clone)]
enum Shape { Dot, Circle(f64), Rect { w: i32, h: i32 } }
#[derive(Debug, Clone)]
struct Point { x: i32, name: String, tags: Vec<String>, at: Option<Color> }
struct Money { cents: i64 }
impl fmt::Display for Money {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "${}.{:02}", self.cents / 100, self.cents % 100)
    }
}
#[derive(Debug)]
enum Fault { Empty, Bad(i32) }
impl fmt::Display for Fault {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Fault::Empty => write!(f, "empty"),
            Fault::Bad(n) => write!(f, "bad {}", n),
        }
    }
}
fn check(n: i32) -> Result<i32, Fault> {
    if n == 0 { return Err(Fault::Empty); }
    if n < 0 { return Err(Fault::Bad(n)); }
    Ok(n * 2)
}
fn twice(n: i32) -> Result<i32, Fault> { let a = check(n)?; Ok(check(a - 10)? + 1) }
fn next(v: &mut Vec<i32>) -> i32 { v.push(v.len() as i32); v[v.len() - 1] }
fn main() {
    let c = Color::Green;
    println!("{:?} {:?}", c, Color::Red);
    println!("{:?} {:?} {:?}", Shape::Dot, Shape::Circle(2.0), Shape::Rect { w: 1, h: 2 });
    let p = Point { x: 1, name: "a\"b".to_string(), tags: vec!["t".to_string()], at: Some(c) };
    println!("{:?}", p);
    println!("{:?} {:?} {:?}", vec![1.0, 2.5], (1, true), None::<i32>.is_none());
    println!("{} {}", Money { cents: 1205 }, Money { cents: 99 }.to_string().len());
    for n in [0, -4, 3, 10, 20] {
        match twice(n) { Ok(v) => println!("ok {}", v), Err(e) => println!("{} {:?}", e, e) }
    }
    let mut v = vec![7];
    println!("{} {} {}", next(&mut v), v.len(), next(&mut v));
    println!("{}", next(&mut v) * 10 - next(&mut v));
    println!("{:.2}|{:8.3}|{:5}|{:>5}|{:<5}|{:^5}|{:5}|{:05}", 2.5, 3.14159, "ab", "ab", 12, "c", 34, -7);
    let mut s = String::new();
    let _ = write!(&mut s, "ok{}", 1);
    println!("{}", s);
    let mut st = vec![3, 2, 1];
    while st.len() > 0 && st.pop().unwrap() != 2 { print!("."); }
    println!("{:?}", st);
    for (i, ch) in "né!".chars().enumerate() { print!("{}{} ", i, ch); }
    let total: i32 = v.iter().sum();
    println!("{} {:?} {:?}", total, v.first(), v.get(99));
}
