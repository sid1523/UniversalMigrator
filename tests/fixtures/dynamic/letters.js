function mix(h, s) { for (let i = 0; i < s.length; i++) h = (Math.imul(h, 31) + s.charCodeAt(i)) | 0; return h; }
for (let k = 0; k < 0x1f000; k += 0x400) {
  let u = 0, l = 0;
  for (let c = k; c < k + 0x400; c++) { const s = String.fromCodePoint(c); u = mix(u, s.toUpperCase()); l = mix(l, s.toLowerCase() + ("a" + s + "\u03a3" + s).toLowerCase()); }
  console.log(k, u, l);
}
console.log("ΟΔΥΣΣΕΥΣ. ΑΣ'Σ Σ ΑΣ\u{1d15e} straße ŉ ǰ ﬁ ᾳ İI \u{10400}\u{10428}".toLowerCase(), "ΐ ﬃ ŉ և ᾳ ß \u{10428}x".toUpperCase());
