#include <iostream>
#include <map>
#include <set>
#include <vector>
#include <string>
#include <algorithm>
#include <memory>
#include <stdexcept>
#include <sstream>
#include <iomanip>
#include <queue>
#include <unordered_map>
struct Item { std::string name; int qty; double price; };
class Shape { public: virtual ~Shape() {} virtual double area() const = 0; virtual std::string id() const { return "shape"; } };
class Sq : public Shape { double s; public: explicit Sq(double x) : s(x) {} double area() const override { return s * s; } std::string id() const override { return "sq"; } };
class Ci : public Shape { double r; public: explicit Ci(double x) : r(x) {} double area() const override { return 3.0 * r * r; } };
template <typename T> T best(const std::vector<T>& v) { T b = v[0]; for (const T& x : v) if (b < x) b = x; return b; }
int parse(const std::string& s) { if (s.empty()) throw std::invalid_argument("empty"); return std::stoi(s); }
int main() {
    std::map<std::string, Item> m; m["b"] = {"bolt", 5, 0.25}; m["a"] = {"axle", 2, 19.5}; m["b"].qty += 7;
    for (const auto& kv : m) std::cout << kv.first << ":" << kv.second.name << " " << kv.second.qty << " " << std::fixed << std::setprecision(2) << kv.second.price * kv.second.qty << "\n";
    std::vector<int> v = {5, 3, 9, 1, 7}; std::sort(v.begin(), v.end(), [](int a, int b) { return a > b; }); for (int x : v) std::cout << x << " "; std::cout << best(v) << "\n";
    std::vector<std::unique_ptr<Shape>> s; s.push_back(std::make_unique<Sq>(2.0)); s.push_back(std::make_unique<Ci>(1.5)); double t = 0; for (const auto& p : s) { t += p->area(); std::cout << p->id() << " "; } std::cout << t << "\n";
    for (const char* w : {"42", "", "-7"}) try { std::cout << parse(w) << "\n"; } catch (const std::invalid_argument& e) { std::cout << "bad " << e.what() << "\n"; }
    std::unordered_map<std::string, int> c; std::istringstream in("a b a c b a"); std::string w; while (in >> w) c[w]++; std::set<std::string> ks; for (const char* z : {"a", "b", "c"}) if (c.count(z)) ks.insert(z); for (const auto& k : ks) std::cout << k << c[k] << " "; std::cout << "\n";
    std::priority_queue<int> q; for (int x : v) q.push(x * 3 % 11); while (!q.empty()) { std::cout << q.top() << ","; q.pop(); } std::cout << "\n";
    std::ostringstream o; o << std::setw(6) << std::setfill('*') << 42 << std::hex << 255; std::cout << o.str() << " " << std::string("hello").substr(1, 3) << " " << (m.find("z") == m.end()) << "\n"; unsigned long long big = 18446744073709551615ULL; std::cout << std::dec << big << " " << big / 10 << "\n";
}
