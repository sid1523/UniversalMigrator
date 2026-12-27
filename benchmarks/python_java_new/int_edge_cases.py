def show_divmod(a: int, b: int) -> None:
    print("dm", a, b, a // b, a % b)


def is_pow2(n: int) -> bool:
    return n > 0 and (n & (n - 1)) == 0


def popcount(n: int) -> int:
    c = 0
    while n > 0:
        n = n & (n - 1)
        c += 1
    return c


def main() -> None:
    show_divmod(7, 3)
    show_divmod(-7, 3)
    show_divmod(7, -3)
    show_divmod(-7, -3)
    show_divmod(-9, 3)
    show_divmod(0, -5)

    big = (1 << 50) + 123456789
    print("big", big, big - 1000000000, big // 97, big % 97)
    neg_big = -(1 << 55) + 42
    print("neg", neg_big, neg_big // 13, neg_big % 13)

    x = 0x5A3C
    y = 0x0FF0
    print("bit", x & y, x | y, x ^ y, ~x, x << 3, x >> 4)
    print("pow2", is_pow2(1), is_pow2(1024), is_pow2(1023), is_pow2(0))
    print("pop", popcount(0), popcount(0xFF), popcount(0x55555555))
    print("abs", abs(-42), abs(0), abs(19))
    print("minmax", min(-5, 3), max(-5, 3), pow(2, 10), pow(3, 7, 100))
    print("boolint", int(True), int(False), True + True + False)

    edge = (1 << 62) - 1
    print("edge", edge, edge // 2, edge % 7)
    # Check arbitrary negative shift/exponent behavior or division by zero
    try:
        z = 10 // 0
        print("bad", z)
    except ZeroDivisionError:
        print("div0-ok")


main()
