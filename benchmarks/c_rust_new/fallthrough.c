#include <stdio.h>

static int days_after(int month) {
    int days = 0;
    switch (month) {
    case 9: days += 30;
    case 10: days += 31;
    case 11: days += 30;
    case 12: days += 31; break;
    case 0: return -1;
    default: days = 1000 + month;
    }
    return days;
}

static unsigned mix_tail(const unsigned char *p, int len) {
    unsigned h = 0x9747b28cu;
    int i = 0;
    for (; i + 4 <= len; i += 4) {
        unsigned k = (unsigned)p[i] | (unsigned)p[i + 1] << 8 | (unsigned)p[i + 2] << 16 | (unsigned)p[i + 3] << 24;
        h = (h ^ k) * 0x5bd1e995u;
        h ^= h >> 13;
    }
    switch (len & 3) {
    case 3: h ^= (unsigned)p[i + 2] << 16; /* fall through */
    case 2: h ^= (unsigned)p[i + 1] << 8; /* fall through */
    case 1: h ^= p[i];
            h *= 0x5bd1e995u;
    }
    return h ^ (h >> 15);
}

int main(void) {
    for (int m = 8; m <= 13; m++) printf("%d ", days_after(m));
    printf("%d\n", days_after(0));
    const char *words[] = {"", "a", "ab", "abc", "abcd", "abcdefg"};
    int sizes[] = {0, 1, 2, 3, 4, 7};
    for (int i = 0; i < 6; i++) printf("%08x\n", mix_tail((const unsigned char *)words[i], sizes[i]));
    return 0;
}
