class Node:
    def __init__(self, key: str, value: int):
        self.key = key
        self.value = value
        self.used = 0


class Cache:
    def __init__(self, size: int):
        self.size = size
        self.clock = 0
        self.nodes: dict[str, Node] = {}
        self.misses = 0

    def get(self, key: str) -> int:
        self.clock += 1
        if key not in self.nodes:
            self.misses += 1
            return -1
        node = self.nodes[key]
        node.used = self.clock
        return node.value

    def put(self, key: str, value: int) -> None:
        self.clock += 1
        if key not in self.nodes and len(self.nodes) >= self.size:
            oldest = min(self.nodes, key=lambda k: self.nodes[k].used)
            del self.nodes[oldest]
        node = Node(key, value)
        node.used = self.clock
        self.nodes[key] = node


def main() -> None:
    c = Cache(2)
    c.put("a", 1)
    c.put("b", 2)
    print(c.get("a"))
    c.put("c", 3)
    print(c.get("b"), c.get("c"), c.misses)
    print(sorted(c.nodes))


main()
