#include <stdio.h>
#include <stdlib.h>
typedef struct node node;
struct node { int v; node *prev; node *next; };
typedef struct { node *head, *tail; int n; } list;
static list L;
static node *head2;
static void push_back(list *l, int v) { node *x = malloc(sizeof(node)); if (!x) { fprintf(stderr, "oom\n"); exit(1); } *x = (node){ .v = v, .prev = l->tail }; if (l->tail) l->tail->next = x; else l->head = x; l->tail = x; l->n++; }
static void unlink_node(list *l, node *x) { if (x->prev) x->prev->next = x->next; else l->head = x->next; if (x->next) x->next->prev = x->prev; else l->tail = x->prev; l->n--; free(x); }
static node *reverse(node *h) { node *r = NULL; while (h) { node *nx = h->next; h->next = r; r = h; h = nx; } return r; }
static void each(const list *l, void (*f)(int, int)) { int i = 0; for (const node *p = l->head; p; p = p->next) f(i++, p->v); }
static void show(int i, int v) { printf("%d:%d ", i, v); }
int main(void) { for (int i = 0; i < 6; i++) push_back(&L, i * i); for (node *p = L.head; p;) { node *nx = p->next; if (p->v % 2) unlink_node(&L, p); p = nx; }
 each(&L, show); each(&L, &show); printf("n=%d\n", L.n); for (node *p = L.tail; p != NULL; p = p->prev) printf("%d ", p->v); head2 = reverse(L.head); while (head2) { node *t = head2; printf("<%d", t->v); head2 = head2->next; free(t); } puts(""); return 0; }
