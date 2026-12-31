def main() -> None:
    x = 42
    y = -19
    print("fmt", "{} + {} = {}".format(x, y, x + y))
    print("idx", "{1}-{0}-{1}".format("left", "right"))
    print("spec", "{:04x} {:>8.2f} {:,d}".format(255, 12.345, 9876543))
    print("esc", "{{{}}}".format(x))
    print("dbg", f"{x=}, {y=}")
    print("bases", bin(0), bin(13), bin(-13), oct(0), oct(63), oct(-8), hex(0), hex(255), hex(-255))
    print("bits", (0).bit_length(), (1).bit_length(), (255).bit_length(), (-3).bit_length(), (-255).bit_count(), (0x5A3C).bit_count())
    print("pad", "hi".center(7, "*"), "hi".center(6, "-"), "hi".ljust(5, "."), "hi".rjust(5, "0"))
    print("swap", "Hello, World! 123".swapcase())
    print("tabs", "a\tbc\tdef\n12\t3".expandtabs(4))
    p, s, rest = "foo::bar::baz".partition("::")
    rp, rs, rrest = "foo::bar::baz".rpartition("::")
    print("part", p, s, rest, "|", rp, rs, rrest)
    print("ridx", "abracadabra".rindex("a"))
    rev = list(reversed([1, 2, 3, 4]))
    print("rev", rev)
    for ch in reversed(["x", "y", "z"]):
        print("rc", ch)


main()
