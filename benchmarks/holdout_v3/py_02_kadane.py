def kadane(xs: list[int]) -> int:
    best = xs[0]
    cur = xs[0]
    for i in range(1, len(xs)):
        v = xs[i]
        cur = v if cur + v < v else cur + v
        if cur > best:
            best = cur
    return best

print(kadane([-2, 1, -3, 4, -1, 2, 1, -5, 4]))
