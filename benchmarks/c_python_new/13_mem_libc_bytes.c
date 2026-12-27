#include <stdint.h>
#include <stdio.h>
#include <string.h>

static unsigned sum_bytes(const uint8_t *buf, int n) {
    unsigned s = 0u;
    for (int i = 0; i < n; i++) {
        s += buf[i];
    }
    return s;
}

int main(void) {
    uint8_t a[12];
    uint8_t b[12];
    memset(a, 0xAB, 12);
    memset(b, 0x00, 12);
    memcpy(b, a, 8);
    printf("sum_a=%u sum_b=%u cmp8=%d cmp12=%d\n",
           sum_bytes(a, 12), sum_bytes(b, 12),
           memcmp(a, b, 8) == 0, memcmp(a, b, 12) > 0);

    uint8_t x[4] = {0x10, 0x7F, 0x00, 0x01};
    uint8_t y[4] = {0x10, 0x80, 0x00, 0x01};
    printf("unsigned_cmp=%d\n", memcmp(x, y, 4) < 0);

    char c1[16];
    char c2[16];
    memset(c1, 65, 6);
    c1[6] = '\0';
    memmove(c2, c1, 7);
    printf("c2=[%s] cm=%d\n", c2, memcmp(c1, c2, 7) == 0);

    memset(c1, 0, 16);
    strcpy(c1, "frame");
    printf("c1_len=%zu eq=%d\n", strlen(c1), memcmp(c1, "frame", 5) == 0);
    return 0;
}
