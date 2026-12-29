#include <stdio.h>
int main(void) { long long L = 1LL << 40; unsigned long long u = 1ULL << 63; int k = 3; printf("%lld %llu %d %6.1f|%-8s|%x\n", L, u, 1 << k, 2.25, "ab", 255); return 3; }
