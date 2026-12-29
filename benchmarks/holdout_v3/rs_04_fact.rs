fn fact(n: i64) -> i64 {
    let mut r: i64 = 1;
    let mut i: i64 = 2;
    while i <= n { r *= i; i += 1; }
    r
}
fn main() {
    println!("{}", fact(12));
}
