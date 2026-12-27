#include <stdio.h>
#include <stdlib.h>
#include <stdbool.h>
#include <stdint.h>
typedef enum { OK, FULL, EMPTY } status;
typedef struct { uint8_t *buf; size_t cap, head, tail; bool full; } ring;
static ring *ring_new(size_t cap) { ring *r = malloc(sizeof(ring)); r->buf = calloc(cap, 1); r->cap = cap; r->head = r->tail = 0; r->full = false; return r; }
static void ring_free(ring *r) { free(r->buf); free(r); }
static status put(ring *r, uint8_t b) { if (r->full) return FULL; r->buf[r->head] = b; r->head = (r->head + 1) % r->cap; r->full = r->head == r->tail; return OK; }
static status get(ring *r, uint8_t *out) { if (r->head == r->tail && !r->full) return EMPTY; *out = r->buf[r->tail]; r->tail = (r->tail + 1) % r->cap; r->full = false; return OK; }
static const char *text(status s) { switch (s) { case OK: return "ok"; case FULL: return "full"; default: return "empty"; } }
int main(void) { ring *r = ring_new(3); uint8_t b = 0; for (int i = 0; i < 4; i++) printf("%s ", text(put(r, (uint8_t)(200 + i * 20)))); status s; while ((s = get(r, &b)) == OK) printf("%u ", b); printf("%s\n", text(s)); ring_free(r); return 0; }
