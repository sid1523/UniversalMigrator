// Digits come from the exact value of a double, and a half goes away from zero.
const values = [0, -0, 1, -1, 0.5, 1.5, 2.5, -2.5, 93.25, 80.25, 0.125, 0.375, 1.005, 1.255, 8.345, 10.235, -1.45, 0.05, 0.000001234, 123.456, 1234.5678, 9.995, 99.99, 0.99999, 1e21, 1.5e300, 5e-324, 123456789012345680000, NaN, Infinity, -Infinity, -0.4];
for (const v of values) {
  console.log([0, 1, 2, 3, 7, 20].map((d) => v.toFixed(d)).join(" "));
  console.log([1, 2, 3, 4, 7, 21].map((p) => v.toPrecision(p)).join(" "));
  console.log([0, 1, 2, 5, 20].map((d) => v.toExponential(d)).join(" "), v.toExponential(), v.toPrecision(), v.toFixed());
}
for (const bad of [() => (1).toFixed(101), () => (1).toFixed(-1), () => (1).toPrecision(0), () => (1).toExponential(101)]) {
  try { console.log(bad()); } catch (e) { console.log((e as Error).name, (e as Error).message); }
}
const texts = ["rust+lang & co", "a b/c?d=e&f#g", "é€😀", "-_.!~*'()", ";,/?:@&=+$#", "100%", ""];
for (const t of texts) {
  console.log(encodeURIComponent(t), encodeURI(t));
  console.log(decodeURIComponent(encodeURIComponent(t)) === t, decodeURI(encodeURI(t)) === t);
}
console.log(decodeURIComponent("rust%2Blang"), decodeURI("rust%2Blang%20%3f%c3%a9"), encodeURIComponent(42), encodeURIComponent(true));
for (const bad of ["%", "%E0%A4%A", "%zz", "%ff", "a%C3"]) {
  try { console.log(decodeURIComponent(bad)); } catch (e) { console.log(e instanceof URIError, (e as Error).name, (e as Error).message); }
}
console.log(["a b", "c&d"].map(encodeURIComponent).join("|"));
