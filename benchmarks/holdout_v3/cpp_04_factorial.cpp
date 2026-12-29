#include <iostream>
long long fact(int n) {
    long long r = 1;
    for (int i = 2; i <= n; ++i) r *= i;
    return r;
}
int main() {
    std::cout << fact(15) << "\n";
    return 0;
}
