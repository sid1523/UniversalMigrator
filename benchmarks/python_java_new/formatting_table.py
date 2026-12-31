def format_row(label: str, qty: int, unit_price: float) -> str:
    total = qty * unit_price
    return f"{label:<10} | {qty:>4d} | {unit_price:>7.2f} | {total:>9.2f}"


def format_bases(n: int) -> str:
    return f"dec={n:+d} hex={n:04x} HEX={n:04X} bin={n:08b} oct={n:04o}"


def format_percent(part: int, whole: int) -> str:
    pct = 0.0 if whole == 0 else (part * 100.0) / whole
    return f"{part}/{whole} ({pct:.1f}%)"


def main() -> None:
    header = f"{'item':<10} | {'qty':>4} | {'unit':>7} | {'total':>9}"
    print(header)
    print("-" * len(header))
    rows_labels = ["apples", "oranges", "bananas"]
    rows_qty = [4, 12, 7]
    rows_price = [1.25, 0.85, 2.1]
    grand = 0.0
    units = 0
    for i in range(len(rows_labels)):
        print(format_row(rows_labels[i], rows_qty[i], rows_price[i]))
        grand += rows_qty[i] * rows_price[i]
        units += rows_qty[i]
    print("-" * len(header))
    print(f"{'TOTAL':<10} | {units:>4d} | {'':>7} | {grand:>9.2f}")
    print(format_bases(42))
    print(format_bases(255))
    print(format_percent(12, 23))
    print(format_percent(0, 0))
    pi = 3.1415926535
    print(f"pi={pi:.4f} big={1234567:,d}")


main()
