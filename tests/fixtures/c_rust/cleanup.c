#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static int work(int n) { int rc = -1; int *a = NULL; char *b = NULL; a = malloc(n * sizeof(int)); if (!a) goto out; b = malloc(8); if (!b || n > 3) goto out; for (int i = 0; i < n; i++) a[i] = i; memcpy(b, "ok", 3); rc = a[n-1] + (int)strlen(b); out: free(b); free(a); return rc; }
static void matmul(const double a[][2], const double b[][2], double c[][2], int n) { for (int i = 0; i < n; i++) for (int j = 0; j < 2; j++) { c[i][j] = 0; for (int k = 0; k < 2; k++) c[i][j] += a[i][k] * b[k][j]; } }
static int bsearch_i(const int *lo, const int *hi, int x) { const int *base = lo; while (lo < hi) { const int *mid = lo + (hi - lo) / 2; if (*mid == x) return (int)(mid - base); if (*mid < x) lo = mid + 1; else hi = mid; } return -1; }
struct pt { int x, y; }; struct box { struct pt lo, hi; };
static struct box grow(struct box b, int d) { b.lo.x -= d; b.hi.y += d; return b; }
static void shift(struct pt *p, int n) { for (; n--; p++) { p->x++; p->y = -p->y; } }
int main(void) { printf("%d %d\n", work(3), work(9)); double a[2][2] = {{1,2},{3,4}}, i2[2][2] = {{0,1},{1,0}}, c[2][2]; matmul(a, i2, c, 2); printf("%g %g %g %g\n", c[0][0], c[0][1], c[1][0], c[1][1]);
 int v[] = {1,3,5,7,9}; printf("%d %d\n", bsearch_i(v, v + 5, 7), bsearch_i(v, v + 5, 4)); struct box q = {{1,2},{3,4}}, r = grow(q, 5); printf("%d %d %d\n", r.lo.x, r.hi.y, q.lo.x); struct pt ps[3] = {{1,1},{2,2}}; shift(ps, 3); shift(&q.hi, 1); printf("%d %d %d %d\n", ps[0].x, ps[1].y, ps[2].x, q.hi.y); return 0; }
