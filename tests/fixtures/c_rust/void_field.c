#include <stdio.h>
struct point { int x, y; };
struct box { void *what; int n; };
static int show(struct point *p) { return p->x * 10 + p->y; }
static int use(void *w) { return show((struct point *)w); }
int main(void) { struct point p = {4, 2}; printf("%d\n", use(&p)); return 0; }
