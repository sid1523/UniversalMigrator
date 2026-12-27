#include <iostream>
#include <string>
#include <vector>
#include <map>
#include <algorithm>
#include <iomanip>
#include <memory>
#include <cstdint>
class Rng { std::uint32_t s; public: explicit Rng(std::uint32_t seed) : s(seed) {} std::uint32_t next() { s ^= s << 13; s ^= s >> 17; s ^= s << 5; return s; } int range(int lo, int hi) { return lo + static_cast<int>(next() % static_cast<std::uint32_t>(hi - lo + 1)); } double unit() { return next() / 4294967296.0; } };
enum class Op { Add, Sub, Mul, Push, Halt };
struct Instr { Op op; int arg; };
class Vm { std::vector<int> stack; std::size_t pc = 0; const std::vector<Instr>& code; int pop() { int v = stack.back(); stack.pop_back(); return v; } public: explicit Vm(const std::vector<Instr>& c) : code(c) {} int run() { for (;;) { const Instr& in = code[pc++]; switch (in.op) { case Op::Push: stack.push_back(in.arg); break; case Op::Add: { int b = pop(), a = pop(); stack.push_back(a + b); break; } case Op::Sub: { int b = pop(); int a = pop(); stack.push_back(a - b); break; } case Op::Mul: stack.push_back(pop() * pop()); break; case Op::Halt: return pop(); } } } };
struct Emp { std::string name; int dept; double pay; };
struct ByPay { bool operator()(const Emp& a, const Emp& b) const { return a.pay > b.pay; } };
static std::uint32_t crc(const std::string& s) { std::uint32_t c = 0xFFFFFFFFu; for (unsigned char ch : s) { c ^= ch; for (int k = 0; k < 8; ++k) c = (c >> 1) ^ (0xEDB88320u & (0u - (c & 1u))); } return ~c; }
int main() {
    Rng r(12345); long long tot = 0; for (int i = 0; i < 1000; ++i) tot += r.range(-50, 100); std::cout << tot << " " << r.next() << " " << std::fixed << std::setprecision(6) << r.unit() << "\n";
    std::vector<Instr> prog{{Op::Push, 6}, {Op::Push, 7}, {Op::Mul, 0}, {Op::Push, 2}, {Op::Sub, 0}, {Op::Halt, 0}}; Vm vm(prog); std::cout << vm.run() << "\n";
    std::vector<Emp> es; for (int i = 0; i < 40; ++i) es.push_back({"e" + std::to_string(i), r.range(1, 3), 1000.0 * r.range(1, 6)}); std::sort(es.begin(), es.end(), ByPay()); for (const auto& e : es) std::cout << e.name << (int)e.pay / 1000 << ' '; std::cout << "\n"; std::stable_sort(es.begin(), es.end(), [](const Emp& a, const Emp& b) { return a.dept < b.dept; }); std::cout << es[0].name << es[39].name << "\n";
    std::map<int, std::vector<const Emp*>> by; for (const Emp& e : es) by[e.dept].push_back(&e); for (const auto& [d, v] : by) { double s = 0; for (const Emp* e : v) s += e->pay; std::cout << d << ":" << v.size() << ":" << s / v.size() << " "; } std::cout << "\n"; std::cout << std::hex << crc("The quick brown fox") << std::dec << "\n";
    std::vector<std::vector<double>> m(3, std::vector<double>(3)); for (int i = 0; i < 3; ++i) for (int j = 0; j < 3; ++j) m[i][j] = (i + 1.0) / (j + 2); double det = 0; for (int i = 0; i < 3; ++i) det += m[0][i] * (m[1][(i + 1) % 3] * m[2][(i + 2) % 3] - m[1][(i + 2) % 3] * m[2][(i + 1) % 3]); std::cout << std::setprecision(3) << (det < 1e-9) << m[2][0] << "\n";
    int life[6][6] = {}; life[1][2] = life[2][3] = life[3][1] = life[3][2] = life[3][3] = 1; for (int g = 0; g < 2; ++g) { int nx[6][6] = {}; for (int y = 0; y < 6; ++y) for (int x = 0; x < 6; ++x) { int n = 0; for (int dy = -1; dy <= 1; ++dy) for (int dx = -1; dx <= 1; ++dx) if ((dy || dx) && y + dy >= 0 && y + dy < 6 && x + dx >= 0 && x + dx < 6) n += life[y + dy][x + dx]; nx[y][x] = n == 3 || (life[y][x] && n == 2); } for (int y = 0; y < 6; ++y) for (int x = 0; x < 6; ++x) life[y][x] = nx[y][x]; } for (auto& row : life) { for (int c : row) std::cout << (c ? '#' : '.'); std::cout << '\n'; }
}
