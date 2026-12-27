#include <algorithm>
#include <cctype>
#include <iostream>
#include <map>
#include <set>
#include <string>
#include <vector>
#include <unordered_map>
#include <deque>
#include <queue>
#include <stack>
std::string trim(const std::string& s) { size_t a = s.find_first_not_of(" \t"); if (a == std::string::npos) return ""; size_t b = s.find_last_not_of(" \t"); return s.substr(a, b - a + 1); }
std::vector<std::string> split(const std::string& s, char sep) { std::vector<std::string> out; std::string cur; for (char c : s) { if (c == sep) { out.push_back(cur); cur.clear(); } else cur += c; } out.push_back(cur); return out; }
int main() {
    std::string s = "Hello, World"; std::transform(s.begin(), s.end(), s.begin(), ::toupper); std::cout << s << "\n"; for (char& c : s) c = std::tolower(c); s[0] = 'J'; std::cout << s << s.find("world") << (s.find("zz") == std::string::npos) << "\n";
    std::string r(s.rbegin(), s.rend()); std::reverse(s.begin(), s.end()); std::cout << r << (r == s) << "\n"; std::sort(r.begin(), r.end()); std::cout << r << "\n"; std::cout << "[" << trim("  a b ") << "]" << split("a,b,,c", ',').size() << "\n";
    s.insert(2, "XX"); s.erase(0, 1); s.replace(0, 2, "__"); s += '!'; s.append("ab"); s.pop_back(); std::cout << s << s.back() << s.front() << s.rfind('o') << "\n"; std::swap(s[0], s[1]); s[2]++; std::cout << s << "\n";
    std::cout << (std::string("a") < "b") << ("abc" < std::string("abd")) << std::string("b").compare("a") << std::isdigit('4') / std::max(1, std::isdigit('4')) << "\n";
    std::map<std::string, std::vector<int>> m; m["x"].push_back(1); m["x"].push_back(2); m["y"]; std::cout << m.size() << m["x"].size() << m.count("z") << "\n"; auto it = m.find("x"); it->second.push_back(5); std::cout << it->first << m.at("x").size() << (m.find("q") == m.end()) << "\n";
    std::map<int, std::string, std::greater<int>> g{{1, "a"}, {3, "c"}, {2, "b"}}; for (const auto& kv : g) std::cout << kv.first << kv.second; std::cout << "\n"; auto res = g.insert({3, "zz"}); std::cout << res.second << res.first->second << "\n"; g.erase(3); for (auto i = g.begin(); i != g.end(); ++i) std::cout << i->first; std::cout << "\n";
    for (auto i = g.begin(); i != g.end();) { if (i->first == 2) i = g.erase(i); else ++i; } std::cout << g.size() << "\n"; std::set<char> cs(s.begin(), s.end()); for (char c : cs) std::cout << c; std::cout << *cs.begin() << "\n"; std::set<std::pair<int, int>> ps; ps.insert({2, 1}); ps.emplace(1, 9); ps.insert({2, 1}); std::cout << ps.size() << ps.begin()->second << "\n";
    try { m.at("nope"); } catch (const std::out_of_range& e) { std::cout << e.what() << "\n"; } try { std::vector<int> v(2); v.at(5) = 1; } catch (std::exception& e) { std::cout << e.what() << "\n"; }
    std::unordered_map<std::string, int> u; u["a"]++; u["a"] += 5; ++u["b"]; std::cout << u["a"] << u["b"] << u.size() << "\n"; int tot = 0; if (u.find("a") != u.end()) tot = u.find("a")->second; std::cout << tot << "\n";
    std::priority_queue<int> pq; for (int x : {3, 9, 4}) pq.push(x); std::cout << pq.top(); pq.pop(); std::cout << pq.top() << "\n"; std::priority_queue<std::pair<int, int>, std::vector<std::pair<int, int>>, std::greater<std::pair<int, int>>> mn; mn.push({5, 1}); mn.push({2, 7}); mn.emplace(2, 3); auto [a, b] = mn.top(); std::cout << a << b << "\n";
    std::deque<int> d{1, 2}; d.push_front(0); d.pop_back(); std::cout << d.front() << d.back() << d.size() << "\n"; std::stack<std::string> st; st.push("p"); st.top() += "q"; std::cout << st.top() << "\n"; std::queue<int> q; q.push(1); q.push(2); q.pop(); std::cout << q.front() << "\n"; auto mb = m.lower_bound("xx"); std::cout << mb->first << "\n"; auto pr = m.begin(); std::advance(pr, 1); std::cout << pr->first << std::next(m.begin())->first << "\n";
}
