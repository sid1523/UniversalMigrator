use std::collections::{HashMap, HashSet, VecDeque};

fn t0() {
    let mut m: HashMap<&str, i32> = HashMap::new(); m.insert("a", 1); println!("{:?} {:?}", m.get("a"), m.get("b"));
}

fn t1() {
    let mut m: HashMap<&str, i32> = HashMap::new(); m.insert("a", 1); if let Some(v) = m.get_mut("a") { *v += 1; } println!("{}", m["a"]);
}

fn t2() {
    let mut m: HashMap<&str, i32> = HashMap::new(); m.insert("a", 1); println!("{:?}", m.remove("a"));
}

fn t3() {
    let mut m: HashMap<&str, i32> = HashMap::new(); let old = m.insert("a", 1); println!("{:?}", old);
}

fn t4() {
    let m: HashMap<i32, i32> = (0..3).map(|i| (i, i * i)).collect(); println!("{}", m[&2]);
}

fn t5() {
    let m: HashMap<&str, i32> = HashMap::from([("a", 1), ("b", 2)]); println!("{} {}", m["a"], m.len());
}

fn t6() {
    let m: HashMap<String, i32> = vec![("a".to_string(), 1)].into_iter().collect(); println!("{}", m.len());
}

fn t7() {
    let mut s: HashSet<i32> = HashSet::new(); println!("{} {} {}", s.insert(1), s.insert(1), s.len());
}

fn t8() {
    let mut s: HashSet<String> = HashSet::new(); s.insert("a".to_string()); println!("{} {}", s.contains("a"), s.remove("a"));
}

fn t9() {
    let s: HashSet<i32> = vec![1, 2, 2].into_iter().collect(); println!("{}", s.len());
}

fn t10() {
    let mut q: VecDeque<i32> = VecDeque::new(); q.push_back(1); q.push_front(0); println!("{:?} {:?}", q.pop_front(), q.len());
}

fn t11() {
    let mut q: VecDeque<i32> = VecDeque::new(); q.push_back(1); while let Some(x) = q.pop_front() { if x < 3 { q.push_back(x + 1); } println!("{}", x); }
}

fn t12() {
    let mut seen: HashSet<(i32, i32)> = HashSet::new(); seen.insert((1, 2)); println!("{}", seen.contains(&(1, 2)));
}

fn t13() {
    let mut m: HashMap<(i32, i32), i32> = HashMap::new(); m.insert((1, 2), 3); println!("{:?}", m.get(&(1, 2)));
}

fn t14() {
    let mut m: HashMap<char, usize> = HashMap::new(); for c in "abca".chars() { *m.entry(c).or_insert(0) += 1; } println!("{}", m[&'a']);
}

fn t15() {
    let mut m: HashMap<String, i32> = HashMap::new(); m.insert("a".to_string(), 1); m.retain(|_, v| *v > 1); println!("{}", m.is_empty());
}

fn t16() {
    let s = "hello world"; println!("{}", s.chars().rev().collect::<String>());
}

fn t17() {
    let s = "hello"; println!("{:?} {:?}", s.chars().next(), s.chars().nth(1));
}

fn t18() {
    let s = "a,b,c"; let p: Vec<&str> = s.split(',').collect(); println!("{:?}", p);
}

fn t19() {
    let s = "a b\nc"; for l in s.lines() { println!("{}", l); }
}

fn t20() {
    let s = "abc"; for (i, c) in s.chars().enumerate() { println!("{} {}", i, c); }
}

fn t21() {
    let s = "abc"; let b = s.as_bytes(); println!("{} {}", b[0], b.len());
}

fn t22() {
    let s = String::from("abc"); println!("{} {}", &s[0..2], &s[1..]);
}

fn t23() {
    let x = 3.14159; println!("{:.2} {:8.3} {}", x, x, x);
}

fn t24() {
    let s = "  hi "; println!("[{}] [{}] [{}]", s.trim(), s.trim_start(), s.trim_end());
}

fn t25() {
    let s = "abc"; println!("{:?} {:?}", s.strip_prefix("a"), s.strip_suffix("x"));
}

fn t26() {
    let s = "Hello"; println!("{} {} {}", s.to_uppercase(), s.to_lowercase(), s.replace("l", "L"));
}

fn t27() {
    let n: i32 = "42".parse().unwrap(); println!("{}", n);
}

fn t28() {
    let n = "x".parse::<i32>(); println!("{}", n.is_err());
}

fn t29() {
    let s: String = vec!["a", "b"].iter().map(|x| x.to_uppercase()).collect::<Vec<_>>().join("+"); println!("{}", s);
}

fn t30() {
    let w = "the cat"; let c: String = w.split(' ').map(|p| p.chars().next().unwrap()).collect(); println!("{}", c);
}
fn main() {
    println!("#0"); t0();
    println!("#1"); t1();
    println!("#2"); t2();
    println!("#3"); t3();
    println!("#4"); t4();
    println!("#5"); t5();
    println!("#6"); t6();
    println!("#7"); t7();
    println!("#8"); t8();
    println!("#9"); t9();
    println!("#10"); t10();
    println!("#11"); t11();
    println!("#12"); t12();
    println!("#13"); t13();
    println!("#14"); t14();
    println!("#15"); t15();
    println!("#16"); t16();
    println!("#17"); t17();
    println!("#18"); t18();
    println!("#19"); t19();
    println!("#20"); t20();
    println!("#21"); t21();
    println!("#22"); t22();
    println!("#23"); t23();
    println!("#24"); t24();
    println!("#25"); t25();
    println!("#26"); t26();
    println!("#27"); t27();
    println!("#28"); t28();
    println!("#29"); t29();
    println!("#30"); t30();
}
