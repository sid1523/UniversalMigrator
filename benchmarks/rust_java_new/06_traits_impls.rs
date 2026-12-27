use std::fmt;

trait Shape {
    fn area(&self) -> f64;
    fn perimeter(&self) -> f64;
}

struct Rect {
    w: f64,
    h: f64,
}

impl Rect {
    fn new(w: f64, h: f64) -> Rect {
        Rect { w, h }
    }

    fn scale(&mut self, k: f64) {
        self.w *= k;
        self.h *= k;
    }
}

impl Shape for Rect {
    fn area(&self) -> f64 {
        self.w * self.h
    }

    fn perimeter(&self) -> f64 {
        2.0 * (self.w + self.h)
    }
}

impl fmt::Display for Rect {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "Rect({}x{})", self.w, self.h)
    }
}

struct Circle {
    r: f64,
}

impl Circle {
    fn new(r: f64) -> Circle {
        Circle { r }
    }
}

impl Shape for Circle {
    fn area(&self) -> f64 {
        3.14159 * self.r * self.r
    }

    fn perimeter(&self) -> f64 {
        2.0 * 3.14159 * self.r
    }
}

fn main() {
    let mut r = Rect::new(3.0, 4.0);
    println!("{} {:.2} {:.2}", r, r.area(), r.perimeter());
    r.scale(2.0);
    println!("{} {:.2} {:.2}", r, r.area(), r.perimeter());

    let c = Circle::new(5.0);
    println!("{:.2} {:.2}", c.area(), c.perimeter());
}
