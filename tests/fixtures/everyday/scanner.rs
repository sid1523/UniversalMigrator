#[derive(Debug, Clone, PartialEq)]
enum Tok { Num(i64), Word(String), Op(char), End }
fn scan(src: &str) -> Result<Vec<Tok>, String> {
    let b = src.as_bytes(); let mut out: Vec<Tok> = Vec::new(); let mut i = 0usize;
    while i < b.len() {
        match b[i] {
            b' ' | b'\t' => { i += 1; }
            b'0'..=b'9' => {
                let start = i;
                while i < b.len() && b[i].is_ascii_digit() { i += 1; }
                let n: i64 = src[start..i].parse().map_err(|_| "too big".to_string())?;
                out.push(Tok::Num(n));
            }
            b'#' => break,
            b'(' | b')' | b'{' | b'}' | b'+' | b'|' => { out.push(Tok::Op(b[i] as char)); i += 1; }
            b'a'..=b'z' => {
                let start = i;
                while i < b.len() && b[i].is_ascii_lowercase() { i += 1; }
                let w = std::str::from_utf8(&b[start..i]).unwrap();
                out.push(Tok::Word(w.to_string()));
            }
            _ if src[i..].starts_with("->") => { out.push(Tok::Word("arrow".to_string())); i += 2; }
            _ => return Err(format!("bad byte {} at {}", b[i], i)),
        }
    }
    out.push(Tok::End);
    Ok(out)
}
fn main() {
    for s in vec!["let x + 12 -> {y|3}", "a # b", "99999999999999999999", "a - b", "(7", "", "ab é"] {
        match scan(s) {
            Ok(toks) => { for t in &toks { match t { Tok::Num(n) => print!("n{} ", n), Tok::Word(w) => print!("w{} ", w), Tok::Op(c) => print!("o{} ", c), Tok::End => println!(".") } } }
            Err(e) => println!("error: {}", e),
        }
    }
}
