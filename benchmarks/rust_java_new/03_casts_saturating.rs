fn show_float_casts(v: f64) {
    println!(
        "{} {} {} {} {}",
        v as i32,
        v as u32,
        v as u8,
        v as i64,
        v as u64
    );
}

fn main() {
    let neg: i32 = -5;
    println!("int_as_u {} {} {}", neg as u8, neg as u16, neg as u32);
    println!("int_as_u64 {}", neg as u64);

    let big: i32 = 300;
    println!("trunc {} {} {}", big as u8, big as i8, (129u8) as i8);

    let high_u8: u8 = 255;
    let high_u16: u16 = 65535;
    let high_u32: u32 = 0xFFFF_FFFF;
    println!("widen {} {} {}", high_u8 as i32, high_u16 as i32, high_u32 as i64);
    println!("reinterp {} {}", high_u32 as i32, (0x8000_0000u32) as i32);

    let flag_t = true;
    let flag_f = false;
    println!("bool_cast {} {} {}", flag_t as i32, flag_f as u64, ('A' as u32));
    println!("char_cast {} {}", 'z' as u8, (66u8) as char);

    show_float_casts(3.9);
    show_float_casts(-10.5);
    show_float_casts(1e30);
    show_float_casts(-1e30);
    show_float_casts(f64::NAN);
    show_float_casts(f64::INFINITY);
    show_float_casts(f64::NEG_INFINITY);

    let max_u64: u64 = u64::MAX;
    let as_f: f64 = max_u64 as f64;
    println!("roundtrip {} {}", as_f as u64, as_f as i64);
}
