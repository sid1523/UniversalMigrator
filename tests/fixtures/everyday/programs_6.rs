
fn t0() {
    let mut v = vec![1, 2, 3]; v.truncate(2); println!("{:?}", v);
}

fn t1() {
    let mut v = vec![1, 2, 3]; v.insert(1, 9); println!("{:?}", v);
}

fn t2() {
    let mut v = vec![1, 2, 3]; let x = v.remove(1); println!("{:?} {}", v, x);
}

fn t3() {
    let mut v = vec![1, 2, 3]; v.swap(0, 2); println!("{:?}", v);
}

fn t4() {
    let mut v = vec![1, 1, 3]; v.dedup(); println!("{:?}", v);
}

fn t5() {
    let mut v = vec![1, 2, 3]; v.extend(vec![4, 5]); println!("{:?}", v);
}

fn t6() {
    let mut v = vec![1, 2, 3]; v.extend_from_slice(&[4, 5]); println!("{:?}", v);
}

fn t7() {
    let mut v = vec![1, 2, 3]; let mut w = vec![4]; v.append(&mut w); println!("{:?} {}", v, w.len());
}

fn t8() {
    let mut v = vec![1, 2, 3]; v.retain(|x| x % 2 == 1); println!("{:?}", v);
}

fn t9() {
    let v = vec![1, 2, 3]; for x in v.iter().rev() { println!("{}", x); }
}

fn t10() {
    let v = vec![1, 2, 3]; let w: Vec<i32> = v.iter().rev().cloned().collect(); println!("{:?}", w);
}

fn t11() {
    let v = vec![1, 2, 3]; println!("{:?}", v.iter().position(|&x| x == 2));
}

fn t12() {
    let v = vec![1, 2, 3]; if let Some(i) = v.iter().position(|x| *x == 2) { println!("{}", i); }
}

fn t13() {
    let v = vec![1, 2, 3]; println!("{:?} {:?}", v.iter().max(), v.iter().min());
}

fn t14() {
    let v = vec![1, 2, 3]; let m = v.iter().max().unwrap(); println!("{}", m);
}

fn t15() {
    let v = vec![1, 2, 3]; let m = *v.iter().min().unwrap(); println!("{}", m);
}

fn t16() {
    let v = vec![1, 2, 3]; println!("{:?} {:?}", v.first(), v.last());
}

fn t17() {
    let v = vec![1, 2, 3]; println!("{:?}", v.get(7));
}

fn t18() {
    let v = vec![1, 2, 3]; let s: i32 = v.iter().filter(|x| **x > 1).map(|x| x * 2).sum(); println!("{}", s);
}

fn t19() {
    let v = vec![1, 2, 3]; let p: i32 = v.iter().product(); println!("{}", p);
}

fn t20() {
    let v = vec![1, 2, 3]; println!("{}", v.iter().sum::<i32>());
}

fn t21() {
    let v = vec![1, 2, 3, 4]; for w in v.windows(2) { println!("{}", w[1] - w[0]); }
}

fn t22() {
    let a = vec![1, 2]; let b = vec![3, 4]; for (x, y) in a.iter().zip(b.iter()) { println!("{}", x * y); }
}

fn t23() {
    let a = vec![1, 2]; let b = vec![3, 4]; let d: i32 = a.iter().zip(&b).map(|(x, y)| x * y).sum(); println!("{}", d);
}

fn t24() {
    let v: Vec<i32> = (1..=5).collect(); println!("{:?}", v);
}

fn t25() {
    let v: Vec<i32> = (1..6).map(|x| x * x).collect(); println!("{:?}", v);
}

fn t26() {
    let v: Vec<i32> = (0..10).step_by(3).collect(); println!("{:?}", v);
}

fn t27() {
    let s: u64 = (1..=5u64).product(); println!("{}", s);
}

fn t28() {
    let v = vec![5, 6, 7]; for x in v.iter().skip(1) { println!("{}", x); }
}

fn t29() {
    let v = vec![5, 6, 7]; for x in v.iter().take(2) { println!("{}", x); }
}

fn t30() {
    let v = vec![5, 6, 7]; let w: Vec<String> = v.iter().map(|x| x.to_string()).collect(); println!("{}", w.join(","));
}

fn t31() {
    let v = vec!["a", "b"]; println!("{}", v.concat());
}

fn t32() {
    let v = vec![vec![1], vec![2, 3]]; let f: Vec<i32> = v.into_iter().flatten().collect(); println!("{:?}", f);
}

fn t33() {
    let v = vec![1, 2, 3]; println!("{:?}", v.binary_search(&2));
}

fn t34() {
    let v = vec![1, 2, 3]; println!("{:?}", v.iter().find(|x| **x > 1));
}

fn t35() {
    let mut v = vec![1, 2, 3]; let d: Vec<i32> = v.drain(..2).collect(); println!("{:?} {:?}", v, d);
}

fn t36() {
    let mut v: Vec<i32> = Vec::with_capacity(4); v.resize(3, 7); println!("{:?}", v);
}

fn t37() {
    let mut v = vec![1, 2, 3]; v.rotate_left(1); println!("{:?}", v);
}

fn t38() {
    let mut v = vec![1, 2, 3]; for x in v.iter_mut() { *x *= 2; } println!("{:?}", v);
}

fn t39() {
    let mut v = vec![1, 2, 3]; for (i, x) in v.iter_mut().enumerate() { *x += i as i32; } println!("{:?}", v);
}

fn t40() {
    let v = vec![3, 1, 2]; let mut s = v.clone(); s.sort_by(|a, b| b.cmp(a)); println!("{:?}", s);
}

fn t41() {
    let words = vec!["bb", "a", "ccc"]; let l = words.iter().max_by_key(|w| w.len()).unwrap(); println!("{}", l);
}

fn t42() {
    let words = vec!["bb", "a", "ccc"]; let l = words.iter().map(|w| w.len()).max().unwrap_or(0); println!("{}", l);
}

fn t43() {
    let mut v = vec![1, 2, 3]; while let Some(x) = v.pop() { println!("{}", x); }
}

fn t44() {
    let v: Vec<f64> = vec![1.5, 2.5]; let m = v.iter().sum::<f64>() / v.len() as f64; println!("{:.3}", m);
}

fn t45() {
    let v = vec![1.5, 0.5]; let m = v.iter().cloned().fold(f64::NEG_INFINITY, f64::max); println!("{:.1}", m);
}

fn t46() {
    let v = [1, 2, 3]; println!("{} {}", v.len(), v.contains(&2));
}

fn t47() {
    let mut g = vec![vec![0; 3]; 2]; g[1][2] = 5; println!("{:?}", g);
}

fn t48() {
    let mut g = [[0i32; 3]; 2]; g[1][2] = 5; println!("{:?}", g);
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
