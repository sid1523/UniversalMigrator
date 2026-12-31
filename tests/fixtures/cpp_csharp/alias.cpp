#include <algorithm>
#include <iostream>
#include <string>
#include <vector>
#include <utility>
struct In { std::vector<int> d; std::string n; };
struct Out { In a; In b; std::pair<int, In> p; int k[3] = {1, 2, 3}; };
void change(Out o) { o.a.d.push_back(1); o.k[0] = 99; }
void changeRef(Out& o) { o.a.d.push_back(1); o.k[0] = 99; }
In make() { In i; i.d = {5, 6}; i.n = "made"; return i; }
struct Holder { In& r; const std::string& s; int& n; Holder(In& r, const std::string& s, int& n) : r(r), s(s), n(n) {} void go() { r.d.clear(); n++; } };
int& pick(std::vector<int>& v, int i) { return v[i]; }
const std::string& longer(const std::string& a, const std::string& b) { return a.size() >= b.size() ? a : b; }
int main() {
    Out o; o.a.d = {1, 2}; change(o); std::cout << o.a.d.size() << o.k[0] << "\n"; changeRef(o); std::cout << o.a.d.size() << o.k[0] << "\n";
    Out c = o; c.a.d[0] = 50; c.p.second.n = "x"; std::cout << o.a.d[0] << o.p.second.n << "|" << c.p.second.n << "\n";
    In& r = o.a; o.a = make(); std::cout << r.n << r.d.size() << "\n";
    std::vector<In> v{o.a, o.b}; In* p = &v[0]; std::swap(v[0], v[1]); std::cout << p->n << "|" << v[1].n << v[1].d.size() << "\n";
    In& second = v[1]; std::sort(v.begin(), v.end(), [](const In& a, const In& b) { return a.d.size() > b.d.size(); }); std::cout << second.n << "|" << v[0].n << v[0].d.size() << v[1].d.size() << "\n";
    int n = 1; std::string s = "one"; Holder h(o.a, s, n); h.go(); s = "changed"; std::cout << o.a.d.size() << n << h.s << "\n";
    std::vector<int> w{3, 1, 2}; pick(w, 1) = 9; int& e = w[0]; e += 5; std::cout << w[0] << w[1] << "\n";
    auto it = std::find(w.begin(), w.end(), 9); *it = 4; std::cout << w[1] << it - w.begin() << "\n";
    for (auto x : v) x.n += "!"; std::cout << v[0].n << "\n"; for (auto& x : v) x.n += "!"; std::cout << v[0].n << "\n";
    std::vector<std::vector<int>> grid(2, std::vector<int>(3, 1)); grid[0][0] = 7; std::cout << grid[1][0] << grid[0][0] << "\n";
    auto row = grid[0]; row[1] = 8; std::cout << grid[0][1] << "\n"; grid.push_back(grid[0]); grid[2][2] = 3; std::cout << grid[0][2] << "\n";
    std::string q = std::move(s); std::cout << s.size() << q << "\n"; std::vector<int> mv = std::move(w); std::cout << w.size() << mv.size() << "\n";
    int arr[2][2] = {{1, 2}, {3, 4}}; int* ap = arr[1]; ap[0] = 9; *(ap + 1) = 8; std::cout << arr[1][0] << arr[1][1] << "\n";
    int* np = &n; int** npp = &np; **npp = 77; std::cout << n << "\n"; std::cout << longer("ab", s = "abc") << "\n";
    std::pair<std::string, int> a1{"z", 1}, b1 = a1; b1.first = "y"; std::cout << a1.first << (b1 < a1) << (a1 == b1) << "\n";
}
