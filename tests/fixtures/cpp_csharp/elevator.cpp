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
enum class Dir { Up, Down, None };
class Elevator { public: explicit Elevator(int id) : id_(id) {} void request(int f) { (f > floor_ ? up_ : down_).insert(f); } bool idle() const { return up_.empty() && down_.empty(); } void step() { if (dir_ == Dir::None) dir_ = !up_.empty() ? Dir::Up : !down_.empty() ? Dir::Down : Dir::None; switch (dir_) { case Dir::Up: ++floor_; if (up_.erase(floor_)) log("open"); if (up_.empty()) dir_ = Dir::None; break; case Dir::Down: --floor_; if (down_.count(floor_) > 0) { down_.erase(floor_); log("open"); } if (down_.empty()) dir_ = Dir::None; break; case Dir::None: break; } ++ticks_; } void log(const std::string& what) { std::cout << "[" << std::setw(3) << ticks_ << "] car " << id_ << " " << what << " @" << floor_ << "\n"; } int ticks() const { return ticks_; } private: int id_, floor_ = 0, ticks_ = 0; Dir dir_ = Dir::None; std::set<int> up_, down_; };
int main() { Elevator e(7); e.request(3); e.request(5); for (int i = 0; i < 4; ++i) e.step(); e.request(1); while (!e.idle()) e.step(); std::cout << e.ticks() << "\n"; }
