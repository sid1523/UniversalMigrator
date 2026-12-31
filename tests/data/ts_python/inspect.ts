try { throw new SyntaxError("s1"); } catch (e) { if (e instanceof Error) console.log(e.name + ": " + e.message); }
try { throw new RangeError("s2"); } catch (e) { console.log(e instanceof Error, e instanceof SyntaxError, String(e)); }
class My extends Error { constructor(m: string, public code: number) { super(m); this.name = "My"; } }
try { throw new My("s3", 4); } catch (e) { if (e instanceof My) console.log(e.name, e.message, e.code, e instanceof Error, `${e}`); }
console.log({ a: 1, b: "x" }, [{ c: [1, { d: "z" }] }], [["a", 1]], { "k-1": null, f: undefined, g: true });
console.log([undefined, null, NaN, -0, "q", { a: [1, { b: 2 }] }], new Map([["a", 1]]), new Set(["b"]), [], {}, [1.5, "it's"]);
const o: Record<string, unknown> = { x: 1, nested: { y: [1, 2], z: { w: { v: 1 } } } }; console.log(o); console.log("%s has %d", "a", 3);
