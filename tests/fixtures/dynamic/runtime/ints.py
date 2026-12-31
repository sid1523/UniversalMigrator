import math, functools, itertools, collections, re, sys, json
def fnv(s):
    h = 0xcbf29ce484222325
    for c in s.encode("utf-8"): h = ((h ^ c) * 0x100000001b3) & 0xffffffffffffffff
    return h
print(fnv("héllo"), hex(fnv("")), fnv("a" * 100))
def xorshift(x):
    x ^= (x << 13) & (2**64 - 1); x ^= x >> 7; x ^= (x << 17) & (2**64 - 1); return x
x = 88172645463325252
for _ in range(5): x = xorshift(x); print(x)
for a in (0, 1, -1, 5, -7, 2**31, -2**31, 2**53 + 1, -2**64, 10**30):
    for b in (3, -3, 2**40, -10**20): print(a // b, a % b, divmod(a, b), a & b, a | b, a ^ b, ~a, a >> 3, a << 5, a * b, a - b, a < b, a == b)
print(2**200, (-3)**5, 2**-2, pow(3, 1000, 10**9 + 7), math.gcd(12, -18), math.isqrt(10**20), math.factorial(25), int("ff", 16), int("-0b101", 0), int(" 12 "), bin(-10), oct(64), (255).bit_length(), int(1e20), int(-2.7), round(2.5), round(3.5), round(-0.5), round(2.675, 2), round(1234, -2))
print(7 / 2, 1e16, 1e15, 0.1 + 0.2, 1e-5, 0.0001, -0.0, float("inf"), float("nan"), 1.0, 100000000000000000000.0, 5 % -3.5, -5 // 2.0, 1_000.5e3)
print(f"{3.14159:.2f} {1234567:,} {255:#x} {255:08b} {-5:+d} {'a':>5}|{'b':^5}|{'c':<5}| {0.5:.0%} {1e10:g} {123456789.0:g} {1.5:e} {12:5d} {True:d} {'é'!r} {'x'!a:>4} {3.0} {1e100}")
print("%5.1f|%-5s|%05d|%x|%r|%s|%%" % (2.25, "ab", -42, 255, "q'", None))
for f in (lambda: 1 / 0, lambda: [][1], lambda: {}["k"], lambda: int("x"), lambda: "a" + 1, lambda: None.x, lambda: undefined_name, lambda: (1, 2)[5], lambda: next(iter([])), lambda: len(5), lambda: [1].index(2), lambda: "abc".index("z"), lambda: 1 % 0, lambda: 1.0 // 0, lambda: math.sqrt(-1)):
    try: print(f())
    except Exception as e: print(type(e).__name__, e, repr(e))
s = "Straße ÀÉ żółw 😀"
print(s.upper(), s.lower(), s.title(), s.swapcase(), s.casefold(), len(s), s[::-1], s.encode("utf-8"), s.encode("utf-8").hex(), s.split(), s.partition(" "), s.center(25, "*"), s.isalpha(), "12".isdigit(), "\t a\n".strip(), "a,b,,c".split(","), " a  b ".split(), "x\ny\r\nz".splitlines(), "abc".translate({97: "Z"}), ord("😀"), chr(955), "ab\x00\x7f\u200b", ["a'b", 'c"d', "\\"])
print(sorted([3, 1, 2], reverse=True), sorted("bCa", key=str.lower), sorted([(1, "b"), (1, "a")]), [1, 2, 3][::-2], list(range(10, 0, -3)), [*range(3)], {**{"a": 1}, "b": 2}, {1, 1}, frozenset([1]), (1,), [[]] * 2, slice(1, 2), 1 < 2 < 3, not [], [0] or "d")
print(collections.Counter("abracadabra").most_common(2), collections.OrderedDict(a=1), collections.defaultdict(list, {1: [2]}), list(itertools.product("ab", [1, 2])), list(itertools.combinations(range(4), 2))[:3], functools.reduce(lambda a, b: a * b, range(1, 6)), list(itertools.groupby([1, 1, 2]))[0][0], collections.deque([1, 2, 3], maxlen=2))
print(json.dumps({"a": [1, 2.0, None, True, "é\n"], "b": {"c": {}}}, sort_keys=True, indent=2), json.loads('{"x": [1, 2.5, "\\u00e9"], "y": 12345678901234567890}'), re.sub(r"(\d+)", lambda m: str(int(m[1]) * 2), "a1b22"), re.findall(r"(\w)(\d)", "a1 b2"))
print(hash(5) == hash(5.0), 5 == 5.0, {5: "a", 5.0: "b"}, 0.1 + 0.2 == 0.3, 10**18 == 1e18, 2**53 + 1 == float(2**53 + 1), 2**53 + 1 > float(2**53))
print(2**53 + 1 == float(2**53), 2**53 == float(2**53), 10**23 == 1e23, 1e23 == 10**23, 10**22 == 1e22, 10**400 == float("inf"), 5 == 5.0)
