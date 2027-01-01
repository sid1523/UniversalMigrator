use std::collections::{BTreeMap};
fn look(m: &BTreeMap<String, i32>, k: &str) -> Option<i32> { let v = m.get(k)?; Some(v * 2) } 
fn t0() {
     let mut m = BTreeMap::new(); m.insert("a".to_string(), 4); println!("{:?} {:?}", look(&m, "a"), look(&m, "b"));
}
fn main() {
    println!("#0"); t0();
}
