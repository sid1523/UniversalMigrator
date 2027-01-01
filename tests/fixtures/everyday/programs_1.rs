use std::collections::{BTreeMap, BTreeSet};

fn t0() {
    let mut m: BTreeMap<i32, i32> = BTreeMap::new(); m.insert(2, 5); m.insert(1, 4); println!("{:?} {:?}", m.first_key_value(), m.last_key_value());
}

fn t1() {
    let mut m: BTreeMap<i32, i32> = BTreeMap::new(); m.insert(2, 5); m.insert(1, 4); for (_, v) in m.iter_mut() { *v += 1; } println!("{:?}", m);
}

fn t2() {
    let mut m: BTreeMap<i32, String> = BTreeMap::new(); m.insert(2, "b".to_string()); m.insert(1, "a".to_string()); while let Some((k, v)) = m.pop_first() { println!("{} {}", k, v); }
}

fn t3() {
    let a: BTreeSet<i32> = [1, 2, 3].into_iter().collect(); let b: BTreeSet<i32> = [2, 3, 4].into_iter().collect(); let c: Vec<i32> = a.intersection(&b).cloned().collect(); println!("{:?}", c);
}

fn t4() {
    let a: BTreeSet<i32> = [3, 1, 2].into_iter().collect(); println!("{:?} {:?} {}", a.first(), a.last(), a.len()); println!("{:?}", a.iter().next());
}
fn main() {
    println!("#0"); t0();
    println!("#1"); t1();
    println!("#2"); t2();
    println!("#3"); t3();
    println!("#4"); t4();
}
