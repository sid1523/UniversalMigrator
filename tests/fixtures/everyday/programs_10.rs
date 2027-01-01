fn biggest<T: PartialOrd + Copy>(v: &[T]) -> T { let mut m = v[0]; for &x in v { if x > m { m = x; } } m } 
fn t0() {
     println!("{} {}", biggest(&[1, 5, 2]), biggest(&[1.5, 0.5]));
}
fn swap2<A, B>(p: (A, B)) -> (B, A) { let (a, b) = p; (b, a) } 
fn t1() {
     println!("{:?}", swap2((1, "x")));
}
fn show<T: std::fmt::Display>(x: T) -> String { format!("<{}>", x) } 
fn t2() {
     println!("{} {} {}", show(1), show("a"), show(2.5));
}
fn largest<T: Ord + Clone>(v: &Vec<T>) -> Option<T> { let mut best: Option<T> = None; for x in v { match &best { Some(b) => { if x > b { best = Some(x.clone()); } } None => { best = Some(x.clone()); } } } best } 
fn t3() {
     let v = vec!["b".to_string(), "c".to_string(), "a".to_string()]; println!("{:?} {:?}", largest(&v), largest(&vec![3, 9, 4]));
}
fn total<T: Copy + std::ops::Add<Output = T>>(a: T, b: T) -> T { a + b } 
fn t4() {
     let a: i32 = 5; let b: u8 = 7; println!("{} {} {}", total(a, 6), total(b, 8), total(0.5, 0.25));
}
struct Stack<T> { items: Vec<T> } impl<T: Clone> Stack<T> { fn new() -> Self { Stack { items: Vec::new() } } fn push(&mut self, x: T) { self.items.push(x); } fn pop(&mut self) -> Option<T> { self.items.pop() } fn len(&self) -> usize { self.items.len() } fn is_empty(&self) -> bool { self.items.is_empty() } fn peek(&self) -> Option<&T> { self.items.last() } } 
fn t5() {
     let mut s: Stack<i32> = Stack::new(); s.push(3); s.push(4); println!("{:?} {:?} {} {}", s.peek().cloned(), s.pop(), s.len(), s.is_empty());
}
#[derive(Debug, Clone, PartialEq)] struct Pair<A, B> { a: A, b: B } impl<A: Clone, B: Clone> Pair<A, B> { fn of(a: A, b: B) -> Pair<A, B> { Pair { a, b } } fn left(&self) -> A { self.a.clone() } } 
fn t6() {
     let p: Pair<i32, String> = Pair::of(1, "z".to_string()); println!("{:?} {} {}", p, p.left(), p.b);
}
fn count_if<T, F: Fn(&T) -> bool>(v: &[T], f: F) -> usize { let mut n = 0; for x in v { if f(x) { n += 1; } } n } 
fn t7() {
     println!("{}", count_if(&[1, 2, 3], |x| *x > 1));
}
fn apply(f: impl Fn(i32) -> i32, x: i32) -> i32 { f(x) } 
fn t8() {
     println!("{}", apply(|x| x * 2, 4));
}

fn t9() {
    let a: i32 = -5; let b: u64 = 40; let c: u8 = 200; println!("{} {} {} {} {} {}", a.count_ones(), b.count_ones(), c.count_ones(), a.leading_zeros(), b.trailing_zeros(), c.leading_zeros()); println!("{} {} {}", b.rotate_left(60), (7u32).rotate_right(2), (0x12345678u32).swap_bytes());
}

fn t10() {
    println!("{} {} {:.3} {}", 2.0f64.powi(10), 1.5f64.powi(3), 2.0f64.powi(-3), (-2.0f64).powi(3));
}

fn t11() {
    let t = (1, "a", 2.5); let (a, b, c) = t; println!("{} {} {}", a, b, c); let (a, b) = (b, a); println!("{} {}", a, b);
}
fn apply2<F>(f: F, n: i32) -> i32 where F: Fn(i32, i32) -> i32 { let mut t = 0; for i in 0..n { t = f(t, i); } t } 
fn t12() {
     let k = 3; println!("{} {}", apply2(|a, b| a + b * k, 5), apply2(|a, b| if b > 1 { a + 1 } else { a }, 5));
}
fn dbl(x: i32) -> i32 { x * 2 } fn twice(f: fn(i32) -> i32, x: i32) -> i32 { f(f(x)) } fn thrice(f: &dyn Fn(i32) -> i32, x: i32) -> i32 { f(f(f(x))) } 
fn t13() {
     println!("{} {}", twice(dbl, 3), thrice(&|x| x + 1, 3));
}
fn map_all<T, U, F: Fn(&T) -> U>(v: &[T], f: F) -> Vec<U> { let mut out = Vec::new(); for x in v { out.push(f(x)); } out } 
fn t14() {
     let v: Vec<i32> = vec![1, 2, 3]; println!("{:?}", map_all::<i32, i32, _>(&v, |x| x * x));
}
struct Evens { at: u32 } impl Iterator for Evens { type Item = u32; fn next(&mut self) -> Option<u32> { if self.at > 8 { return None; } self.at += 2; Some(self.at - 2) } } 
fn t15() {
     let g = Evens { at: 2 }; for x in g { if x == 4 { continue; } println!("{}", x); } let mut e = Evens { at: 6 }; while let Some(x) = e.next() { println!("w {}", x); }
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
}
