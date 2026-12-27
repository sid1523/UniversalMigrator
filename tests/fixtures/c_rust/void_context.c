#include <stdio.h>
typedef int (*visit)(void *user, int v);
static int each(const int *a, int n, visit f, void *user) { for (int i = 0; i < n; i++) if (f(user, a[i])) return 1; return 0; }
struct sum { int total; int seen; };
static int add(void *user, int v) { struct sum *s = (struct sum *)user; s->total += v; s->seen++; return v < 0; }
int main(void) { int a[4] = {3, 4, -5, 6}; struct sum s = {0, 0}; int r = each(a, 4, add, &s); printf("%d %d %d\n", r, s.total, s.seen); return 0; }
