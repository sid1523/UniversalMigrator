def parse_positive(text: str) -> int:
    s = text.strip()
    if not s:
        raise ValueError("empty input")
    val = int(s)
    if val <= 0:
        raise ValueError(f"must be positive: {val}")
    return val


def safe_ratio(num_s: str, den_s: str) -> int:
    try:
        num = parse_positive(num_s)
        den = parse_positive(den_s)
        if den == 1:
            raise ZeroDivisionError("unit denominator blocked")
        return num // den
    except ValueError as err:
        print("val-err:", err)
        return -1
    except ZeroDivisionError as err:
        print("div-err:", err)
        return -2


def run_batch(pairs: list[str]) -> int:
    ok = 0
    cleanup = 0
    for entry in pairs:
        parts = entry.split("/")
        if len(parts) != 2:
            print("bad-entry:", entry)
            continue
        try:
            r = safe_ratio(parts[0], parts[1])
            if r >= 0:
                print("ok:", r)
                ok += 1
        finally:
            cleanup += 1
    print("cleanup:", cleanup)
    return ok


def lookup(table: dict[str, int], key: str) -> int:
    try:
        return table[key]
    except KeyError:
        return -99


def main() -> None:
    samples = ["100/4", " 42 / 6 ", "bad/3", "10/0", "10/1", "only_one", "-5/2"]
    print("count:", run_batch(samples))
    d: dict[str, int] = {"alpha": 7}
    print("lookup:", lookup(d, "alpha"), lookup(d, "beta"))


main()
