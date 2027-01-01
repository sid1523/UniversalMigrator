enum Tree { Leaf, Node(Box<Tree>, i32, Box<Tree>) }
impl Tree {
    fn insert(self, x: i32) -> Tree {
        match self {
            Tree::Leaf => Tree::Node(Box::new(Tree::Leaf), x, Box::new(Tree::Leaf)),
            Tree::Node(l, v, r) => if x < v { Tree::Node(Box::new(l.insert(x)), v, r) } else { Tree::Node(l, v, Box::new(r.insert(x))) }
        }
    }
    fn sum(&self) -> i32 { match self { Tree::Leaf => 0, Tree::Node(l, v, r) => l.sum() + v + r.sum() } }
}
#[derive(Debug, Clone)]
enum Expr { Num(i64), Add(Box<Expr>, Box<Expr>), Mul(Box<Expr>, Box<Expr>), Neg(Box<Expr>) }
fn eval(e: &Expr) -> i64 {
    match e {
        Expr::Num(n) => *n,
        Expr::Add(a, b) => eval(a) + eval(b),
        Expr::Mul(a, b) => eval(a) * eval(b),
        Expr::Neg(a) => -eval(a),
    }
}
fn main() {
    let mut t = Tree::Leaf;
    for x in [5, 2, 8, 1] { t = t.insert(x); }
    println!("{}", t.sum());
    let e = Expr::Add(Box::new(Expr::Num(2)), Box::new(Expr::Mul(Box::new(Expr::Num(3)), Box::new(Expr::Neg(Box::new(Expr::Num(4)))))));
    let f = e.clone();
    println!("{} {:?}", eval(&f), e);
}
