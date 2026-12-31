#include <stdint.h>
#include <stdio.h>
static int32_t bsearch_i32(const int32_t *a, int32_t n, int32_t target) {
    int32_t lo = 0, hi = n - 1;
    while (lo <= hi) {
        int32_t mid = lo + (hi - lo) / 2;
        if (a[mid] == target) return mid;
        if (a[mid] < target) lo = mid + 1;
        else hi = mid - 1;
    }
    return -1;
}
int main(void) {
    int32_t arr[6] = {2, 5, 9, 14, 21, 34};
    printf("%d %d\n", bsearch_i32(arr, 6, 14), bsearch_i32(arr, 6, 15));
    return 0;
}
