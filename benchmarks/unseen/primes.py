def factors(n: int) -> list[int]:
    out: list[int] = []
    p = 2
    while p * p <= n:
        while n % p == 0:
            out.append(p)
            n //= p
        p += 1
    if n > 1:
        out.append(n)
    return out


def digits(n: int, base: int) -> str:
    if n == 0:
        return "0"
    marks = "0123456789abcdef"
    text = ""
    while n > 0:
        text = marks[n % base] + text
        n //= base
    return text


def main() -> None:
    for n in range(84, 91):
        print(n, " * ".join(str(f) for f in factors(n)))
    print(digits(255, 2), digits(48879, 16), digits(0, 7))
    words = "the cat and the hat and the bat".split()
    seen: dict[str, int] = {}
    for w in words:
        seen[w] = seen.get(w, 0) + 1
    for w in sorted(seen):
        print(w, seen[w])


main()
