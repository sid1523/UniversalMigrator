const v = [0, -0, 1, -1, 2.5, -2.5, 3, 7, -7, 2147483647, -2147483648, 2147483648, 4294967295, 1e21, NaN, Infinity, -Infinity, "3", "x", "", true, false, null, undefined, 10n, [2], { valueOf() { return 4; } }];
const s = (x) => Object.is(x, -0) ? "-0" : typeof x === "bigint" ? x + "n" : String(x);
const f = [(a, b) => a + b, (a, b) => a - b, (a, b) => a * b, (a, b) => a / b, (a, b) => a % b, (a, b) => a & b, (a, b) => a | b, (a, b) => a ^ b, (a, b) => a << b, (a, b) => a >>> b,
  (a, b) => a < b, (a, b) => a <= b, (a, b) => a > b, (a, b) => a >= b, (a, b) => a === b, (a, b) => a !== b, (a, b) => a == b, (a, b) => { let c = a; c++; return c; }, (a, b) => { let c = a; c--; return c; }, (a, b) => a ? 1 : 2, (a, b) => !b];
f.forEach((g, i) => { for (const a of v) { let line = i + ":"; for (const b of v) { let r; try { r = s(g(a, b)); } catch (e) { r = e.name; } line += r + ","; } console.log(line); } });
