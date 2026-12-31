const assert = require('assert');
const { applyDiscount } = require('../src/pricing.js');

test('zero discount keeps price', () => {
  assert.strictEqual(applyDiscount(100, 0), 100);
});

test('ten percent discount floors', () => {
  assert.strictEqual(applyDiscount(105, 10), 95);
});
