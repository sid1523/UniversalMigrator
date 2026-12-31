use std::collections::HashMap;
fn parse(line: &str) -> Result<(String, Vec<i32>, bool), String> {
    let mut name = String::new(); let mut nums: Vec<i32> = Vec::new();
    for (i, w) in line.split_whitespace().enumerate() { if i == 0 { name = w.to_string(); } else { let n: i32 = w.parse().map_err(|_| "bad".to_string())?; nums.push(n); } }
    if name.is_empty() { return Err("no name".to_string()); }
    let many = nums.len() > 2; Ok((name, nums, many))
}
fn minmax(v: &Vec<i32>) -> Option<(i32, i32)> { if v.is_empty() { return None; } let mut r = (v[0], v[0]); for x in v { if *x < r.0 { r.0 = *x; } if *x > r.1 { r.1 = *x; } } Some(r) }
fn grid() -> Vec<(usize, usize, char)> { vec![(0, 1, 'a'), (2, 3, 'b')] }
fn main() {
    let mut seen: HashMap<String, i32> = HashMap::new();
    for l in vec!["ann 3 1 2", "bob 5", "cat x", "", "ann 1"] {
        match parse(l) {
            Ok((name, nums, many)) => { *seen.entry(name.clone()).or_insert(0) += nums.len() as i32; println!("{} {:?} {}", name, nums, many); match minmax(&nums) { Some((a, b)) => println!("{}..{}", a, b), None => println!("-") } }
            Err(e) => println!("error {}", e),
        }
    }
    let mut names: Vec<&String> = seen.keys().collect(); names.sort(); for n in &names { println!("{}={}", n, seen[*n]); }
    for (x, y, c) in grid() { println!("{} {} {}", x, y, c); }
    let g = grid(); let (px, _, pc) = g[1]; println!("{} {}", px, pc);
    let mut v: Vec<i32> = seen.values().copied().collect(); v.sort(); println!("{:?}", v);
    let t = (4, "four"); println!("{} {}", t.0, t.1);
}
