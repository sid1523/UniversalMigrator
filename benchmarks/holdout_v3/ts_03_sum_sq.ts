function sumSq(n: number): number {
  let s: number = 0;
  for (let i: number = 1; i <= n; i++) s += i * i;
  return s;
}
console.log(sumSq(20));
