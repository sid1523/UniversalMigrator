#include <stdio.h>
#include <stdlib.h>

static int *make_identity(int n) {
    int *m = calloc((size_t)(n * n), sizeof(int));
    if (!m) return NULL;
    for (int i = 0; i < n; i++) m[i * n + i] = 1;
    return m;
}

static int *multiply(const int *a, const int *b, int n) {
    int *out = malloc((size_t)(n * n) * sizeof(int));
    if (!out) return NULL;
    for (int r = 0; r < n; r++)
        for (int c = 0; c < n; c++) {
            int s = 0;
            for (int k = 0; k < n; k++) s += a[r * n + k] * b[k * n + c];
            out[r * n + c] = s;
        }
    return out;
}

int main(void) {
    int n = 3;
    int step[9] = {1, 1, 0, 0, 1, 1, 1, 0, 1};
    int *acc = make_identity(n);
    if (!acc) return 1;
    for (int i = 0; i < 5; i++) {
        int *next = multiply(acc, step, n);
        if (!next) return 1;
        free(acc);
        acc = next;
    }
    for (int r = 0; r < n; r++)
        printf("%d %d %d\n", acc[r * n], acc[r * n + 1], acc[r * n + 2]);
    free(acc);
    return 0;
}
