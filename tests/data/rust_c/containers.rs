const TABLE: &[u8; 4] = b"abcd";
const NAMES: [&str; 3] = ["one", "two", "three"];
const LIMIT: usize = 2 * 4;
#[derive(Debug, Clone, PartialEq)]
struct Item { name: String, qty: i32 }
struct Shelf { items: Vec<Item>, grid: Vec<Vec<i32>>, last: Option<Item> }
#[derive(Clone, Copy)]
struct Frac(i64, i64);
#[derive(Debug, Clone, Copy, PartialEq)]
enum Op { Push(i64), Add, Div }
impl Frac {
    fn new(a: i64, b: i64) -> Self { Self(a, b) }
    fn times(&self, o: &Frac) -> Self { Self::new(self.0 * o.0, self.1 * o.1) }
}
impl Shelf {
    fn new() -> Self { Self { items: Vec::new(), grid: vec![vec![0; 2]; 2], last: None } }
    fn add(&mut self, name: &str, qty: i32) {
        self.items.push(Item { name: name.to_string(), qty });
        self.last = Some(Item { name: name.to_string(), qty });
    }
    fn total(&self) -> i32 { let mut t = 0; for it in self.items.iter() { t += it.qty; } t }
}
fn run(ops: &[Op]) -> Result<i64, String> {
    let mut st: Vec<i64> = Vec::new();
    for op in ops {
        match op {
            Op::Push(n) => st.push(*n),
            Op::Add => { let b = st.pop().ok_or("empty".to_string())?; let a = st.pop().ok_or("empty".to_string())?; st.push(a + b); }
            Op::Div => { let b = st.pop().ok_or("empty".to_string())?; if b == 0 { return Err("zero".to_string()); } let a = st.pop().ok_or("empty".to_string())?; st.push(a / b); }
        }
    }
    st.pop().ok_or("nothing".to_string())
}
fn split2(n: i32) -> (i32, bool) { (n / 2, n % 2 == 1) }
fn add_pair((a, b): (i32, i32)) -> i32 { a + b }
fn main() {
    println!("{} {} {}", TABLE[1], NAMES[2], LIMIT);
    let mut s = Shelf::new();
    s.add("pen", 3); s.add("ink", 4);
    s.grid[1][0] = 5;
    s.grid.push(vec![7, 8]);
    println!("{} {} {} {}", s.total(), s.grid[1][0], s.grid[2][1], s.items.len());
    if let Some(it) = &s.last { println!("{} {}", it.name, it.qty); }
    let f = Frac::new(1, 2).times(&Frac::new(3, 4));
    println!("{}/{}", f.0, f.1);
    match run(&[Op::Push(6), Op::Push(3), Op::Div]) { Ok(v) => println!("ok {}", v), Err(e) => println!("err {}", e) }
    match run(&[Op::Push(6), Op::Add]) { Ok(v) => println!("ok {}", v), Err(e) => println!("err {}", e) }
    let (half, odd) = split2(9);
    println!("{} {} {}", half, odd, add_pair((2, 3)));
    let mut ps: Vec<(i32, String)> = Vec::new();
    ps.push((1, "x".to_string()));
    for (n, t) in ps.iter() { println!("{}{}", n, t); }
    for w in "a b c".split(' ') { print!("{};", w); }
    println!();
    let mut fs: Vec<f64> = vec![1.5, 2.5];
    println!("{:.2} {}", fs.pop().unwrap_or(0.0), fs.len());
    let a = [1, 2, 3]; let mut b = a; b[0] = 9; println!("{} {}", a[0], b[0]);
}
