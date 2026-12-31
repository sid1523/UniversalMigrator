from dataclasses import dataclass


@dataclass
class Order:
    order_id: int
    customer: str
    amount_cents: int
    priority: int = 1

    def discounted(self, pct: int) -> int:
        return self.amount_cents - (self.amount_cents * pct) // 100


@dataclass
class Point:
    x: int
    y: int

    def dist2(self, other: "Point") -> int:
        dx = self.x - other.x
        dy = self.y - other.y
        return dx * dx + dy * dy


def total_by_customer(orders: list[Order]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for o in orders:
        totals[o.customer] = totals.get(o.customer, 0) + o.amount_cents
    return totals


def main() -> None:
    orders = [
        Order(101, "li", 5000, 2),
        Order(102, "mo", 3000),
        Order(103, "li", 2500, 1),
        Order(104, "jo", 4000, 3),
    ]
    print("disc", orders[0].discounted(10), orders[1].priority)
    by_cust = total_by_customer(orders)
    for name in sorted(by_cust):
        print("cust", name, by_cust[name])
    ranked = sorted(orders, key=lambda o: (-o.priority, o.order_id))
    print("top", ranked[0].order_id, ranked[1].order_id)
    p1 = Point(1, 2)
    p2 = Point(1, 2)
    p3 = Point(4, 6)
    print("eq", p1 == p2, p1 == p3, p1.dist2(p3))


main()
