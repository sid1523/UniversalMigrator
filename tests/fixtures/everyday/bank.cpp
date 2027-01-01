#include <iostream>
#include <map>
#include <string>
#include <vector>
#include <algorithm>
#include <numeric>
#include <stdexcept>
#include <deque>
#include <stack>
#include <cstdint>
struct Tx { int id; std::string from, to; std::int64_t cents; };
class Insufficient : public std::runtime_error { public: explicit Insufficient(const std::string& w) : std::runtime_error("insufficient funds: " + w) {} };
class Bank { std::map<std::string, std::int64_t> bal; std::vector<Tx> log; int next = 1;
public:
    void open(const std::string& n, std::int64_t c) { bal[n] = c; }
    int move(const std::string& a, const std::string& b, std::int64_t c) { if (bal.at(a) < c) throw Insufficient(a); bal[a] -= c; bal[b] += c; log.push_back({next, a, b, c}); return next++; }
    std::int64_t total() const { std::int64_t t = 0; for (const auto& kv : bal) t += kv.second; return t; }
    const std::vector<Tx>& history() const { return log; }
    std::int64_t of(const std::string& n) const { auto it = bal.find(n); return it == bal.end() ? -1 : it->second; }
};
std::uint32_t fnv(const std::string& s) { std::uint32_t h = 2166136261u; for (char c : s) { h ^= static_cast<unsigned char>(c); h *= 16777619u; } return h; }
int main() {
    Bank b; b.open("ann", 10000); b.open("bob", 250);
    std::cout << b.move("ann", "bob", 1234) << " " << b.move("bob", "ann", 84) << "\n";
    try { b.move("bob", "cy", 999999); } catch (const Insufficient& e) { std::cout << e.what() << "\n"; }
    try { b.move("zed", "cy", 1); } catch (const std::out_of_range&) { std::cout << "no account\n"; }
    for (const auto& t : b.history()) std::cout << t.id << " " << t.from << "->" << t.to << " " << t.cents << "\n";
    std::cout << b.total() << " " << b.of("ann") << " " << b.of("bob") << " " << b.of("x") << " " << fnv("hello") << "\n";
    std::vector<int> v(10); std::iota(v.begin(), v.end(), 1); std::reverse(v.begin(), v.begin() + 5); std::cout << std::accumulate(v.begin(), v.end(), 0) << " " << *std::max_element(v.begin(), v.end()) << " " << std::count_if(v.begin(), v.end(), [](int x) { return x % 2 == 0; }) << "\n";
    std::deque<int> d; for (int i = 0; i < 6; i++) { if (i % 2) d.push_front(i); else d.push_back(i); } for (int x : d) std::cout << x; std::cout << "\n";
    std::stack<char> st; std::string s = "{[()]}("; bool ok = true; for (char c : s) { if (c == '(' || c == '[' || c == '{') st.push(c); else { char o = st.top(); st.pop(); ok = ok && ((c == ')' && o == '(') || (c == ']' && o == '[') || (c == '}' && o == '{')); } } std::cout << (ok && st.empty() ? "balanced" : "open") << st.size() << "\n";
}
