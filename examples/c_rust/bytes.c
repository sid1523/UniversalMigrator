#include "bytes.h"

static const uint8_t hex_digits[16] = {
    '0', '1', '2', '3', '4', '5', '6', '7',
    '8', '9', 'a', 'b', 'c', 'd', 'e', 'f'
};

int encode(const uint8_t *src, int count, uint8_t *dest, int capacity) {
    if (count < 0 || capacity < 0 || count > capacity / 2) return -1;
    uint8_t *start = dest;
    while (count--) {
        uint8_t byte = *src++;
        *dest++ = hex_digits[byte >> 4];
        *dest++ = hex_digits[byte & 15];
    }
    return (int)(dest - start);
}

uint32_t byte_sum(const uint8_t *src, int count) {
    uint32_t total = 0;
    for (int i = 0; i < count; ++i) total += src[i];
    return total;
}
