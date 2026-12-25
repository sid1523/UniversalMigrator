fn primes(limit: usize) -> Vec<usize> {
    let mut composite = vec![false; limit + 1];
    let mut found = Vec::new();
    for n in 2..=limit {
        if composite[n] {
            continue;
        }
        found.push(n);
        for m in (n * n..=limit).step_by(n) {
            composite[m] = true;
        }
    }
    found
}

fn gcd(a: i32, b: i32) -> i32 {
    if b == 0 { a } else { gcd(b, a % b) }
}

fn multiply(a: &[Vec<i32>], b: &[Vec<i32>]) -> Vec<Vec<i32>> {
    let mut out = vec![vec![0; b[0].len()]; a.len()];
    for i in 0..a.len() {
        for j in 0..b[0].len() {
            for k in 0..b.len() {
                out[i][j] += a[i][k] * b[k][j];
            }
        }
    }
    out
}

fn main() {
    println!("{:?}", primes(40));
    println!("{} {} {}", gcd(84, 36), -7 / 2, -7 % 3);
    let hash = "hello".bytes().fold(2166136261u32, |h, b| (h ^ b as u32).wrapping_mul(16777619));
    println!("{:08x}", hash);
    for row in multiply(&[vec![1, 2], vec![3, 4]], &[vec![5, 6], vec![7, 8]]) {
        println!("{} {}", row[0], row[1]);
    }
}
