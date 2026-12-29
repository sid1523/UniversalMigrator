def mod_pow(b: int, e: int, m: int) -> int:
    res = 1 % m
    b = b % m
    while e > 0:
        if e % 2 == 1:
            res = (res * b) % m
        b = (b * b) % m
        e = e // 2
    return res

print(mod_pow(7, 128, 1000000007), mod_pow(3, 55, 97))
