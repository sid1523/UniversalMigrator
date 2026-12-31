#include "bytes.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

int main(void) {
    uint8_t bytes[4] = {0, 15, 128, 255};
    uint8_t out[8];
    assert(encode(bytes, 4, out, 7) == -1);
    assert(encode(bytes, 4, out, 8) == 8);
    assert(memcmp(out, "000f80ff", 8) == 0);
    assert(byte_sum(bytes, 4) == 398);
    printf("encoded %d bytes, sum = %u\n", 4, byte_sum(bytes, 4));
    return 0;
}
