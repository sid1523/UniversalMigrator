#include <cstdio>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>
#include <cmath>
#include <cstdint>
#include <climits>
#include <limits>
struct P { double x, y; }; std::ostream& operator<<(std::ostream& o, const P& p) { return o << "(" << p.x << ", " << p.y << ")"; }
enum class Color { Red, Green = 5, Blue }; enum Old { A, B = 7 };
int main() {
    std::cout << std::setw(6) << 42 << std::setw(6) << std::left << 42 << "|" << std::right << std::setw(8) << 3.14159 << std::setw(4) << 'x' << std::setw(3) << true << "\n";
    std::cout << std::hex << std::showbase << 255 << " " << -1 << std::dec << " " << std::oct << 8 << std::dec << std::noshowbase << "\n";
    std::cout << std::fixed << std::setprecision(3) << 2.0 / 3 << " " << 1e10 << " " << std::scientific << 12345.678 << std::defaultfloat << " " << 12345.678 << " " << 1e-7 << "\n";
    std::cout << std::setprecision(6) << 100000.0 << " " << 1000000.0 << " " << 0.0001 << " " << 1.0f / 3 << " " << 3.0 << " " << -0.0 << " " << 1e100 << "\n";
    std::cout << std::boolalpha << true << false << std::noboolalpha << true << " " << std::setfill('*') << std::setw(7) << -12 << std::internal << std::setw(7) << -12 << std::showpos << 5 << std::noshowpos << std::setfill(' ') << "\n";
    std::cout << P{1.5, -2} << " " << static_cast<int>(Color::Blue) << B << A << "\n";
    std::ostringstream os; os << "n=" << 5 << ' ' << 2.50; std::string s = os.str(); std::cout << s << s.size() << "\n"; os.str(""); os << 1; std::cout << os.str() << "\n";
    std::istringstream in("12 abc 3.5\nline two\nx"); int i; std::string w; double d; in >> i >> w >> d; std::string rest; std::getline(in, rest); std::getline(in, rest); std::cout << i << w << d << rest << "\n"; int bad = 9; if (!(in >> bad)) std::cout << "bad" << bad << "\n";
    std::istringstream nums("1,2,,3"); std::string part; while (std::getline(nums, part, ',')) std::cout << "[" << part << "]"; std::cout << "\n";
    std::printf("%5d|%-5d|%05d|%x|%c|%s|%.2f|%g|%lu|%lld|%%|%+d\n", 42, 42, 42, 255, 'z', "str", 1.005, 1e-5, 7ul, 1LL << 40, 3);
    std::cout << INT_MAX << " " << std::numeric_limits<std::int64_t>::min() << " " << std::numeric_limits<double>::max() << " " << std::sqrt(2.0) << " " << std::pow(2, 10) << " " << std::round(-2.5) << " " << std::floor(-2.5) << " " << 7 / 2 << 7 / 2.0 << "\n";
    std::int8_t small = 65; std::uint8_t byte = 66; std::cout << small << byte << +small << "\n"; std::cout << std::stoi("  42x") + std::stoi("-7") << std::stod("2.5e1") << std::to_string(1.5) << std::to_string(-3) << "\n";
    try { std::stoi("zz"); } catch (const std::invalid_argument& e) { std::cout << e.what() << "\n"; } try { std::stoi("99999999999"); } catch (const std::exception& e) { std::cout << e.what() << "\n"; }
    std::cout << std::string(3, 'a') + "b" + 'c' << "\t" << "q\"\\" << "\n"; std::cerr << "err\n"; float f = 0.1f; std::cout << f * 3 << " " << (double)f << " " << (f == 0.1) << "\n"; return 3;
}
