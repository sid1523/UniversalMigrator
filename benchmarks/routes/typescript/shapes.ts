interface Shape {
  name(): string;
  area(): number;
}

class Rect implements Shape {
  constructor(protected w: number, protected h: number) {}
  name(): string { return "rect"; }
  area(): number { return this.w * this.h; }
}

class Square extends Rect {
  constructor(side: number) { super(side, side); }
  name(): string { return "square"; }
}

const shapes: Shape[] = [new Rect(3, 4), new Square(5), new Rect(1, 9)];
for (const shape of shapes) {
  console.log(`${shape.name()} ${shape.area()}`);
}
console.log("largest", Math.max(...shapes.map((s) => s.area())));
