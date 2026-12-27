#include <stdio.h>

#define DIM 3

static void mat_mul(int a[DIM][DIM], int b[DIM][DIM], int out[DIM][DIM]) {
    for (int i = 0; i < DIM; i++) {
        for (int j = 0; j < DIM; j++) {
            int sum = 0;
            for (int k = 0; k < DIM; k++) {
                sum += a[i][k] * b[k][j];
            }
            out[i][j] = sum;
        }
    }
}

static int mat_trace(int m[DIM][DIM]) {
    int t = 0;
    for (int i = 0; i < DIM; i++) {
        t += m[i][i];
    }
    return t;
}

int main(void) {
    int a[DIM][DIM] = { {1, 2, 3}, {4, 5, 6}, {7, 8, 9} };
    int b[DIM][DIM] = { {9, 8, 7}, {6, 5, 4}, {3, 2, 1} };
    int c[DIM][DIM] = { {0, 0, 0}, {0, 0, 0}, {0, 0, 0} };
    mat_mul(a, b, c);
    for (int i = 0; i < DIM; i++) {
        printf("%d %d %d\n", c[i][0], c[i][1], c[i][2]);
    }
    printf("trace=%d\n", mat_trace(c));
    return 0;
}
