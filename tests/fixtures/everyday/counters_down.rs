fn cnt(n: u32) -> u32 { let mut t = 0; for i in (0..n).rev() { t = t * 2 + i; } t }
fn main() {
    println!("{} {} {}", cnt(0), cnt(1), cnt(9));
    let mut s = 0u64; for i in 0..=255u8 { s += i as u64; } println!("{}", s);
    for i in (250..=255u8).rev() { print!("{} ", i); } println!();
    for i in (0..=3u16).rev() { print!("{} ", i.wrapping_sub(1)); } println!();
    let v = vec![1, 2, 3]; for i in (0..v.len()).rev() { print!("{} ", v[i]); } println!();
    let n: u64 = 4; for i in (1..n).rev() { for j in (0..i).rev() { if j == 1 { continue; } print!("{}{} ", i, j); } } println!();
    for i in (0..3u32).rev() { if i == 0 { break; } println!("{}", i - 1); }
}
