#include <stdio.h>

typedef int (*binary_op)(int, int);

static int add(int a, int b) { return a + b; }
static int sub(int a, int b) { return a - b; }
static int mul(int a, int b) { return a * b; }

struct entry {
    char symbol;
    binary_op run;
};

static const struct entry table[] = {{'+', add}, {'-', sub}, {'*', mul}};

static int fold(const int *values, int n, int start, binary_op op) {
    int acc = start;
    for (int i = 0; i < n; i++) acc = op(acc, values[i]);
    return acc;
}

int main(void) {
    int values[] = {3, 5, 7, 2};
    int n = (int)(sizeof values / sizeof values[0]);
    for (int i = 0; i < 3; i++)
        printf("%c %d\n", table[i].symbol, table[i].run(10, 4));
    printf("%d %d\n", fold(values, n, 0, add), fold(values, n, 1, mul));
    binary_op chosen = n > 3 ? sub : add;
    printf("%d\n", chosen(1, 2));
    return 0;
}
