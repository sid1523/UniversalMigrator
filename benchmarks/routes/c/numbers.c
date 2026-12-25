#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

static int primes(int limit, int *out) {
    bool *composite = calloc((size_t)limit + 1, sizeof *composite);
    int n = 0;
    for (int i = 2; i <= limit; i++) {
        if (composite[i]) continue;
        out[n++] = i;
        for (int j = i * i; j <= limit; j += i) composite[j] = true;
    }
    free(composite);
    return n;
}

static int gcd(int a, int b) { return b == 0 ? a : gcd(b, a % b); }

static void multiply(int a[2][2], int b[2][2], int out[2][2]) {
    for (int i = 0; i < 2; i++)
        for (int j = 0; j < 2; j++) {
            out[i][j] = 0;
            for (int k = 0; k < 2; k++) out[i][j] += a[i][k] * b[k][j];
        }
}

int main(void) {
    int found[40];
    int n = primes(40, found);
    for (int i = 0; i < n; i++) printf("%d%s", found[i], i + 1 < n ? ", " : "\n");
    printf("%d %d %d\n", gcd(84, 36), -7 / 2, -7 % 3);
    uint32_t hash = 2166136261u;
    for (const char *p = "hello"; *p; p++) hash = (hash ^ (uint8_t)*p) * 16777619u;
    printf("%08x\n", hash);
    int a[2][2] = {{1, 2}, {3, 4}}, b[2][2] = {{5, 6}, {7, 8}}, c[2][2];
    multiply(a, b, c);
    for (int i = 0; i < 2; i++) printf("%d %d\n", c[i][0], c[i][1]);
    return 0;
}
