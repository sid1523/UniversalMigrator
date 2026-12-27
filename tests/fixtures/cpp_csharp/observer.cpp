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
struct Observer { virtual ~Observer() = default; virtual void notify(const std::string& topic, int v) = 0; };
class Logger : public Observer { std::vector<std::string>* sink; std::string prefix; public: Logger(std::vector<std::string>* s, std::string p) : sink(s), prefix(std::move(p)) {} void notify(const std::string& t, int v) override { sink->push_back(prefix + t + "=" + std::to_string(v)); } };
class Sum : public Observer { int& total; public: explicit Sum(int& t) : total(t) {} void notify(const std::string&, int v) override { total += v; } };
class Subject { std::map<std::string, std::vector<Observer*>> subs; std::map<std::string, int> last; public: void attach(const std::string& t, Observer& o) { subs[t].push_back(&o); } void detach(Observer* o) { for (auto& [t, v] : subs) v.erase(std::remove(v.begin(), v.end(), o), v.end()); } void set(const std::string& t, int v) { int& old = last[t]; if (old == v) return; old = v; for (Observer* o : subs[t]) o->notify(t, v); } };
int main() { std::vector<std::string> log; int total = 0; Logger a(&log, "A:"), b(&log, "B:"); Sum s(total); Subject sub; sub.attach("t", a); sub.attach("t", b); sub.attach("t", s); sub.attach("p", s); sub.set("t", 5); sub.set("t", 5); sub.detach(&b); sub.set("t", 7); sub.set("p", 100); for (const auto& l : log) std::cout << l << ' '; std::cout << total << "\n"; }
