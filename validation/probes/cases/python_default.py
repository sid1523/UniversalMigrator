def f(a: list[int] = [1]) -> int:
    a.append(2)
    return len(a)
f()
print(f())
