struct Item { v: i32, next: Option<Box<Item>> }
struct List { head: Option<Box<Item>>, len: usize }
impl List {
    fn new() -> Self { List { head: None, len: 0 } }
    fn push(&mut self, v: i32) { let old = self.head.take(); self.head = Some(Box::new(Item { v, next: old })); self.len += 1; }
    fn pop(&mut self) -> Option<i32> {
        match self.head.take() { None => None, Some(n) => { self.head = n.next; self.len -= 1; Some(n.v) } }
    }
    fn sum(&self) -> i32 { let mut t = 0; let mut at = &self.head; while let Some(n) = at { t += n.v; at = &n.next; } t }
    fn reverse(&mut self) {
        let mut prev: Option<Box<Item>> = None;
        let mut at = self.head.take();
        while let Some(mut n) = at { at = n.next.take(); n.next = prev; prev = Some(n); }
        self.head = prev;
    }
}
fn main() {
    let mut l = List::new();
    for i in 1..=4 { l.push(i * i); }
    println!("{} {}", l.sum(), l.len);
    println!("{:?}", l.pop());
    l.reverse();
    while let Some(x) = l.pop() { print!("{} ", x); }
    println!("{:?}", l.pop());
}
