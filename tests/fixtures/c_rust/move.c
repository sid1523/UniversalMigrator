#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef struct { int *data; int len; int cap; } Vec;
static void push(Vec *v, int x) {
    if (v->len == v->cap) {
        int nc = v->cap ? v->cap * 2 : 2;
        int *grown = realloc(v->data, nc * sizeof *grown);
        if (!grown) exit(3);
        v->data = grown; v->cap = nc;
    }
    v->data[v->len++] = x;
}
static Vec make(int n) { Vec v = {0}; for (int i = 0; i < n; i++) push(&v, i * i); return v; }
static char *join(const char *a, const char *b) {
    size_t n = strlen(a) + strlen(b) + 2;
    char *r = malloc(n);
    if (r == NULL) return NULL;
    snprintf(r, n, "%s-%s", a, b);
    return r;
}
int main(void) {
    Vec v = make(7);
    int *p = v.data;
    int s = 0;
    for (int i = 0; i < v.len; i++) s += p[i];
    printf("%d %d %d\n", s, v.len, v.cap);
    char *x = join("left", "right");
    char *y = join(x, "end");
    free(x);
    x = y;
    printf("%s %zu\n", x, strlen(x));
    x[0] = 'L';
    printf("%s\n", x);
    free(x);
    free(v.data);
    v.data = NULL;
    printf("%d\n", v.data == NULL);
    return 0;
}
