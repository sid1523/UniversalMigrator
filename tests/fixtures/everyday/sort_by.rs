use std::cmp::Reverse;
use std::collections::{BTreeMap, HashMap};
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
struct Pos { row: i32, col: i32 }
#[derive(Debug, Clone)]
struct Emp { name: String, dept: String, pay: i64 }
fn top(words: &[&str], k: usize) -> Vec<(String, usize)> {
    let mut m: HashMap<String, usize> = HashMap::new();
    for w in words { *m.entry(w.to_string()).or_insert(0) += 1; }
    let mut v: Vec<(String, usize)> = m.into_iter().collect();
    v.sort_by(|a, b| b.1.cmp(&a.1).then(a.0.cmp(&b.0)));
    v.truncate(k);
    v
}
fn main() {
    println!("{:?}", top(&["b", "a", "c", "b", "a", "d"], 3));
    let mut ps = vec![Pos { row: 2, col: 1 }, Pos { row: 1, col: 5 }, Pos { row: 1, col: 2 }]; ps.sort(); println!("{:?} {}", ps, ps[0] < ps[1]);
    let mut es = vec![Emp { name: "Zed".to_string(), dept: "ops".to_string(), pay: 10 }, Emp { name: "Amy".to_string(), dept: "dev".to_string(), pay: 30 }, Emp { name: "Bob".to_string(), dept: "ops".to_string(), pay: 30 }];
    es.sort_by(|x, y| x.name.cmp(&y.name)); for e in &es { println!("{} {} {}", e.name, e.dept, e.pay); }
    es.sort_by_key(|e| Reverse(e.pay)); println!("{}", es[0].name);
    es.sort_by(|a, b| a.dept.cmp(&b.dept).then_with(|| b.pay.cmp(&a.pay))); println!("{:?}", es[1]);
    es.sort_by_key(|e| e.name.clone()); println!("{}", es[2].name);
    let mut fs = vec![2.5, -1.0, 9.25]; fs.sort_by(|a, b| a.partial_cmp(b).unwrap()); println!("{:.2} {:.2}", fs[0], fs[2]);
    let mut ns = vec![3, 1, 2]; ns.sort_by(|a, b| b.cmp(a)); println!("{:?}", ns);
    let mut bt: BTreeMap<i32, Vec<(String, i32)>> = BTreeMap::new(); bt.entry(1).or_insert_with(Vec::new).push(("x".to_string(), 2)); println!("{:?}", bt[&1]);
    let vv: Vec<Vec<Option<i32>>> = vec![vec![Some(1), None], vec![]]; println!("{:?}", vv);
}
