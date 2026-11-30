from __future__ import annotations
class Node:
    def __init__(self, v: int, next: Node | None) -> None:
        self.value = v
        self.next = next
    def get(self) -> int:
        return self.value
class Double(Node):
    def get(self) -> int:
        return self.value * 2
def fail(x: int) -> int:
    if x == 0:
        raise ValueError("zero")
    return x + 1
def f(x: int) -> Node:
    a = Node(x, None)
    b = Node(fail(x), a)
    a.next = b
    return a
try:
    a = f(0)
except ValueError:
    print(101)
b = f(2)
print(b.next.value)
