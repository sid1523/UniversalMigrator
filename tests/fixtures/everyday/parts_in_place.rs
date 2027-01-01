struct B { v: Vec<i32> }
fn main() { let mut v: Vec<i32> = vec![5, 4, 3, 2, 1, 0]; v[2..5].sort(); println!("{:?}", v); v[..2].reverse(); println!("{:?}", v); let k = 3; v[k..].sort_unstable(); println!("{:?}", v);
 let mut b = B { v: vec![3, 2, 1] }; b.v[1..].sort(); println!("{:?}", b.v); v[1..=2].reverse(); println!("{:?}", v); let mut w = vec!["c".to_string(), "b".to_string(), "a".to_string()]; w[0..2].sort(); println!("{} {} {}", w[0], w[1], w[2]); }
