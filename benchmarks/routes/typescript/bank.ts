class InsufficientFunds extends Error {}

class Account {
  private history: number[] = [];

  constructor(readonly owner: string, public balance: number) {}

  deposit(amount: number): void {
    if (amount <= 0) throw new RangeError("amount must be positive");
    this.balance += amount;
    this.history.push(amount);
  }

  withdraw(amount: number): void {
    if (amount > this.balance) {
      throw new InsufficientFunds(`${this.owner} needs ${amount - this.balance} more`);
    }
    this.balance -= amount;
    this.history.push(-amount);
  }

  get entries(): number {
    return this.history.length;
  }
}

const ann = new Account("Ann", 50);
ann.deposit(25);
ann.withdraw(60);
try {
  ann.withdraw(100);
} catch (e) {
  if (e instanceof InsufficientFunds) console.log("refused: " + e.message);
  else throw e;
}
try {
  ann.deposit(-1);
} catch (e) {
  if (e instanceof RangeError) console.log("invalid: " + e.message);
  else throw e;
}
console.log(ann.owner, ann.balance, ann.entries);
