#include <bits/stdc++.h>
#include "multi_util.hpp"
int util::Counter::made = 0;
int main() { util::Counter c("k"); c.hit(); c.hit(3); std::cout << c << util::Counter::made << util::clampTo(15, 0, 10) << util::kLimit << util::join({"a", "b", "c"}, "-") << "\n"; }
