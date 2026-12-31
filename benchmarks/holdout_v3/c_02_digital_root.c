#include <stdint.h>
#include <stdio.h>
static int32_t droot(int32_t n) {
    while (n >= 10) {
        int32_t s = 0;
        while (n > 0) { s += n % 10; n /= 10; }
        n = s;
    }
    return n;
}
int main(void) {
    printf("%d %d\n", droot(9875), droot(12345));
    return 0;
}
