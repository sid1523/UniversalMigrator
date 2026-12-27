#include <stdio.h>

typedef int (*IntOp)(int, int);

static int add_op(int a, int b) {
    return a + b;
}

static int mul_op(int a, int b) {
    return a * b;
}

static int sub_op(int a, int b) {
    return a - b;
}

static int fold(const int *arr, int n, int init, IntOp op) {
    int acc = init;
    for (int i = 0; i < n; i++) {
        acc = op(acc, arr[i]);
    }
    return acc;
}

static int apply_twice(IntOp op, int x, int k) {
    return op(op(x, k), k);
}

int main(void) {
    int vals[4] = {2, 3, 4, 5};
    IntOp op = add_op;
    int s = fold(vals, 4, 0, op);
    op = mul_op;
    int p = fold(vals, 4, 1, op);
    int d = apply_twice(sub_op, 20, 6);
    printf("sum=%d prod=%d twice=%d\n", s, p, d);
    return 0;
}
