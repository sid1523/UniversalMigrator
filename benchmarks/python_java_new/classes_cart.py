class Item:
    def __init__(self, sku: str, qty: int, price_cents: int):
        self.sku = sku
        self.qty = qty
        self.price_cents = price_cents

    def line_total(self) -> int:
        return self.qty * self.price_cents


class Cart:
    TAX_PERCENT = 8

    def __init__(self, owner: str):
        self.owner = owner
        self.items: list[Item] = []

    def add(self, sku: str, qty: int, price_cents: int) -> None:
        for item in self.items:
            if item.sku == sku:
                item.qty += qty
                return
        self.items.append(Item(sku, qty, price_cents))

    def subtotal(self) -> int:
        total = 0
        for item in self.items:
            total += item.line_total()
        return total

    def tax(self) -> int:
        return (self.subtotal() * self.TAX_PERCENT + 50) // 100

    def grand_total(self) -> int:
        return self.subtotal() + self.tax()

    def total_units(self) -> int:
        units = 0
        for item in self.items:
            units += item.qty
        return units


def fmt_cents(c: int) -> str:
    sign = "-" if c < 0 else ""
    v = abs(c)
    return f"{sign}${v // 100}.{v % 100:02d}"


def main() -> None:
    cart = Cart("maya")
    cart.add("pen", 3, 199)
    cart.add("book", 2, 1250)
    cart.add("pen", 2, 199)
    cart.add("mug", 1, 795)
    print(cart.owner, cart.total_units(), len(cart.items))
    for item in cart.items:
        print(item.sku, item.qty, fmt_cents(item.line_total()))
    print("sub", fmt_cents(cart.subtotal()))
    print("tax", fmt_cents(cart.tax()))
    print("due", fmt_cents(cart.grand_total()))


main()
