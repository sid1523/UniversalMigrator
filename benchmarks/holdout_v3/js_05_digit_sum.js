function digitSum(n) {
  let s = 0;
  while (n > 0) { s += n % 10; n = Math.floor(n / 10); }
  return s;
}
console.log(digitSum(918273));
