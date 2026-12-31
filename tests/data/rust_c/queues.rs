use std::collections::{HashMap, HashSet, VecDeque};
const ALPHA: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
fn encode(data: &[u8]) -> String {
    let mut out = String::new();
    for chunk in data.chunks(3) {
        let b0 = chunk[0] as u32;
        let b1 = if chunk.len() > 1 { chunk[1] as u32 } else { 0 };
        let b2 = *chunk.get(2).unwrap_or(&0) as u32;
        let n = (b0 << 16) | (b1 << 8) | b2;
        out.push(ALPHA[((n >> 18) & 63) as usize] as char);
        out.push(ALPHA[((n >> 12) & 63) as usize] as char);
        out.push(if chunk.len() > 1 { ALPHA[((n >> 6) & 63) as usize] as char } else { '=' });
        out.push(if chunk.len() > 2 { ALPHA[(n & 63) as usize] as char } else { '=' });
    }
    out
}
#[derive(Debug, Clone, PartialEq)]
struct Poly { c: Vec<f64> }
impl Poly {
    fn new(c: Vec<f64>) -> Poly { let mut p = Poly { c }; p.trim(); p }
    fn trim(&mut self) { while self.c.len() > 1 && *self.c.last().unwrap() == 0.0 { self.c.pop(); } }
    fn mul(&self, o: &Poly) -> Poly {
        let mut r = vec![0.0; self.c.len() + o.c.len() - 1];
        for (i, a) in self.c.iter().enumerate() { for (j, b) in o.c.iter().enumerate() { r[i + j] += a * b; } }
        Poly::new(r)
    }
    fn eval(&self, x: f64) -> f64 { self.c.iter().rev().fold(0.0, |acc, &k| acc * x + k) }
}
fn bfs(edges: &[(usize, usize)], n: usize, from: usize) -> Vec<Option<u32>> {
    let mut adj: Vec<Vec<usize>> = vec![Vec::new(); n];
    for &(a, b) in edges { adj[a].push(b); adj[b].push(a); }
    let mut dist = vec![None; n];
    let mut q = VecDeque::new();
    dist[from] = Some(0);
    q.push_back(from);
    while let Some(u) = q.pop_front() {
        for &v in &adj[u] { if dist[v].is_none() { dist[v] = Some(dist[u].unwrap() + 1); q.push_back(v); } }
    }
    dist
}
fn main() {
    println!("{} {}", encode(b"Hello"), encode("ab".as_bytes()));
    let p = Poly::new(vec![1.0, 2.0, 0.0]);
    println!("{:?} {} {}", p.mul(&p), p.eval(3.0), p.c.len());
    println!("{:?}", bfs(&[(0, 1), (1, 2)], 4, 0));
    let mut seen: HashSet<i32> = HashSet::new();
    println!("{} {} {} {}", seen.insert(3), seen.insert(3), seen.len(), seen.contains(&4));
    let mut freq: HashMap<String, usize> = HashMap::new();
    for w in "The cat the dog".to_lowercase().split_whitespace() { *freq.entry(w.to_string()).or_insert(0) += 1; }
    let mut top: Vec<(&String, &usize)> = freq.iter().collect();
    top.sort_by(|a, b| b.1.cmp(a.1).then(a.0.cmp(b.0)));
    for (w, n) in top.iter().take(2) { println!("{:<5}{:>3}", w, n); }
    if let Some(n) = freq.get("cat") { println!("cat {}", n); }
    let mut iv = vec![(5, 8), (1, 3), (2, 4)];
    iv.sort_by_key(|p| p.0);
    let mut merged: Vec<(i32, i32)> = Vec::new();
    for (s, e) in iv { if let Some(last) = merged.last_mut() { if s <= last.1 { last.1 = last.1.max(e); continue; } } merged.push((s, e)); }
    for m in merged.iter_mut() { m.0 += 1; }
    println!("{:?}", merged);
}
