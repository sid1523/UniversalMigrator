const ROMAN_PAIRS: Array<[number, string]> = [
    [1000, "M"], [900, "CM"], [500, "D"], [400, "CD"],
    [100, "C"], [90, "XC"], [50, "L"], [40, "XL"],
    [10, "X"], [9, "IX"], [5, "V"], [4, "IV"], [1, "I"],
];

function toRoman(num: number): string {
    if (!Number.isInteger(num) || num < 1 || num > 3999) {
        throw new RangeError(`out of range: ${num}`);
    }
    let rem = num;
    let out = "";
    for (const [val, sym] of ROMAN_PAIRS) {
        while (rem >= val) {
            out += sym;
            rem -= val;
        }
    }
    return out;
}

function fromRoman(raw: string): number {
    const s = raw.trim().toUpperCase();
    const values: Record<string, number> = { I: 1, V: 5, X: 10, L: 50, C: 100, D: 500, M: 1000 };
    let total = 0;
    for (let i = 0; i < s.length; i++) {
        const cur = values[s[i]];
        const next = i + 1 < s.length ? values[s[i + 1]] : 0;
        if (!cur) throw new Error(`invalid symbol: ${s[i]}`);
        total += cur < next ? -cur : cur;
    }
    if (toRoman(total) !== s) {
        throw new Error(`non-canonical roman: ${raw}`);
    }
    return total;
}

const nums = [1, 4, 9, 42, 99, 444, 1994, 2026, 3999];
for (const n of nums) {
    const r = toRoman(n);
    const back = fromRoman(r);
    console.log(`${n}=${r}:${back === n}`);
}
