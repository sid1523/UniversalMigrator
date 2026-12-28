def lcs_table(a: list[str], b: list[str]) -> list[list[int]]:
    n, m = len(a), len(b)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            if a[i] == b[j]:
                dp[i][j] = 1 + dp[i + 1][j + 1]
            else:
                dp[i][j] = dp[i + 1][j] if dp[i + 1][j] >= dp[i][j + 1] else dp[i][j + 1]
    return dp


def unified_ops(a: list[str], b: list[str]) -> list[str]:
    dp = lcs_table(a, b)
    i = j = 0
    ops: list[str] = []
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            ops.append(" " + a[i])
            i += 1
            j += 1
        elif dp[i + 1][j] >= dp[i][j + 1]:
            ops.append("-" + a[i])
            i += 1
        else:
            ops.append("+" + b[j])
            j += 1
    while i < len(a):
        ops.append("-" + a[i])
        i += 1
    while j < len(b):
        ops.append("+" + b[j])
        j += 1
    return ops


def main() -> None:
    old = ["alpha", "beta", "gamma", "delta", "epsilon"]
    new = ["alpha", "beta-2", "gamma", "zeta", "epsilon", "omega"]
    ops = unified_ops(old, new)
    added = sum(1 for x in ops if x.startswith("+"))
    removed = sum(1 for x in ops if x.startswith("-"))
    kept = sum(1 for x in ops if x.startswith(" "))
    print(f"kept={kept} add={added} del={removed}")
    print("|".join(ops))


if __name__ == "__main__":
    main()
