#include <iostream>
long long ipow(long long b, int e) {
    long long r = 1;
    while (e > 0) {
        if (e & 1) r *= b;
        b *= b;
        e >>= 1;
    }
    return r;
}
int main() {
    std::cout << ipow(3, 12) << "\n";
    return 0;
}
