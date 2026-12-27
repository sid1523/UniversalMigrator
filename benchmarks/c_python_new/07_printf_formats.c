#include <stdint.h>
#include <stdio.h>
#include <string.h>

static void print_row(const char *tag, int count, double value) {
    printf("%-8s %04d %8.3f\n", tag, count, value);
}

int main(void) {
    int neg = -42;
    int pos = 19;
    unsigned int u = 305419896u;
    int64_t s64 = -1234567890123LL;
    uint64_t u64 = 18446744073709551600ULL;
    const char *label = "alpha";
    double pi = 3.14159265;
    double third = 1.0 / 3.0;

    puts("format check");
    printf("d=%d i=%i pad=%06d left=%-5d\n", neg, 7, pos, 12);
    printf("u=%u hex=%x HEX=%X zhex=%08x ZHEX=%08X oct=%o\n", u, u, u, 0xABCu, 0xABCu, 255u);
    printf("s64=%lld u64=%llu zu=%zu\n", (long long)s64, (unsigned long long)u64, strlen(label));
    printf("s=[%s] r=[%8s] l=[%-8s] d=[%*s] dl=[%-*s]\n", label, label, label, 7, label, 7, label);
    printf("c=%c f=%.2f wf=%8.3f pct=100%%\n", 'Q', pi, pi);
    printf("lf=%.4f zero=%.2f neg_f=%.3f\n", third, 0.0, -pi);
    print_row("alpha", 7, pi);
    print_row("beta", 123, third);
    print_row("gamma", 4096, -2.5);
    return 4;
}
