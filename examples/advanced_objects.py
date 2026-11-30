class Counter:
    def __init__(self, value: int) -> None:
        self.value = value
    def add(self, amount: int) -> int:
        self.value = self.value + amount
        return self.value
    def get(self) -> int:
        return self.value
class DoubleCounter(Counter):
    def get(self) -> int:
        return self.value * 2
c: Counter = DoubleCounter(5)
a = c
print(c.add(2))
print(a.get())
