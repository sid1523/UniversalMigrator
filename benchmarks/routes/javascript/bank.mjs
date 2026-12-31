class InsufficientFunds extends Error {}

class Account {
  constructor(owner, balance = 0) {
    this.owner = owner;
    this.balance = balance;
    this.history = [];
  }

  deposit(amount) {
    if (amount <= 0) throw new RangeError("amount must be positive");
    this.balance += amount;
    this.history.push(amount);
  }

  withdraw(amount) {
    if (amount > this.balance) {
      throw new InsufficientFunds(`${this.owner} needs ${amount - this.balance} more`);
    }
    this.balance -= amount;
    this.history.push(-amount);
  }
}

const ann = new Account("Ann", 50);
ann.deposit(25);
ann.withdraw(60);
try {
  ann.withdraw(100);
} catch (e) {
  console.log("refused: " + e.message);
}
try {
  ann.deposit(-1);
} catch (e) {
  console.log("invalid: " + e.message);
}
console.log(ann.owner, ann.balance, ann.history.length);
