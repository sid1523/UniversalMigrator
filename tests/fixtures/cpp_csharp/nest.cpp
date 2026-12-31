#include <algorithm>
#include <functional>
#include <iostream>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <vector>
class Matrix { std::size_t r, c; std::vector<double> d; public: Matrix(std::size_t r, std::size_t c, double v = 0) : r(r), c(c), d(r * c, v) {} double& operator()(std::size_t i, std::size_t j) { return d[i * c + j]; } double operator()(std::size_t i, std::size_t j) const { return d[i * c + j]; } friend Matrix operator*(const Matrix& a, const Matrix& b) { Matrix o(a.r, b.c); for (std::size_t i = 0; i < a.r; ++i) for (std::size_t j = 0; j < b.c; ++j) for (std::size_t k = 0; k < a.c; ++k) o(i, j) += a(i, k) * b(k, j); return o; } static Matrix eye(std::size_t n) { Matrix m(n, n); for (std::size_t i = 0; i < n; ++i) m(i, i) = 1; return m; } bool operator==(const Matrix& o) const { return d == o.d; } };
struct Event { int when; std::string what; std::function<void()> act; };
class Bus { std::map<std::string, std::vector<std::function<void(const std::string&)>>> subs; public: void on(const std::string& t, std::function<void(const std::string&)> f) { subs[t].push_back(std::move(f)); } int emit(const std::string& t, const std::string& m) { auto it = subs.find(t); if (it == subs.end()) return 0; for (auto& f : it->second) f(m); return static_cast<int>(it->second.size()); } };
class Lru { struct Item { int k; std::string v; long stamp; }; std::vector<Item> items; std::size_t cap; long clock = 0; public: explicit Lru(std::size_t c) : cap(c) {} std::optional<std::string> get(int k) { for (auto& i : items) if (i.k == k) { i.stamp = ++clock; return i.v; } return std::nullopt; } void put(int k, const std::string& v) { for (Item& i : items) if (i.k == k) { i.v = v; i.stamp = ++clock; return; } if (items.size() == cap) { auto old = std::min_element(items.begin(), items.end(), [](const Item& a, const Item& b) { return a.stamp < b.stamp; }); items.erase(old); } items.push_back({k, v, ++clock}); } };
class Shape { public: enum class Kind { Circle, Square }; virtual ~Shape() {} virtual Kind kind() const = 0; virtual double area() const { return 0; } }; class Sq : public Shape { double s; public: Sq(double s) : s(s) {} Kind kind() const override { return Kind::Square; } double area() const override { return s * s; } };
const char* name(Shape::Kind k) { switch (k) { case Shape::Kind::Circle: return "circle"; case Shape::Kind::Square: return "square"; } return "?"; }
struct Tnode { std::string n; std::vector<std::shared_ptr<Tnode>> kids; explicit Tnode(std::string n) : n(std::move(n)) {} std::shared_ptr<Tnode> add(const std::string& s) { kids.push_back(std::make_shared<Tnode>(s)); return kids.back(); } int depth() const { int m = 0; for (const auto& k : kids) m = std::max(m, k->depth()); return m + 1; } };
void dump(const std::shared_ptr<Tnode>& t, int ind) { std::cout << std::string(ind * 2, ' ') << t->n << "\n"; for (auto& k : t->kids) dump(k, ind + 1); }
int main() {
    Matrix m(2, 2); m(0, 0) = 1; m(0, 1) = 2; m(1, 0) = 3; m(1, 1) = 4; const Matrix p = m * m; std::cout << p(0, 0) << p(1, 1) << (m * Matrix::eye(2) == m) << (p == m) << "\n";
    Bus b; std::vector<std::string> log; b.on("a", [&log](const std::string& s) { log.push_back("1" + s); }); b.on("a", [&](const std::string& s) { log.push_back("2" + s); }); std::cout << b.emit("a", "x") << b.emit("q", "y") << log.size() << log[1] << "\n";
    Lru c(2); c.put(1, "one"); c.put(2, "two"); c.get(1); c.put(3, "three"); std::cout << c.get(2).has_value() << *c.get(1) << c.get(3)->size() << "\n";
    std::vector<std::unique_ptr<Shape>> v; v.push_back(std::make_unique<Sq>(1.5)); std::cout << name(v[0]->kind()) << v[0]->area() << "\n";
    auto root = std::make_shared<Tnode>("root"); root->add("a")->add("b"); root->add("c"); dump(root, 0); std::cout << root->depth() << "\n"; auto copy = *root; copy.n = "copy"; copy.kids[0]->n = "shared"; std::cout << root->n << root->kids[0]->n << "\n";
    std::vector<Event> ev; int state = 0; ev.push_back({3, "c", [&state] { state += 3; }}); ev.push_back({1, "a", [&state] { state *= 5; }}); ev.push_back({2, "b", [&state] { state += 1; }}); std::sort(ev.begin(), ev.end(), [](const Event& x, const Event& y) { return x.when < y.when; }); for (const Event& e : ev) { e.act(); std::cout << e.what << state; } std::cout << "\n";
    std::set<std::string> words{"b", "a"}; auto [pos, fresh] = words.insert("c"); std::cout << *pos << fresh << words.insert("a").second << "\n";
}
