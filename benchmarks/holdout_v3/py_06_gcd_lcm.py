def gcd(a: int, b: int) -> int:
    while b != 0:
        t = a % b
        a = b
        b = t
    return a

def lcm(a: int, b: int) -> int:
    return (a // gcd(a, b)) * b

print(gcd(1071, 462), lcm(12, 18))
