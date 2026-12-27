#include <iostream>
#include <map>
#include <string>
#include <vector>
int g = 0;
int bump() { g += 10; return 1; }
struct C { int total = 0; int walk(int n) { if (n == 0) return 0; total += walk(n - 1); total += n; return n; } std::vector<int> v; int grow() { v.push_back(7); v.push_back(8); v.push_back(9); return (int)v.size(); } };
int main() {
    std::map<std::string, std::size_t> m;
    m["a"] = m.size(); m["b"] = m.size(); m["c"] = m.size();
    for (auto& [k, v] : m) std::cout << k << v << " ";
    g += bump(); std::cout << g << "\n";
    C c; c.v.push_back(1); c.v[0] = c.grow(); std::cout << c.v[0] << c.v.size() << "\n";
    c.walk(4); std::cout << c.total << "\n";
    int a[3] = {1, 2, 3}; int i = 0; a[i] = ++i; std::cout << a[0] << a[1] << i << "\n";
    unsigned char b = 250; b += 10; std::cout << (int)b << "\n";
    short s = 32767; ++s; std::cout << s << "\n";
    int x = 7; x *= 1.5; std::cout << x << "\n"; x -= 0.5; std::cout << x << "\n";
    unsigned u = 3; std::cout << (u - 4 > 0) << " " << u - 4 << " " << -u << "\n";
    int neg = -1; std::cout << (neg < (int)u) << ((unsigned)neg > u) << "\n";
    std::vector<int> e; std::cout << (e.size() - 1 > 5) << "\n";
    long long big = 1LL << 40; int t = (int)big; std::cout << t << " " << (big >> 38) << " " << (-17 >> 2) << " " << -17 / 4 << " " << -17 % 4 << "\n";
    char ch = 'a'; ch += 1; std::cout << ch << ch + 1 << char(ch + 1) << "\n";
    bool flag = 5; flag = flag + 3; std::cout << flag << true + true << "\n";
    unsigned long long h = 14695981039346656037ULL; for (char q : std::string("hey")) { h ^= (unsigned char)q; h *= 1099511628211ULL; } std::cout << h << "\n";
    for (char q : std::string("\x7f")) std::cout << (int)q << "\n";
}
