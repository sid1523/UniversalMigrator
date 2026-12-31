#include <stdint.h>
#include <stdio.h>
static int32_t is_pal(int32_t x) {
    if (x < 0) return 0;
    int32_t orig = x, rev = 0;
    while (x > 0) { rev = rev * 10 + (x % 10); x /= 10; }
    return orig == rev ? 1 : 0;
}
int main(void) {
    printf("%d %d\n", is_pal(12321), is_pal(12345));
    return 0;
}
