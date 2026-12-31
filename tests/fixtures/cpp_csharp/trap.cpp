#include <iostream>
#include <vector>
#include <stdexcept>
struct G { ~G() { std::cout << "never\n"; } };
void f(int n) { G g; if (n == 0) throw std::runtime_error("boom"); f(n - 1); }
int main() { std::cout << "start\n"; f(2); }
