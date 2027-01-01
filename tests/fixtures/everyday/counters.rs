fn a(n: u32) -> u32 { let mut t = 0; for i in 0..n { t = i.wrapping_sub(3); } t }
fn b(n: u8) -> u8 { let mut t = 0u8; for i in 0..=n { t = t.wrapping_add(i * 1); } t }
fn c(n: i32) -> i32 { let mut t = 0; for i in 0..n { t = i.wrapping_mul(2000000000); } t }
fn d(v: &Vec<i32>) -> usize { let mut t = 0; for i in 0..v.len() { t = i.wrapping_sub(5); } t }
fn e() -> u64 { let mut t = 0; for i in 1..=6u64 { t = (i * i).wrapping_sub(99); } t }
fn f() -> u32 { let mut t = 0; for i in (0..6u32).rev() { t = i.wrapping_sub(2); } t }
struct S { n: u32 } impl S { fn g(&self) -> u32 { let mut t = 0; for i in 1..self.n { t = i.wrapping_sub(7); } t } }
fn main() { println!("{} {} {} {} {} {} {}", a(2), b(30), c(4), d(&vec![1, 2]), e(), f(), S { n: 3 }.g()); let m = 3u16; for i in 0..m { print!("{} ", i.wrapping_sub(1)); } let k = vec![1u32, 2]; for i in 0..k[1] { print!("{} ", i.wrapping_sub(1)); } println!(); for i in 0..5u32 { if i > 2 { println!("{}", i - 3); } } }
