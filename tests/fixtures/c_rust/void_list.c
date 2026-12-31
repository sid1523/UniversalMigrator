#include <stdio.h>
#include <stdlib.h>
typedef void (*show)(const void *item);
typedef struct { void *items; int count; } bag;
struct pt { int x; double w; };
static void put(const void *item) { const struct pt *p = item; printf("%d:%.2f ", p->x, p->w); }
static void each(const bag *b, show f) { const struct pt *p = b->items; for (int i = 0; i < b->count; i++) f(&p[i]); }
int main(void) { bag b; struct pt *p = malloc(3 * sizeof(struct pt)); for (int i = 0; i < 3; i++) { p[i].x = i; p[i].w = i / 4.0; } b.items = p; b.count = 3; each(&b, put); printf("\n"); free(b.items); return 0; }
