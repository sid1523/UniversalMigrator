use std::collections::{BTreeMap, HashMap};
#[derive(Debug, Clone, Default)]
struct Shop { by: HashMap<String, Vec<i32>>, n: BTreeMap<i32, i32> }
impl Shop {
    fn add(&mut self, k: &str, v: i32) {
        self.by.entry(k.to_string()).or_insert_with(Vec::new).push(v);
        *self.n.entry(v % 3).or_insert(0) += v;
    }
}
fn main() {
    let mut m: HashMap<String, Vec<i32>> = HashMap::new();
    m.entry("a".to_string()).or_insert_with(Vec::new).push(1);
    m.entry("a".to_string()).or_default().push(2);
    m.entry("b".to_string()).or_insert_with(|| vec![7]).push(3);
    println!("{:?} {:?}", m["a"], m["b"]);
    let mut c: HashMap<char, i32> = HashMap::new();
    for ch in "hello".chars() { c.entry(ch).and_modify(|x| *x += 1).or_insert(1); }
    println!("{} {}", c[&'l'], c[&'h']);
    c.entry('h').or_insert(50);
    c.entry('z').or_insert(50);
    println!("{} {}", c[&'h'], c[&'z']);
    let e = c.entry('h').or_insert(0);
    *e += 5;
    println!("{}", c[&'h']);
    let was = *c.entry('h').or_insert(0);
    c.insert('h', 99);
    println!("{}", was);
    let mut deep: BTreeMap<i32, BTreeMap<i32, i32>> = BTreeMap::new();
    deep.entry(1).or_default().insert(2, 3);
    deep.entry(1).or_default().insert(0, 4);
    println!("{:?}", deep);
    let mut s = Shop { by: HashMap::new(), n: BTreeMap::new() };
    for i in 0..7 { s.add(if i % 2 == 0 { "even" } else { "odd" }, i); }
    println!("{:?} {:?} {:?}", s.by["even"], s.by["odd"], s.n);
    let mut g: BTreeMap<usize, Vec<String>> = BTreeMap::new();
    for w in ["one", "two", "three", "four"] { g.entry(w.len()).or_default().push(w.to_string()); }
    for (k, v) in &g { println!("{} {}", k, v.join("|")); }
}
