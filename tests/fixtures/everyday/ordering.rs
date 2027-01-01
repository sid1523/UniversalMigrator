#[derive(Clone)]
struct Job { id: i32, size: u64, rank: i32 }

fn arrange(jobs: &mut Vec<Job>) {
    jobs.sort_by_key(|j| (j.rank, j.size));
}

fn kind(b: u8) -> i32 {
    match b {
        b'a' => 1,
        b'b' | b'c' => 2,
        b'0'..=b'9' => 3,
        b'\n' => 4,
        _ => 0,
    }
}

fn main() {
    let mut jobs: Vec<Job> = Vec::new();
    let mut seed: u64 = 12345;
    for i in 0..200 {
        seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
        jobs.push(Job { id: i, size: (seed >> 60) & 3, rank: ((seed >> 50) & 7) as i32 - 4 });
    }
    arrange(&mut jobs);
    let mut mix: u64 = 7;
    for j in jobs.iter() {
        mix = mix.wrapping_mul(31).wrapping_add(j.id as u64);
        if j.id % 40 == 0 { println!("{} {} {}", j.id, j.size, j.rank); }
    }
    println!("{:x} {:016X} {:x} {:5x}|", mix, mix, 0u64, 255u64);
    let mut v: Vec<i32> = vec![5, -3, 9, 0, -3, 7, 1];
    v.sort_by_key(|&x| -x);
    for x in v.iter() { println!("{}", x); }
    let mut none: Vec<i32> = Vec::new();
    none.sort_by_key(|&x| x);
    println!("{}", none.len());
    let big: u64 = 18446744073709551615;
    println!("{:x} {:X}", big, big - 15);
    let text = b"ab0\n?c";
    let mut total = 0;
    for i in 0..text.len() { total = total * 10 + kind(text[i]); }
    println!("{} {}", total, text.is_empty());
}
