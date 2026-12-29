#include <stdint.h>
#include <stdio.h>

#define RB_CAP 8u

typedef struct {
    int32_t data[RB_CAP];
    uint32_t head;
    uint32_t tail;
    uint32_t count;
    uint32_t overwrites;
} RingBuf;

static void rb_init(RingBuf *rb) {
    rb->head = 0;
    rb->tail = 0;
    rb->count = 0;
    rb->overwrites = 0;
    for (uint32_t i = 0; i < RB_CAP; i++) {
        rb->data[i] = 0;
    }
}

static void rb_push(RingBuf *rb, int32_t val) {
    rb->data[rb->tail] = val;
    rb->tail = (rb->tail + 1u) % RB_CAP;
    if (rb->count == RB_CAP) {
        rb->head = (rb->head + 1u) % RB_CAP;
        rb->overwrites++;
    } else {
        rb->count++;
    }
}

static int rb_pop(RingBuf *rb, int32_t *out) {
    if (rb->count == 0) {
        return 0;
    }
    *out = rb->data[rb->head];
    rb->head = (rb->head + 1u) % RB_CAP;
    rb->count--;
    return 1;
}

int main(void) {
    RingBuf rb;
    rb_init(&rb);
    for (int32_t i = 1; i <= 11; i++) {
        rb_push(&rb, i * 10);
    }
    printf("count=%u overwrites=%u\n", rb.count, rb.overwrites);
    int32_t v = 0;
    int32_t acc = 0;
    while (rb_pop(&rb, &v)) {
        printf("%d ", v);
        acc += v;
    }
    printf("\nsum=%d empty_pop=%d\n", acc, rb_pop(&rb, &v));
    rb_push(&rb, -42);
    rb_push(&rb, 99);
    rb_pop(&rb, &v);
    printf("next=%d remain=%u\n", v, rb.count);
    return 0;
}
