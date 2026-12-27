#include <cstdint>
#include <iomanip>
#include <iostream>
#include <string>
#include <array>

std::uint32_t fnv1a(const std::string& s) {
    std::uint32_t h = 2166136261u;
    for (unsigned char c : s) {
        h ^= c;
        h *= 16777619u;
    }
    return h;
}

class XorShift {
public:
    explicit XorShift(std::uint64_t seed) : state_(seed) {}
    std::uint64_t next() {
        state_ ^= state_ << 13;
        state_ ^= state_ >> 7;
        state_ ^= state_ << 17;
        return state_;
    }
    int below(int n) { return static_cast<int>(next() % static_cast<std::uint64_t>(n)); }
private:
    std::uint64_t state_;
};

int main() {
    std::cout << std::hex << std::setfill('0') << std::setw(8) << fnv1a("hello") << " " << std::setw(8) << fnv1a("") << std::dec << "\n";
    XorShift rng(88172645463325252ULL);
    std::array<int, 6> hist{};
    for (int i = 0; i < 600; ++i) ++hist[rng.below(6)];
    for (std::size_t i = 0; i < hist.size(); ++i) std::cout << hist[i] << (i + 1 < hist.size() ? "," : "\n");
    std::uint8_t small = 250;
    small += 10;
    unsigned int zero = 0;
    zero -= 1;
    int neg = -17;
    std::cout << static_cast<int>(small) << " " << zero << " " << neg / 5 << " " << neg % 5 << " " << (neg >> 2) << "\n";
    std::cout << static_cast<std::int8_t>(200) + 0 << " " << (1u << 31) << " " << 0.1 + 0.2 << " " << 1e7 << " " << 100.0 / 3 << "\n";
    return 0;
}
