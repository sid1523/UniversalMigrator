#include <iostream>
int sum_sq(int n) {
    int s = 0;
    for (int i = 1; i <= n; ++i) s += i * i;
    return s;
}
int main() {
    std::cout << sum_sq(25) << "\n";
    return 0;
}
