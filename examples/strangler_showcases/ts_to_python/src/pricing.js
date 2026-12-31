function applyDiscount(price, pct) {
  return price - Math.floor((price * pct) / 100);
}
module.exports = { applyDiscount };
