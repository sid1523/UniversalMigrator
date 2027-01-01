use std::collections::{HashSet, BinaryHeap};

fn t0() {
    let a: HashSet<i32> = [1, 2].into_iter().collect(); let b: HashSet<i32> = [2, 1, 4].into_iter().collect(); println!("{} {} {}", a.is_subset(&b), a.is_superset(&b), a.is_disjoint(&b));
}

fn t1() {
    let mut h: BinaryHeap<i32> = BinaryHeap::new(); h.push(2); h.push(5); h.push(3); println!("{:?} {} {:?}", h.pop(), h.len(), h.peek());
}

fn t2() {
    let mut h = BinaryHeap::new(); h.push(std::cmp::Reverse((3, 1))); h.push(std::cmp::Reverse((1, 7))); if let Some(std::cmp::Reverse((d, n))) = h.pop() { println!("{} {}", d, n); }
}

fn t3() {
    let mut h = BinaryHeap::from(vec![4, 9, 1]); while let Some(x) = h.pop() { print!("{} ", x); } println!("{}", h.is_empty());
}

fn t4() {
    use std::cmp::Reverse; let mut h: BinaryHeap<Reverse<i32>> = BinaryHeap::new(); h.push(Reverse(5)); h.push(Reverse(2)); while let Some(Reverse(x)) = h.pop() { println!("{}", x); }
}
#[derive(Debug, PartialEq, Eq, PartialOrd, Ord, Clone, Copy)] struct Sx13 { cost: u32, at: usize } 
fn t5() {
     let mut h = BinaryHeap::new(); h.push(Sx13 { cost: 3, at: 1 }); h.push(Sx13 { cost: 9, at: 0 }); println!("{:?}", h.pop().unwrap());
}
#[derive(PartialEq, Eq)] struct Sx14 { cost: u32, at: usize } impl Ord for Sx14 { fn cmp(&self, o: &Self) -> std::cmp::Ordering { o.cost.cmp(&self.cost).then_with(|| self.at.cmp(&o.at)) } } impl PartialOrd for Sx14 { fn partial_cmp(&self, o: &Self) -> Option<std::cmp::Ordering> { Some(self.cmp(o)) } } 
fn t6() {
     let mut h = BinaryHeap::new(); h.push(Sx14 { cost: 3, at: 1 }); h.push(Sx14 { cost: 9, at: 0 }); while let Some(Sx14 { cost, at }) = h.pop() { println!("{} {}", cost, at); }
}
struct Px15 { x: i32 } impl std::fmt::Display for Px15 { fn fmt(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result { write!(f, "<{}>", self.x) } } 
fn t7() {
     let p = Px15 { x: 3 }; println!("{} {}", p, p.to_string());
}
struct Px16 { x: i32 } impl std::ops::Add for Px16 { type Output = Px16; fn add(self, o: Px16) -> Px16 { Px16 { x: self.x + o.x } } } 
fn t8() {
     let p = Px16 { x: 3 } + Px16 { x: 4 }; println!("{}", p.x);
}
fn bigx18<T: PartialOrd + Copy>(v: &[T]) -> T { let mut m = v[0]; for &x in v { if x > m { m = x; } } m } 
fn t9() {
     println!("{} {}", bigx18(&[1, 5, 2]), bigx18(&[1.5, 0.5]));
}
struct Stx19<T> { v: Vec<T> } impl<T> Stx19<T> { fn new() -> Self { Stx19 { v: Vec::new() } } fn put(&mut self, x: T) { self.v.push(x); } fn n(&self) -> usize { self.v.len() } } 
fn t10() {
     let mut s: Stx19<i32> = Stx19::new(); s.put(4); println!("{}", s.n());
}
enum Ex20 { A(i32), B { x: i32, y: i32 }, C } 
fn t11() {
     for e in [Ex20::A(1), Ex20::B { x: 2, y: 3 }, Ex20::C] { let n = match e { Ex20::A(n) => n, Ex20::B { x, y } => x * y, Ex20::C => 0 }; println!("{}", n); }
}
#[derive(Debug, Clone, PartialEq)] enum Tx21 { Num(f64), Op(char), End } 
fn t12() {
     let v = vec![Tx21::Num(1.5), Tx21::Op('+'), Tx21::End]; println!("{:?} {}", v, v[1] == Tx21::Op('+'));
}
#[derive(Debug)] enum Erx22 { Bad(String), Neg } fn fx22(x: i32) -> Result<i32, Erx22> { if x < 0 { return Err(Erx22::Neg); } if x > 9 { return Err(Erx22::Bad(format!("big {}", x))); } Ok(x) } 
fn t13() {
     for x in [1, -1, 10] { match fx22(x) { Ok(n) => println!("{}", n), Err(e) => println!("{:?}", e) } }
}
fn fx23(x: i32) -> Result<i32, String> { if x < 0 { Err("neg".to_string()) } else { Ok(x * 2) } } fn gx23(x: i32) -> Result<i32, String> { let y = fx23(x)?; Ok(y + 1) } 
fn t14() {
     println!("{:?} {:?}", gx23(1), gx23(-1)); println!("{}", gx23(-1).unwrap_or(0));
}
fn fx24(x: i32) -> Option<i32> { if x > 0 { Some(x) } else { None } } fn gx24(x: i32) -> Option<i32> { let y = fx24(x)?; Some(y + 1) } 
fn t15() {
     println!("{:?} {:?}", gx24(1), gx24(-1));
}
struct Nx25 { v: i32, next: Option<Box<Nx25>> } 
fn t16() {
     let l = Nx25 { v: 1, next: Some(Box::new(Nx25 { v: 2, next: None })) }; let mut s = 0; let mut at = Some(&l); while let Some(n) = at { s += n.v; at = n.next.as_deref(); } println!("{}", s);
}
struct Cx26 { n: i32 } impl Iterator for Cx26 { type Item = i32; fn next(&mut self) -> Option<i32> { if self.n < 3 { self.n += 1; Some(self.n) } else { None } } } 
fn t17() {
     let c = Cx26 { n: 0 }; for x in c { println!("{}", x); }
}

fn t18() {
    let g = vec![vec![1, 2], vec![3, 4]]; let t: i32 = g.iter().map(|r| r.iter().sum::<i32>()).sum(); println!("{} {:?}", t, g);
}

fn t19() {
    let mut g = vec![vec![0; 3]; 2]; g[1][2] = 5; for r in &g { println!("{}", r.iter().map(|x| x.to_string()).collect::<Vec<_>>().join(" ")); }
}

fn t20() {
    let mut a = [[0i32; 3]; 3]; for i in 0..3 { for j in 0..3 { a[i][j] = (i * j) as i32; } } println!("{:?}", a);
}

fn t21() {
    let x = 5; let s = match x { 1 | 2 => "low", 3..=5 => "mid", n if n > 100 => "huge", _ => "hi" }; println!("{}", s);
}

fn t22() {
    let t = (1, "a", 2.5); let (a, b, c) = t; println!("{} {} {}", a, b, c);
}

fn t23() {
    let x: i32 = 7; println!("{} {} {} {}", x.pow(3), x.abs(), (-7i32).rem_euclid(3), (-7i32) / 2); println!("{:?} {:?}", x.checked_add(i32::MAX), x.checked_sub(1)); println!("{} {}", x.wrapping_add(i32::MAX), x.saturating_add(i32::MAX));
}

fn t24() {
    let x = 2.0f64; println!("{} {:.3} {} {} {}", x.sqrt().floor(), x.powi(10), x.max(3.0), x.powf(0.5) as i32, (2.7f64).round()); println!("{}", (10.0f64).ln() > 2.0);
}

fn t25() {
    let x = 10u32; println!("{} {} {} {}", x.count_ones(), x.leading_zeros(), x.trailing_zeros(), x.is_power_of_two()); println!("{} {}", u32::MAX, i64::MIN);
}

fn t26() {
    'o: for i in 0..5 { for j in 0..5 { if i * j == 6 { println!("{} {}", i, j); break 'o; } } }
}

fn t27() {
    let v = loop { break 7; }; println!("{}", v); let y = if v > 3 { "a" } else { "b" }; println!("{}", y);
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
}
