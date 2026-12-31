#include <stdio.h>
#include <stdlib.h>
static int dir = 1;
static int cmp(const void *a, const void *b) { const double *x = a, *y = b; if (*x < *y) return -dir; return *x > *y ? dir : 0; }
static void order(double *v, size_t n) { qsort(v, n, sizeof *v, cmp); }
int main(void) { double v[5] = {2.5, -1, 9, 0.25, 3}; order(v, 5); for (int i = 0; i < 5; i++) printf("%g ", v[i]); dir = -1; order(v, 5); for (int i = 0; i < 5; i++) printf("%g ", v[i]); printf("\n"); return 0; }
