#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

typedef struct {
    int head;
    int tail;
    int count;
    int cap;
} RingMeta;

static void ring_push(RingMeta *m, uint8_t *buf, uint8_t byte) {
    if (m->count == m->cap) {
        m->head = (m->head + 1) % m->cap;
        m->count--;
    }
    buf[m->tail] = byte;
    m->tail = (m->tail + 1) % m->cap;
    m->count++;
}

static int ring_pop(RingMeta *m, const uint8_t *buf) {
    if (m->count == 0) return -1;
    int v = (int)buf[m->head];
    m->head = (m->head + 1) % m->cap;
    m->count--;
    return v;
}

static uint32_t fnv1a(const uint8_t *data, int n) {
    uint32_t h = 2166136261u;
    for (int i = 0; i < n; i++) {
        h ^= (uint32_t)data[i];
        h *= 16777619u;
    }
    return h;
}

int main(void) {
    int cap = 8;
    uint8_t *buf = (uint8_t *)calloc((size_t)cap, sizeof(uint8_t));
    if (buf == NULL) return 1;
    RingMeta m = {0, 0, 0, cap};
    for (int i = 0; i < 12; i++) {
        ring_push(&m, buf, (uint8_t)(i * 19 + 3));
    }
    uint32_t h = fnv1a(buf, cap);
    printf("hash=%08X count=%d\n", h, m.count);
    while (m.count > 0) {
        printf("%d ", ring_pop(&m, buf));
    }
    printf("\n");
    free(buf);
    return 0;
}
