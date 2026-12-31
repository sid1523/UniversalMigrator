"use strict";
class A { #p = 1; static n = 0; constructor(x) { this.x = x; A.n++; } get p() { return this.#p; } set p(v) { this.#p = v * 2; } static make() { return new this(7); } toString() { return "A" + this.x; } }
class B extends A { constructor() { super(3); this.y = super.toString(); } get p() { return super.p + 100; } set p(v) { super.p = v; } *[Symbol.iterator]() { yield 1; yield* [2, 3]; return 4; } }
var b = new B(); b.p = 5; console.log(String(b), b.y, b.p, [...b], A.n, B.make() instanceof B, Object.keys(b), b);
console.log([3, 1, 10, 2].sort(), [3, 1, 10, 2].sort((a, b) => a - b), [5, undefined, 1, , 3].sort(), ["b", "a", "C"].sort());
var many = []; for (let i = 0; i < 2000; i++) many.push({ k: (i * 7919) % 13, i }); many.sort((a, b) => a.k - b.k); console.log(many.every((v, i) => !i || many[i - 1].k < v.k || (many[i - 1].k === v.k && many[i - 1].i < v.i)));
console.log([1, [2, [3, [4]]]].flat(Infinity), [1, 2, 3].reduceRight((a, x) => a + "-" + x), [1, 2, 3, 4, 5].copyWithin(0, 3), [1, 2, 3].indexOf(NaN), [NaN].includes(NaN), Array(3), [, 1], [1, 2, 3].fill(0, 1), Array.from({ length: 3 }, (_, i) => i * i), [3, 4].entries().next());
var a = [1, 2, 3]; a[5] = 6; a.length = 4; a.foo = "bar"; delete a[0]; console.log(a, a.length, 0 in a, Object.keys(a)); a.splice(1, 1, "x", "y"); console.log(a, a.shift(), a.unshift(9), a.pop());
var m = new Map([[NaN, 1], [0, 2], ["0", 3], [a, 4]]); m.set(-0, 5); for (const [k, v] of m) { if (v === 5) { m.delete("0"); m.set("new", 6); } console.log(k === a ? "arr" : k, v); } console.log(m.size, new Set([1, 1, 2]), new Map([[{ a: 1 }, new Set(["x"])]]), m.get(0));
var o = Object.freeze({ a: 1 }); try { o.a = 2; } catch (e) { console.log(e.name); } try { undefined.x; } catch (e) { console.log(e.name + ": " + e.message); } try { null.f(); } catch (e) { console.log(e.name, e.message); } try { let q = 1; q(); } catch (e) { console.log(e.name); }
var order = {}; order.z = 1; order[10] = 1; order[2] = 1; order.a = 1; order["-1"] = 1; console.log(Object.entries(order), JSON.stringify(order)); for (var k in Object.create(order, { own: { value: 1, enumerable: true } })) console.log(k);
var p = new Proxy({}, { get: (t, k) => typeof k === "string" ? "<" + k + ">" : undefined, has: () => true, ownKeys: () => ["q"], getOwnPropertyDescriptor: () => ({ value: 1, enumerable: true, configurable: true }) }); console.log(p.hello, "zz" in p, Object.keys(p));
var { x, ...rest } = { x: 1, y: 2, z: 3 }, [q, , w = 9, ...r] = [1, 2, undefined, 4, 5]; console.log(x, rest, q, w, r);
function* g() { try { const got = yield 1; console.log("got", got); yield 2; } finally { console.log("cleanup"); } } var it = g(); console.log(it.next(), it.next("v"), it.return(8), it.next());
label: for (var i = 0; i < 3; i++) for (var j = 0; j < 3; j++) { if (j === 1) continue label; if (i === 2) break label; console.log(i, j); }
console.log(typeof null, typeof undefined, typeof (() => 1), [] + {}, [] == false, null == 0, null >= 0, "b" + "a" + +"a" + "a", [2] * [3], "5" - 2, "5" + 2, true + 1, [1, 2] + [3], void 0 ?? "d", 0 || null, a?.b?.c);
console.log({ a: { b: { c: { d: 1 } } }, f() {}, [Symbol("s")]: 1, "k-y": "it's", u: undefined, n: null, d: new Date(86400000), r: /x/g, e: [[[[1]]]], long: Array.from({ length: 120 }, (_, i) => i) });
console.log(new Error("boom").message, [1.0, -0, "a\nb"], [undefined, null], [[]], {}, "%s is %d and %i %j %%", "a", 1);
console.log("%s is %d and %i %j%%", "a", "4.5", 4.9, { a: 1 });
var c = {}; c.self = c; console.log(c);
console.log(new Date(Date.UTC(2024, 1, 29, 12, 30, 5, 7)).toISOString(), new Date("2024-02-30").getTime(), new Date(NaN).getTime(), Date.parse("2020-01-01T00:00:00Z"));
