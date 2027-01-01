
fn t0() {
    let s = "abc".to_string(); let b = s.into_bytes(); println!("{} {}", b[2], b.len());
}

fn t1() {
    let s = "a=b=c"; println!("{:?} {:?}", s.split_once('='), s.rsplit_once('='));
}

fn t2() {
    let s = "abc"; let t: u32 = s.bytes().map(|b| b as u32).sum(); println!("{}", t);
}

fn t3() {
    let s = "abc"; for (i, b) in s.bytes().enumerate() { println!("{} {}", i, b); }
}

fn t4() {
    let mut c = [0; 26]; for b in "hello".bytes() { c[(b - b'a') as usize] += 1; } println!("{} {}", c[7], c[11]);
}

fn t5() {
    let mut b: Vec<u8> = vec![3, 1, 2]; b.sort(); println!("{:?} {}", b, b.len());
}

fn t6() {
    let b: Vec<u8> = vec![3, 1, 2]; println!("{:?} {:?} {:?}", b.iter().max(), b.first(), b.get(7));
}

fn t7() {
    let v = vec![1, 3, 5, 7]; println!("{:?} {:?}", v.binary_search(&5), v.binary_search(&4));
}

fn t8() {
    let v = vec![1, 3, 5, 7]; println!("{}", v.partition_point(|&x| x < 4));
}

fn t9() {
    let mut v = vec![1, 2, 3, 4]; let w: Vec<i32> = v.drain(..).collect(); println!("{:?} {}", w, v.len());
}

fn t10() {
    let mut v = vec![1, 2, 3, 4]; let w: Vec<i32> = v.drain(1..3).collect(); println!("{:?} {:?}", w, v);
}

fn t11() {
    let mut v = vec![1, 2, 3, 4]; for x in v.drain(..2) { println!("{}", x); } println!("{:?}", v);
}

fn t12() {
    let v = vec![1.5, 0.5, 2.5]; let m = v.iter().cloned().fold(f64::NEG_INFINITY, f64::max); println!("{}", m);
}

fn t13() {
    let v: Vec<f64> = vec![1.5, 0.5, 2.5]; let m = v.iter().fold(0.0, |a, b| a + b); println!("{:.2}", m / v.len() as f64);
}

fn t14() {
    let mut v: Vec<f64> = vec![1.5, 0.5, 2.5]; v.sort_by(|a, b| a.partial_cmp(b).unwrap()); println!("{:?}", v);
}

fn t15() {
    let v = vec![3, 1, 2]; let m = v.iter().map(|x| { let y = x * 2; y + 1 }).collect::<Vec<i32>>(); println!("{:?}", m);
}

fn t16() {
    let k = 3; let add = |x: i32| x + k; println!("{} {}", add(1), add(2));
}

fn t17() {
    let add = |a: i32, b: i32| -> i32 { let c = a + b; c * 2 }; println!("{}", add(1, 2));
}

fn t18() {
    let n: i32 = "x".parse().unwrap_or(-1); let m: i32 = "12".parse::<i32>().unwrap_or(0); println!("{} {}", n, m);
}

fn t19() {
    let n: Result<i32, _> = "12".parse::<i32>(); if let Ok(k) = n { println!("{}", k); }
}

fn t20() {
    let n = "12a".parse::<i32>(); println!("{} {}", n.is_ok(), n.is_err());
}

fn t21() {
    let n = "12".parse::<i32>().ok(); println!("{:?}", n);
}

fn t22() {
    let v: Vec<i32> = "1 2 3".split(' ').map(|s| s.parse().unwrap()).collect(); println!("{:?}", v);
}

fn t23() {
    let v: Vec<i32> = "1 2 3".split_whitespace().map(|s| s.parse::<i32>().unwrap()).collect(); println!("{:?}", v);
}

fn t24() {
    match "7".parse::<u8>() { Ok(n) => println!("{}", n), Err(e) => println!("bad {}", e) }
}

fn t25() {
    match "700".parse::<u8>() { Ok(n) => println!("{}", n), Err(e) => println!("bad {}", e) }
}

fn t26() {
    let x: f64 = "2.5".parse().unwrap(); println!("{:.1} {}", x, x);
}

fn t27() {
    let x = "2.50e3".parse::<f64>().unwrap_or(0.0); println!("{}", x);
}

fn t28() {
    let c = 'a'; println!("{} {} {} {}", c.is_alphabetic(), c.to_ascii_uppercase(), c as u32, (b'a' + 2) as char);
}

fn t29() {
    let c = '7'; println!("{:?} {}", c.to_digit(10), c.is_numeric());
}

fn t30() {
    let c = '7'; let d = c.to_digit(10).unwrap(); println!("{}", d * 2);
}

fn t31() {
    let d = std::char::from_digit(7, 10).unwrap(); println!("{}", d);
}

fn t32() {
    let c = char::from(98u8); println!("{} {}", c, ('a' as u8 + 3) as char);
}

fn t33() {
    let s: String = "abc".chars().map(|c| c.to_ascii_uppercase()).collect(); println!("{}", s);
}

fn t34() {
    let s: String = "abc".chars().map(|c| ((c as u8 - b'a' + 3) % 26 + b'a') as char).collect(); println!("{}", s);
}

fn t35() {
    let s: String = "Hello World".chars().filter(|c| c.is_uppercase()).collect(); println!("{}", s);
}

fn t36() {
    let s = "x"; let t = format!("{}-{:>5}|{:<5}|{:^5}|{:05}|{:+}", s, 1, 2, 3, 4, 5); println!("{}", t);
}

fn t37() {
    println!("{:>8.2}|{:<8.2}|{:^9}|{:*^9}|{:->6}", 3.14159, 2.5, "mid", "mid", 42);
}

fn t38() {
    let w = 7; println!("{:>w$}|{:>1$}|{:.*}", 5, 6, 2, 1.23456);
}

fn t39() {
    println!("{:x} {:X} {:#x} {:b} {:#b} {:o} {:08b} {:#010b}", 255, 255, 255, 5, 5, 8, 5, 5);
}

fn t40() {
    let x = 1e21; println!("{} {:?} {:?}", x, 1.0, 0.1 + 0.2);
}

fn t41() {
    let x = 1.0; let y = 2.5e-7; println!("{} {} {}", x, y, 1.0 / 3.0);
}

fn t42() {
    let mut s = String::from("abc"); let c = s.pop(); println!("{:?} {}", c, s);
}

fn t43() {
    let mut s = String::from("abc"); while let Some(c) = s.pop() { print!("{}", c); } println!();
}

fn t44() {
    let mut s = String::from("abcdef"); s.truncate(3); s.insert_str(1, "--"); let c = s.remove(0); println!("{} {}", c, s);
}

fn t45() {
    let mut s = String::from("abc"); s.clear(); println!("[{}] {}", s, s.is_empty()); s += "x"; s.push_str("yz"); println!("{}", s);
}

fn t46() {
    let s = "a,b,,c"; let v: Vec<&str> = s.split(',').collect(); println!("{} {:?}", v.len(), v); println!("{:?}", s.splitn(2, ',').collect::<Vec<_>>());
}

fn t47() {
    let s = "abc"; println!("{:?} {:?}", s.chars().nth(1), s.chars().last()); println!("{}", s.eq_ignore_ascii_case("ABC"));
}

fn t48() {
    let s = "  x y "; println!("[{}] [{}] [{}]", s.trim(), s.trim_start(), s.trim_end()); println!("{}", "xxabxx".trim_matches('x'));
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
    println!("#31"); t31();
    println!("#32"); t32();
    println!("#33"); t33();
    println!("#34"); t34();
    println!("#35"); t35();
    println!("#36"); t36();
    println!("#37"); t37();
    println!("#38"); t38();
    println!("#39"); t39();
    println!("#40"); t40();
    println!("#41"); t41();
    println!("#42"); t42();
    println!("#43"); t43();
    println!("#44"); t44();
    println!("#45"); t45();
    println!("#46"); t46();
    println!("#47"); t47();
    println!("#48"); t48();
}
