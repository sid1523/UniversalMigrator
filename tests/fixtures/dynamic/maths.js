const names = ["sin", "cos", "tan", "asin", "acos", "atan", "sinh", "cosh", "tanh", "asinh", "acosh", "atanh", "exp", "expm1", "log", "log2", "log10", "log1p", "cbrt"];
const inputs = [0, -0, 1, -1, 0.5, 1e-9, 5e-324, 1e22, 1e300, 709.7, -745, Infinity, NaN];
for (let i = 1; i < 40; i++) inputs.push(i / 7, -i * 1.37, i * 1e5 + 0.1, 1 / i, 1 + i / 1000);
function mix(h, s) { for (let i = 0; i < s.length; i++) h = (Math.imul(h, 31) + s.charCodeAt(i)) | 0; return h; }
for (const n of names) { let h = 0; for (const x of inputs) h = mix(h, String(Math[n](x)) + (Object.is(Math[n](x), -0) ? "-" : "")); console.log(n, h); }
let p = 0; for (const x of inputs) for (const y of [0.5, -1, 2, 3, -2.5, 1 / 3, 17, Infinity, 1e10]) p = mix(p, String(x ** y) + Math.pow(-x, y) + Math.atan2(x, y));
console.log("pow", p);
