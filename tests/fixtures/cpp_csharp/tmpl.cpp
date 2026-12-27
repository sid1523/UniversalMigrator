#include <array>
#include <iostream>
#include <optional>
#include <stdexcept>
#include <string>
#include <tuple>
#include <vector>
#include <map>
namespace geo { struct V { int x = 0, y = 0; V operator+(const V& o) const { return {x + o.x, y + o.y}; } V& operator+=(const V& o) { x += o.x; y += o.y; return *this; } bool operator==(const V& o) const { return x == o.x && y == o.y; } bool operator<(const V& o) const { return x != o.x ? x < o.x : y < o.y; } V operator-() const { return {-x, -y}; } int operator[](int i) const { return i ? y : x; } }; V operator*(int k, const V& v) { return {k * v.x, k * v.y}; } std::ostream& operator<<(std::ostream& o, V v) { return o << v.x << "/" << v.y; } int norm(const V& v) { return v.x * v.x + v.y * v.y; } }
template <typename T, int N> class Ring { std::array<T, N> a{}; int at = 0, n = 0; public: void put(const T& x) { a[(at + n) % N] = x; if (n < N) ++n; else at = (at + 1) % N; } T get(int i) const { if (i >= n) throw std::out_of_range("ring"); return a[(at + i) % N]; } int size() const { return n; } template <typename F> void each(F f) const { for (int i = 0; i < n; ++i) f(get(i)); } };
template <typename T> T sum(const std::vector<T>& v) { T t{}; for (const auto& x : v) t += x; return t; }
template <typename K, typename V> std::vector<K> keys(const std::map<K, V>& m) { std::vector<K> r; for (const auto& [k, v] : m) r.push_back(k); return r; }
template <typename T> void show(const T& x) { std::cout << "g" << x << " "; } void show(int x) { std::cout << "i" << x << " "; }
template <typename T> struct Tree { struct Node { T v; Node* l = nullptr; Node* r = nullptr; Node(T v) : v(v) {} }; Node* root = nullptr; int n = 0; void add(const T& v) { Node** p; if (!root) { root = new Node(v); n++; return; } Node* c = root; while (true) { if (v < c->v) { if (!c->l) { c->l = new Node(v); n++; return; } c = c->l; } else { if (!c->r) { c->r = new Node(v); n++; return; } c = c->r; } } } void walk(Node* p, std::vector<T>& out) const { if (!p) return; walk(p->l, out); out.push_back(p->v); walk(p->r, out); } };
std::optional<int> half(int x) { if (x % 2) return std::nullopt; return x / 2; }
std::tuple<int, std::string, double> tup() { return {1, "t", 2.5}; }
struct Agg { int a; std::string s = "def"; std::vector<int> v; };
int over(int) { return 1; } int over(double) { return 2; } int over(const std::string&) { return 3; } int over(bool) { return 4; } int def(int a, int b = 5) { return a * b; }
int main() {
    using geo::V; V a{1, 2}, b{3, 4}; a += b; std::cout << a + b << " " << 2 * a << " " << -a << " " << (a == V{4, 6}) << a[1] << norm(a) << "\n"; std::map<V, int> mv; mv[a] = 1; mv[b] = 2; std::cout << mv.begin()->second << "\n";
    Ring<int, 3> r; for (int i = 0; i < 5; i++) r.put(i); r.each([](int x) { std::cout << x; }); Ring<std::string, 2> rs; rs.put("a"); std::cout << rs.get(0) << rs.size() << "\n"; try { rs.get(1); } catch (const std::out_of_range& e) { std::cout << e.what() << "\n"; }
    std::cout << sum(std::vector<double>{1.5, 2}) << sum<std::string>({"x", "y"}) << sum(std::vector<V>{a, b}) << keys(std::map<int, char>{{4, 'a'}, {2, 'b'}})[0] << "\n"; show(1); show('c'); show("s"); show(2.5); std::cout << "\n";
    Tree<int> t; for (int x : {5, 2, 8, 1}) t.add(x); std::vector<int> o; t.walk(t.root, o); for (int x : o) std::cout << x; std::cout << t.n << "\n";
    auto h = half(6); std::cout << h.has_value() << *h << half(3).value_or(-1) << (half(3) ? 1 : 0) << "\n"; h = std::nullopt; std::cout << (h == std::nullopt) << "\n"; auto [i, s, d] = tup(); std::cout << i << s << d << std::get<1>(tup()) << "\n";
    Agg g{1}; Agg g2{2, "z", {1, 2}}; std::cout << g.s << g.v.size() << g2.s << g2.v[1] << "\n"; std::cout << over(1) << over(1.0) << over("s") << over('c') << over(true) << over(2.0f) << def(2) << def(2, 3) << "\n";
    constexpr int N = 4; int arr[N] = {1, 2}; int tot = 0; for (int x : arr) tot += x; std::cout << tot << sizeof(arr) / sizeof(arr[0]) << "\n"; std::array<int, 3> q{3, 2, 1}; auto q2 = q; q2[0] = 9; std::cout << q[0] << q2[0] << q.size() << "\n";
    switch (tot) { case 1: std::cout << "one"; case 3: std::cout << "three"; case 4: std::cout << "four"; break; default: std::cout << "no"; } std::cout << "\n"; int cnt = 0; do { if (cnt == 2) continue; cnt++; } while (cnt < 2); std::cout << cnt << "\n";
}
