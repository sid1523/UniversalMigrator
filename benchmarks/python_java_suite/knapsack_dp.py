def knapsack(weights: list[int], values: list[int], cap: int) -> tuple[int, list[int]]:
    n = len(weights)
    dp: list[list[int]] = []
    for _ in range(n + 1):
        dp.append([0] * (cap + 1))
    for i in range(1, n + 1):
        w = weights[i - 1]
        v = values[i - 1]
        for c in range(cap + 1):
            best = dp[i - 1][c]
            if w <= c:
                cand = dp[i - 1][c - w] + v
                if cand > best:
                    best = cand
            dp[i][c] = best
    chosen: list[int] = []
    rem = cap
    for i in range(n, 0, -1):
        if dp[i][rem] != dp[i - 1][rem]:
            chosen.append(i - 1)
            rem -= weights[i - 1]
    chosen.reverse()
    return (dp[n][cap], chosen)


def edit_distance(a: str, b: str) -> int:
    m = len(a)
    n = len(b)
    dp: list[list[int]] = []
    for i in range(m + 1):
        row = [0] * (n + 1)
        row[0] = i
        dp.append(row)
    for j in range(n + 1):
        dp[0][j] = j
    for i in range(1, m + 1):
        for j in range(1, n + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            best = dp[i - 1][j] + 1
            ins = dp[i][j - 1] + 1
            rep = dp[i - 1][j - 1] + cost
            if ins < best:
                best = ins
            if rep < best:
                best = rep
            dp[i][j] = best
    return dp[m][n]


def main() -> None:
    best, picks = knapsack([2, 3, 4, 5, 9], [3, 4, 8, 8, 10], 10)
    print("knap", best, picks)
    print("ed1", edit_distance("kitten", "sitting"))
    print("ed2", edit_distance("saturday", "sunday"))
    print("ed3", edit_distance("", "abc"))


main()
