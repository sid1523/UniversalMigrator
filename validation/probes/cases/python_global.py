x = 1
def f(a: int = x) -> int:
    return a
x = 2
print(f())
