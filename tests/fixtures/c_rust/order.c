#include <stdio.h>
static int calls;
static int next(void) { return ++calls; }
static int grid[3][4];
static int fact(int n) { static int depth; depth++; return n < 2 ? depth : fact(n - 1); }
typedef int (*op)(int, int);
static int add(int a, int b) { return a + b; }
static int sub(int a, int b) { return a - b; }
static const op ops[] = { add, sub };
static int apply(op f, int a, int b) { return f ? f(a, b) : -1; }
struct cell { int v; int hist[3]; } cells[2];
int main(void) {
    int i = 0, a[5] = {0};
    a[i++] = 10; a[i++] += 5; a[i]++; ++a[i]; { int at = next(); a[at] += next(); }
    for (int r = 0; r < 3; r++) for (int c = 0; c < 4; c++) grid[r][c] = r * c;
    grid[2][3]--; int *row = grid[1]; row[2] <<= 3;
    int s = 0; for (int r = 0; r < 3; r++) for (int c = 0; c < 4; c++) s = s * 3 + grid[r][c];
    printf("%d %d %d %d %d | %d %d\n", a[0], a[1], a[2], a[3], calls, s, (int)(sizeof grid / sizeof grid[0]));
    { int x = fact(3); int y = fact(2); printf("%d %d\n", x, y); }
    printf("%d %d %d\n", apply(ops[0], 7, 2), apply(ops[1], 7, 2), apply(0, 1, 1));
    cells[1].hist[2]++; cells[1].hist[next() % 3] -= 4; cells[0] = cells[1]; cells[0].v--;
    printf("%d %d %d %d\n", cells[0].hist[0], cells[0].hist[2], cells[0].v, cells[1].v);
    unsigned char u = 250; u += 10; signed char sc = 127; sc++; short sh = 32767; sh += 2; unsigned x = 0; x--;
    printf("%d %d %d %u %d\n", u, sc, sh, x, -7 / 2 * 10 + -7 % 3);
    char text[] = "a-b"; text[1]++; text[0] += 2; char hi = (char)200; printf("%s %d %d\n", text, hi, hi >> 1);
    if (next() > 100 && next()) puts("no"); else printf("calls %d\n", calls);
    int k = 3; do { if (k == 2) continue; printf("k%d ", k); } while (k-- > 0); puts("");
    switch (k) { case -1: k = 5; case 7: k++; break; default: k = 0; } printf("%d\n", k);
    return 0;
}
