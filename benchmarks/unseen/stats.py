def mean(xs: list[float]) -> float:
    if not xs:
        raise ValueError("no data")
    return sum(xs) / len(xs)


def median(xs: list[float]) -> float:
    s = sorted(xs)
    n = len(s)
    if n % 2 == 1:
        return s[n // 2]
    return (s[n // 2 - 1] + s[n // 2]) / 2


def histogram(xs: list[int], width: int) -> dict[int, int]:
    out: dict[int, int] = {}
    for x in xs:
        b = x // width * width
        out[b] = out.get(b, 0) + 1
    return out


data = [3, 17, 8, 22, 5, 9, 14, 21, 2, 11]
fl = [float(x) for x in data]
print(f"{mean(fl):.3f} {median(fl):.1f}")
h = histogram(data, 5)
for k in sorted(h):
    print(k, "#" * h[k])
try:
    mean([])
except ValueError as e:
    print("error:", e)
words = "the cat and the dog and the bird".split()
counts: dict[str, int] = {}
for w in words:
    counts[w] = counts.get(w, 0) + 1
best = max(counts, key=lambda w: counts[w])
print(best, counts[best], len(counts))
print(", ".join(w.upper() for w in words if len(w) > 3))
