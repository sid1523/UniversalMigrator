#include <stdint.h>
#include <stdio.h>
static int32_t tri_sum(int32_t n) {
    int32_t total = 0;
    for (int32_t i = 1; i <= n; i++) total += i * (i + 1) / 2;
    return total;
}
int main(void) {
    printf("%d\n", tri_sum(20));
    return 0;
}
