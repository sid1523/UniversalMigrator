#include <stdint.h>
#include <stdio.h>

static int32_t trunc_div(int32_t a, int32_t b) {
    return a / b;
}

static int32_t trunc_mod(int32_t a, int32_t b) {
    return a % b;
}

static uint32_t rotl32(uint32_t v, unsigned s) {
    if (s == 0u) return v;
    return (v << s) | (v >> (32u - s));
}

static uint64_t splitmix_step(uint64_t x) {
    x += 0x9E3779B97F4A7C15ULL;
    x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ULL;
    x = (x ^ (x >> 27)) * 0x94D049BB133111EBULL;
    return x ^ (x >> 31);
}

int main(void) {
    int32_t nums[4] = {-17, -1, 17, 1};
    int32_t dens[4] = {5, -5, -5, 5};
    for (int i = 0; i < 4; i++) {
        int32_t a = nums[i];
        int32_t b = dens[i];
        printf("%d / %d = %d, rem = %d\n", a, b, trunc_div(a, b), trunc_mod(a, b));
    }
    uint32_t u = 0x80000005u;
    printf("udiv=%u umod=%u\n", u / 3u, u % 3u);
    printf("ushr=%08X rotl=%08X\n", u >> 4, rotl32(u, 7u));
    printf("smax_shl=%u\n", (uint32_t)1u << 31);
    uint64_t h = splitmix_step(42ULL);
    printf("sm=%llu\n", (unsigned long long)h);
    return 0;
}
