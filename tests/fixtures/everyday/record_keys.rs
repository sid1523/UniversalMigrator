use std::collections::{HashMap, HashSet, VecDeque};
#[derive(Debug, Clone, PartialEq, Eq, Hash)]
struct Pos { x: i32, y: i32, name: String }
fn flood(w: i32, h: i32) -> usize {
    let mut seen: HashSet<(i32, i32)> = HashSet::new();
    let mut q: VecDeque<(i32, i32)> = VecDeque::new();
    q.push_back((0, 0));
    seen.insert((0, 0));
    while let Some((x, y)) = q.pop_front() {
        for (dx, dy) in [(1, 0), (0, 1), (-1, 0), (0, -1)] {
            let n = (x + dx, y + dy);
            if n.0 < 0 || n.1 < 0 || n.0 >= w || n.1 >= h { continue; }
            if seen.contains(&n) { continue; }
            seen.insert(n);
            q.push_back(n);
        }
    }
    seen.len()
}
fn main() {
    println!("{}", flood(4, 5)); let mut e = HashMap::new(); e.insert((1, 2), 3usize); e.insert((4, 5), 1usize); println!("{}", count(&e));
    let mut m: HashMap<(i32, String), i32> = HashMap::new();
    m.insert((-1, "a;b,ü".to_string()), 3);
    m.insert((-1, "a".to_string()), 4);
    m.insert((-1, "a".to_string()), 5);
    println!("{} {}", m.len(), m[&(-1, "a".to_string())]);
    let mut ks: Vec<(i32, String)> = m.keys().cloned().collect();
    ks.sort();
    println!("{:?}", ks);
    let mut c: HashMap<(i32, i32), usize> = HashMap::new();
    for p in [(1, 2), (3, 4), (1, 2)] { *c.entry(p).or_insert(0) += 1; }
    let mut v: Vec<((i32, i32), usize)> = c.into_iter().collect();
    v.sort();
    println!("{:?}", v);
    let mut ps: HashSet<Pos> = HashSet::new();
    let p = Pos { x: 1, y: -2147483648, name: String::from("q") };
    println!("{} {}", ps.insert(p.clone()), ps.insert(p.clone()));
    println!("{:?}", c_len(&ps));
}
fn c_len(s: &HashSet<Pos>) -> usize { s.len() }
fn count(c: &HashMap<(i32, i32), usize>) -> usize { let mut t = 0; for (k, v) in c { t += (k.0 * 10 + k.1) as usize * v; } t }
