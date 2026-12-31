use std::collections::HashMap;
#[derive(Debug, Clone, PartialEq)]
struct P { x: i32, name: String, tags: Vec<String> }
fn make() -> Vec<(String, i32)> { vec![("pear".to_string(), 3), ("apple".to_string(), 3), ("fig".to_string(), 1)] }
fn pair() -> (i32, i32) { (1, 2) }
fn main() {
    let mut v = make(); v.sort(); println!("{:?}", v);
    let a = pair(); let b = pair(); println!("{} {} {} {} {}", a == b, a != b, a < b, a <= b, a > (1, 1));
    let mut grid: Vec<(i32, i32)> = vec![(3, 1), (1, 9), (1, 2), (3, 0)]; grid.sort(); println!("{:?} {}", grid, grid.contains(&(1, 9)));
    println!("{}", grid.contains(&(9, 9)));
    let p = P { x: 1, name: "a \"q\"\n".to_string(), tags: vec!["t".to_string()] }; let q = p.clone(); println!("{:?} {}", p, p == q);
    let l1 = vec![1, 2, 3]; let l2 = vec![1, 2, 3]; println!("{} {}", l1 == l2, l1 < vec![1, 3]);
    let t: (String, char, bool) = ("é".to_string(), '\'', true); println!("{:?}", t);
    let nested: Vec<Vec<i32>> = vec![vec![2, 1], vec![1, 5], vec![1]]; let mut n = nested.clone(); n.sort(); println!("{:?} {}", n, n == nested);
    let mut m: HashMap<String, i32> = HashMap::new(); for w in "b a b c a b".split_whitespace() { *m.entry(w.to_string()).or_insert(0) += 1; }
    let mut items: Vec<(String, i32)> = m.into_iter().collect(); items.sort(); println!("{:?}", items);
    println!("{:?} {:?}", vec!["x".to_string(), "y z".to_string()], 'c');
}
