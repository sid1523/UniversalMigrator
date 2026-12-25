#include <cctype>
#include <cstddef>
#include <iostream>
#include <string>
#include <utility>
#include <vector>

class Parser {
public:
    explicit Parser(std::string text) : text_(std::move(text)) {}

    int expression() {
        int value = term();
        while (peek() == '+' || peek() == '-') {
            char op = peek();
            ++pos_;
            int right = term();
            value = op == '+' ? value + right : value - right;
        }
        return value;
    }

private:
    char peek() const { return pos_ < text_.size() ? text_[pos_] : '\0'; }

    int factor() {
        if (peek() == '(') {
            ++pos_;
            int inner = expression();
            ++pos_;
            return inner;
        }
        int value = 0;
        while (std::isdigit(static_cast<unsigned char>(peek()))) {
            value = value * 10 + (peek() - '0');
            ++pos_;
        }
        return value;
    }

    int term() {
        int value = factor();
        while (peek() == '*') {
            ++pos_;
            value *= factor();
        }
        return value;
    }

    std::string text_;
    std::size_t pos_ = 0;
};

int main() {
    const std::vector<std::string> sources = {"1+2*3", "(1+2)*3", "10-4-3", "2*(3+4)*5"};
    for (const auto& source : sources) {
        std::cout << source << " = " << Parser(source).expression() << "\n";
    }
}
