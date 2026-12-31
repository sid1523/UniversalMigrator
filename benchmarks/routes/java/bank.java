import java.util.ArrayList;
import java.util.List;

class InsufficientFundsException extends RuntimeException {
    InsufficientFundsException(String message) {
        super(message);
    }
}

class Account {
    private final String owner;
    private int balance;
    private final List<Integer> history = new ArrayList<>();

    Account(String owner, int balance) {
        this.owner = owner;
        this.balance = balance;
    }

    void deposit(int amount) {
        if (amount <= 0) {
            throw new IllegalArgumentException("amount must be positive");
        }
        balance += amount;
        history.add(amount);
    }

    void withdraw(int amount) {
        if (amount > balance) {
            throw new InsufficientFundsException(owner + " needs " + (amount - balance) + " more");
        }
        balance -= amount;
        history.add(-amount);
    }

    String getOwner() { return owner; }
    int getBalance() { return balance; }
    int getHistorySize() { return history.size(); }
}

public class Main {
    public static void main(String[] args) {
        Account ann = new Account("Ann", 50);
        ann.deposit(25);
        ann.withdraw(60);
        try {
            ann.withdraw(100);
        } catch (InsufficientFundsException e) {
            System.out.println("refused: " + e.getMessage());
        }
        try {
            ann.deposit(-1);
        } catch (IllegalArgumentException e) {
            System.out.println("invalid: " + e.getMessage());
        }
        System.out.println(ann.getOwner() + " " + ann.getBalance() + " " + ann.getHistorySize());
    }
}
