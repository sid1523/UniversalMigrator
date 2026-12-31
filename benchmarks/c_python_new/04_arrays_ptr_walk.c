#include <stdio.h>

static int sum_walk(const int *begin, int n) {
    const int *p = begin;
    const int *end = begin + n;
    int total = 0;
    while (p < end) {
        total += *p++;
    }
    return total;
}

static void scale_in_place(int *arr, int n, int factor) {
    for (int i = 0; i < n; i++) {
        arr[i] *= factor;
    }
}

static void reverse_walk(int *arr, int n) {
    int *lo = arr;
    int *hi = arr + (n - 1);
    while (lo < hi) {
        int tmp = *lo;
        *lo = *hi;
        *hi = tmp;
        lo++;
        hi--;
    }
}

int main(void) {
    int data[6] = {2, 5, -3, 8, 1, 4};
    int s0 = sum_walk(data, 6);
    scale_in_place(data, 6, 3);
    reverse_walk(data, 6);
    int s1 = sum_walk(data, 6);
    printf("s0=%d s1=%d\n", s0, s1);
    for (int i = 0; i < 6; i++) {
        printf("%d%c", data[i], i + 1 < 6 ? ' ' : '\n');
    }
    return 0;
}
