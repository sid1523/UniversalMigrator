function collatz(n) {
  let s = 0;
  while (n !== 1) { n = (n % 2 === 0) ? Math.floor(n / 2) : (3 * n + 1); s++; }
  return s;
}
console.log(collatz(27));
