#include <stdio.h>
#include <stdint.h>

static uint32_t state = 2463534242u;

static uint32_t next_random(void) {
    state ^= state << 13;
    state ^= state >> 17;
    state ^= state << 5;
    return state;
}

static void swap(int *a, int *b) {
    int t = *a;
    *a = *b;
    *b = t;
}

static void shuffle(int *v, int n) {
    for (int i = n - 1; i > 0; i--) {
        int j = (int)(next_random() % (uint32_t)(i + 1));
        swap(&v[i], &v[j]);
    }
}

static int unique_id(void) {
    static int counter = 100;
    return counter++;
}

int main(void) {
    int v[10];
    for (int i = 0; i < 10; i++) v[i] = i;
    shuffle(v, 10);
    int inversions = 0;
    for (int i = 0; i < 10; i++)
        for (int j = i + 1; j < 10; j++) inversions += v[i] > v[j];
    for (int i = 0; i < 10; i++) printf("%d ", v[i]);
    printf("| %d\n", inversions);
    unique_id();
    unique_id();
    printf("%d %u\n", unique_id(), (unsigned)(next_random() & 0xffffu));
    return 0;
}
