function* ids(n: number) { try { for (let i = 0; i < n; i++) yield i * i; } finally { console.log("closed"); } }
console.log([...ids(3)]); for (const x of ids(9)) { if (x > 3) break; console.log(x); }
const g = ids(1); console.log(g.next(), g.next(), g.next());
function* echo(): Generator<string, void, string> { let got = yield "first"; while (true) { got = yield got + "!"; if (got === "end") return; } }
const e = echo(); console.log(e.next("ignored").value, e.next("a").value, e.next("b").value, e.next("end").done);
class Tree { constructor(public v: number, public l?: Tree, public r?: Tree) {} *[Symbol.iterator](): Generator<number> { if (this.l) yield* this.l; yield this.v; if (this.r) yield* this.r; } *twice() { yield this.v; yield this.v * 2; } }
console.log(Array.from(new Tree(2, new Tree(1), new Tree(3)))); let s = 0; for (const v of new Tree(5, new Tree(4))) s += v; console.log(s, [...new Tree(7).twice()]);
const take = function* <T>(it: Iterable<T>, n: number) { let k = 0; for (const x of it) { if (k++ >= n) return; yield x; } }; console.log([...take([1, 2, 3, 4], 2)], new Set(take("hello", 4)).size); const [a, b] = ids(5); console.log(a, b); function* none() {} console.log([...none()], g); class Q { x = 1; name = "q"; } console.log(new Q(), [new Q()]);
const [m1, m2] = new Map([["k", 1], ["j", 2]]); console.log(m1, m2); const [s1, ...s2] = new Set([1, 2, 3]); console.log(s1, s2); const [c1, , c3] = "héy"; console.log(c1, c3); let x1 = 1, x2 = 2; [x1, x2] = [x2, x1]; console.log(x1, x2);
