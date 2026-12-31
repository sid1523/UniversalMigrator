#include <iostream>
#include <vector>
#include <string>
#include <map>
#include <set>
#include <memory>
#include <algorithm>
#include <functional>
#include <stdexcept>
#include <iomanip>
#include <numeric>
#include <queue>
#include <stack>
#include <deque>
#include <optional>
#include <sstream>
#include <cstdint>
#include <cmath>
template <typename T> class Grid { int w_, h_; std::vector<T> cells_; public: Grid(int w, int h, const T& init = T()) : w_(w), h_(h), cells_(static_cast<std::size_t>(w * h), init) {} T& at(int x, int y) { check(x, y); return cells_[y * w_ + x]; } const T& at(int x, int y) const { check(x, y); return cells_[y * w_ + x]; } int width() const { return w_; } int height() const { return h_; } template <typename F> Grid<T> map(F f) const { Grid<T> g(w_, h_); for (int y = 0; y < h_; ++y) for (int x = 0; x < w_; ++x) g.at(x, y) = f(at(x, y), x, y); return g; } private: void check(int x, int y) const { if (x < 0 || y < 0 || x >= w_ || y >= h_) throw std::out_of_range("(" + std::to_string(x) + "," + std::to_string(y) + ")"); } };
template <typename T> std::ostream& operator<<(std::ostream& os, const Grid<T>& g) { for (int y = 0; y < g.height(); ++y) { for (int x = 0; x < g.width(); ++x) os << (x ? " " : "") << g.at(x, y); os << '\n'; } return os; }
template <typename T, typename Cmp = std::less<T>> void insertion(std::vector<T>& v, Cmp cmp = Cmp()) { for (std::size_t i = 1; i < v.size(); ++i) { T x = std::move(v[i]); std::size_t j = i; for (; j > 0 && cmp(x, v[j - 1]); --j) v[j] = std::move(v[j - 1]); v[j] = std::move(x); } }
template <typename It> int countOdd(It b, It e) { int n = 0; for (; b != e; ++b) if (*b % 2) ++n; return n; }
int main() { Grid<int> g(3, 2, 1); g.at(1, 1) = 5; auto h = g.map([](int v, int x, int y) { return v * 10 + x - y; }); std::cout << g << h; try { g.at(3, 0); } catch (const std::out_of_range& e) { std::cout << e.what() << "\n"; } Grid<std::string> s(2, 1); s.at(0, 0) = "hi"; std::cout << s; std::vector<int> v{5, 2, 9, 1}; insertion(v); for (int x : v) std::cout << x; insertion(v, std::greater<int>()); for (int x : v) std::cout << x; std::vector<std::string> w{"b", "a"}; insertion(w, [](const std::string& a, const std::string& b) { return a < b; }); std::cout << w[0] << countOdd(v.begin(), v.end()) << "\n"; }
