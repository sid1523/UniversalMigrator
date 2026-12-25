function primes(limit: number): number[] {
  const sieve: boolean[] = new Array(limit + 1).fill(true);
  const found: number[] = [];
  for (let n = 2; n <= limit; n++) {
    if (!sieve[n]) continue;
    found.push(n);
    for (let m = n * n; m <= limit; m += n) sieve[m] = false;
  }
  return found;
}

const gcd = (a: number, b: number): number => (b === 0 ? a : gcd(b, a % b));

function multiply(a: number[][], b: number[][]): number[][] {
  return a.map((row) => b[0].map((_, j) => row.reduce((sum, x, k) => sum + x * b[k][j], 0)));
}

console.log(primes(40).join(", "));
console.log(gcd(84, 36), Math.trunc(-7 / 2), -7 % 3);
for (const row of multiply([[1, 2], [3, 4]], [[5, 6], [7, 8]])) {
  console.log(row.join(" "));
}
