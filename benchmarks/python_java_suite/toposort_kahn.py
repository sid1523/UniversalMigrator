def topo_sort(n: int, src: list[int], dst: list[int]) -> list[int]:
    indeg = [0] * n
    for i in range(len(dst)):
        indeg[dst[i]] += 1
    queue: list[int] = []
    for i in range(n):
        if indeg[i] == 0:
            queue.append(i)
    order: list[int] = []
    while len(queue) > 0:
        queue.sort()
        u = queue.pop(0)
        order.append(u)
        for i in range(len(src)):
            if src[i] == u:
                v = dst[i]
                indeg[v] -= 1
                if indeg[v] == 0:
                    queue.append(v)
    if len(order) != n:
        raise ValueError("cycle detected")
    return order


def main() -> None:
    print("dag", topo_sort(6, [5, 5, 4, 4, 2, 3], [2, 0, 0, 1, 3, 1]))
    try:
        topo_sort(3, [0, 1, 2], [1, 2, 0])
    except ValueError as err:
        print("cyc", err)


main()
