// lastIndex below zero counts as zero, and a function in a list keeps its text.
const re = /(?:^|[^\d])(\d)(?!\d)/g;
re.lastIndex = -1;
console.log(re.exec("a1 b2")[1], re.lastIndex);
const sticky = /b/y; sticky.lastIndex = -5; console.log(sticky.test("b"), sticky.lastIndex);
const list = [function () {
  return "1.2.3"
}, (a, b) => a + b, 7];
for (const x of list) console.log(`${x}`, typeof x === "function" ? [x(1, 2), Object.keys(x).length] : "");
class Point { constructor(x) { this.x = x; } }
class Deep extends Point { constructor() { super(4); this.y = 5; } }
try { Point(1); } catch (e) { console.log(e.name, e.message); }
console.log(new Point(2).x, JSON.stringify(new Deep()), Reflect.construct(Point, [3]).x);
class Bare { }
class Fields { a = 1; static made = 2; }
class Kid extends Bare { }
class KidFields extends Fields { b = 3; }
const Unnamed = class { constructor(a, b = 2) { this.sum = a + b; } };
for (const C of [Bare, Fields, Kid, KidFields, Deep, Unnamed]) {
  try { C(1); console.log("called"); } catch (e) { console.log(e instanceof TypeError, e.message); }
  try { C.call({}); console.log("called"); } catch (e) { console.log(e.message); }
  console.log(JSON.stringify(new C(1)), new C(1) instanceof C, C.name, C.length);
}
class MyError extends Error { constructor(m) { super(m); this.name = "MyError"; } }
try { throw new MyError("x"); } catch (e) { console.log(String(e), e instanceof MyError, e instanceof Error); }
let Later; Later = class { }; const held = { Inner: class { }, "two words": class extends Bare { } };
const own = class { static name = "mine"; }, called = class Called { };
console.log(Later.name, held.Inner.name, held["two words"].name, own.name, called.name, [class { }][0].name === "", new Later() instanceof Later);
