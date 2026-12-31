function countWords(text: string): Map<string, number> {
  const counts = new Map<string, number>();
  for (const word of text.toLowerCase().split(" ")) {
    const clean = word.replace(/[.,!]/g, "");
    if (clean) counts.set(clean, (counts.get(clean) ?? 0) + 1);
  }
  return counts;
}

const counts = countWords("The quick fox. The lazy dog! A quick, quick end.");
let total = 0;
for (const word of [...counts.keys()].sort()) {
  const n = counts.get(word)!;
  console.log(`${word}: ${n}`);
  total += n;
}
console.log("total", total);
