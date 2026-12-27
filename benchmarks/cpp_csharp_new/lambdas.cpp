#include <algorithm>
#include <functional>
#include <iostream>
#include <numeric>
#include <vector>

std::function<int()> counter(int start) {
    int n = start;
    return [n]() mutable { return n++; };
}

int applyTwice(const std::function<int(int)>& f, int x) { return f(f(x)); }

int main() {
    auto c1 = counter(5);
    auto c2 = c1;
    c1();
    c1();
    std::cout << c1() << " " << c2() << "\n";
    int calls = 0;
    int base = 10;
    auto add = [base, &calls](int x) {
        ++calls;
        return x + base;
    };
    base = 1000;
    std::cout << applyTwice(add, 1) << " " << calls << "\n";
    std::vector<int> v{5, 3, 8, 1, 9, 2};
    std::sort(v.begin(), v.end(), [](int a, int b) { return a > b; });
    for (int x : v) std::cout << x << ' ';
    std::cout << '\n' << std::accumulate(v.begin(), v.end(), 0) << " "
              << std::count_if(v.begin(), v.end(), [](int x) { return x % 2 == 1; }) << "\n";
    std::vector<std::function<int(int)>> ops;
    for (int k = 1; k <= 3; ++k) ops.push_back([k](int x) { return x * k; });
    int acc = 1;
    for (const auto& op : ops) acc = op(acc) + 1;
    std::cout << acc << "\n";
    return 0;
}
