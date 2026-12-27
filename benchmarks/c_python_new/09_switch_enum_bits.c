#include <stdint.h>
#include <stdio.h>

enum Op {
    OP_ERR = -1,
    OP_ADD = 1,
    OP_XOR = 2,
    OP_MIX = 3
};

static uint32_t eval_op(enum Op op, uint32_t acc, uint32_t v) {
    switch (op) {
    case OP_ADD:
        acc += v;
        break;
    case OP_XOR:
        acc ^= v;
        break;
    case OP_MIX:
        acc = acc * 31u + v;
        acc ^= acc >> 3;
        break;
    default:
        acc = acc;
        break;
    }
    return acc;
}

static int fib(int n) {
    if (n <= 1) return n;
    return fib(n - 1) + fib(n - 2);
}

int main(void) {
    uint32_t acc = 7u;
    int i = 0;
    do {
        enum Op op = (i % 3 == 0) ? OP_ADD : (i % 3 == 1) ? OP_XOR : OP_MIX;
        acc = eval_op(op, acc, (uint32_t)(i * 5 + 1));
        i++;
    } while (i < 9);
    printf("acc=%08X err=%d fib=%d\n", acc, (int)OP_ERR, fib(8));
    return 0;
}
