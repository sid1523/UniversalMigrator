#[derive(Debug, Clone, PartialEq)]
struct Node { val: i32, left: Option<Box<Node>>, right: Option<Box<Node>> }
impl Node {
    fn new(v: i32) -> Self { Node { val: v, left: None, right: None } }
    fn insert(&mut self, v: i32) {
        if v < self.val {
            match self.left { Some(ref mut l) => l.insert(v), None => self.left = Some(Box::new(Node::new(v))) }
        } else {
            match &mut self.right { Some(r) => r.insert(v), None => self.right = Some(Box::new(Node::new(v))) }
        }
    }
    fn walk(&self, out: &mut Vec<i32>) {
        if let Some(l) = &self.left { l.walk(out); }
        out.push(self.val);
        if let Some(r) = &self.right { r.walk(out); }
    }
    fn height(&self) -> usize {
        let l = match &self.left { Some(n) => n.height(), None => 0 };
        let r = match &self.right { Some(n) => n.height(), None => 0 };
        1 + if l > r { l } else { r }
    }
}
fn main() {
    let mut n = Node::new(5);
    for x in [3, 8, 1, 4] { n.insert(x); }
    let mut o = vec![];
    n.walk(&mut o);
    println!("{:?} {}", o, n.height());
    let mut m = n.clone();
    println!("{}", m == n);
    m.insert(9);
    println!("{} {}", m == n, m.height());
    println!("{:?}", Node::new(2));
}
