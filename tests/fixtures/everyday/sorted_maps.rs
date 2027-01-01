use std::collections::{BTreeMap, BTreeSet};

fn t0() {
    let mut m: BTreeMap<i32, &str> = BTreeMap::new(); m.insert(2, "b"); m.insert(1, "a"); println!("{:?}", m);
}

fn t1() {
    let mut m: BTreeMap<String, i32> = BTreeMap::new(); m.insert("x".into(), 5); let t: i32 = m.values().sum(); println!("{}", t);
}

fn t2() {
    let mut s: BTreeSet<i32> = BTreeSet::new(); s.insert(3); s.insert(1); for x in &s { println!("{}", x); }
}

fn t3() {
    let s: BTreeSet<char> = "hello".chars().collect(); println!("{:?}", s);
}
fn main() {
    println!("#0"); t0();
    println!("#1"); t1();
    println!("#2"); t2();
    println!("#3"); t3();
}
