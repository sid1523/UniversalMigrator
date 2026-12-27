fn checked_step(x: i32, y: i32) -> i32 {
    x + y
}

fn main() {
    let a: i32 = 10;
    let b: i32 = 20;
    assert!(a < b);
    assert_eq!(checked_step(a, b), 30);
    assert_ne!(checked_step(a, b), 31);
    println!("before_shadow {}", a);
    {
        let a: i32 = 99;
        assert_eq!(a, 99);
        println!("inner_shadow {}", a);
    }
    println!("after_shadow {}", a);

    let nums = vec![2i32, 4, 6];
    let mut total = 0;
    for n in &nums {
        total += n;
    }
    assert_eq!(total, 12);
    println!("ok_total {}", total);

    let limit: i32 = i32::MAX;
    let _boom = checked_step(limit, 1);
    println!("unreachable");
}
