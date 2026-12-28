fn load_le64(data: &[u8], off: usize) -> u64 {
    let mut v: u64 = 0;
    for i in 0..8 {
        v |= (data[off + i] as u64) << (i * 8);
    }
    v
}

fn sipround(v0: &mut u64, v1: &mut u64, v2: &mut u64, v3: &mut u64) {
    *v0 = v0.wrapping_add(*v1);
    *v1 = v1.rotate_left(13);
    *v1 ^= *v0;
    *v0 = v0.rotate_left(32);

    *v2 = v2.wrapping_add(*v3);
    *v3 = v3.rotate_left(16);
    *v3 ^= *v2;

    *v0 = v0.wrapping_add(*v3);
    *v3 = v3.rotate_left(21);
    *v3 ^= *v0;

    *v2 = v2.wrapping_add(*v1);
    *v1 = v1.rotate_left(17);
    *v1 ^= *v2;
    *v2 = v2.rotate_left(32);
}

fn siphash24(k0: u64, k1: u64, msg: &[u8]) -> u64 {
    let mut v0: u64 = 0x736f6d6570736575u64 ^ k0;
    let mut v1: u64 = 0x646f72616e646f6du64 ^ k1;
    let mut v2: u64 = 0x6c7967656e657261u64 ^ k0;
    let mut v3: u64 = 0x7465646279746573u64 ^ k1;

    let nblocks = msg.len() / 8;
    for i in 0..nblocks {
        let m = load_le64(msg, i * 8);
        v3 ^= m;
        sipround(&mut v0, &mut v1, &mut v2, &mut v3);
        sipround(&mut v0, &mut v1, &mut v2, &mut v3);
        v0 ^= m;
    }

    let mut last: u64 = (msg.len() as u64) << 56;
    let rem = msg.len() & 7;
    let base = nblocks * 8;
    for i in 0..rem {
        last |= (msg[base + i] as u64) << (i * 8);
    }
    v3 ^= last;
    sipround(&mut v0, &mut v1, &mut v2, &mut v3);
    sipround(&mut v0, &mut v1, &mut v2, &mut v3);
    v0 ^= last;

    v2 ^= 0xff;
    sipround(&mut v0, &mut v1, &mut v2, &mut v3);
    sipround(&mut v0, &mut v1, &mut v2, &mut v3);
    sipround(&mut v0, &mut v1, &mut v2, &mut v3);
    sipround(&mut v0, &mut v1, &mut v2, &mut v3);
    v0 ^ v1 ^ v2 ^ v3
}

fn main() {
    let k0: u64 = 0x0706050403020100u64;
    let k1: u64 = 0x0f0e0d0c0b0a0908u64;
    let mut buf = [0u8; 15];
    for i in 0..15 {
        buf[i] = i as u8;
    }
    let h0 = siphash24(k0, k1, &[]);
    let h15 = siphash24(k0, k1, &buf);
    println!("sip0={:016x} sip15={:016x}", h0, h15);
}
