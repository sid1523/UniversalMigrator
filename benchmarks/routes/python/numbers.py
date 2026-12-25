def primes(limit: int) -> list[int]:
    sieve = [True] * (limit + 1)
    found: list[int] = []
    for n in range(2, limit + 1):
        if sieve[n]:
            found.append(n)
            for multiple in range(n * n, limit + 1, n):
                sieve[multiple] = False
    return found


def gcd(a: int, b: int) -> int:
    while b:
        a, b = b, a % b
    return a


def multiply(a: list[list[int]], b: list[list[int]]) -> list[list[int]]:
    return [[sum(a[i][k] * b[k][j] for k in range(len(b))) for j in range(len(b[0]))] for i in range(len(a))]


def main() -> None:
    print(primes(40))
    print(gcd(84, 36), -7 // 2, -7 % 3)
    for row in multiply([[1, 2], [3, 4]], [[5, 6], [7, 8]]):
        print(" ".join(str(x) for x in row))


if __name__ == "__main__":
    main()
