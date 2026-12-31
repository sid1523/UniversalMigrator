function tri(n: number): number {
  let s: number = 0;
  for (let i: number = 1; i <= n; i++) s += i;
  return s;
}
console.log(tri(100));
