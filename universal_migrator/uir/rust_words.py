"""What Rust does with letters, bytes, texts that change, sets and formats, as small functions in Rust.

rust_library.py makes each of them for the types where it is used. T is what a list holds, K what a map or a set holds and V what a map
gives for it; C is ``char`` or ``u8``. NAME is the name of the function. What Rust leaves open, and what these do not cover, stops the program.
"""
from __future__ import annotations

import re

_PLAIN = 'if k > 127 {{ panic!("{0} of a letter that is not in ASCII"); }}'


def _is(what: str, test: str, any_letter: bool = False) -> str:
    return f"fn NAME(c: C) -> bool {{ let k: i64 = c as i64; {_PLAIN.format(what) if any_letter else ''} return {test}; }}"


_UPPER, _LOWER, _DIGIT = "(k >= 65 && k <= 90)", "(k >= 97 && k <= 122)", "(k >= 48 && k <= 57)"
LETTER = {
    ("to_ascii_uppercase", 0): f"fn NAME(c: C) -> C {{ let k: i64 = c as i64; if {_LOWER} {{ return (k - 32) as u8 as C; }} return c; }}",
    ("to_ascii_lowercase", 0): f"fn NAME(c: C) -> C {{ let k: i64 = c as i64; if {_UPPER} {{ return (k + 32) as u8 as C; }} return c; }}",
    ("to_digit", 1): f"fn NAME(c: C, r: u32) -> Option<u32> {{ let k: i64 = c as i64; let mut d: i64 = 99; if {_DIGIT} {{ d = k - 48; }} else if {_LOWER} {{ d = k - 87; }} else if {_UPPER} {{ d = k - 55; }} "
                     "if r < 2 || r > 36 { panic!(\"to_digit: invalid radix\"); } if d < r as i64 { return Some(d as u32); } return None; }",
    ("is_digit", 1): f"fn NAME(c: C, r: u32) -> bool {{ let k: i64 = c as i64; let mut d: i64 = 99; if {_DIGIT} {{ d = k - 48; }} else if {_LOWER} {{ d = k - 87; }} else if {_UPPER} {{ d = k - 55; }} "
                     "if r < 2 || r > 36 { panic!(\"to_digit: invalid radix\"); } return d < r as i64; }",
    ("is_numeric", 0): _is("is_numeric", _DIGIT, any_letter=True), ("is_uppercase", 0): _is("is_uppercase", _UPPER, any_letter=True), ("is_lowercase", 0): _is("is_lowercase", _LOWER, any_letter=True),
    ("is_control", 0): _is("is_control", "k < 32 || k == 127 || (k > 127 && k < 160)"), ("is_ascii", 0): _is("is_ascii", "k < 128"),
    ("is_ascii_hexdigit", 0): _is("", f"{_DIGIT} || (k >= 65 && k <= 70) || (k >= 97 && k <= 102)"), ("is_ascii_control", 0): _is("", "k < 32 || k == 127"),
    ("is_ascii_graphic", 0): _is("", "k > 32 && k < 127"),
    ("len_utf8", 0): "fn NAME(c: C) -> usize { let k: i64 = c as i64; if k < 128 { return 1; } if k < 2048 { return 2; } if k < 65536 { return 3; } return 4; }",
    ("eq_ignore_ascii_case", 1): f"fn NAME(c: C, d: C) -> bool {{ let mut k: i64 = c as i64; if {_UPPER} {{ k += 32; }} let c1: i64 = k; k = d as i64; if {_UPPER} {{ k += 32; }} return c1 == k; }}",
}
OPTION = {   # changed in its place
    ("take", 0): "fn NAME(o: &mut Option<T>) -> Option<T> { if !o.um_some { return None; } o.um_some = false; return Some(o.um_value); }",
    ("replace", 1): "fn NAME(o: &mut Option<T>, x: T) -> Option<T> { let some: bool = o.um_some; let old: T = o.um_value; o.um_some = true; o.um_value = x; if some { return Some(old); } return None; }",
    ("insert", 1): "fn NAME(o: &mut Option<T>, x: T) -> T { o.um_some = true; o.um_value = x; return o.um_value; }",
}
NUMBER = {
    ("powi", 1): "fn NAME(x: f64, n: i32) -> f64 { let mut a: f64 = x; let mut b: i64 = n as i64; let mut r: f64 = 1.0; if b < 0 { b = -b; } while b > 0 { if b % 2 == 1 { r = r * a; } b = b / 2; if b > 0 { a = a * a; } } if n < 0 { return 1.0 / r; } return r; }",
    ("from digit", 1): "fn NAME(d: u32, r: u32) -> Option<char> { if r > 36 { panic!(\"from_digit: radix is too high (maximum 36)\"); } if d >= r { return None; } if d < 10 { return Some((d + 48) as u8 as char); } return Some((d + 87) as u8 as char); }",
}
_TRUNC = "if x != x || x == 0.0 || x >= 4503599627370496.0 || x <= -4503599627370496.0 { return x; } let whole: i64 = x as i64; let t: f64 = whole as f64;"
_LOST = "let nothing: f64 = 0.0; if x - x != 0.0 { return nothing / nothing; }"
# The methods of f64. Those in _um_f_ are the ones of the maths library of the target, here kept to what it takes everywhere.
FLOAT = {
    ("sqrt", 0): "fn NAME(x: f64) -> f64 { if x < 0.0 { let nothing: f64 = 0.0; return nothing / nothing; } return _um_f_sqrt(x); }",
    ("trunc", 0): f"fn NAME(x: f64) -> f64 {{ {_TRUNC} if whole == 0 {{ return x * 0.0; }} return t; }}",
    ("floor", 0): f"fn NAME(x: f64) -> f64 {{ {_TRUNC} if t > x {{ return t - 1.0; }} return t; }}",
    ("ceil", 0): f"fn NAME(x: f64) -> f64 {{ {_TRUNC} if t < x {{ return t + 1.0; }} if whole == 0 {{ return x * 0.0; }} return t; }}",
    ("round", 0): f"fn NAME(x: f64) -> f64 {{ {_TRUNC} let rest: f64 = x - t; if rest >= 0.5 {{ return t + 1.0; }} if rest <= -0.5 {{ return t - 1.0; }} if whole == 0 {{ return x * 0.0; }} return t; }}",
    ("fract", 0): "fn NAME(x: f64) -> f64 { if x == 0.0 || x >= 4503599627370496.0 || x <= -4503599627370496.0 { return x - x; } let whole: i64 = x as i64; let t: f64 = whole as f64; return x - t; }".replace("{ if x ==", "{ if x != x { return x; } if x =="),
    ("signum", 0): "fn NAME(x: f64) -> f64 { if x != x { return x; } let one: f64 = 1.0; if x < 0.0 || (x == 0.0 && one / x < 0.0) { return -1.0; } return 1.0; }",
    ("is_nan", 0): "fn NAME(x: f64) -> bool { return x != x; }",
    ("is_finite", 0): "fn NAME(x: f64) -> bool { return x - x == 0.0; }",
    ("is_infinite", 0): "fn NAME(x: f64) -> bool { return x == x && x - x != 0.0; }",
    ("to_radians", 0): "fn NAME(x: f64) -> f64 { let turn: f64 = 3.141592653589793 / 180.0; return x * turn; }",
    ("to_degrees", 0): "fn NAME(x: f64) -> f64 { let turn: f64 = 180.0 / 3.141592653589793; return x * turn; }",
    **{(n, 0): f"fn NAME(x: f64) -> f64 {{ {_LOST} return _um_f_{n}(x); }}" for n in ("sin", "cos", "tan")},
    **{(n, 0): f"fn NAME(x: f64) -> f64 {{ if !(x >= -1.0 && x <= 1.0) {{ let nothing: f64 = 0.0; return nothing / nothing; }} return _um_f_{n}(x); }}" for n in ("asin", "acos")},
    ("atan", 0): "fn NAME(x: f64) -> f64 { if x != x { return x; } return _um_f_atan(x); }",
    ("atan2", 1): "fn NAME(x: f64, y: f64) -> f64 { if x != x { return x; } if y != y { return y; } return _um_f_atan2(x, y); }",
    **{(told, 0): f"fn NAME(x: f64) -> f64 {{ let nothing: f64 = 0.0; if x != x || x < 0.0 {{ return nothing / nothing; }} if x == 0.0 {{ return -1.0 / nothing; }} if x - x != 0.0 {{ return x; }} return _um_f_{n}(x); }}"
       for told, n in (("ln", "log"), ("log10", "log10"))},
    ("powf", 1): ("fn NAME(x: f64, y: f64) -> f64 { let nothing: f64 = 0.0; if x == 1.0 || y == 0.0 { return 1.0; } if x != x || y != y { return nothing / nothing; } "
                  "let mut size: f64 = x; if x < 0.0 { size = -x; } if y - y != 0.0 { if size == 1.0 { return 1.0; } if (size > 1.0) == (y > 0.0) { return 1.0 / nothing; } return 0.0; } "
                  "let mut whole: bool = true; let mut odd: bool = false; if y < 9007199254740992.0 && y > -9007199254740992.0 { let n: i64 = y as i64; let back: f64 = n as f64; whole = back == y; odd = whole && n % 2 != 0; } "
                  "let one: f64 = 1.0; let mut minus: bool = x < 0.0 || (x == 0.0 && one / x < 0.0); if x < 0.0 && !whole && size - size == 0.0 { return nothing / nothing; } minus = minus && odd; let mut r: f64 = 0.0; "
                  "if size == 0.0 { if y < 0.0 { r = 1.0 / nothing; } } else { if size - size != 0.0 { if y > 0.0 { r = size; } } else { if y == 0.5 { r = _um_f_sqrt(size); } else { let far: f64 = y * _um_f_log(size); if far > 709.79 { r = 1.0 / nothing; } else { if far > 709.78 { let half: f64 = _um_f_pow(size, y / 2.0); r = half * half; } else { r = _um_f_pow(size, y); } } } } } if minus { return -r; } return r; }"),
    ("exp", 0): "fn NAME(x: f64) -> f64 { let nothing: f64 = 0.0; if x != x { return x; } if x > 709.782712893384 { return 1.0 / nothing; } if x < -745.2 { return 0.0; } return _um_f_exp(x); }",
}
BYTES = {
    ("sort", 0): "fn NAME(v: &mut Vec<u8>) { let mut held: Vec<i64> = Vec::new(); let mut k: i64 = 0; while k < 256 { held.push(0); k += 1; } let mut i: usize = 0; while i < v.len() { held[v[i] as usize] += 1; i += 1; } "
                 "i = 0; k = 0; while k < 256 { let mut n: i64 = held[k as usize]; while n > 0 { v[i] = k as u8; i += 1; n -= 1; } k += 1; } }",
    ("contains", 1): "fn NAME(v: &Vec<u8>, x: u8) -> bool { let mut i: usize = 0; while i < v.len() { if v[i] == x { return true; } i += 1; } return false; }",
    ("reverse", 0): "fn NAME(v: &mut Vec<u8>) { let n: usize = v.len(); let mut i: usize = 0; while i < n / 2 { let a: u8 = v[i]; v[i] = v[n - 1 - i]; v[n - 1 - i] = a; i += 1; } }",
}
BYTES["sort_unstable", 0] = BYTES["sort", 0]
GRID = "fn NAME(rows: usize, columns: usize, x: T) -> Vec<Vec<T>> { let mut out: Vec<Vec<T>> = Vec::new(); let mut r: usize = 0; while r < rows { let mut row: Vec<T> = Vec::new(); let mut c: usize = 0; while c < columns { row.push(x.clone()); c += 1; } out.push(row); r += 1; } return out; }"
FILLED = "fn NAME(n: usize, x: T) -> Vec<T> { let mut out: Vec<T> = Vec::new(); let mut i: usize = 0; while i < n { out.push(x.clone()); i += 1; } return out; }"
LIST = {
    ("drain", 2): "fn NAME(v: &mut Vec<T>, a: usize, b: usize) -> Vec<T> { if a > b || b > v.len() { panic!(\"a range outside of what it is a part of\"); } let mut out: Vec<T> = Vec::new(); let mut kept: Vec<T> = Vec::new(); "
                  "let mut i: usize = 0; while i < v.len() { if i >= a && i < b { out.push(v[i].clone()); } else if i >= b { kept.push(v[i].clone()); } i += 1; } while v.len() > a { v.pop(); } "
                  "i = 0; while i < kept.len() { v.push(kept[i].clone()); i += 1; } return out; }",
    ("binary_search", 1): "fn NAME(v: &Vec<T>, x: T) -> RESULT { let mut lo: usize = 0; let mut hi: usize = v.len(); while lo < hi { let mid: usize = lo + (hi - lo) / 2; if v[mid] < x { lo = mid + 1; } else { hi = mid; } } "
                          "if lo < v.len() && v[lo] == x { if lo + 1 < v.len() && v[lo + 1] == x { panic!(\"binary_search with several equal items, of which Rust may take any\"); } "
                          "return RESULT { um_ok: true, um_value: lo, um_error: 0 }; } return RESULT { um_ok: false, um_value: 0, um_error: lo }; }",
}
_FIND = "let at: Option<usize> = FIND(&rest, p); if !at.um_some { break; } let i: usize = at.um_value;"
TEXT = {
    ("letter at", 1): "fn NAME(s: &str, at: usize) -> char { let rest: String = s[at..].to_string(); for c in rest.chars() { return c; } panic!(\"cannot remove a char from the end of a string\"); }",
    ("without at", 1): "fn NAME(s: &str, at: usize) -> String { let mut out: String = s[..at].to_string(); let rest: String = s[at..].to_string(); let mut first: bool = true; "
                       "for c in rest.chars() { if !first { out.push(c); } first = false; } return out; }",
    ("but last", 0): "fn NAME(s: &str) -> String { let mut out: String = String::new(); let mut held: String = String::new(); for c in s.chars() { out.push_str(&held); held = String::new(); held.push(c); } return out; }",
    ("with at", 2): "fn NAME(s: &str, at: usize, p: &str) -> String { let a: String = s[..at].to_string(); let b: String = s[at..].to_string(); let mut out: String = String::new(); out.push_str(&a); out.push_str(p); out.push_str(&b); return out; }",
    ("cut at", 1): "fn NAME(s: &str, n: usize) -> String { if n >= s.len() { return s.to_string(); } return s[..n].to_string(); }",
    ("trim_start_matches", 1): "fn NAME(s: &str, p: &str) -> String { let mut rest: String = s.to_string(); if p.len() == 0 { return rest; } while rest.starts_with(p) { let n: usize = p.len(); rest = rest[n..].to_string(); } return rest; }",
    ("trim_end_matches", 1): "fn NAME(s: &str, p: &str) -> String { let mut rest: String = s.to_string(); if p.len() == 0 { return rest; } while rest.ends_with(p) { let n: usize = rest.len() - p.len(); rest = rest[..n].to_string(); } return rest; }",
    ("to_ascii_uppercase", 0): f"fn NAME(s: &str) -> String {{ let mut out: String = String::new(); for c in s.chars() {{ let k: i64 = c as i64; if {_LOWER} {{ out.push((k - 32) as u8 as char); }} else {{ out.push(c); }} }} return out; }}",
    ("to_ascii_lowercase", 0): f"fn NAME(s: &str) -> String {{ let mut out: String = String::new(); for c in s.chars() {{ let k: i64 = c as i64; if {_UPPER} {{ out.push((k + 32) as u8 as char); }} else {{ out.push(c); }} }} return out; }}",
    ("splitn", 2): "fn NAME(s: &str, n: usize, p: &str) -> Vec<String> { let mut out: Vec<String> = Vec::new(); let mut rest: String = s.to_string(); let mut k: usize = 1; "
                   f"while k < n {{ {_FIND} out.push(rest[..i].to_string()); let from: usize = i + p.len(); rest = rest[from..].to_string(); k += 1; }} if n > 0 {{ out.push(rest); }} return out; }}",
    ("matches", 1): "fn NAME(s: &str, p: &str) -> Vec<String> { if p.len() == 0 { panic!(\"matches of an empty text\"); } let mut out: Vec<String> = Vec::new(); let mut rest: String = s.to_string(); "
                    f"while rest.len() > 0 {{ {_FIND} out.push(p.to_string()); let from: usize = i + p.len(); rest = rest[from..].to_string(); }} return out; }}",
}
TEXT["eq_ignore_ascii_case", 1] = f"fn NAME(s: &str, p: &str) -> bool {{ let mut a: Vec<i64> = Vec::new(); for c in s.chars() {{ let mut k: i64 = c as i64; if {_UPPER} {{ k += 32; }} a.push(k); }} let mut i: usize = 0; for c in p.chars() {{ let mut k: i64 = c as i64; if {_UPPER} {{ k += 32; }} if i >= a.len() {{ return false; }} if a[i] != k {{ return false; }} i += 1; }} return i == a.len(); }}"
TEXT["trim_matches", 1] = ("fn NAME(s: &str, p: &str) -> String { let mut rest: String = s.to_string(); if p.len() == 0 { return rest; } while rest.starts_with(p) { let n: usize = p.len(); rest = rest[n..].to_string(); } "
                           "while rest.ends_with(p) { let n: usize = rest.len() - p.len(); rest = rest[..n].to_string(); } return rest; }")
# a method that changes a text: (what it gives, what the text is then)
CHANGES = {("pop", 0): ("last letter", "but last"), ("pop there", 0): ("last there", "but last"), ("remove", 1): ("letter at", "without at"), ("insert", 2): (None, "with at"), ("insert_str", 2): (None, "with at"),
           ("truncate", 1): (None, "cut at"), ("clear", 0): (None, "")}
TEXT["last letter", 0] = "fn NAME(s: &str) -> Option<char> { let mut last: char = ' '; if s.len() == 0 { return None; } for c in s.chars() { last = c; } return Some(last); }"
TEXT["has item", 0] = "fn NAME(s: &str) -> bool { return s.len() > 0; }"
TEXT["last there", 0] = "fn NAME(s: &str) -> char { let mut last: char = ' '; for c in s.chars() { last = c; } return last; }"
RESULT = {
    ("unwrap", 0): "fn NAME(r: RESULT) -> T { if !r.um_ok { panic!(\"called `Result::unwrap()` on an `Err` value\"); } return r.um_value; }",
    ("expect", 1): "fn NAME(r: RESULT, why: &str) -> T { if !r.um_ok { panic!(\"{}\", why); } return r.um_value; }",
    ("is_ok", 0): "fn NAME(r: &RESULT) -> bool { return r.um_ok; }",
    ("is_err", 0): "fn NAME(r: &RESULT) -> bool { return !r.um_ok; }",
    ("unwrap_or", 1): "fn NAME(r: RESULT, other: T) -> T { if r.um_ok { return r.um_value; } return other; }",
    ("ok", 0): "fn NAME(r: RESULT) -> Option<T> { if r.um_ok { return Some(r.um_value); } return None; }",
    ("err", 0): "fn NAME(r: RESULT) -> Option<E> { if r.um_ok { return None; } return Some(r.um_error); }",
}
_UP = "while at > 0 { let up: usize = (at - 1) / 2; if x <= v[up] { break; } v[at] = v[up].clone(); at = up; } v[at] = x;"
_POP = ("let x: T = v[v.len() - 1].clone(); v.pop(); let n: usize = v.len(); if n == 0 { return GIVE(x); } let top: T = v[0].clone(); let mut at: usize = 0; let mut child: usize = 1; "
        "while child + 1 < n { if v[child] <= v[child + 1] { child += 1; } v[at] = v[child].clone(); at = child; child = 2 * at + 1; } if child == n - 1 { v[at] = v[child].clone(); at = child; } " + _UP + " return GIVE(top); }")
_DOWN = ("let x: T = v[at].clone(); let mut child: usize = 2 * at + 1; let mut on: bool = true; while on && child + 1 < n { if v[child] <= v[child + 1] { child += 1; } if x >= v[child] { on = false; } "
         "else { v[at] = v[child].clone(); at = child; child = 2 * at + 1; } } if on && child == n - 1 && x < v[child] { v[at] = v[child].clone(); at = child; } v[at] = x;")
HEAP = {   # as in std::collections::BinaryHeap, step by step
    ("push", 1): "fn NAME(v: &mut Vec<T>, x: T) { let mut at: usize = v.len(); v.push(x.clone()); " + _UP + " }",
    ("pop there", 0): "fn NAME(v: &mut Vec<T>) -> T { " + _POP.replace("GIVE(x)", "x").replace("GIVE(top)", "top"),
    ("pop", 0): "fn NAME(v: &mut Vec<T>) -> Option<T> { if v.len() == 0 { return None; } " + _POP.replace("GIVE", "Some"),
    ("into heap", 0): "fn NAME(w: &Vec<T>) -> BinaryHeap<T> { let mut v: Vec<T> = w.clone(); let n: usize = v.len(); let mut from: usize = n / 2; while from > 0 { from -= 1; let mut at: usize = from; " + _DOWN + " } return v; }",
    ("into_sorted_vec", 0): "fn NAME(w: &Vec<T>) -> Vec<T> { let mut v: Vec<T> = w.clone(); let mut n: usize = v.len(); while n > 1 { n -= 1; let a: T = v[0].clone(); let b: T = v[n].clone(); v[0] = b; v[n] = a; let mut at: usize = 0; " + _DOWN + " } return v; }",
}
SORTED_KEYS = {   # of a BTreeMap and a BTreeSet, whose keys come in order
    ("first_key_value", 0): "fn NAME(k: &Vec<K>, m: &WHOLE) -> Option<(K, V)> { if k.len() == 0 { return None; } return Some((k[0].clone(), m[&k[0]].clone())); }",
    ("last_key_value", 0): "fn NAME(k: &Vec<K>, m: &WHOLE) -> Option<(K, V)> { if k.len() == 0 { return None; } let n: usize = k.len() - 1; return Some((k[n].clone(), m[&k[n]].clone())); }",
    ("pop_first", 0): "fn NAME(k: &Vec<K>, m: &mut WHOLE) -> Option<(K, V)> { if k.len() == 0 { return None; } let a: K = k[0].clone(); let b: V = m[&a].clone(); m.remove(&a); return Some((a, b)); }",
    ("pop_last", 0): "fn NAME(k: &Vec<K>, m: &mut WHOLE) -> Option<(K, V)> { if k.len() == 0 { return None; } let a: K = k[k.len() - 1].clone(); let b: V = m[&a].clone(); m.remove(&a); return Some((a, b)); }",
}
SORTED_SET = {
    ("pop_first", 0): "fn NAME(k: &Vec<K>, m: &mut WHOLE) -> Option<K> { if k.len() == 0 { return None; } let a: K = k[0].clone(); m.remove(&a); return Some(a); }",
    ("pop_last", 0): "fn NAME(k: &Vec<K>, m: &mut WHOLE) -> Option<K> { if k.len() == 0 { return None; } let a: K = k[k.len() - 1].clone(); m.remove(&a); return Some(a); }",
}
MERGED = ("fn NAME(a: &Vec<T>, b: &Vec<T>) -> Vec<T> { let mut out: Vec<T> = Vec::new(); let mut i: usize = 0; let mut j: usize = 0; while i < a.len() || j < b.len() { "
          "if j >= b.len() { out.push(a[i].clone()); i += 1; } else if i >= a.len() { out.push(b[j].clone()); j += 1; } else if a[i] == b[j] { out.push(a[i].clone()); i += 1; j += 1; } "
          "else if a[i] < b[j] { out.push(a[i].clone()); i += 1; } else { out.push(b[j].clone()); j += 1; } } return out; }")
PARSE_FLOAT = f"""fn NAME(s: &str) -> RESULT {{
    let b: Vec<u8> = s.as_bytes().to_vec();
    if b.len() == 0 {{ return RESULT {{ um_ok: false, um_value: 0.0, um_error: "cannot parse float from empty string".to_string() }}; }}
    let mut i: usize = 0;
    let mut minus: bool = false;
    if b[0] == 43 || b[0] == 45 {{ minus = b[0] == 45; i = 1; }}
    let mut word: String = String::new();
    let mut digits: i64 = 0;
    let mut good: bool = true;
    let mut state: i64 = 0;
    let mut power: i64 = 0;
    while i < b.len() {{
        let mut k: i64 = b[i] as i64;
        if {_UPPER} {{ k += 32; }}
        word.push(k as u8 as char);
        if {_DIGIT} {{ if state == 2 {{ state = 3; }} if state == 3 {{ power += 1; }} else {{ digits += 1; }} }}
        else if k == 46 {{ if state != 0 {{ good = false; }} state = 1; }}
        else if k == 101 {{ if state > 1 {{ good = false; }} state = 2; }}
        else if k == 43 || k == 45 {{ if state != 2 || b[i - 1] as i64 == 43 || b[i - 1] as i64 == 45 {{ good = false; }} }}
        else {{ good = false; }}
        i += 1;
    }}
    if word == "inf" || word == "infinity" {{ if minus {{ return RESULT {{ um_ok: true, um_value: f64::NEG_INFINITY, um_error: String::new() }}; }} return RESULT {{ um_ok: true, um_value: f64::INFINITY, um_error: String::new() }}; }}
    if word == "nan" {{ return RESULT {{ um_ok: true, um_value: f64::NAN, um_error: String::new() }}; }}
    if !good || digits == 0 || state == 2 {{ return RESULT {{ um_ok: false, um_value: 0.0, um_error: "invalid float literal".to_string() }}; }}
    return RESULT {{ um_ok: true, um_value: um_float_of(s), um_error: String::new() }};
}}"""

# {[name or number]:[[fill]align][sign][#][0][width][.precision][how]}
SPEC = re.compile(r"(?P<what>[A-Za-z_]\w*|\d+)?(?::(?:(?P<fill>.)?(?P<align>[<>^]))?(?P<sign>\+)?(?P<alt>#)?(?P<zero>0(?!\$))?(?:(?P<wide>[A-Za-z_]\w*|\d+)\$|(?P<width>[1-9]\d*))?"
                  r"(?:\.(?:(?P<many>[A-Za-z_]\w*|\d+)\$|(?P<exact>\d+)|(?P<star>\*)))?(?P<how>[xXob?])?\s*)?", re.DOTALL)


def written_in(base: int, upper: bool, mark: str) -> str:
    """An integer in another base. A negative one shows the bits that it has."""
    letter = 55 if upper else 87
    return (f"fn NAME(x: WIDE) -> String {{ let mut n: WIDE = x; let mut out: String = String::new(); if n == 0 {{ out.push_str(\"0\"); }} "
            f"while n > 0 {{ let d: i64 = (n % {base}) as i64; n = n / {base}; let mut more: String = String::new(); if d < 10 {{ more.push((d + 48) as u8 as char); }} else {{ more.push((d + {letter}) as u8 as char); }} "
            f"more.push_str(&out); out = more; }} let mut whole: String = String::from(\"{mark}\"); whole.push_str(&out); return whole; }}")


PADDED = ("fn NAME(s: &str, width: usize, fill: &str, align: i64) -> String { let mut n: usize = 0; for c in s.chars() { n += 1; } if n >= width { return s.to_string(); } let gap: usize = width - n; let mut before: usize = 0; "
          "if align == 1 { before = gap; } if align == 2 { before = gap / 2; } let mut out: String = String::new(); let mut i: usize = 0; while i < before { out.push_str(fill); i += 1; } out.push_str(s); "
          "while i < gap { out.push_str(fill); i += 1; } return out; }")
ZEROED = ("fn NAME(s: &str, width: usize, mark: usize) -> String { let mut head: String = String::new(); let mut rest: String = s.to_string(); if rest.starts_with(\"-\") || rest.starts_with(\"+\") { head = rest[..1].to_string(); rest = rest[1..].to_string(); } "
          "if mark > 0 { head.push_str(&rest[..2]); rest = rest[2..].to_string(); } let mut out: String = head.to_string(); let mut n: usize = head.len() + rest.len(); while n < width { out.push_str(\"0\"); n += 1; } out.push_str(&rest); return out; }")
SIGNED = "fn NAME(s: &str) -> String { if s.starts_with(\"-\") { return s.to_string(); } let mut out: String = String::from(\"+\"); out.push_str(s); return out; }"
SHORT = "fn NAME(s: &str, n: usize) -> String { let mut out: String = String::new(); let mut k: usize = 0; for c in s.chars() { if k < n { out.push(c); } k += 1; } return out; }"
