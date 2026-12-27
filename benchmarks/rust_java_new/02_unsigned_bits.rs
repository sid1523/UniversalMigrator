fn mix_u32(a: u32, b: u32) -> u32 {
    let x = a.wrapping_add(b.rotate_left(7));
    let y = x ^ b.swap_bytes();
    y.wrapping_mul(0x9E37_79B1u32).rotate_right(13)
}

fn mix_u64(a: u64, b: u64) -> u64 {
    let x = a.wrapping_add(b.rotate_left(17));
    let y = x ^ b.swap_bytes();
    y.wrapping_mul(0x9E37_79B9_7F4A_7C15u64).rotate_right(29)
}

fn main() {
    let big_u32: u32 = 0xF000_0005;
    let two: u32 = 2;
    println!("u32_div {} {} {} {}", big_u32 / two, big_u32 % 7, big_u32 >> 4, big_u32 > 100);
    println!("u32_bits {} {} {} {}", big_u32.leading_zeros(), big_u32.trailing_zeros(), big_u32.count_ones(), big_u32.count_zeros());
    println!("u32_ones {} {} {}", big_u32.leading_ones(), big_u32.trailing_ones(), big_u32.swap_bytes());
    println!("u32_mix {}", mix_u32(0x1234_5678, 0xDEAD_BEEF));

    let big_u64: u64 = 0xFFFF_FFFF_0000_0009;
    let three: u64 = 3;
    println!("u64_div {} {} {} {}", big_u64 / three, big_u64 % 9, big_u64 >> 8, big_u64 > 10);
    println!("u64_bits {} {} {} {}", big_u64.leading_zeros(), big_u64.trailing_zeros(), big_u64.count_ones(), big_u64.swap_bytes());
    println!("u64_rot {} {}", big_u64.rotate_left(5), big_u64.rotate_right(5));
    println!("u64_mix {}", mix_u64(0x0123_4567_89AB_CDEF, 0xFEDC_BA98_7654_3210));

    let b: u8 = 0b1010_0000;
    println!("u8_bits {} {} {} {}", b.leading_zeros(), b.trailing_zeros(), b.count_ones(), b.rotate_left(3));
    println!("u8_rrot {} {}", b.rotate_right(2), b.leading_ones());

    let w: u16 = 0x0F00;
    println!("u16_bits {} {} {} {}", w.leading_zeros(), w.trailing_zeros(), w.count_ones(), w.swap_bytes());

    let sz: usize = 64;
    println!("pow2 {} {} {} {}", sz.is_power_of_two(), (13u32).next_power_of_two(), (0u32).leading_zeros(), (0u64).trailing_zeros());
}
