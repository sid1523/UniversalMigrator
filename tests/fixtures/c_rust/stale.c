#include <stdio.h>
#include <stdlib.h>
struct n { int v; char name[8]; struct n *next; };
struct it { int c; int h[2]; };
static struct n *mk(int v, struct n *next) { struct n *p = malloc(sizeof *p); p->v = v; p->name[0] = 'a' + v; p->name[1] = 0; p->next = next; return p; }
int main(void) {
    struct n *l = mk(1, mk(2, mk(3, NULL)));
    struct n *cur = l; char *nm = cur->name; cur = cur->next;
    printf("%s %s\n", nm, cur->name);
    struct it a[3] = {{1,{2,3}},{4,{5,6}},{7,{8,9}}};
    int i = 0; int *c = &a[i].c; int *h = a[i].h; i++; *c += 10; h++; i++;
    printf("%d %d %d\n", *c, a[0].c, *h);
    for (i = 0; i < 3; i++) { c = &a[i].c; int k = i; i = 0; *c += k; i = k; }
    printf("%d %d %d\n", a[0].c, a[1].c, a[2].c);
    int x[2] = {1,2}; int *p = x; { int x[2] = {7,8}; p[1] += x[0]; x[1]++; } printf("%d\n", x[1]);
    int *prev = calloc(5, sizeof(int)), *now = calloc(5, sizeof *now); prev[0] = 1;
    for (int r = 0; r < 4; r++) { now[0] = 1; for (int j = 1; j < 5; j++) now[j] = prev[j-1] + prev[j]; int *t = prev; prev = now; now = t; }
    for (int j = 0; j < 5; j++) printf("%d ", prev[j]);
    free(prev); free(now); puts("");
    const char *s = "one", *q = s; s = "two"; printf("%s %s\n", s, q);
    while (l) { struct n *d = l; l = l->next; free(d); }
    return 0;
}
