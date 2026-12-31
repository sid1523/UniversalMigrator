var xs = [0, -0, 1, -1, 0.1, 0.2 + 0.1, 1e21, 1e-7, 123456789012345680000, 5e-324, 1.7976931348623157e308, NaN, Infinity, -Infinity, 4294967296, 2147483648, -2147483649, 9007199254740993, 0.000001, 1e300 * 10, 100, 1.5, 2.5, -1.5, 1/3];
xs.forEach(function (x) {
  console.log(String(x), x | 0, x >>> 0, x >> 1, x << 31, ~x, Object.is(x, -0), Math.round(x), Math.trunc(x), Math.sign(x), Math.fround(x), Math.clz32(x));
  try { console.log(x.toFixed(2), x.toExponential(3), x.toPrecision(4), x.toString(2).slice(0, 60), x.toString(36).slice(0, 14)); } catch (e) { console.log(e.name, e.message); }
});
console.log(5 % 3, -5 % 3, 5 % -3, 5.5 % 2, -0 % 1, 1 % 0, 5 % Infinity, 1e308 % 3);
console.log(1 << 32, 1 << 33, 1 >>> 33, -1 >>> 0, -1 >>> 31, -8 >> 1, 2 ** 31 | 0, 2 ** 53 + 1, (-8) ** (1 / 3), 2 ** -1074, 0 ** 0, 1 ** NaN);
console.log(parseInt("0x1f"), parseInt("12px"), parseInt("z", 36), parseInt(""), parseInt("-0"), parseFloat("1e3x"), parseFloat(".5."), Number(""), Number(" 12 "), Number("0b101"), Number("0o17"), Number("1_0"), Number("Infinity"), +[], +{}, +"1e1000", Number(null), Number(undefined));
console.log((25).toString(2), (255).toString(16), (0.5).toString(2), (-255).toString(36), (1e21).toString(7).slice(0, 12), (0.1).toString(3).slice(0, 20));
console.log(0.1 * 3, 1.005 * 1000, 4.35 * 100, 1.1 + 2.2, 1e16 + 1, 123456.789e3, 0.1 + 0.7, 1.0000000000000002, 9.95.toFixed(1), 1.45.toFixed(1), (1000000000000000128).toString(), (1000000000000000128).toFixed(0), (0).toFixed(2), (-1.5).toFixed(0), (2.5).toFixed(0), 1e-10.toFixed(2));
["sqrt", "ceil", "floor", "abs"].forEach(function (f) { console.log(f, [0, -0, 0.5, 1, -1, 2.5, 10, NaN, -Infinity].map(function (v) { var r = Math[f](v); return isFinite(r) ? r.toPrecision(12) : r; }).join(" ")); });
console.log(Math.max(), Math.min(), Math.max(1, "3", 2), Math.max(NaN, 1), Math.hypot(3, 4), Math.atan2(-0, -1), Math.imul(0xffffffff, 5), Math.imul(123456789, 987654321));
console.log(10n ** 30n, -7n / 2n, -7n % 2n, 5n - 8n, 1n << 100n, -5n >> 1n, 123456789123456789n * 987654321987654321n, BigInt("0xff"), BigInt.asIntN(8, 255n), BigInt.asUintN(8, -1n), 2n > 1, 1n == 1, typeof 1n, (255n).toString(16), 0n ? 1 : 2);
console.log(6n & 3n, 6n | 1n, 6n ^ 3n, ~6n, -6n & 5n, -1n & 0xffffffffffffffffffffn, -(1n << 90n) | 12345678901234567890n, -65536n ^ 65535n, -(1n<<64n) & -1n, 0n & -5n, (1n<<200n) ^ -(1n<<199n));
try { 1n + 1; } catch (e) { console.log(e.name, e.message); }
try { 1n / 0n; } catch (e) { console.log(e.name, e.message); }
console.log(Number.MAX_SAFE_INTEGER, Number.EPSILON, Number.MIN_VALUE, Number.isInteger(5.0), Number.isSafeInteger(2 ** 53));
console.log((1234567.891).toLocaleString("en-US"), (0).toLocaleString());
var i8 = new Int8Array([127, 128, 255, -129, 1.9, NaN]), u8c = new Uint8ClampedArray([300, -5, 1.5, 2.5, NaN]), f32 = new Float32Array([0.1, 1e40, 16777217]), u32 = new Uint32Array([-1, 2 ** 32]);
console.log(Array.from(i8), Array.from(u8c), Array.from(f32), Array.from(u32));
