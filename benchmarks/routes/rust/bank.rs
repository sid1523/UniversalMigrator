use std::fmt;

#[derive(Debug)]
enum BankError {
    Invalid,
    Insufficient { owner: String, missing: i32 },
}

impl fmt::Display for BankError {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        match self {
            BankError::Invalid => write!(f, "invalid: amount must be positive"),
            BankError::Insufficient { owner, missing } => write!(f, "refused: {} needs {} more", owner, missing),
        }
    }
}

struct Account {
    owner: String,
    balance: i32,
    history: Vec<i32>,
}

impl Account {
    fn new(owner: &str, balance: i32) -> Self {
        Account { owner: owner.to_string(), balance, history: Vec::new() }
    }

    fn deposit(&mut self, amount: i32) -> Result<(), BankError> {
        if amount <= 0 {
            return Err(BankError::Invalid);
        }
        self.balance += amount;
        self.history.push(amount);
        Ok(())
    }

    fn withdraw(&mut self, amount: i32) -> Result<(), BankError> {
        if amount > self.balance {
            return Err(BankError::Insufficient { owner: self.owner.clone(), missing: amount - self.balance });
        }
        self.balance -= amount;
        self.history.push(-amount);
        Ok(())
    }
}

fn main() -> Result<(), BankError> {
    let mut ann = Account::new("Ann", 50);
    ann.deposit(25)?;
    ann.withdraw(60)?;
    if let Err(e) = ann.withdraw(100) {
        println!("{}", e);
    }
    if let Err(e) = ann.deposit(-1) {
        println!("{}", e);
    }
    println!("{} {} {}", ann.owner, ann.balance, ann.history.len());
    Ok(())
}
