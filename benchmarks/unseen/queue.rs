struct Ring { data: Vec<i32>, head: usize, len: usize }

impl Ring {
    fn new(cap: usize) -> Self { Ring { data: vec![0; cap], head: 0, len: 0 } }
    fn push(&mut self, v: i32) -> bool {
        if self.len == self.data.len() { return false; }
        let at = (self.head + self.len) % self.data.len();
        self.data[at] = v;
        self.len += 1;
        true
    }
    fn pop(&mut self) -> Option<i32> {
        if self.len == 0 { return None; }
        let v = self.data[self.head];
        self.head = (self.head + 1) % self.data.len();
        self.len -= 1;
        Some(v)
    }
}

fn main() {
    let mut r = Ring::new(3);
    for i in 1..=4 { println!("{} {}", i * 10, r.push(i * 10)); }
    println!("{:?}", r.pop());
    r.push(99);
    let mut sum = 0;
    while let Some(v) = r.pop() { sum += v; print!("{} ", v); }
    println!("= {}", sum);
    let names = vec!["x", "yy", "zzz"];
    for (i, n) in names.iter().enumerate() { println!("{}:{:>4}:{}", i, n, n.len()); }
}
