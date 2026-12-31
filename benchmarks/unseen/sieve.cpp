#include <iostream>
#include <vector>
#include <numeric>
#include <algorithm>

std::vector<int> primes(int n) {
    std::vector<bool> composite(n + 1, false);
    std::vector<int> out;
    for (int i = 2; i <= n; ++i) {
        if (composite[i]) continue;
        out.push_back(i);
        for (long long j = 1LL * i * i; j <= n; j += i) composite[j] = true;
    }
    return out;
}

int gcd(int a, int b) { return b == 0 ? a : gcd(b, a % b); }

int main() {
    std::vector<int> p = primes(60);
    std::cout << p.size() << " " << p.back() << "\n";
    int sum = std::accumulate(p.begin(), p.end(), 0);
    std::cout << sum << "\n";
    std::vector<int> q(p);
    std::reverse(q.begin(), q.end());
    for (int i = 0; i < 5; ++i) std::cout << q[i] << (i < 4 ? "," : "\n");
    std::sort(q.begin(), q.end());
    std::cout << q[0] << " " << gcd(p[3] * 12, 84) << " " << std::max(q[1], q[2]) << "\n";
    unsigned int h = 2166136261u;
    for (int x : p) { h ^= static_cast<unsigned int>(x); h *= 16777619u; }
    std::cout << h << "\n";
}
