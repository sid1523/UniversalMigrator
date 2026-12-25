use std::collections::BTreeMap;

fn count_words(text: &str) -> BTreeMap<String, i32> {
    let mut counts = BTreeMap::new();
    for word in text.to_lowercase().split_whitespace() {
        let clean = word.trim_matches(|c: char| !c.is_alphabetic());
        if !clean.is_empty() {
            *counts.entry(clean.to_string()).or_insert(0) += 1;
        }
    }
    counts
}

fn main() {
    let counts = count_words("The quick fox. The lazy dog! A quick, quick end.");
    for (word, n) in &counts {
        println!("{}: {}", word, n);
    }
    println!("total {}", counts.values().sum::<i32>());
}
