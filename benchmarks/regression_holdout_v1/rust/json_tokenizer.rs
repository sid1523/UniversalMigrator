#[derive(Debug, Clone, PartialEq)]
enum JsonTok {
    LBrace,
    RBrace,
    LBracket,
    RBracket,
    Colon,
    Comma,
    Bool(bool),
    Null,
    Num(i64),
    Str(String),
}

fn tokenize(input: &str) -> Result<Vec<JsonTok>, String> {
    let bytes = input.as_bytes();
    let mut i = 0usize;
    let mut out = Vec::new();
    while i < bytes.len() {
        let b = bytes[i];
        if b == b' ' || b == b'\t' || b == b'\n' || b == b'\r' {
            i += 1;
            continue;
        }
        match b {
            b'{' => { out.push(JsonTok::LBrace); i += 1; }
            b'}' => { out.push(JsonTok::RBrace); i += 1; }
            b'[' => { out.push(JsonTok::LBracket); i += 1; }
            b']' => { out.push(JsonTok::RBracket); i += 1; }
            b':' => { out.push(JsonTok::Colon); i += 1; }
            b',' => { out.push(JsonTok::Comma); i += 1; }
            b'"' => {
                i += 1;
                let mut s = String::new();
                while i < bytes.len() && bytes[i] != b'"' {
                    if bytes[i] == b'\\' {
                        i += 1;
                        if i >= bytes.len() {
                            return Err("unterminated escape".to_string());
                        }
                        match bytes[i] {
                            b'"' => s.push('"'),
                            b'\\' => s.push('\\'),
                            b'n' => s.push('\n'),
                            b't' => s.push('\t'),
                            _ => return Err("bad escape".to_string()),
                        }
                    } else {
                        s.push(bytes[i] as char);
                    }
                    i += 1;
                }
                if i >= bytes.len() {
                    return Err("unterminated string".to_string());
                }
                i += 1;
                out.push(JsonTok::Str(s));
            }
            b'-' | b'0'..=b'9' => {
                let start = i;
                if bytes[i] == b'-' {
                    i += 1;
                }
                while i < bytes.len() && bytes[i].is_ascii_digit() {
                    i += 1;
                }
                let text = std::str::from_utf8(&bytes[start..i]).unwrap();
                let n: i64 = text.parse().map_err(|_| "bad number".to_string())?;
                out.push(JsonTok::Num(n));
            }
            _ if input[i..].starts_with("true") => { out.push(JsonTok::Bool(true)); i += 4; }
            _ if input[i..].starts_with("false") => { out.push(JsonTok::Bool(false)); i += 5; }
            _ if input[i..].starts_with("null") => { out.push(JsonTok::Null); i += 4; }
            _ => return Err("unexpected token".to_string()),
        }
    }
    Ok(out)
}

fn main() {
    let sample = r#"{"ok": true, "n": -42, "items": [1, "a\"b", null, false]}"#;
    let tokens = tokenize(sample).unwrap();
    let mut num_sum: i64 = 0;
    let mut str_count: i64 = 0;
    let mut bool_count: i64 = 0;
    for t in &tokens {
        match t {
            JsonTok::Num(v) => num_sum += *v,
            JsonTok::Str(_) => str_count += 1,
            JsonTok::Bool(_) => bool_count += 1,
            _ => {}
        }
    }
    println!("tokens={} strs={} bools={} sum={}", tokens.len(), str_count, bool_count, num_sum);
}
