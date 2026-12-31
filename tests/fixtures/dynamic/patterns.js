// Random patterns on random strings, short and long: what a matcher skips or remembers must not change a result.
let seed = 12345;
const rnd = (n) => { seed = (Math.imul(seed, 1103515245) + 12345) >>> 0; return (seed >>> 8) % n; };
const pick = (a) => a[rnd(a.length)];
const atom = (d) => {
  const k = rnd(d > 0 ? 16 : 11);
  if (k < 5) return pick(["a", "b", "0", "\\.", "-", " "]);
  if (k < 11) return pick(["\\d", "\\s", "\\w", "[a-c]", "[^b]", "[0-9a]", "\\D", ".", "[\\s=]", "[é-ü]", "\\S"]);
  if (k < 14) return "(" + (rnd(2) ? "?:" : "") + alt(d - 1) + ")";
  return pick(["(?=", "(?!"]) + alt(d - 1) + ")";
};
const term = (d) => { const a = atom(d); return a + (a.startsWith("(?=") || a.startsWith("(?!") || a.startsWith("(?<") ? "" : a[0] === "(" ? pick(["", "", "?", "{2}", /[*+{]/.test(a) ? "" : "*"]) : pick(["", "", "", "*", "+", "?", "{0,9}", "{1,20}", "{2}", "{1,12}", "*?", "+?", "{0,9}?"])); };
const seq = (d) => { let r = ""; for (let n = 1 + rnd(3); n > 0; n--) r += term(d); return r; };
function alt(d) { return rnd(4) ? seq(d) : seq(d) + "|" + seq(d); }
const word = () => { let r = ""; for (let n = rnd(8); n > 0; n--) r += pick(["a", "b", "c", "0", "7", ".", "-", " ", "=", "é", "\n", "00000", "    ", "aaaa", "A"]); return r; };
let total = 0;
for (let round = 0; round < 1000; round++) {
  const source = pick(["", "", "", "^", "\\b"]) + alt(1) + pick(["", "", "", "$"]);
  const flags = pick(["", "g", "i", "m", "gi", "y", "u", "gu", "s"]);
  const re = new RegExp(source, flags);
  let s = word() + word();
  if (round % 2) for (let n = 0; n < 5; n++) s += word() + word();
  let h = 0;
  const add = (v) => { const t = String(v); for (let i = 0; i < t.length; i++) h = (Math.imul(h, 31) + t.charCodeAt(i)) | 0; };
  const m = re.exec(s);
  add(m && [m.index, ...m].join("|")); add(re.lastIndex);
  re.lastIndex = 0; add(s.replace(re, "<$&>")); add(s.split(re).join("/")); re.lastIndex = 0; add(re.test(s));
  total = (Math.imul(total, 7) + h) | 0;
  if (round % 25 === 24) console.log(round, source, flags, total);
}
