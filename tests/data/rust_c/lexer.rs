use std::cmp::Ordering;
#[derive(Debug, Clone, PartialEq)]
enum Tok { Num(i64), Op(char), End }
#[derive(Debug, Clone)]
struct Emp { name: String, pay: f64, dept: u32 }
struct Lexer { src: Vec<char>, pos: usize }
impl Lexer {
    fn new(s: &str) -> Self { Self { src: s.chars().collect(), pos: 0 } }
    fn next(&mut self) -> Result<Tok, String> {
        while self.pos < self.src.len() && self.src[self.pos] == ' ' { self.pos += 1; }
        if self.pos >= self.src.len() { return Ok(Tok::End); }
        let c = self.src[self.pos];
        match c {
            '0'..='9' => {
                let mut n: i64 = 0;
                while self.pos < self.src.len() && self.src[self.pos].is_ascii_digit() {
                    n = n * 10 + (self.src[self.pos] as i64 - '0' as i64);
                    self.pos += 1;
                }
                Ok(Tok::Num(n))
            }
            '+' | '*' => { self.pos += 1; Ok(Tok::Op(c)) }
            other => Err(format!("char {}", other)),
        }
    }
    fn all(&mut self) -> Result<Vec<Tok>, String> {
        let mut out = Vec::new();
        loop {
            let t = self.next()?;
            if t == Tok::End { break; }
            out.push(t);
        }
        Ok(out)
    }
}
fn gcd(a: u64, b: u64) -> u64 { if b == 0 { a } else { gcd(b, a % b) } }
fn bsearch(xs: &[i32], t: i32) -> Option<usize> {
    let (mut lo, mut hi) = (0, xs.len());
    while lo < hi {
        let mid = lo + (hi - lo) / 2;
        match xs[mid].cmp(&t) { Ordering::Equal => return Some(mid), Ordering::Less => lo = mid + 1, Ordering::Greater => hi = mid }
    }
    None
}
fn main() {
    println!("{:?}", Lexer::new("12 + 3*4").all());
    println!("{:?}", Lexer::new("1 - 2").all());
    let mut es = vec![
        Emp { name: "Zed".to_string(), pay: 10.5, dept: 2 },
        Emp { name: "Amy".to_string(), pay: 20.0, dept: 1 },
        Emp { name: "Bob".to_string(), pay: 20.0, dept: 2 },
    ];
    es.sort_by(|a, b| b.pay.partial_cmp(&a.pay).unwrap().then_with(|| a.name.cmp(&b.name)));
    for e in &es { println!("{:<6}|{:>8.2}|{}", e.name, e.pay, e.dept); }
    let total: f64 = es.iter().filter(|e| e.dept == 2).map(|e| e.pay).sum();
    println!("{} {}", total, es.iter().map(|e| e.name.as_str()).collect::<Vec<_>>().join(","));
    es[0].pay += 1.5;
    println!("{} {:?} {:?}", es[0].pay, bsearch(&[1, 3, 5, 7], 5), bsearch(&[1, 3], 4));
    println!("{} {:?}", gcd(48, 18), (1..5).map(|x| x * x).max());
    let word: String = "hello".chars().rev().collect();
    println!("{} {}", word, word.len());
}
