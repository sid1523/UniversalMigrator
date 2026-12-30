use std::collections::HashMap;
#[derive(Debug, Clone, Copy, PartialEq)]
struct Interval { lo: i32, hi: i32 }
struct Set { parts: Vec<Interval> }
impl Set {
    fn new() -> Self { Set { parts: Vec::new() } }
    fn add(&mut self, lo: i32, hi: i32) {
        let mut out: Vec<Interval> = Vec::new();
        let mut cur = Interval { lo, hi };
        for p in &self.parts {
            if p.hi < cur.lo || p.lo > cur.hi { out.push(*p); }
            else { cur.lo = cur.lo.min(p.lo); cur.hi = cur.hi.max(p.hi); }
        }
        out.push(cur);
        out.sort_by(|a, b| a.lo.cmp(&b.lo));
        self.parts = out;
    }
    fn len(&self) -> usize { self.parts.len() }
}
#[derive(Debug)]
struct Stats { count: usize, mean: f64, max: Option<f64> }
impl Stats {
    fn of(xs: &[f64]) -> Option<Self> {
        if xs.is_empty() { return None; }
        let mut sum = 0.0;
        let mut max = xs[0];
        for &x in xs { sum += x; if x > max { max = x; } }
        Some(Self { count: xs.len(), mean: sum / xs.len() as f64, max: Some(max) })
    }
}
fn horner(cs: &[f64], x: f64) -> f64 { let mut r = 0.0; for c in cs.iter().rev() { r = r * x + c; } r }
fn roman(s: &str) -> Result<i32, String> {
    let mut total = 0;
    let mut prev = 0;
    for c in s.chars().rev() {
        let v = match c { 'I' => 1, 'V' => 5, 'X' => 10, 'L' => 50, _ => return Err(format!("bad {}", c)) };
        if v < prev { total -= v; } else { total += v; prev = v; }
    }
    Ok(total)
}
fn maze(grid: &[&str]) -> i32 {
    let cells: Vec<Vec<char>> = grid.iter().map(|r| r.chars().collect()).collect();
    let mut dist = vec![vec![-1i32; cells[0].len()]; cells.len()];
    let mut queue: Vec<(usize, usize)> = vec![(0, 0)];
    dist[0][0] = 0;
    let mut head = 0;
    while head < queue.len() {
        let (r, c) = queue[head];
        head += 1;
        for (dr, dc) in [(0i32, 1i32), (1, 0), (0, -1), (-1, 0)] {
            let (nr, nc) = (r as i32 + dr, c as i32 + dc);
            if nr < 0 || nc < 0 || nr >= cells.len() as i32 || nc >= cells[0].len() as i32 { continue; }
            let (nr, nc) = (nr as usize, nc as usize);
            if cells[nr][nc] == '#' || dist[nr][nc] >= 0 { continue; }
            dist[nr][nc] = dist[r][c] + 1;
            queue.push((nr, nc));
        }
    }
    dist[cells.len() - 1][cells[0].len() - 1]
}
fn main() {
    let mut s = Set::new();
    s.add(1, 3); s.add(10, 12); s.add(2, 5); s.add(6, 7);
    println!("{} {:?}", s.len(), s.parts);
    println!("{:?} {}", Stats::of(&[1.0, 4.0, 2.5]), Stats::of(&[]).is_none());
    println!("{}", horner(&[1.0, 2.0, 3.0], 2.0));
    println!("{:?} {:?}", roman("XLIV"), roman("XQ"));
    println!("{}", maze(&["..#", "#..", "#.."]));
    let mut counts: HashMap<String, i32> = HashMap::new();
    for w in "a b a c b a".split_whitespace() { *counts.entry(w.to_string()).or_insert(0) += 1; }
    let mut words: Vec<(String, i32)> = counts.into_iter().collect();
    words.sort();
    println!("{:?}", words);
    let evens: Vec<i32> = (1..=6).filter(|n| n % 2 == 0).map(|n| n * n).collect();
    println!("{:?} {}", evens, evens.iter().any(|&e| e > 30));
}
