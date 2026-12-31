fn sum_sq(n: i64) -> i64 {
    let mut s: i64 = 0;
    let mut i: i64 = 1;
    while i <= n { s += i * i; i += 1; }
    s
}
fn main() {
    println!("{}", sum_sq(20));
}
