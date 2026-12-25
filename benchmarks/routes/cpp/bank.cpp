#include <iostream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

class InsufficientFunds : public std::runtime_error {
public:
    explicit InsufficientFunds(const std::string& message) : std::runtime_error(message) {}
};

class Account {
public:
    Account(std::string owner, int balance) : owner_(std::move(owner)), balance_(balance) {}

    void deposit(int amount) {
        if (amount <= 0) throw std::invalid_argument("amount must be positive");
        balance_ += amount;
        history_.push_back(amount);
    }

    void withdraw(int amount) {
        if (amount > balance_) {
            throw InsufficientFunds(owner_ + " needs " + std::to_string(amount - balance_) + " more");
        }
        balance_ -= amount;
        history_.push_back(-amount);
    }

    const std::string& owner() const { return owner_; }
    int balance() const { return balance_; }
    std::size_t entries() const { return history_.size(); }

private:
    std::string owner_;
    int balance_;
    std::vector<int> history_;
};

int main() {
    Account ann("Ann", 50);
    ann.deposit(25);
    ann.withdraw(60);
    try {
        ann.withdraw(100);
    } catch (const InsufficientFunds& e) {
        std::cout << "refused: " << e.what() << "\n";
    }
    try {
        ann.deposit(-1);
    } catch (const std::invalid_argument& e) {
        std::cout << "invalid: " << e.what() << "\n";
    }
    std::cout << ann.owner() << " " << ann.balance() << " " << ann.entries() << "\n";
}
