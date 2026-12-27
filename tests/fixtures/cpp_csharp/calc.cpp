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
class Stack { static const int kMax = 8; double data[kMax]; int n; public: Stack() : n(0) {} void push(double d) { if (n == kMax) throw std::overflow_error("full"); data[n++] = d; } double pop() { if (n == 0) throw std::underflow_error("empty"); return data[--n]; } int size() const { return n; } };
double rpn(const std::string& e) { Stack s; std::istringstream in(e); for (std::string t; in >> t;) { if (t.size() == 1 && std::string("+-*/").find(t[0]) != std::string::npos) { double b = s.pop(), a = s.pop(); switch (t[0]) { case '+': a += b; break; case '-': a -= b; break; case '*': a *= b; break; default: a /= b; } s.push(a); } else s.push(std::stod(t)); } if (s.size() != 1) throw std::logic_error("left " + std::to_string(s.size())); return s.pop(); }
int main() { for (const std::string& e : std::vector<std::string>{"3 4 + 2 *", "1 +", "1 2", "5 1 2 + 4 * + 3 -", "1 0 /", "0 0 /", "1 1 1 1 1 1 1 1 1"}) { try { std::cout << rpn(e) << "\n"; } catch (const std::runtime_error& x) { std::cout << "rt " << x.what() << "\n"; } catch (const std::logic_error& x) { std::cout << "lg " << x.what() << "\n"; } } }
