function fact(n: number): number {
  let r: number = 1;
  for (let i: number = 2; i <= n; i++) r *= i;
  return r;
}
console.log(fact(10));
