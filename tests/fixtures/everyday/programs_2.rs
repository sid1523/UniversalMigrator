use std::collections::{HashMap};
#[derive(Debug, Clone, Copy, PartialEq, PartialOrd)] struct Metres(f64); impl Metres { fn double(&self) -> Metres { Metres(self.0 * 2.0) } fn add(&mut self, x: f64) { self.0 += x; } } 
fn t0() {
     let mut m = Metres(1.5); m.add(0.5); println!("{:?} {} {:?}", m, m.0, m.double()); println!("{}", m == Metres(2.0));
}
#[derive(Debug, Clone, PartialEq, Eq, Hash, PartialOrd, Ord)] struct Id(u32, String); 
fn t1() {
     let a = Id(1, "x".to_string()); let b = a.clone(); println!("{:?} {} {} {}", a, a.1, b.0, a == b); let v = vec![Id(3, "c".into()), Id(1, "z".into()), Id(1, "a".into())]; let mut w = v.clone(); w.sort(); println!("{:?}", w);
}
fn run(s: &str) -> Result<i32, Box<dyn std::error::Error>> { let n: i32 = s.trim().parse()?; if n > 10 { return Err("too big".into()); } Ok(n * 2) } 
fn t2() {
     for s in ["4", " 5 ", "q", "11"] { match run(s) { Ok(n) => println!("ok {}", n), Err(e) => println!("err {}", e) } }
}
#[derive(Debug)] enum MyErr { Parse(String), Neg(i32) } impl std::fmt::Display for MyErr { fn fmt(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result { match self { MyErr::Parse(s) => write!(f, "parse {}", s), MyErr::Neg(n) => write!(f, "neg {}", n) } } } fn go(s: &str) -> Result<i32, MyErr> { let n = s.parse::<i32>().map_err(|e| MyErr::Parse(e.to_string()))?; if n < 0 { Err(MyErr::Neg(n)) } else { Ok(n) } } 
fn t3() {
     for s in ["1", "-3", "z"] { match go(s) { Ok(n) => println!("{}", n), Err(e) => println!("{} {:?}", e, e) } }
}

fn t4() {
    let s = "a1b22"; let d: u32 = s.chars().filter_map(|c| c.to_digit(10)).sum(); println!("{}", d); let v: Vec<u32> = s.chars().filter(|c| c.is_ascii_digit()).map(|c| c.to_digit(10).unwrap()).collect(); println!("{:?}", v);
}

fn t5() {
    let x = 7; let kind = match x { 0 => "zero", n if n % 2 == 0 => "even", _ => "odd" }; println!("{}", kind); let y = match x { 1 | 2 => 10, 3..=9 => 20, other => other * 2 }; println!("{}", y);
}
fn fib(n: u64, memo: &mut HashMap<u64, u64>) -> u64 { if n < 2 { return n; } if let Some(&v) = memo.get(&n) { return v; } let r = fib(n - 1, memo) + fib(n - 2, memo); memo.insert(n, r); r } 
fn t6() {
     let mut m = HashMap::new(); println!("{}", fib(80, &mut m));
}

fn t7() {
    let mut a = [5, 3, 8, 1]; let n = a.len(); for i in 0..n { for j in 0..n - 1 - i { if a[j] > a[j + 1] { a.swap(j, j + 1); } } } println!("{:?}", a);
}

fn t8() {
    let v: Vec<i32> = (1..=10).collect(); let (e, o): (Vec<i32>, Vec<i32>) = v.iter().partition(|&&x| x % 2 == 0); println!("{:?} {:?} {:?}", e, o, v.iter().skip_while(|x| **x < 4).step_by(3).collect::<Vec<_>>()); println!("{:?}", v.chunks(4).map(|c| c.iter().sum::<i32>()).collect::<Vec<i32>>());
}

fn t9() {
    let mut s = String::new(); for i in 0..3 { if !s.is_empty() { s.push_str(", "); } s += &format!("{:02}", i); } println!("[{}] {}", s, s.len()); println!("{}", s.replace(", ", "-").to_uppercase()); println!("{:?}", s.char_indices().filter(|(_, c)| *c == '0').map(|(i, _)| i).collect::<Vec<_>>());
}
#[derive(Debug, Clone)] enum Tok { Num(f64), Op(char), L, R } fn lex(s: &str) -> Vec<Tok> { let cs: Vec<char> = s.chars().collect(); let mut i = 0; let mut out = vec![]; while i < cs.len() { let c = cs[i]; if c.is_ascii_digit() { let mut t = String::new(); while i < cs.len() && (cs[i].is_ascii_digit() || cs[i] == '.') { t.push(cs[i]); i += 1; } out.push(Tok::Num(t.parse().unwrap())); continue; } match c { '(' => out.push(Tok::L), ')' => out.push(Tok::R), '+' | '-' | '*' | '/' => out.push(Tok::Op(c)), _ => {} } i += 1; } out } 
fn t10() {
     println!("{:?}", lex("3.5+(4*2)"));
}

fn t11() {
    let m1 = vec![vec![1, 2], vec![3, 4]]; let m2 = vec![vec![5, 6], vec![7, 8]]; let mut r = vec![vec![0; 2]; 2]; for i in 0..2 { for j in 0..2 { r[i][j] = (0..2).map(|k| m1[i][k] * m2[k][j]).sum(); } } println!("{:?}", r); let t: Vec<Vec<i32>> = (0..2).map(|j| m1.iter().map(|row| row[j]).collect()).collect(); println!("{:?}", t);
}
enum Tree { Leaf, Node(Box<Tree>, i32, Box<Tree>) } impl Tree { fn insert(self, x: i32) -> Tree { match self { Tree::Leaf => Tree::Node(Box::new(Tree::Leaf), x, Box::new(Tree::Leaf)), Tree::Node(l, v, r) => if x < v { Tree::Node(Box::new(l.insert(x)), v, r) } else { Tree::Node(l, v, Box::new(r.insert(x))) } } } fn sum(&self) -> i32 { match self { Tree::Leaf => 0, Tree::Node(l, v, r) => l.sum() + v + r.sum() } } } 
fn t12() {
     let mut t = Tree::Leaf; for x in [5, 2, 8, 1] { t = t.insert(x); } println!("{}", t.sum());
}
#[derive(Debug)] struct Node { val: i32, left: Option<Box<Node>>, right: Option<Box<Node>> } impl Node { fn new(v: i32) -> Self { Node { val: v, left: None, right: None } } fn insert(&mut self, v: i32) { if v < self.val { match self.left { Some(ref mut l) => l.insert(v), None => self.left = Some(Box::new(Node::new(v))) } } else { match &mut self.right { Some(r) => r.insert(v), None => self.right = Some(Box::new(Node::new(v))) } } } fn walk(&self, out: &mut Vec<i32>) { if let Some(l) = &self.left { l.walk(out); } out.push(self.val); if let Some(r) = &self.right { r.walk(out); } } } 
fn t13() {
     let mut n = Node::new(5); for x in [3, 8, 1, 4] { n.insert(x); } let mut o = vec![]; n.walk(&mut o); println!("{:?}", o);
}

fn t14() {
    let data = "name,age\nann,30\nbob,x\n"; let mut total = 0; let mut bad = 0; for line in data.lines().skip(1) { let f: Vec<&str> = line.split(',').collect(); if let Ok(a) = f[1].parse::<i32>() { total += a; } else { bad += 1; } } println!("{} {}", total, bad);
}

fn t15() {
    let mut v = vec![1, 2, 3, 4, 5, 6]; v.retain(|x| x % 2 == 0); v.insert(1, 9); v.extend(vec![7, 7]); v.truncate(4); println!("{:?} {:?} {:?}", v, v.iter().position(|&x| x == 9), v.iter().max()); let last = v.pop(); println!("{:?} {}", last, v.contains(&4)); println!("{:?}", v.iter().rev().take(2).collect::<Vec<_>>());
}

fn t16() {
    let a: i32 = 7; println!("{} {} {} {}", a / -2, a % -2, a.rem_euclid(-2), (-a).div_euclid(2)); println!("{} {}", i32::MAX.wrapping_add(1), (300i32 as u8) as char); println!("{}", (2.5f64).round() as i64);
}
fn main() {
    println!("#0"); t0();
    println!("#1"); t1();
    println!("#2"); t2();
    println!("#3"); t3();
    println!("#4"); t4();
    println!("#5"); t5();
    println!("#6"); t6();
    println!("#7"); t7();
    println!("#8"); t8();
    println!("#9"); t9();
    println!("#10"); t10();
    println!("#11"); t11();
    println!("#12"); t12();
    println!("#13"); t13();
    println!("#14"); t14();
    println!("#15"); t15();
    println!("#16"); t16();
}
