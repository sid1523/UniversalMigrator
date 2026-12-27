#include <stdio.h>
#include <ctype.h>
#include <limits.h>
struct a { char c; double d; short s; }; struct b { struct a x[3]; char t; };
int main(void) {
    printf("%g|%G|%e|%.0e|%g|%g|%.3g|%#g|%g\n", 0.0001, 1e-5, 12.5, 15.0, 1e6, 123456789.0, 0.00012345, 1.5, 100000.0);
    printf("%5.1f|%-8.2f|%+.1f|%08.3f|% d|%05d|%-5d|%+d\n", 2.25, 1.0, 0.05, -3.14159, 5, -42, 7, 0);
    printf("%x|%#X|%o|%#o|%08x|%u|%hhd|%hu\n", 255u, 255u, 8u, 8u, 48879u, UINT_MAX, 300, 70000);
    printf("%.3d|%8.3d|%-8.3d|%.0d|%c%c|%3c|%-3c|\n", 5, 5, 5, 0, 'a', 'b', 'c', 'd');
    printf("%s|%10s|%-10s|%.2s|%*.*s|%%\n", "hey", "hey", "hey", "hey", 6, 1, "hey");
    printf("%lld %llu %zu %zu\n", LLONG_MIN, ULLONG_MAX, sizeof(struct a), sizeof(struct b));
    printf("%d %d %d %d\n", !!isspace('\v'), !!isprint(' '), !!ispunct('_'), !!isalpha('1'));
    printf("%.2f %.1f %.0f %.0f %f\n", 1.005, 0.25, 0.5, 1.5, 1e15);
    int n = printf("abc\n"); printf("%d\n", n);
    char b[5]; int w = snprintf(b, sizeof b, "%d", 1234567); printf("%s %d\n", b, w);
    puts("\xc3\xa9"); putchar('\n'); fprintf(stderr, "e%d", 1);
    return 0;
}
