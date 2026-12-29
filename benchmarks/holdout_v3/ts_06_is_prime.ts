function isPrime(n: number): boolean {
  if (n < 2) return false;
  for (let d: number = 2; d * d <= n; d++) { if (n % d === 0) return false; }
  return true;
}
let c: number = 0;
for (let i: number = 2; i <= 80; i++) if (isPrime(i)) c++;
console.log(c);
