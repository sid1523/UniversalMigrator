use std::collections::HashMap;

fn main() {
    let mut nums = vec![5i64, 2, 9, 1, 5, 6];
    nums.push(3);
    nums.sort();
    nums.reverse();
    println!("vec {} {} {}", nums.len(), nums[0], nums[nums.len() - 1]);
    println!("contains {} {}", nums.contains(&5), nums.contains(&99));
    let mut popped: i64 = 0;
    if let Some(last) = nums.pop() {
        popped = last;
    }
    println!("popped {} len {}", popped, nums.len());

    let repeated = vec![7i32; 4];
    let mut rsum: i32 = 0;
    for x in &repeated {
        rsum += x;
    }
    println!("rep {} {}", repeated.len(), rsum);

    let mut text = String::from("  alpha, beta, alpha, gamma  ");
    let trimmed = text.trim().to_string();
    text.push_str("!");
    println!("str {} {} {}", trimmed.len(), trimmed.starts_with("alpha"), trimmed.ends_with("gamma"));
    println!("case {} {}", trimmed.to_uppercase(), trimmed.to_lowercase());
    println!("repl {}", trimmed.replace("alpha", "DELTA"));

    let mut counts: HashMap<String, i64> = HashMap::new();
    for word in trimmed.split(", ") {
        *counts.entry(word.to_string()).or_insert(0) += 1;
    }
    counts.insert(String::from("extra"), 10);
    println!("map_get {} {}", counts.get("alpha").copied().unwrap_or(0), counts.get("none").copied().unwrap_or(-1));
    println!("map_has {} {}", counts.contains_key("beta"), counts.contains_key("zeta"));
    counts.remove("extra");
    println!("map_len {} {}", counts.len(), counts["alpha"]);

    let mut total_count: i64 = 0;
    for v in counts.values() {
        total_count += v;
    }
    println!("total_count {}", total_count);
}
