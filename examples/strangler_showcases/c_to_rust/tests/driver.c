#include <stdint.h>
#include <stdio.h>

int32_t clamp_i32(int32_t v, int32_t lo, int32_t hi);
int32_t dot2(int32_t ax, int32_t ay, int32_t bx, int32_t by);

int main(void) {
    printf("%d %d %d %d\n",
           clamp_i32(-5, 0, 10),
           clamp_i32(7, 0, 10),
           clamp_i32(20, 0, 10),
           dot2(3, 4, 5, -2));
    return 0;
}
