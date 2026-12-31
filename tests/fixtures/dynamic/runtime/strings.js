var s = "héllo wörld 😀 ß é Ω Σς";
console.log("ΟΔΟΣ ΣΑΣ Σ ΑΣΑ ΪΫ".toLowerCase(), "οδός ϊ".length);
console.log(s, s.length, s.toUpperCase(), s.toLowerCase(), s.indexOf("😀"), s.charCodeAt(12), s.codePointAt(12), Array.from(s).length, [...s].reverse().join(""));
console.log(JSON.stringify("\u2028\u0000\u001f\"\\\/\ud800\t\n"), JSON.stringify({ a: [1, undefined, function () {}, null, NaN], b: undefined, c: new Date(0), d: { toJSON: function () { return "j"; } } }), JSON.stringify([1, { a: 2 }], null, 2), JSON.stringify({ b: 1, a: 2, 1: 3, 0: 4 }));
console.log(JSON.parse('{"a":[1,2,{"b":"\\u00e9\\n"}],"c":1e3}', function (k, v) { return typeof v === "number" ? v + 1 : v; }));
["{", "[1,]", "nul", '{"a" 1}', '"\n"', "01", ""].forEach(function (t) { try { JSON.parse(t); console.log("ok?"); } catch (e) { console.log(e.name); } });
console.log("a-b-c".split("-"), "abc".split(""), "a1b2".split(/\d/), "a1b2".split(/(\d)/), "aXbX".split("X", 1), "".split(","), "".split(""));
console.log("abc".replace("b", "[$&$`$'$$]"), "aaa".replaceAll("a", "b"), "John Smith".replace(/(\w+)\s(\w+)/, "$2, $1"), "abc".replace(/./g, function (m, i) { return m + i; }), "2020-01-02".replace(/(?<y>\d+)-(?<m>\d+)/, "$<m>/$<y>"));
console.log("x".padStart(5, "ab"), "x".padEnd(4, "ab") + "|", "  t \u00a0\ufeff".trim() + "|", "ab".repeat(3), "abc".at(-1), "abcdef".substring(4, 1), "abcdef".substr(-3, 2), "abcdef".slice(-3, -1), "abc".localeCompare("abd"), "a" < "B", "a" < "b", "\u{1F600}" > "\uffff");
console.log("aBc".match(/b/i), "abcabc".match(/b/g), [..."a1b22".matchAll(/([a-z])(\d+)/g)].map(function (m) { return m[1] + ":" + m[2] + "@" + m.index; }), /(?<=\$)\d+/.exec("cost $42")[0], /^\s*$/m.test("a\n\nb"), /(a+)+b/.test("aaaaaaaaaaaaaaaaaac"), /\u{1F600}/u.test(s), /[^\x00-\x7f]/g[Symbol.replace]("aé", "?"));
var re = /a(b)?/y; re.lastIndex = 1; console.log(re.exec("xab"), re.lastIndex, String(re), re.flags, new RegExp("/", "g").source);
console.log(encodeURIComponent("é 😀&/"), decodeURIComponent("%F0%9F%98%80"), encodeURI("a b?c=é"), escape("é ü"), unescape("%u0041%42"));
try { decodeURIComponent("%E0%A4%A"); } catch (e) { console.log(e.name, e.message); }
console.log("e\u0301".normalize ? "x" : "y", "A".codePointAt(0), String.fromCodePoint(128512, 65), String.raw`a\n${1 + 1}`, `t${[1, 2]}${{}}${null}`);
var big = ""; for (var i = 0; i < 200000; i++) big += i % 10; console.log(big.length, big.slice(99995, 100005), big.lastIndexOf("9876"));
var h = 0; for (i = 0; i < big.length; i++) h = (h * 31 + big.charCodeAt(i)) | 0; console.log(h);
