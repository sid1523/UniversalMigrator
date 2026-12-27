import math


def compute_with_cleanup(a: int, b: int) -> int:
    log: list[str] = []
    try:
        log.append("try")
        if b == 0:
            return -1
        q, r = divmod(a, b)
        log.append(f"q={q},r={r}")
        return q + r
    finally:
        log.append("fin")
        print("log", ",".join(log))


def main() -> None:
    print("c1", compute_with_cleanup(17, 5))
    print("c2", compute_with_cleanup(9, 0))
    print("c3", compute_with_cleanup(-7, 3))
    print("fact", math.factorial(0), math.factorial(5), math.factorial(12))
    print("close", math.isclose(0.1 + 0.2, 0.3), math.isclose(1.0, 2.0))
    print("ang", f"{math.radians(180.0):.4f}", f"{math.degrees(math.pi):.1f}")
    print("trunc", math.trunc(3.9), math.trunc(-3.9))
    print("prod", math.prod([2, 3, 4, 5]))
    print("powmod", pow(2, 10, 1000), pow(7, 256, 1000000007))
    try:
        int("xyz", 16)
    except ValueError:
        print("bad-hex-ok")
    try:
        xs = [10, 20]
        print(xs[5])
    except IndexError:
        print("idx-ok")
    try:
        ys: list[int] = []
        ys.pop()
    except IndexError:
        print("pop-ok")


main()
