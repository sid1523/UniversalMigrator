#include <stdint.h>
#include <stdio.h>

static uint32_t adler_walk(const uint8_t *buf, int n) {
    const uint8_t *p = buf;
    const uint8_t *end = buf + n;
    uint32_t s1 = 1u;
    uint32_t s2 = 0u;
    while (p < end) {
        s1 = (s1 + (uint32_t)(*p++)) % 65521u;
        s2 = (s2 + s1) % 65521u;
    }
    return (s2 << 16) | s1;
}

static int find_max_offset(const uint8_t *buf, int n) {
    const uint8_t *p = buf;
    const uint8_t *end = buf + n;
    uint8_t best = 0u;
    int best_idx = 0;
    while (p < end) {
        int idx = (int)(p - buf);
        if (*p > best) {
            best = *p;
            best_idx = idx;
        }
        p++;
    }
    return best_idx;
}

int main(void) {
    uint8_t data[16];
    for (int i = 0; i < 16; i++) {
        data[i] = (uint8_t)((i * 73 + 19) & 0xFF);
    }
    uint32_t a = adler_walk(data, 16);
    int idx = find_max_offset(data, 16);
    printf("adler=%08X max_idx=%d max_val=%u\n", a, idx, (unsigned)data[idx]);
    return 0;
}
