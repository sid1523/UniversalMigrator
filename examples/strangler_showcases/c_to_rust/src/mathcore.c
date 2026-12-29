#include <stdint.h>

int32_t clamp_i32(int32_t v, int32_t lo, int32_t hi) {
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

int32_t dot2(int32_t ax, int32_t ay, int32_t bx, int32_t by) {
    return ax * bx + ay * by;
}
