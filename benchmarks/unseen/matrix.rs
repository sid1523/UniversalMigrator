#[derive(Clone, Copy)]
struct M {
    a: [[i64; 2]; 2],
}

fn mul(x: &M, y: &M, m: i64) -> M {
    let mut r = M { a: [[0; 2]; 2] };
    for i in 0..2 {
        for j in 0..2 {
            for k in 0..2 {
                r.a[i][j] = (r.a[i][j] + x.a[i][k] * y.a[k][j]) % m;
            }
        }
    }
    r
}

fn fib(mut n: u64, m: i64) -> i64 {
    let mut r = M { a: [[1, 0], [0, 1]] };
    let mut b = M { a: [[1, 1], [1, 0]] };
    while n > 0 {
        if n & 1 == 1 {
            r = mul(&r, &b, m);
        }
        b = mul(&b, &b, m);
        n >>= 1;
    }
    r.a[0][1]
}

fn main() {
    for n in [1u64, 2, 10, 50, 90] {
        println!("{} {}", n, fib(n, 1_000_000_007));
    }
}
