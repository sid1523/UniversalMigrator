def dijkstra_flat(n: int, src_u: list[int], dst_v: list[int], wt: list[int], start: int) -> list[int]:
    inf = 1000000000
    dist = [inf] * n
    used = [False] * n
    dist[start] = 0
    for _ in range(n):
        u = -1
        best = inf
        for i in range(n):
            if not used[i] and dist[i] < best:
                best = dist[i]
                u = i
        if u < 0:
            break
        used[u] = True
        for k in range(len(src_u)):
            if src_u[k] == u:
                v = dst_v[k]
                nd = dist[u] + wt[k]
                if nd < dist[v]:
                    dist[v] = nd
    return dist


def main() -> None:
    src_u = [0, 0, 1, 1, 2, 3, 4, 2]
    dst_v = [1, 2, 2, 3, 3, 4, 5, 5]
    wt = [4, 2, 1, 5, 8, 2, 3, 15]
    d = dijkstra_flat(6, src_u, dst_v, wt, 0)
    print("dist", d)
    total = sum(x for x in d if x < 1000000000)
    print("total", total)


main()
