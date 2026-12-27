#include <iostream>
#include <optional>
#include <string>
#include <utility>
#include <vector>

template <typename T>
class Stack {
public:
    void push(const T& v) { items_.push_back(v); }
    std::optional<T> pop() {
        if (items_.empty()) return std::nullopt;
        T top = items_.back();
        items_.pop_back();
        return top;
    }
    std::size_t size() const { return items_.size(); }
private:
    std::vector<T> items_;
};

template <typename T>
T largest(const std::vector<T>& v) {
    T best = v[0];
    for (const T& x : v)
        if (best < x) best = x;
    return best;
}

template <typename A, typename B>
std::pair<B, A> flip(const std::pair<A, B>& p) {
    return {p.second, p.first};
}

int main() {
    Stack<int> ints;
    for (int i = 1; i <= 4; ++i) ints.push(i * i);
    int sum = 0;
    while (auto v = ints.pop()) sum = sum * 10 + *v;
    std::cout << sum << " " << ints.size() << "\n";
    Stack<std::string> words;
    words.push("alpha");
    words.push("beta");
    std::cout << words.pop().value() << " " << words.pop().value_or("none") << " " << words.pop().value_or("none") << "\n";
    std::cout << largest<int>({3, 9, 4}) << " " << largest(std::vector<std::string>{"pear", "zoo", "fig"}) << "\n";
    auto f = flip(std::make_pair(std::string("key"), 42));
    std::cout << f.first << ":" << f.second << "\n";
    return 0;
}
