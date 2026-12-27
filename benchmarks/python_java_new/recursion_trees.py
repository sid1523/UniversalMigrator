def fib_memo(n: int, memo: dict[int, int]) -> int:
    if n <= 1:
        return n
    if n in memo:
        return memo[n]
    val = fib_memo(n - 1, memo) + fib_memo(n - 2, memo)
    memo[n] = val
    return val


def bsearch(xs: list[int], target: int, lo: int, hi: int) -> int:
    if lo > hi:
        return -1
    mid = (lo + hi) // 2
    if xs[mid] == target:
        return mid
    if xs[mid] < target:
        return bsearch(xs, target, mid + 1, hi)
    return bsearch(xs, target, lo, mid - 1)


def merge(left: list[int], right: list[int]) -> list[int]:
    out: list[int] = []
    i = 0
    j = 0
    while i < len(left) and j < len(right):
        if left[i] <= right[j]:
            out.append(left[i])
            i += 1
        else:
            out.append(right[j])
            j += 1
    while i < len(left):
        out.append(left[i])
        i += 1
    while j < len(right):
        out.append(right[j])
        j += 1
    return out


def merge_sort(xs: list[int]) -> list[int]:
    if len(xs) <= 1:
        return xs
    mid = len(xs) // 2
    return merge(merge_sort(xs[:mid]), merge_sort(xs[mid:]))


def mod_pow(base: int, exp: int, mod: int) -> int:
    if exp == 0:
        return 1 % mod
    half = mod_pow(base, exp // 2, mod)
    sq = (half * half) % mod
    if exp % 2 == 1:
        return (sq * (base % mod)) % mod
    return sq


def main() -> None:
    memo: dict[int, int] = {}
    print("fib", fib_memo(10, memo), fib_memo(30, memo))
    data = [38, 27, 43, 3, 9, 82, 10, 17, 3]
    s = merge_sort(data)
    print("sorted", s)
    print("find", bsearch(s, 17, 0, len(s) - 1), bsearch(s, 99, 0, len(s) - 1))
    print("pow", mod_pow(3, 13, 1000), mod_pow(2, 50, 1000000007))


main()
