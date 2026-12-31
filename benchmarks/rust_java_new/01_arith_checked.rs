fn compute_checked(a: i32, b: i32) -> i32 {
    let s = a.checked_add(b).unwrap_or(-1);
    let d = a.checked_sub(b).unwrap_or(-2);
    let p = a.checked_mul(b).unwrap_or(-3);
    let q = a.checked_div(b).unwrap_or(-4);
    s.wrapping_add(d).wrapping_add(p).wrapping_add(q)
}

fn main() {
    let a: i32 = 2_000_000_000;
    let b: i32 = 1_000_000_000;
    println!("wrap_i32 {} {} {}", a.wrapping_add(b), (-a).wrapping_sub(b), a.wrapping_mul(3));
    println!("sat_i32 {} {} {}", a.saturating_add(b), (-a).saturating_sub(b), a.saturating_mul(3));
    println!("chk_i32 {} {}", compute_checked(a, b), compute_checked(42, 6));

    let neg_min: i32 = i32::MIN;
    println!("min_ops {} {} {}", neg_min.wrapping_neg(), neg_min.saturating_neg(), neg_min.wrapping_abs());

    let x: i64 = 9_000_000_000_000_000_000;
    let y: i64 = 1_000_000_000_000_000_000;
    println!("wrap_i64 {} {}", x.wrapping_add(y), (-x).wrapping_sub(y));
    println!("sat_i64 {} {}", x.saturating_add(y), (-x).saturating_sub(y));
    println!("chk_i64 {} {}", x.checked_add(y).is_none(), (100i64).checked_mul(5).unwrap_or(0));

    let u: u8 = 250;
    let v: u8 = 10;
    println!("u8_wrap {} {} {}", u.wrapping_add(v), v.wrapping_sub(u), u.wrapping_mul(3));
    println!("u8_sat {} {} {}", u.saturating_add(v), v.saturating_sub(u), u.saturating_mul(3));
    println!("u8_chk {} {}", u.checked_add(v).is_none(), v.checked_sub(u).is_none());

    let d1: i32 = (-7i32).div_euclid(3);
    let r1: i32 = (-7i32).rem_euclid(3);
    let d2: i32 = (-7i32).div_euclid(-3);
    let r2: i32 = (-7i32).rem_euclid(-3);
    println!("euclid {} {} {} {}", d1, r1, d2, r2);
    println!("misc {} {} {} {}", (-5i32).abs_diff(3), (-9i32).signum(), (0i32).signum(), (7i32).signum());
    println!("pow {} {}", (3i32).pow(5), (10u8).saturating_pow(4));
}
