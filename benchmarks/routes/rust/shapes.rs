trait Shape {
    fn name(&self) -> &'static str;
    fn area(&self) -> i32;
}

struct Rect {
    w: i32,
    h: i32,
}

struct Square {
    side: i32,
}

impl Shape for Rect {
    fn name(&self) -> &'static str { "rect" }
    fn area(&self) -> i32 { self.w * self.h }
}

impl Shape for Square {
    fn name(&self) -> &'static str { "square" }
    fn area(&self) -> i32 { self.side * self.side }
}

fn main() {
    let shapes: Vec<Box<dyn Shape>> = vec![
        Box::new(Rect { w: 3, h: 4 }),
        Box::new(Square { side: 5 }),
        Box::new(Rect { w: 1, h: 9 }),
    ];
    for shape in &shapes {
        println!("{} {}", shape.name(), shape.area());
    }
    println!("largest {}", shapes.iter().map(|s| s.area()).max().unwrap());
}
