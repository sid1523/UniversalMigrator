def count_primes(n: int) -> int:
    prime = [True] * (n + 1)
    prime[0] = False
    prime[1] = False
    p = 2
    while p * p <= n:
        if prime[p]:
            m = p * p
            while m <= n:
                prime[m] = False
                m += p
        p += 1
    c = 0
    for f in prime:
        if f:
            c += 1
    return c

print(count_primes(200))
