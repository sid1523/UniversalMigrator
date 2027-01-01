use std::collections::{HashMap, HashSet, VecDeque};
#[derive(Debug, Clone, PartialEq)] enum Token { Num(f64), Plus, Minus, Star, Slash, LParen, RParen } struct Lexer { chars: Vec<char>, pos: usize } impl Lexer { fn new(s: &str) -> Self { Lexer { chars: s.chars().collect(), pos: 0 } } fn tokens(&mut self) -> Result<Vec<Token>, String> { let mut out = Vec::new(); while self.pos < self.chars.len() { let c = self.chars[self.pos]; match c { ' ' => { self.pos += 1; } '0'..='9' | '.' => { let start = self.pos; while self.pos < self.chars.len() && (self.chars[self.pos].is_ascii_digit() || self.chars[self.pos] == '.') { self.pos += 1; } let t: String = self.chars[start..self.pos].iter().collect(); out.push(Token::Num(t.parse::<f64>().map_err(|e| e.to_string())?)); } '+' => { out.push(Token::Plus); self.pos += 1; } '-' => { out.push(Token::Minus); self.pos += 1; } '*' => { out.push(Token::Star); self.pos += 1; } '/' => { out.push(Token::Slash); self.pos += 1; } '(' => { out.push(Token::LParen); self.pos += 1; } ')' => { out.push(Token::RParen); self.pos += 1; } _ => return Err(format!("bad char {}", c)) } } Ok(out) } } 
fn t0() {
     println!("{:?}", Lexer::new("1 + (2.5*3)").tokens()); println!("{:?}", Lexer::new("1 & 2").tokens());
}
fn transpose(m: &Vec<Vec<i32>>) -> Vec<Vec<i32>> { (0..m[0].len()).map(|c| m.iter().map(|r| r[c]).collect()).collect() } 
fn t1() {
     println!("{:?}", transpose(&vec![vec![1, 2, 3], vec![4, 5, 6]]));
}
fn bfs(g: &HashMap<u32, Vec<u32>>, s: u32) -> Vec<u32> { let mut seen = HashSet::new(); let mut q = VecDeque::new(); let mut out = vec![]; q.push_back(s); seen.insert(s); while let Some(n) = q.pop_front() { out.push(n); if let Some(ns) = g.get(&n) { for &m in ns { if seen.insert(m) { q.push_back(m); } } } } out } 
fn t2() {
     let mut g = HashMap::new(); g.insert(1, vec![2, 3]); g.insert(2, vec![4]); g.insert(3, vec![4]); println!("{:?}", bfs(&g, 1));
}
struct Stack<T> { items: Vec<T> } impl<T> Stack<T> { fn new() -> Self { Stack { items: Vec::new() } } fn push(&mut self, t: T) { self.items.push(t); } fn pop(&mut self) -> Option<T> { self.items.pop() } fn peek(&self) -> Option<&T> { self.items.last() } fn len(&self) -> usize { self.items.len() } } 
fn t3() {
     let mut s: Stack<i32> = Stack::new(); s.push(1); s.push(2); println!("{:?}", s.peek()); println!("{:?} {}", s.pop(), s.len());
}
fn wrap(s: &str, w: usize) -> Vec<String> { let mut out = vec![]; let mut line = String::new(); for word in s.split(' ') { if !line.is_empty() && line.len() + 1 + word.len() > w { out.push(line.clone()); line.clear(); } if !line.is_empty() { line.push(' '); } line.push_str(word); } if !line.is_empty() { out.push(line); } out } 
fn t4() {
     for l in wrap("the quick brown fox jumps over", 10) { println!("|{:<10}|", l); }
}
fn fib(n: u64, memo: &mut HashMap<u64, u64>) -> u64 { if n < 2 { return n; } if let Some(&v) = memo.get(&n) { return v; } let r = fib(n - 1, memo) + fib(n - 2, memo); memo.insert(n, r); r } 
fn t5() {
     let mut m = HashMap::new(); println!("{}", fib(80, &mut m));
}
fn hanoi(n: u32, a: char, b: char, c: char, out: &mut Vec<(char, char)>) { if n == 0 { return; } hanoi(n - 1, a, c, b, out); out.push((a, c)); hanoi(n - 1, b, a, c, out); } 
fn t6() {
     let mut v = Vec::new(); hanoi(3, 'A', 'B', 'C', &mut v); println!("{} {:?}", v.len(), v[0]); for (f, t) in &v { print!("{}{} ", f, t); } println!();
}

fn t7() {
    let mut a = [5, 3, 8, 1]; let n = a.len(); for i in 0..n { for j in 0..n - 1 - i { if a[j] > a[j + 1] { a.swap(j, j + 1); } } } println!("{:?} {}", a, a.iter().map(|x| x.to_string()).collect::<Vec<_>>().join(","));
}
fn primes(n: usize) -> Vec<usize> { let mut s = vec![true; n + 1]; s[0] = false; if n >= 1 { s[1] = false; } let mut i = 2; while i * i <= n { if s[i] { let mut j = i * i; while j <= n { s[j] = false; j += i; } } i += 1; } s.iter().enumerate().filter(|(_, &p)| p).map(|(i, _)| i).collect() } 
fn t8() {
     println!("{:?}", primes(30));
}
fn perms(v: &mut Vec<i32>, k: usize, out: &mut Vec<Vec<i32>>) { if k == v.len() { out.push(v.clone()); return; } for i in k..v.len() { v.swap(k, i); perms(v, k + 1, out); v.swap(k, i); } } 
fn t9() {
     let mut o = vec![]; perms(&mut vec![1, 2, 3], 0, &mut o); println!("{} {:?}", o.len(), o);
}

fn t10() {
    let v = vec!["apple", "bob", "cat"]; let lens: HashMap<&str, usize> = v.iter().map(|s| (*s, s.len())).collect(); println!("{}", lens["bob"]); let total: usize = lens.values().sum(); println!("{}", total); let longest = v.iter().max_by_key(|s| s.len()).unwrap(); println!("{}", longest);
}
fn div(a: i32, b: i32) -> Option<i32> { if b == 0 { None } else { Some(a / b) } } fn calc(a: i32, b: i32, c: i32) -> Option<i32> { let x = div(a, b)?; let y = div(x, c)?; Some(x + y) } 
fn t11() {
     println!("{:?} {:?} {}", calc(100, 5, 2), calc(1, 0, 2), calc(8, 2, 2).unwrap_or(-1)); if let Some(x) = div(9, 3).filter(|x| *x > 2).and_then(|x| div(x, 1)) { println!("{}", x); }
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
}
