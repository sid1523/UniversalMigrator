function sumEven(n) {
  let s = 0;
  for (let i = 2; i <= n; i += 2) s += i;
  return s;
}
console.log(sumEven(50));
