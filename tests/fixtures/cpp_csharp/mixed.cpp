#include <iostream>
#include <string>
#include <vector>
#include <array>
#include <map>
#include <algorithm>
#include <numeric>
#define SQ(x) ((x) * (x))
#define LOG(m) std::cout << __LINE__ << ":" << m << "\n"
enum Level { LOW = 1, MID, HIGH = 10, TOP }; enum class Bit : unsigned char { A = 1, B = 2, C = 4 };
constexpr Bit operator|(Bit a, Bit b) { return static_cast<Bit>(static_cast<unsigned char>(a) | static_cast<unsigned char>(b)); } constexpr bool has(Bit s, Bit f) { return (static_cast<unsigned char>(s) & static_cast<unsigned char>(f)) != 0; }
Level& operator++(Level& l) { l = l == LOW ? MID : HIGH; return l; }
class Frac { long n, d; static long g(long a, long b) { return b == 0 ? (a < 0 ? -a : a) : g(b, a % b); } public: Frac(long n = 0, long d = 1) : n(n / g(n, d)), d(d / g(n, d)) { if (this->d < 0) { this->n = -this->n; this->d = -this->d; } } Frac& operator+=(const Frac& o) { *this = Frac(n * o.d + o.n * d, d * o.d); return *this; } friend Frac operator+(Frac a, const Frac& b) { return a += b; } friend bool operator<(const Frac& a, const Frac& b) { return a.n * b.d < b.n * a.d; } friend std::ostream& operator<<(std::ostream& os, const Frac& f) { os << f.n; if (f.d != 1) os << '/' << f.d; return os; } Frac& operator++() { n += d; return *this; } Frac operator++(int) { Frac t = *this; ++*this; return t; } };
class Date { int y_, m_, d_; public: Date(int y, int m, int d) : y_(y), m_(m), d_(d) {} static bool leap(int y) { return (y % 4 == 0 && y % 100 != 0) || y % 400 == 0; } static int dim(int y, int m) { static const int t[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31}; return m == 2 && leap(y) ? 29 : t[m - 1]; } Date next() const { Date r = *this; if (++r.d_ > dim(y_, m_)) { r.d_ = 1; if (++r.m_ > 12) { r.m_ = 1; ++r.y_; } } return r; } std::string iso() const { auto pad = [](int v) { return v < 10 ? "0" + std::to_string(v) : std::to_string(v); }; return std::to_string(y_) + "-" + pad(m_) + "-" + pad(d_); } };
int calls() { static int n = 0; static std::vector<int> seen; seen.push_back(++n); return (int)seen.size() * 10 + n; }
void fill(int* a, int n, int v) { for (int i = 0; i < n; ++i) a[i] = v + i; } int total(const int* b, const int* e) { int s = 0; while (b != e) s += *b++; return s; } void incr(int* p) { ++*p; (*p) += 2; } void two(int& a, int& b) { int t = a; a = b; b = t; }
struct Pt { int x; int y; }; Pt mid(Pt a, Pt b) { a.x = (a.x + b.x) / 2; a.y = (a.y + b.y) / 2; return a; }
int main() {
    LOG(SQ(3 + 1)); Level l = LOW; ++l; std::cout << l << TOP << (l < HIGH) << "\n"; Bit s = Bit::A | Bit::C; std::cout << has(s, Bit::B) << has(s, Bit::C) << "\n";
    Frac f(1, 2); f += Frac(1, 3); std::cout << f << " " << f + 2 << " " << (Frac(1, 3) < Frac(1, 2)) << " "; Frac o = f++; std::cout << o << " " << f << "\n";
    Date d(2023, 12, 30); for (int i = 0; i < 3; ++i) d = d.next(); std::cout << d.iso() << " " << Date(2024, 2, 28).next().iso() << "\n"; calls(); std::cout << calls() << "\n";
    int a[5]; fill(a, 5, 3); std::cout << total(a, a + 5) << total(&a[1], &a[3]) << "\n"; int q = 1; incr(&q); std::cout << q << "\n"; int z = 9; two(q, z); two(a[0], a[4]); std::cout << q << z << a[0] << a[4] << "\n"; int* dyn = new int[4](); dyn[2] = 5; std::cout << dyn[0] + dyn[2] << "\n"; delete[] dyn;
    Pt p{2, 4}, r{4, 8}; Pt mm = mid(p, r); std::cout << mm.x << mm.y << p.x << "\n"; const auto& [px, py] = mm; std::cout << px + py << "\n"; Pt* pp = &p; pp->x = 40; Pt cp = *pp; cp.y = 0; std::cout << p.x << p.y << "\n";
    std::vector<int> v(5); std::iota(v.begin(), v.end(), 1); v.insert(v.begin() + 2, 99); v.erase(v.begin()); std::rotate(v.begin(), v.begin() + 1, v.end()); for (std::size_t i = 0; i < v.size(); ++i) std::cout << v[i] << (i + 1 < v.size() ? "," : "\n"); std::vector<int> w(v.begin() + 1, v.end()); w.resize(6, -1); std::cout << w.size() << w.back() << *std::max_element(w.begin(), w.end()) << "\n";
}
