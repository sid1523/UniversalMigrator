#include <cstddef>
#include <iostream>
#include <vector>

using Matrix = std::vector<std::vector<int>>;

std::vector<int> primes(int limit) {
    std::vector<bool> composite(limit + 1, false);
    std::vector<int> found;
    for (int n = 2; n <= limit; ++n) {
        if (composite[n]) continue;
        found.push_back(n);
        for (int m = n * n; m <= limit; m += n) composite[m] = true;
    }
    return found;
}

int gcd(int a, int b) { return b == 0 ? a : gcd(b, a % b); }

Matrix multiply(const Matrix& a, const Matrix& b) {
    Matrix out(a.size(), std::vector<int>(b[0].size(), 0));
    for (std::size_t i = 0; i < a.size(); ++i)
        for (std::size_t j = 0; j < b[0].size(); ++j)
            for (std::size_t k = 0; k < b.size(); ++k) out[i][j] += a[i][k] * b[k][j];
    return out;
}

int main() {
    for (int p : primes(40)) std::cout << p << " ";
    std::cout << "\n" << gcd(84, 36) << " " << -7 / 2 << " " << -7 % 3 << "\n";
    for (const auto& row : multiply({{1, 2}, {3, 4}}, {{5, 6}, {7, 8}})) {
        std::cout << row[0] << " " << row[1] << "\n";
    }
}
