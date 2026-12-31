fn lt(a: &str, b: &str) -> bool { a < b }
fn main() { let hi = "\u{ffff}"; let em = "\u{1f600}"; println!("{} {} {} {} {}", lt("a", "b"), lt(hi, em), lt(em, hi), lt("Z", "a"), lt("ab", "abc")); let mut v: Vec<String> = vec![em.to_string(), hi.to_string(), "é".to_string(), "z".to_string(), "Z".to_string()]; v.sort(); println!("{} {}", v[4] == em, v[0]); }
