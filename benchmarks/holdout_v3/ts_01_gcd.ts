function gcd(a: number, b: number): number {
  while (b !== 0) { const t: number = a % b; a = b; b = t; }
  return a;
}
console.log(gcd(198, 72));
