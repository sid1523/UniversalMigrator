class DSU:
    def __init__(self, n: int):
        self.parent = list(range(n))
        self.rank = [0] * n
        self.components = n

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> bool:
        ra = self.find(a)
        rb = self.find(b)
        if ra == rb:
            return False
        if self.rank[ra] < self.rank[rb]:
            self.parent[ra] = rb
        elif self.rank[ra] > self.rank[rb]:
            self.parent[rb] = ra
        else:
            self.parent[rb] = ra
            self.rank[ra] += 1
        self.components -= 1
        return True


def main() -> None:
    dsu = DSU(8)
    pairs_a = [0, 1, 3, 4, 6, 0, 5]
    pairs_b = [1, 2, 4, 5, 7, 2, 3]
    for i in range(len(pairs_a)):
        merged = dsu.union(pairs_a[i], pairs_b[i])
        print("u", pairs_a[i], pairs_b[i], merged, dsu.components)
    print("same", dsu.find(0) == dsu.find(2), dsu.find(0) == dsu.find(3), dsu.find(3) == dsu.find(5))
    sizes: dict[int, int] = {}
    for i in range(8):
        r = dsu.find(i)
        sizes[r] = sizes.get(r, 0) + 1
    print("sizes", sorted(sizes.values()))


main()
