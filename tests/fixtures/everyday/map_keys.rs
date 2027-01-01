use std::collections::BTreeMap;
fn main() {
    let mut bt: BTreeMap<i32, String> = BTreeMap::new(); bt.insert(2, "b".to_string()); bt.insert(1, "a".to_string()); bt.insert(10, "c".to_string());
    let ks: Vec<i32> = bt.keys().copied().collect(); println!("{:?}", ks); let both: Vec<(i32, String)> = bt.iter().map(|(k, v)| (*k, v.clone())).collect(); for (k, v) in &both { println!("{}{}", k, v); }
    let big: Vec<i32> = bt.keys().filter(|k| **k > 1).cloned().collect(); println!("{:?}", big);
}
