class Account:
    def __init__(self, owner: str, cents: int):
        self.owner = owner
        self.cents = cents
        self.log: list[int] = []

    def move(self, amount: int) -> bool:
        if self.cents + amount < 0:
            return False
        self.cents += amount
        self.log.append(amount)
        return True


def money(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100}.{cents % 100:02d}"


def main() -> None:
    a = Account("ann", 1050)
    b = Account("bob", 5)
    for amount in [-200, 325, -5000, -75]:
        if a.move(amount):
            print("ok", money(amount), money(a.cents))
        else:
            print("no", money(amount))
    b.move(-10)
    print(b.owner, money(b.cents), len(b.log))
    print(sum(a.log), max(a.log), min(a.log))


main()
