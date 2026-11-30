def total(xs: list[int]) -> int:
    i = 0
    s = 0
    while i < len(xs):
        s = s + xs[i]
        i = i + 1
    return s
