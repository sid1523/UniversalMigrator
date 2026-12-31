#include <algorithm>
#include <functional>
#include <iostream>
#include <numeric>
#include <string>
#include <vector>
std::function<int(int)> adder(int n) { return [n](int x) { return x + n; }; }
std::function<int()> counter() { int c = 0; return [c]() mutable { return ++c; }; }
int applyf(const std::function<int(int)>& f, int x) { return f(x); }
template <typename F> int twice(F f, int x) { return f(f(x)); }
int dbl(int x) { return 2 * x; }
void each(std::vector<int>& v, const std::function<void(int&)>& f) { for (int& x : v) f(x); }
struct Acc { int sum = 0; void run(const std::vector<int>& v) { std::for_each(v.begin(), v.end(), [this](int x) { sum += x; }); } };
void outer(int& total, const std::string& tag) { auto f = [&](int k) { total += k; std::cout << tag << total; }; f(2); f(3); std::cout << "\n"; }
int main() {
    std::vector<std::function<int()>> fs; for (int i = 0; i < 3; i++) fs.push_back([i] { return i * i; }); for (auto& f : fs) std::cout << f(); std::cout << "\n";
    int k = 5; auto byval = [k] { return k; }; auto byref = [&k] { return k; }; auto all = [=] { return k + 1; }; k = 6; std::cout << byval() << byref() << all() << "\n";
    auto c1 = counter(); c1(); auto c2 = c1; std::cout << c1() << c1() << c2() << "\n";
    std::cout << adder(3)(4) << applyf(adder(1), 1) << applyf(dbl, 4) << twice(dbl, 3) << twice([k](int x) { return x + k; }, 1) << "\n";
    std::vector<int> v{4, 1, 3}; each(v, [](int& x) { x *= 10; }); std::cout << v[0] << v[2] << "\n";
    Acc a; a.run(v); std::cout << a.sum << "\n"; int t = 1; outer(t, "t"); std::cout << t << "\n";
    std::function<int(int)> fib = [&](int n) { return n < 2 ? n : fib(n - 1) + fib(n - 2); }; std::cout << fib(15) << "\n";
    auto gen = [](auto a, auto b) { return a + b; }; std::cout << gen(1, 2) << gen(std::string("a"), "b") << gen(1.5, 1) << "\n";
    std::vector<std::string> w{"bb", "a", "ccc"}; std::vector<int> l; std::transform(w.begin(), w.end(), std::back_inserter(l), [](const std::string& s) { return (int)s.size(); }); std::cout << l[0] << l[1] << l[2] << "\n";
    std::cout << std::accumulate(v.begin(), v.end(), 0.5) << " " << std::accumulate(w.begin(), w.end(), std::string("<"), [](std::string a, const std::string& b) { return a + b; }) << "\n";
    int threshold = 20; std::cout << std::count_if(v.begin(), v.end(), [threshold](int x) { return x > threshold; }) << std::any_of(v.begin(), v.end(), [&](int x) { return x == threshold; }) << "\n";
    v.erase(std::remove_if(v.begin(), v.end(), [](int x) { return x == 10; }), v.end()); std::cout << v.size() << v[1] << "\n";
    auto cmp = [](const std::string& a, const std::string& b) { return a.size() < b.size(); }; std::sort(w.begin(), w.end(), cmp); std::cout << w[0] << w[2] << *std::max_element(w.begin(), w.end(), cmp) << "\n";
    std::function<void()> empty; std::cout << (empty ? 1 : 0) << (fib ? 1 : 0) << "\n"; int z = [&] { int q = 3; return q * k; }(); std::cout << z << "\n";
}
