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
struct Node { char ch; int freq; std::shared_ptr<Node> left, right; Node(char c, int f, std::shared_ptr<Node> l = nullptr, std::shared_ptr<Node> r = nullptr) : ch(c), freq(f), left(l), right(r) {} bool leaf() const { return !left && !right; } };
using NodePtr = std::shared_ptr<Node>;
struct Cmp { bool operator()(const NodePtr& a, const NodePtr& b) const { return a->freq != b->freq ? a->freq > b->freq : a->ch > b->ch; } };
void codes(const NodePtr& n, const std::string& pre, std::map<char, std::string>& out) { if (!n) return; if (n->leaf()) { out[n->ch] = pre.empty() ? "0" : pre; return; } codes(n->left, pre + '0', out); codes(n->right, pre + '1', out); }
int main() { const std::string text = "abracadabra alakazam"; std::map<char, int> freq; for (char c : text) ++freq[c]; std::priority_queue<NodePtr, std::vector<NodePtr>, Cmp> pq; for (const auto& [c, f] : freq) pq.push(std::make_shared<Node>(c, f)); while (pq.size() > 1) { NodePtr a = pq.top(); pq.pop(); NodePtr b = pq.top(); pq.pop(); pq.push(std::make_shared<Node>(std::min(a->ch, b->ch), a->freq + b->freq, a, b)); } std::map<char, std::string> table; codes(pq.top(), "", table); std::string bits; for (char c : text) bits += table[c]; for (auto& [c, s] : table) std::cout << "'" << c << "' " << s << "\n"; std::cout << bits << " " << bits.size() << "\n"; std::string back; NodePtr cur = pq.top(); for (char b : bits) { cur = b == '0' ? cur->left : cur->right; if (cur->leaf()) { back += cur->ch; cur = pq.top(); } } std::cout << (back == text ? "ok" : "BAD") << "\n"; }
