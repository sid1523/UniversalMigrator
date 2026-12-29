#include <iostream>
bool is_prime(int n) {
    if (n < 2) return false;
    for (int d = 2; d * d <= n; ++d) {
        if (n % d == 0) return false;
    }
    return true;
}
int main() {
    int c = 0;
    for (int i = 2; i <= 100; ++i) if (is_prime(i)) ++c;
    std::cout << c << "\n";
    return 0;
}
