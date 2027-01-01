use std::collections::{HashMap, VecDeque, BinaryHeap};
fn half(x: i32) -> Option<i32> { if x % 2 == 0 { Some(x / 2) } else { None } } fn quarter(x: i32) -> Option<i32> { let h = half(x)?; let q = half(h)?; Some(q) } 
fn t0() {
     println!("{:?} {:?} {:?}", quarter(8), quarter(6), quarter(5));
}
fn ends(v: &Vec<i32>) -> Option<i32> { let a = v.first()?; let b = v.last()?; Some(a + b) } 
fn t1() {
     println!("{:?} {:?}", ends(&vec![1, 2, 3]), ends(&vec![]));
}
fn word(s: &str) -> Option<char> { let c = s.chars().next()?; Some(c.to_ascii_uppercase()) } 
fn t2() {
     println!("{:?} {:?}", word("abc"), word(""));
}
fn parse(s: &str) -> Result<i32, String> { let n: i32 = s.parse().map_err(|_| format!("bad {}", s))?; if n < 0 { return Err("neg".to_string()); } Ok(n) } 
fn t3() {
     for s in ["1", "x", "-4"] { match parse(s) { Ok(n) => println!("{}", n), Err(e) => println!("{}", e) } }
}
fn sum(v: &[&str]) -> Result<i32, std::num::ParseIntError> { let mut t = 0; for s in v { t += s.parse::<i32>()?; } Ok(t) } 
fn t4() {
     println!("{:?} {}", sum(&["1", "2"]), sum(&["1", "z"]).is_err());
}

fn t5() {
    let s = "3 4 +"; let mut st: Vec<f64> = Vec::new(); for t in s.split_whitespace() { match t { "+" => { let b = st.pop().unwrap(); let a = st.pop().unwrap(); st.push(a + b); } n => st.push(n.parse::<f64>().unwrap()) } } println!("{:?}", st);
}

fn t6() {
    for s in ["1.5", "-2", "1e3", "abc", ".5", "inf", "", "1.", "+3.25", "1e", "0x1"] { match s.parse::<f64>() { Ok(x) => println!("{}", x), Err(_) => println!("bad {}", s) } }
}
use std::cmp::Reverse; 
fn t7() {
     let mut h = BinaryHeap::new(); h.push(Reverse((5u32, 1usize))); h.push(Reverse((2, 7))); h.push(Reverse((9, 3))); while let Some(Reverse((d, n))) = h.pop() { println!("{} {}", d, n); }
}

fn t8() {
    let g: Vec<Vec<(usize, u32)>> = vec![vec![(1, 4), (2, 1)], vec![(3, 1)], vec![(1, 2), (3, 5)], vec![]]; let mut dist = vec![u32::MAX; 4]; dist[0] = 0; let mut h = BinaryHeap::new(); h.push(std::cmp::Reverse((0u32, 0usize))); while let Some(std::cmp::Reverse((d, u))) = h.pop() { if d > dist[u] { continue; } for &(v, w) in &g[u] { let nd = d + w; if nd < dist[v] { dist[v] = nd; h.push(std::cmp::Reverse((nd, v))); } } } println!("{:?}", dist);
}

fn t9() {
    let mut words: Vec<String> = "the quick brown fox jumps over the lazy dog".split(' ').map(String::from).collect(); words.sort_by(|a, b| b.len().cmp(&a.len()).then(a.cmp(b))); words.dedup(); println!("{}", words.join(","));
}

fn t10() {
    let mut counts: HashMap<char, usize> = HashMap::new(); for c in "hello".chars() { *counts.entry(c).or_insert(0) += 1; } let mut v: Vec<(char, usize)> = counts.into_iter().collect(); v.sort_by(|a, b| b.1.cmp(&a.1).then(a.0.cmp(&b.0))); println!("{:?}", v);
}

fn t11() {
    let mut grid = vec![vec!['.'; 5]; 3]; grid[1][2] = '#'; for row in &grid { println!("{}", row.iter().collect::<String>()); } let n = grid.iter().flatten().filter(|&&c| c == '#').count(); println!("{}", n);
}

fn t12() {
    let v = vec![3, 1, 2]; let (min, max) = v.iter().fold((i32::MAX, i32::MIN), |(lo, hi), &x| (lo.min(x), hi.max(x))); println!("{} {}", min, max);
}
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)] enum Dir { N, E, S, W } impl Dir { fn turn(self) -> Dir { match self { Dir::N => Dir::E, Dir::E => Dir::S, Dir::S => Dir::W, Dir::W => Dir::N } } } 
fn t13() {
     let mut d = Dir::N; for _ in 0..5 { d = d.turn(); } println!("{:?} {} {}", d, d == Dir::E, Dir::N < Dir::S);
}

fn t14() {
    let text = "line one\nline two\n\nlast"; for (i, l) in text.lines().enumerate().filter(|(_, l)| !l.is_empty()) { println!("{:>3}: {}", i + 1, l); } println!("{}", text.lines().map(|l| l.len()).max().unwrap_or(0));
}

fn t15() {
    let mut q: VecDeque<(i32, i32)> = VecDeque::new(); q.push_back((0, 0)); let mut seen = vec![vec![false; 4]; 4]; seen[0][0] = true; let mut n = 0; while let Some((x, y)) = q.pop_front() { n += 1; for (dx, dy) in [(0, 1), (1, 0), (0, -1), (-1, 0)] { let (a, b) = (x + dx, y + dy); if a >= 0 && b >= 0 && a < 4 && b < 4 && !seen[a as usize][b as usize] { seen[a as usize][b as usize] = true; q.push_back((a, b)); } } } println!("{}", n);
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
}
