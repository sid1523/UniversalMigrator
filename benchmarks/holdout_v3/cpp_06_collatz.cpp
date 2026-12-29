#include <iostream>
int collatz(int n) {
    int s = 0;
    while (n != 1) { n = (n % 2 == 0) ? (n / 2) : (3 * n + 1); ++s; }
    return s;
}
int main() {
    std::cout << collatz(19) << "\n";
    return 0;
}
