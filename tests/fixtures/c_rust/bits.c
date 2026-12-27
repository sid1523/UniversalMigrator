#include <stdio.h>
#include <stdint.h>
#include <string.h>
static uint32_t rotl(uint32_t x, int k) { return (x << k) | (x >> (32 - k)); }
static uint32_t state[4];
static uint32_t *slot(int i) { return &state[i & 3]; }
static uint32_t mix(const uint8_t *p, size_t n) { uint32_t h = 0x811c9dc5u; while (n--) { h ^= *p++; h *= 16777619u; } return rotl(h, 7); }
int main(void) { uint8_t b[8]; memset(b, 0xAB, sizeof b); b[3] = 1; for (int i = 0; i < 9; i++) state[i % 4] += mix(b, i % 8) >> i; for (int i = 0; i < 4; i++) printf("%08x ", state[i]); int64_t big = (int64_t)1 << 40; printf("%lld %d %u\n", (long long)(big >> 3), (int)(uint16_t)-1, ~0u >> 1); short s = -5; printf("%d %d %d\n", s >> 1, s & 0xF, s / 2); unsigned a = 3; int c = -4; printf("%d %u\n", a + c < 0, a + c); return *slot(1) == state[1] ? 0 : 1; }
