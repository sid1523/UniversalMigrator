function isPrime(n) {
  if (n < 2) return false;
  for (let d = 2; d * d <= n; d++) { if (n % d === 0) return false; }
  return true;
}
let count = 0;
for (let i = 2; i <= 100; i++) if (isPrime(i)) count++;
console.log(count);
