#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define BUCKETS 7
struct entry { char *key; int value; struct entry *next; };
struct map { struct entry *buckets[BUCKETS]; size_t size; };
static unsigned hash(const char *s) { unsigned h = 5381; while (*s) h = h * 33 ^ (unsigned char)*s++; return h; }
static struct map *map_new(void) { struct map *m = malloc(sizeof *m); if (!m) return NULL; memset(m, 0, sizeof *m); return m; }
static struct entry *find(struct map *m, const char *k) { for (struct entry *e = m->buckets[hash(k) % BUCKETS]; e != NULL; e = e->next) if (!strcmp(e->key, k)) return e; return NULL; }
static void put(struct map *m, const char *k, int v) {
    struct entry *e = find(m, k);
    if (!e) { e = malloc(sizeof *e); e->key = strdup(k); unsigned b = hash(k) % BUCKETS; e->next = m->buckets[b]; m->buckets[b] = e; m->size++; }
    e->value = v;
}
static int erase(struct map *m, const char *k) {
    unsigned b = hash(k) % BUCKETS; struct entry *prev = NULL;
    for (struct entry *e = m->buckets[b]; e; prev = e, e = e->next) if (!strcmp(e->key, k)) { if (prev) prev->next = e->next; else m->buckets[b] = e->next; free(e->key); free(e); m->size--; return 1; }
    return 0;
}
int main(void) { struct map *m = map_new(); put(m, "a", 1); put(m, "b", 2); put(m, "a", 3); printf("%d %d %zu\n", find(m, "a")->value, find(m, "zz") == NULL, m->size); { int gone = erase(m, "a"); printf("%d %zu\n", gone, m->size); } return 0; }
