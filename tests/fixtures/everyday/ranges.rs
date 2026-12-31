#[derive(Debug, Clone, PartialEq)]
enum Bad { Empty, Digits, Odd(i32) }

fn number(t: &str) -> Result<i64, String> {
    if t.is_empty() { return Err("nothing".to_string()); }
    let n: i64 = t.parse().map_err(|_| "bad number".to_string())?;
    Ok(n * 2)
}
fn small(t: &str) -> Result<u8, Bad> {
    if t.is_empty() { return Err(Bad::Empty); }
    let n: u8 = t.parse().map_err(|_| Bad::Digits)?;
    if n % 2 == 1 { return Err(Bad::Odd(n as i32)); }
    Ok(n)
}
fn told(t: &str) { match small(t) { Ok(n) => println!("ok {}", n), Err(Bad::Empty) => println!("empty"), Err(Bad::Digits) => println!("digits"), Err(Bad::Odd(k)) => println!("odd {}", k) } }
fn total(v: &[i64]) -> i64 { let mut s: i64 = 0; for x in v { s += *x; } s }
fn shape(b: u8) -> i32 { match b { b'{' | b'[' => 1, b'}' | b']' => -1, b'(' => 5, b')' => -5, b'"' | b'\'' => 9, _ => 0 } }
fn letter(c: char) -> i32 { match c { '{' => 1, '}' => 2, ',' => 3, '|' => 4, _ => 0 } }
fn main() {
    for t in vec!["21", "-4", "x", "", "9223372036854775808"] { match number(t) { Ok(n) => println!("{}", n), Err(e) => println!("{}", e) } }
    told("8"); told("7"); told(""); told("256"); told("-1");
    let s = "héllo wörld €5 😀 end";
    let b = s.as_bytes();
    println!("[{}] [{}] [{}] [{}] [{}]", &s[0..1], &s[1..3], &s[7..], &s[..6], &s[3..=5]);
    println!("{} {}", s[8..].starts_with("örld"), s[7..].starts_with("wör"));
    println!("{} {}", std::str::from_utf8(&b[0..3]).unwrap(), std::str::from_utf8(&b[14..]).unwrap());
    let mut i = 0usize; let mut sum = 0; let text = "a{b[c]}(\"')"; let tb = text.as_bytes();
    while i < tb.len() { sum = sum * 3 + shape(tb[i]); i += 1; }
    println!("{} {} {} {} {} {}", sum, letter('{'), letter('}'), letter(','), letter('|'), letter('x'));
    let v: Vec<i64> = vec![1, 2, 3, 4, 5];
    println!("{} {} {} {} {}", total(&v[1..3]), total(&v[2..]), total(&v[..2]), total(&v[1..=3]), total(&v[5..]));
}
