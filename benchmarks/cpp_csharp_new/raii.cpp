#include <iostream>
#include <stdexcept>
#include <string>

class Guard {
public:
    Guard(const std::string& name, int& depth) : name_(name), depth_(depth) {
        ++depth_;
        std::cout << "enter " << name_ << " " << depth_ << "\n";
    }
    ~Guard() {
        std::cout << "leave " << name_ << " " << depth_ << "\n";
        --depth_;
    }
    Guard(const Guard&) = delete;
    Guard& operator=(const Guard&) = delete;
private:
    std::string name_;
    int& depth_;
};

int divide(int a, int b, int& depth) {
    Guard g("divide", depth);
    if (b == 0) throw std::invalid_argument("division by zero");
    return a / b;
}

int main() {
    int depth = 0;
    {
        Guard outer("block", depth);
        std::cout << divide(7, 2, depth) << "\n";
    }
    try {
        Guard g("try", depth);
        std::cout << divide(1, 0, depth) << "\n";
    } catch (const std::invalid_argument& e) {
        std::cout << "caught " << e.what() << "\n";
    }
    for (int i = 0; i < 3; i++) {
        Guard g("loop", depth);
        if (i == 1) continue;
        std::cout << "body " << i << "\n";
    }
    std::cout << "depth " << depth << "\n";
    return 0;
}
