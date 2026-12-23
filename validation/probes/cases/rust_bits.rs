fn main() { let a: u8 = 250; let b: u8 = 10; println!("{} {} {}", a.wrapping_add(b), b.wrapping_sub(a), b.trailing_zeros()); let c: u32 = 4000000000; let d = c; println!("{}", d.wrapping_add(c)); }
