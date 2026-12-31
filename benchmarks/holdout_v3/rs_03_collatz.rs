fn collatz(mut n: i64) -> i64 {
    let mut s: i64 = 0;
    while n != 1 {
        if n % 2 == 0 { n /= 2; } else { n = 3 * n + 1; }
        s += 1;
    }
    s
}
fn main() {
    println!("{}", collatz(27));
}
