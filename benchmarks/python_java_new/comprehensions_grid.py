def matrix_sum(rows: int, cols: int) -> int:
    grid = [[r * cols + c + 1 for c in range(cols)] for r in range(rows)]
    diag = [grid[i][i] for i in range(min(rows, cols))]
    evens = [cell for row in grid for cell in row if cell % 2 == 0]
    print("diag", diag)
    print("evens_count", len(evens), "evens_sum", sum(evens))
    return sum(sum(row) for row in grid)


def main() -> None:
    print("mat", matrix_sum(4, 4))
    nums = [3, -2, 7, 4, -5, 8, 1, 6, 3, 4]
    squares = [x * x for x in nums if x > 0]
    print("squares", squares)
    sq_map = {x: x * x for x in nums if x > 0 and x < 7}
    for k in sorted(sq_map):
        print("map", k, sq_map[k])
    mods = {x % 5 for x in nums if x >= 0}
    print("mods", sorted(mods))
    words = ["pear", "fig", "apple", "kiwi", "plum"]
    long_upper = [w.upper() for w in words if len(w) >= 4]
    print("long", "|".join(long_upper))
    has_big = any(x > 7 for x in nums)
    all_small = all(x < 10 for x in nums)
    print("flags", has_big, all_small)
    print("gen", sum(x * 3 for x in nums if x > 0))


main()
