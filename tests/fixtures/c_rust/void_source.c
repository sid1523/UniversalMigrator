#include <stdio.h>
typedef struct { void *data; int (*get)(void *, int); } src;
typedef struct { int a[4]; } arr;
static int get(void *d, int i) { arr *x = d; return x->a[i]; }
static int total(src *s) { int t = 0; for (int i = 0; i < 4; i++) t += s->get(s->data, i); return t; }
int main(void) { arr x = {{1, 2, 3, 4}}; src s; s.data = &x; s.get = get; printf("%d\n", total(&s)); return 0; }
