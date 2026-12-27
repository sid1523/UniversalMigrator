#include <stdio.h>
#include <stdlib.h>
static int up(const void *a, const void *b) { int x = *(const int *)a, y = *(const int *)b; return (x > y) - (x < y); }
int main(void) { int v[9] = {5, 3, 9, -1, 7, 0, 22, 8, 1}; qsort(v, 9, sizeof(int), up); for (int i = 0; i < 9; i++) printf("%d ", v[i]);
 int k = 7, m = 6; int *f = bsearch(&k, v, 9, sizeof v[0], up); int *g = bsearch(&m, v, 9, sizeof v[0], up); printf("%d %d\n", f ? (int)(f - v) : -1, g == NULL); return 0; }
