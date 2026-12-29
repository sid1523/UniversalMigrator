from collections import deque


def solve_maze(grid: list[str], start: tuple[int, int], goal: tuple[int, int]) -> list[tuple[int, int]]:
    rows = len(grid)
    cols = len(grid[0])
    queue: deque[tuple[int, int]] = deque([start])
    parent: dict[tuple[int, int], tuple[int, int] | None] = {start: None}
    dirs = [(1, 0), (-1, 0), (0, 1), (0, -1)]

    while queue:
        r, c = queue.popleft()
        if (r, c) == goal:
            path: list[tuple[int, int]] = []
            cur: tuple[int, int] | None = goal
            while cur is not None:
                path.append(cur)
                cur = parent[cur]
            path.reverse()
            return path
        for dr, dc in dirs:
            nr, nc = r + dr, c + dc
            if 0 <= nr < rows and 0 <= nc < cols and grid[nr][nc] != "#" and (nr, nc) not in parent:
                parent[(nr, nc)] = (r, c)
                queue.append((nr, nc))
    return []


def main() -> None:
    maze = [
        ".....#.",
        ".###.#.",
        "...#...",
        ".#.#.#.",
        ".#...#.",
        ".#####.",
        ".......",
    ]
    path = solve_maze(maze, (0, 0), (6, 6))
    print(f"steps={len(path) - 1}")
    print(f"start={path[0]} mid={path[len(path) // 2]} end={path[-1]}")


if __name__ == "__main__":
    main()
