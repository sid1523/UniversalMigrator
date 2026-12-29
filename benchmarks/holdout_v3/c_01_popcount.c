#include <stdint.h>
#include <stdio.h>
static uint32_t popcount32(uint32_t x) {
    uint32_t c = 0;
    while (x) { c += x & 1u; x >>= 1; }
    return c;
}
int main(void) {
    printf("%u %u\n", popcount32(0xF0F0F0F0u), popcount32(1023u));
    return 0;
}
