#include <limits.h>
#include <stdio.h>

static unsigned long lcg_step(unsigned long state) {
    return state * 1103515245UL + 12345UL;
}

static long diff_and_scale(long a, long b) {
    return (a - b) * 3L;
}

static long abs_long(long x) {
    return x < 0L ? -x : x;
}

int main(void) {
    unsigned long s = 17UL;
    for (int i = 0; i < 6; i++) {
        s = lcg_step(s);
    }
    unsigned long wrap = 0UL - 1UL;
    long d = diff_and_scale(-12L, 7L);
    long k = abs_long(-999L);
    printf("s=%lu wrap=%lu\n", s, wrap);
    printf("d=%ld k=%ld\n", d, k);
    printf("lmax_mod=%ld lmin_pos=%d\n", (long)(LONG_MAX % 97L), LONG_MIN < 0L ? 1 : 0);
    unsigned long mixed = 10UL;
    int neg = -3;
    printf("cmp=%d\n", neg < mixed ? 1 : 0);
    return 0;
}
