
fn t0() {
    let v = vec![1.5, 2.5, 4.0]; let mean = v.iter().sum::<f64>() / v.len() as f64; let var = v.iter().map(|x| (x - mean).powi(2)).sum::<f64>() / (v.len() - 1) as f64; println!("{:.4} {:.4} {}", mean, var.sqrt(), v.iter().cloned().fold(f64::NEG_INFINITY, f64::max));
}
fn is_prime(n: u32) -> bool { if n < 2 { return false; } let mut i = 2; while i * i <= n { if n % i == 0 { return false; } i += 1; } true } 
fn t1() {
     let p: Vec<u32> = (1..40).filter(|&n| is_prime(n)).collect(); println!("{:?} {}", p, p.iter().sum::<u32>());
}
fn gcd(a: u64, b: u64) -> u64 { if b == 0 { a } else { gcd(b, a % b) } } 
fn t2() {
     println!("{} {}", gcd(48, 18), (1..=20u64).fold(1, |a, b| a / gcd(a, b) * b));
}

fn t3() {
    let s = "Hello, World"; let r: String = s.chars().rev().collect(); let v = s.chars().filter(|c| "aeiou".contains(*c)).count(); println!("{} {} {}", r, v, s.to_lowercase().split(", ").collect::<Vec<_>>().join("|"));
}

fn t4() {
    let mut stack = vec![]; let mut ok = true; for c in "{[()]}(".chars() { match c { '(' | '[' | '{' => stack.push(c), ')' => ok &= stack.pop() == Some('('), ']' => ok &= stack.pop() == Some('['), '}' => ok &= stack.pop() == Some('{'), _ => (), } } println!("{} {}", ok, stack.is_empty());
}
#[derive(Debug, Clone, Default)] struct Config { name: String, retries: u32, verbose: bool } impl Config { fn with_name(mut self, n: &str) -> Self { self.name = n.to_string(); self } fn retries(mut self, n: u32) -> Self { self.retries = n; self } } 
fn t5() {
     let c = Config::default().with_name("x").retries(3); println!("{:?}", c); let d = Config { verbose: true, ..c.clone() }; println!("{:?} {}", d, c.name);
}
struct Matrix { rows: usize, cols: usize, data: Vec<f64> } impl Matrix { fn new(rows: usize, cols: usize) -> Self { Matrix { rows, cols, data: vec![0.0; rows * cols] } } fn get(&self, r: usize, c: usize) -> f64 { self.data[r * self.cols + c] } fn set(&mut self, r: usize, c: usize, v: f64) { self.data[r * self.cols + c] = v; } fn mul(&self, o: &Matrix) -> Matrix { let mut m = Matrix::new(self.rows, o.cols); for i in 0..self.rows { for j in 0..o.cols { let mut s = 0.0; for k in 0..self.cols { s += self.get(i, k) * o.get(k, j); } m.set(i, j, s); } } m } } 
fn t6() {
     let mut a = Matrix::new(2, 2); a.set(0, 0, 1.0); a.set(0, 1, 2.0); a.set(1, 0, 3.0); let b = a.mul(&a); println!("{:?} {}", b.data, b.rows);
}
use std::fmt; #[derive(Clone, Copy, PartialEq)] enum Cell { Empty, X, O } impl fmt::Display for Cell { fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result { let s = match self { Cell::Empty => ".", Cell::X => "X", Cell::O => "O" }; write!(f, "{}", s) } } struct Board { cells: [Cell; 9] } impl fmt::Display for Board { fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result { for r in 0..3 { for c in 0..3 { write!(f, "{}", self.cells[r * 3 + c])?; } writeln!(f)?; } Ok(()) } } 
fn t7() {
     let mut b = Board { cells: [Cell::Empty; 9] }; b.cells[4] = Cell::X; b.cells[0] = Cell::O; print!("{}", b);
}
fn binary(v: &[i32], x: i32) -> Option<usize> { let (mut lo, mut hi) = (0, v.len()); while lo < hi { let mid = (lo + hi) / 2; match v[mid].cmp(&x) { std::cmp::Ordering::Equal => return Some(mid), std::cmp::Ordering::Less => lo = mid + 1, std::cmp::Ordering::Greater => hi = mid } } None } 
fn t8() {
     println!("{:?} {:?}", binary(&[1, 3, 5, 7], 5), binary(&[1, 3], 2));
}
fn quick(v: &mut Vec<i32>, lo: isize, hi: isize) { if lo >= hi { return; } let p = v[hi as usize]; let mut i = lo - 1; for j in lo..hi { if v[j as usize] <= p { i += 1; v.swap(i as usize, j as usize); } } v.swap((i + 1) as usize, hi as usize); quick(v, lo, i); quick(v, i + 2, hi); } 
fn t9() {
     let mut v = vec![5, 2, 9, 1, 5]; let n = v.len() as isize; quick(&mut v, 0, n - 1); println!("{:?}", v);
}
fn merge(a: Vec<i32>) -> Vec<i32> { if a.len() < 2 { return a; } let mid = a.len() / 2; let r = merge(a[mid..].to_vec()); let l = merge(a[..mid].to_vec()); let (mut i, mut j) = (0, 0); let mut out = Vec::with_capacity(a.len()); while i < l.len() && j < r.len() { if l[i] <= r[j] { out.push(l[i]); i += 1; } else { out.push(r[j]); j += 1; } } out.extend_from_slice(&l[i..]); out.extend_from_slice(&r[j..]); out } 
fn t10() {
     println!("{:?}", merge(vec![4, 1, 3, 9, 7]));
}
fn caesar(s: &str, k: u8) -> String { s.chars().map(|c| if c.is_ascii_lowercase() { ((c as u8 - b'a' + k) % 26 + b'a') as char } else if c.is_ascii_uppercase() { ((c as u8 - b'A' + k) % 26 + b'A') as char } else { c }).collect() } 
fn t11() {
     println!("{} {}", caesar("Hello, z", 3), caesar("abc", 25));
}

fn t12() {
    let mut dp = vec![vec![0usize; 6]; 5]; let a: Vec<char> = "ABCB".chars().collect(); let b: Vec<char> = "BDCAB".chars().collect(); for i in 1..=a.len() { for j in 1..=b.len() { dp[i][j] = if a[i - 1] == b[j - 1] { dp[i - 1][j - 1] + 1 } else { dp[i - 1][j].max(dp[i][j - 1]) }; } } println!("{}", dp[a.len()][b.len()]);
}
#[derive(Debug, Clone, Copy, PartialEq)] enum State { Idle, Running { pid: u32 }, Done(i32) } fn next(s: State) -> State { match s { State::Idle => State::Running { pid: 7 }, State::Running { pid } if pid > 5 => State::Done(pid as i32), State::Running { .. } => State::Idle, State::Done(_) => State::Idle } } 
fn t13() {
     let mut s = State::Idle; for _ in 0..4 { println!("{:?}", s); s = next(s); } println!("{}", s == State::Running { pid: 7 });
}

fn t14() {
    let nums = [1, 2, 3, 4, 5, 6]; let (a, b) = nums.split_at(2); println!("{:?} {:?} {:?}", a, b, nums.iter().rev().step_by(2).collect::<Vec<_>>()); println!("{:?} {:?}", &nums[1..3], nums.first()); let s: i32 = nums.iter().zip(nums.iter().skip(1)).map(|(a, b)| a * b).sum(); println!("{}", s); println!("{}", nums.windows(2).all(|w| w[0] < w[1]));
}

fn t15() {
    let x: u8 = 250; println!("{:?} {} {}", x.checked_add(10), x.wrapping_add(10), x.saturating_add(10)); println!("{:08b} {:x} {:#X} {:o}", x, x, x, x); println!("{} {}", u64::MAX, i64::MIN); println!("{} {}", x as i8, -1i32 as u32); println!("{}", 1u32 << 5 | 3);
}
struct Rng(u64); impl Rng { fn next(&mut self) -> u64 { self.0 ^= self.0 << 13; self.0 ^= self.0 >> 7; self.0 ^= self.0 << 17; self.0 } fn below(&mut self, n: u64) -> u64 { self.next() % n } } 
fn t16() {
     let mut r = Rng(42); let v: Vec<u64> = (0..5).map(|_| r.below(100)).collect(); println!("{:?}", v); println!("{}", r.next());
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
