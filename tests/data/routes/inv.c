#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
typedef struct Node { char key[16]; int val; struct Node *next; } Node;
typedef struct { Node *b[8]; int n; } Map;
static unsigned h(const char *s) { unsigned x = 5381; while (*s) x = x * 33 ^ (unsigned char)*s++; return x; }
static int *at(Map *m, const char *k) { Node **p = &m->b[h(k) % 8]; while (*p && strcmp((*p)->key, k)) p = &(*p)->next; if (!*p) { *p = calloc(1, sizeof(Node)); strncpy((*p)->key, k, 15); m->n++; } return &(*p)->val; }
static int cmp(const void *a, const void *b) { const Node *x = *(Node *const *)a, *y = *(Node *const *)b; return x->val != y->val ? y->val - x->val : strcmp(x->key, y->key); }
int main(void) {
  Map m = {0}; const char *t = "one two three two three three Four"; char w[16]; int k = 0;
  for (const char *p = t;; p++) { if (isalpha((unsigned char)*p)) w[k++] = (char)tolower(*p); else { if (k) { w[k] = 0; ++*at(&m, w); k = 0; } if (!*p) break; } }
  Node **all = malloc(m.n * sizeof *all); int n = 0; for (int i = 0; i < 8; i++) for (Node *q = m.b[i]; q; q = q->next) all[n++] = q;
  qsort(all, n, sizeof *all, cmp); for (int i = 0; i < n; i++) printf("%-6s|%3d|%#x\n", all[i]->key, all[i]->val, h(all[i]->key));
  free(all); for (int i = 0; i < 8; i++) for (Node *q = m.b[i]; q;) { Node *nx = q->next; free(q); q = nx; }
  short s = (short)70000; unsigned char c = 300 & 0xff; long long L = 1LL << 40; printf("%d %d %lld %u %5.2f|%e|%g|%c|%%|%05d|%+d\n", s, c, L, 0u - 1, 3.14159, 12345.678, 0.0001, 'z', -42, 7);
  return n; }
