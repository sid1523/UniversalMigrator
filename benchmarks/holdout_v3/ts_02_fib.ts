function fib(n: number): number {
  let a: number = 0;
  let b: number = 1;
  for (let i: number = 0; i < n; i++) { const t: number = a + b; a = b; b = t; }
  return a;
}
console.log(fib(18));
