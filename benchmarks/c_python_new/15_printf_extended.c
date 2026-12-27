#include <stdint.h>
#include <stdio.h>

static void show_signed_bytes(int v) {
    signed char sc = (signed char)v;
    unsigned char uc = (unsigned char)v;
    short sh = (short)(v * 200);
    unsigned short uh = (unsigned short)(v * 200);
    printf("hhd=%hhd hhu=%hhu hd=%hd hu=%hu\n", sc, uc, sh, uh);
}

int main(void) {
    int pos = 42;
    int neg = -42;
    unsigned int val = 0x1A2Bu;
    double x = 123.456789;

    fputs("ext:", stdout);
    putchar(' ');
    putchar('O');
    putchar('K');
    putchar('\n');

    printf("plus=%+d %+d space=% d % d\n", pos, neg, pos, neg);
    printf("alt=%#x %#X %#o %#x %#o\n", val, val, 63u, 0u, 0u);
    printf("dyn=[%*d] [%-*d] [%0*d]\n", 6, pos, 6, pos, 6, pos);
    printf("sci=%.2e %.2E gen=%g %.4G\n", x, x, 0.0025, x);
    printf("dprec=%.*f\n", 3, x);
    show_signed_bytes(200);
    show_signed_bytes(-5);
    return 0;
}
