fn safe_div(a: i64, b: i64) -> Result<i64, String> {
    if b == 0 {
        return Err(String::from("division by zero"));
    }
    Ok(a / b)
}

fn parse_pos(s: &str) -> Result<i64, String> {
    let v = match s.trim().parse::<i64>() {
        Ok(n) => n,
        Err(_) => return Err(format!("not a number: {}", s)),
    };
    if v <= 0 {
        return Err(format!("not positive: {}", v));
    }
    Ok(v)
}

fn ratio(num_s: &str, den_s: &str) -> Result<i64, String> {
    let a = parse_pos(num_s)?;
    let b = parse_pos(den_s)?;
    let q = safe_div(a, b)?;
    Ok(q)
}

fn find_first_even(xs: &[i64]) -> Option<i64> {
    for &x in xs {
        if x % 2 == 0 {
            return Some(x);
        }
    }
    None
}

fn main() -> Result<(), String> {
    for (a, b) in [(" 20 ", "4"), ("10", "0"), ("abc", "2"), ("15", "-3")] {
        match ratio(a, b) {
            Ok(v) => println!("ok {}", v),
            Err(e) => println!("err {}", e),
        }
    }
    let r1 = ratio("42", "6")?;
    println!("r1 {}", r1);
    println!("ok_check {} {}", ratio("9", "3").is_ok(), ratio("9", "x").is_err());

    let evens = vec![1i64, 3, 5, 8, 9];
    let odds = vec![1i64, 3, 5];
    let f1: Option<i64> = find_first_even(&evens);
    let f2: Option<i64> = find_first_even(&odds);
    println!("opt {} {} {} {}", f1.is_some(), f1.unwrap(), f2.is_none(), f2.unwrap_or(-99));
    if let Some(v) = f1 {
        println!("iflet {}", v * 2);
    }
    let opt_msg = match f2 {
        Some(v) => format!("found {}", v),
        None => String::from("missing"),
    };
    println!("{}", opt_msg);
    Ok(())
}
