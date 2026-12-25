#include <stdio.h>
#include <stdint.h>
#include <string.h>

static uint32_t table[256];

static void fill(void) {
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t c = i;
        for (int k = 0; k < 8; k++) c = (c & 1) ? 0xEDB88320u ^ (c >> 1) : c >> 1;
        table[i] = c;
    }
}

static uint32_t crc(const unsigned char *p, size_t n) {
    uint32_t c = 0xFFFFFFFFu;
    for (size_t i = 0; i < n; i++) c = table[(c ^ p[i]) & 0xFF] ^ (c >> 8);
    return c ^ 0xFFFFFFFFu;
}

static int bits(uint32_t v) {
    int n = 0;
    while (v) { v &= v - 1; n++; }
    return n;
}

int main(void) {
    const char *words[] = {"123456789", "hello", ""};
    fill();
    for (int i = 0; i < 3; i++) {
        uint32_t c = crc((const unsigned char *)words[i], strlen(words[i]));
        printf("%08X %d\n", c, bits(c));
    }
    return 0;
}
