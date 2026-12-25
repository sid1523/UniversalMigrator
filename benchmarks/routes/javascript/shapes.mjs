class Shape {
  name() { return "shape"; }
  area() { throw new Error("not implemented"); }
}

class Rect extends Shape {
  constructor(w, h) {
    super();
    this.w = w;
    this.h = h;
  }
  name() { return "rect"; }
  area() { return this.w * this.h; }
}

class Square extends Rect {
  constructor(side) { super(side, side); }
  name() { return "square"; }
}

const shapes = [new Rect(3, 4), new Square(5), new Rect(1, 9)];
for (const shape of shapes) {
  console.log(`${shape.name()} ${shape.area()}`);
}
console.log("largest", Math.max(...shapes.map((s) => s.area())));
