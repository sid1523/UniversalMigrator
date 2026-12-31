fn main() {
    let nums = vec![1i64, 2, 3, 4, 5, 6, 7, 8];
    let threshold: i64 = 3;

    let sum_sq: i64 = nums.iter().filter(|x| **x > threshold).map(|x| x * x).sum();
    let cnt: usize = nums.iter().filter(|x| **x % 2 == 0).count();
    let doubled: Vec<i64> = nums.iter().map(|x| x * 2).collect();
    let folded: i64 = nums.iter().fold(10i64, |acc, x| acc + x);

    println!("sum_sq {} cnt {} folded {}", sum_sq, cnt, folded);
    println!("doubled {} {} {}", doubled.len(), doubled[0], doubled[7]);

    let has_big = nums.iter().any(|x| *x > 7);
    let all_pos = nums.iter().all(|x| *x > 0);
    let all_even = nums.iter().all(|x| *x % 2 == 0);
    println!("pred {} {} {}", has_big, all_pos, all_even);

    let mx = nums.iter().map(|x| x * 3).max().unwrap();
    let mn = nums.iter().map(|x| x + 5).min().unwrap();
    println!("extrema {} {}", mx, mn);

    let mut weighted: i64 = 0;
    for (i, v) in nums.iter().enumerate() {
        weighted += (i as i64) * v;
    }
    println!("weighted {}", weighted);

    let words = vec!["hi", "rust", "java"];
    let total_len: usize = words.iter().map(|w| w.len()).sum();
    println!("total_len {}", total_len);
}
