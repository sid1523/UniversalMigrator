from dataclasses import dataclass


@dataclass(order=True)
class Interval:
    start: int
    end: int

    def length(self) -> int:
        return self.end - self.start


def merge_intervals(items: list[Interval]) -> list[Interval]:
    if not items:
        return []
    ordered = sorted(items, key=lambda iv: (iv.start, iv.end))
    out: list[Interval] = [Interval(ordered[0].start, ordered[0].end)]
    for i in range(1, len(ordered)):
        cur = ordered[i]
        last = out[-1]
        if cur.start <= last.end:
            if cur.end > last.end:
                last.end = cur.end
        else:
            out.append(Interval(cur.start, cur.end))
    return out


def main() -> None:
    raw = [
        Interval(1, 3),
        Interval(8, 10),
        Interval(2, 6),
        Interval(15, 18),
        Interval(5, 7),
        Interval(9, 12),
    ]
    merged = merge_intervals(raw)
    total = 0
    for iv in merged:
        print("iv", iv.start, iv.end, iv.length())
        total += iv.length()
    print("covered", total, "cmp", Interval(1, 3) < Interval(2, 0), Interval(2, 4) <= Interval(2, 4))


main()
