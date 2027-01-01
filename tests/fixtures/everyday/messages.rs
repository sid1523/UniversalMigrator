use std::collections::HashMap;
#[derive(Debug)]
struct Cell { text: String, end: usize }
#[derive(Debug)]
struct Frame { kind: u8, size: usize, body: String }
fn field(line: &str, at: usize) -> Result<Cell, String> {
    let b = line.as_bytes(); let mut end = at;
    while end < b.len() && b[end] != b',' { end += 1; }
    if end == at { return Err(format!("empty field at {}", at)); }
    Ok(Cell { text: line[at..end].to_string(), end })
}
fn frame(raw: &[u8]) -> Result<Frame, String> {
    if raw.len() < 2 { return Err("short".to_string()); }
    let size = raw[1] as usize;
    if raw.len() < 2 + size { return Err(format!("need {} have {}", size, raw.len() - 2)); }
    let body = std::str::from_utf8(&raw[2..2 + size]).unwrap().to_string();
    Ok(Frame { kind: raw[0], size, body })
}
fn amount(s: &str) -> Result<i32, String> {
    let v: i32 = s.trim().parse().map_err(|_| format!("not a number: {}", s))?;
    if v < 0 { return Err("negative".to_string()); }
    Ok(v)
}
fn main() {
    let mut at = 0; while at < 9 { match field("ab,cé,,z", at) { Ok(c) => { println!("[{}]", c.text); at = c.end + 1; } Err(e) => { println!("{}", e); at += 1; } } }
    let mut totals: HashMap<String, i32> = HashMap::new();
    for line in ["ann,12", "bob, 7", "ann,x", "cé,2147483648", "d,-3", "ann,30"].iter() {
        let b = line.as_bytes(); let mut cut = 0; while b[cut] != b',' { cut += 1; }
        let who = &line[..cut];
        match amount(&line[cut + 1..]) { Ok(v) => { *totals.entry(who.to_string()).or_insert(0) += v; } Err(e) => println!("{}: {}", who, e) }
    }
    for n in vec!["ann", "bob", "cé"] { println!("{} {}", n, totals.get(n).copied().unwrap_or(-1)); }
    for raw in vec![vec![1u8, 2, 104, 105], vec![2u8, 9, 1], vec![3u8], vec![4u8, 3, 226, 130, 172, 0]] {
        match frame(&raw) { Ok(f) => println!("{} {} {}", f.kind, f.size, f.body), Err(e) => println!("{}", e) }
    }
}
