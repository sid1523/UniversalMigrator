class InsufficientFunds(Exception):
    pass


class Account:
    def __init__(self, owner: str, balance: int = 0) -> None:
        self.owner = owner
        self.balance = balance
        self.history: list[int] = []

    def deposit(self, amount: int) -> None:
        if amount <= 0:
            raise ValueError("amount must be positive")
        self.balance += amount
        self.history.append(amount)

    def withdraw(self, amount: int) -> None:
        if amount > self.balance:
            raise InsufficientFunds(f"{self.owner} needs {amount - self.balance} more")
        self.balance -= amount
        self.history.append(-amount)


def main() -> None:
    ann = Account("Ann", 50)
    ann.deposit(25)
    ann.withdraw(60)
    try:
        ann.withdraw(100)
    except InsufficientFunds as error:
        print("refused:", error)
    try:
        ann.deposit(-1)
    except ValueError as error:
        print("invalid:", error)
    print(ann.owner, ann.balance, len(ann.history))


if __name__ == "__main__":
    main()
