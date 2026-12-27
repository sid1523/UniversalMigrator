#include <stdio.h>
#include <string.h>
static int g[5] = {1,2,3,4,5};
static int total;
static void swap(int *a, int *b) { int t = *a; *a = *b; *b = t; }
static void addto(int *dst, const int *src, int n) { for (int i = 0; i < n; i++) dst[i] += src[i]; }
static void bump(int *p) { *p += 1; total += *p; g[0] = 100; *p += g[0]; }
static int sum(const int *v, int n) { int s = 0; while (n-- > 0) s += *v++; return s; }
int main(void) {
    int v[6] = {5,1,4,2,3,9};
    swap(&v[1], &v[4]);
    swap(v, v);
    addto(v + 1, v, 5);
    for (int i = 0; i < 6; i++) printf("%d ", v[i]);
    bump(&g[0]);
    bump(g + 2);
    printf("\n%d %d %d %d\n", g[0], g[2], total, sum(g, 5));
    char s[16] = "abcdef";
    memmove(s + 2, s, 4);
    printf("%s\n", s);
    return 0;
}
