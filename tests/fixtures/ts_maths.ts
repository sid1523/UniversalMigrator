const F: Array<(x: number) => number> = [Math.sin, Math.cos, Math.tan, Math.asin, Math.acos, Math.atan, Math.sinh, Math.cosh, Math.tanh, Math.asinh, Math.acosh, Math.atanh, Math.exp, Math.expm1, Math.log, Math.log2, Math.log10, Math.log1p, Math.cbrt];
const X = [0, -0, 1, -1, 0.5, 1e-9, 1e22, 1e300, 710.3, -745, Infinity, -Infinity, NaN];
for (const f of F) for (const x of X) console.log(f(x));
for (let i = 1; i < 60; i++) for (const f of F) console.log(f(i / 7.3), f(-i * 1.37));
for (const x of X) for (const y of X) console.log(Math.pow(x, y), x ** y, Math.atan2(x, y), Math.hypot(x, y));
let z = 1.1; z **= 7.3; console.log(z, Math.hypot(), Math.hypot(3, 4, 5.5), Math.LN2, Math.LN10, Math.LOG2E, Math.LOG10E, Math.SQRT2, Math.SQRT1_2, 2 ** 10);
