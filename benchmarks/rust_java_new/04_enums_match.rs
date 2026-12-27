#[derive(Debug, Clone, PartialEq)]
enum Expr {
    Num(i64),
    Neg(i64),
    Add(i64, i64),
    Clamp { val: i64, lo: i64, hi: i64 },
    Zero,
}

impl Expr {
    fn eval(&self) -> i64 {
        match self {
            Expr::Zero => 0,
            Expr::Num(n) => *n,
            Expr::Neg(n) => -n,
            Expr::Add(a, b) => a + b,
            Expr::Clamp { val, lo, hi } => {
                if *val < *lo {
                    *lo
                } else if *val > *hi {
                    *hi
                } else {
                    *val
                }
            }
        }
    }

    fn tag(&self) -> &'static str {
        match self {
            Expr::Zero => "zero",
            Expr::Num(_) | Expr::Neg(_) => "unary",
            Expr::Add(_, _) => "add",
            Expr::Clamp { .. } => "clamp",
        }
    }
}

fn bucket(n: i32) -> i32 {
    match n {
        x if x < 0 => -1,
        0 => 0,
        1 | 2 => 10,
        3..=7 => 20,
        x if x % 2 == 0 => 30,
        _ => 40,
    }
}

fn main() {
    let items = vec![
        Expr::Zero,
        Expr::Num(42),
        Expr::Neg(9),
        Expr::Add(15, 27),
        Expr::Clamp { val: 99, lo: 0, hi: 50 },
        Expr::Clamp { val: -5, lo: 0, hi: 50 },
    ];
    for e in &items {
        println!("{} {}", e.tag(), e.eval());
    }
    let mut sum: i64 = 0;
    for e in &items {
        if let Expr::Clamp { val, .. } = e {
            sum += val;
        }
    }
    println!("clamp_sum {}", sum);
    for n in [-3, 0, 1, 2, 5, 8, 9] {
        println!("b {} {}", n, bucket(n));
    }
}
