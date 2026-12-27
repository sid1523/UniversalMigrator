#include <stdio.h>

typedef int (*BinOp)(int, int);

static int op_add(int a, int b) {
    return a + b;
}

static int op_sub(int a, int b) {
    return a - b;
}

static int op_mul(int a, int b) {
    return a * b;
}

static int op_xor(int a, int b) {
    return a ^ b;
}

int main(void) {
    BinOp ops[4] = { op_add, op_sub, op_mul, op_xor };
    int codes[6] = { 0, 2, 1, 3, 0, 2 };
    int vals[6]  = { 7, 3, 5, 11, 4, 2 };
    int acc = 10;
    for (int i = 0; i < 6; i++) {
        int prev = acc;
        acc = ops[codes[i]](acc, vals[i]);
        printf("step %d: %d -> %d\n", i, prev, acc);
    }
    printf("final=%d\n", acc);
    return 0;
}
