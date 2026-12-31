function depth(n) { return n === 0 ? 0 : 1 + depth(n - 1); } console.log(depth(5000));
var inf = function () { return inf() + 1; }; try { inf(); } catch (e) { console.log(e instanceof RangeError, e.name, e.message); }
var t = 0; for (var i = 0; i < 3000000; i++) { var o = { a: i, b: [i, i + 1] }; t = (t + o.a + o.b[1]) % 1000003; } console.log(t);
var words = {}; for (i = 0; i < 100000; i++) { var k = "w" + (i * 31 % 5003); words[k] = (words[k] || 0) + 1; } console.log(Object.keys(words).length, words.w7);
var sieve = new Uint8Array(1000000), n = 0; for (i = 2; i < sieve.length; i++) if (!sieve[i]) { n++; for (var j = i * 2; j < sieve.length; j += i) sieve[j] = 1; } console.log(n);
