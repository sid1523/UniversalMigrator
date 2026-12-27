#include <iostream>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

enum class Kind { Deposit, Withdraw };

struct Entry {
    Kind kind;
    long cents;
};

class InsufficientFunds : public std::runtime_error {
public:
    InsufficientFunds(const std::string& who, long missing)
        : std::runtime_error(who + " is short by " + std::to_string(missing)), missing_(missing) {}
    long missing() const { return missing_; }
private:
    long missing_;
};

class Account {
public:
    Account() = default;
    explicit Account(std::string owner) : owner_(std::move(owner)) {}
    void apply(const Entry& e) {
        switch (e.kind) {
            case Kind::Deposit:
                balance_ += e.cents;
                break;
            case Kind::Withdraw:
                if (e.cents > balance_) throw InsufficientFunds(owner_, e.cents - balance_);
                balance_ -= e.cents;
                break;
        }
        history_.push_back(e);
    }
    long balance() const { return balance_; }
    std::size_t entries() const { return history_.size(); }
private:
    std::string owner_;
    long balance_ = 0;
    std::vector<Entry> history_;
};

int main() {
    std::map<std::string, Account> bank;
    bank["zoe"] = Account("zoe");
    bank.emplace("amy", Account("amy"));
    bank["zoe"].apply({Kind::Deposit, 500});
    bank["amy"].apply(Entry{Kind::Deposit, 250});
    try {
        bank["amy"].apply({Kind::Withdraw, 100});
        bank["amy"].apply({Kind::Withdraw, 400});
    } catch (const InsufficientFunds& e) {
        std::cout << e.what() << " (" << e.missing() << ")\n";
    } catch (const std::exception& e) {
        std::cout << "other " << e.what() << "\n";
    }
    try {
        bank.at("bob").apply({Kind::Deposit, 1});
    } catch (const std::out_of_range&) {
        std::cout << "no such account\n";
    }
    Account snapshot = bank["zoe"];
    bank["zoe"].apply({Kind::Withdraw, 75});
    for (const auto& [name, account] : bank) std::cout << name << " " << account.balance() << " " << account.entries() << "\n";
    std::cout << snapshot.balance() << "\n";
    return 0;
}
