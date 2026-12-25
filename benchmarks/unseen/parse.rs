use std::collections::HashMap;

#[derive(Debug, Clone, PartialEq)]
enum Token { Num(i64), Op(char) }

fn lex(s: &str) -> Vec<Token> {
    let mut out = Vec::new();
    let mut n: Option<i64> = None;
    for c in s.chars() {
        if let Some(d) = c.to_digit(10) {
            n = Some(n.unwrap_or(0) * 10 + d as i64);
        } else {
            if let Some(v) = n { out.push(Token::Num(v)); n = None; }
            if c != ' ' { out.push(Token::Op(c)); }
        }
    }
    if let Some(v) = n { out.push(Token::Num(v)); }
    out
}

fn eval(tokens: &[Token]) -> Result<i64, String> {
    let mut total = 0;
    let mut sign = 1;
    for t in tokens {
        match t {
            Token::Num(v) => total += sign * v,
            Token::Op('+') => sign = 1,
            Token::Op('-') => sign = -1,
            Token::Op(c) => return Err(format!("bad {}", c)),
        }
    }
    Ok(total)
}

fn main() {
    for s in ["1 + 22 - 3", "4 * 5"] {
        match eval(&lex(s)) {
            Ok(v) => println!("{} = {}", s, v),
            Err(e) => println!("{}: {}", s, e),
        }
    }
    let mut m: HashMap<String, usize> = HashMap::new();
    for w in "a b a c b a".split_whitespace() { *m.entry(w.to_string()).or_insert(0) += 1; }
    println!("{} {}", m["a"], m.len());
}
