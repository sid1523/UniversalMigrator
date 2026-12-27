#include <stdio.h>

static int calls;
static int histogram[8];
static unsigned long long total = 0;

static void record(int value) {
    calls++;
    histogram[value & 7]++;
    total += (unsigned)value;
}

static int busiest(void) {
    int best = 0;
    for (int i = 1; i < 8; i++)
        if (histogram[i] > histogram[best]) best = i;
    return best;
}

static void reset(void) {
    calls = 0;
    total = 0;
    for (int i = 0; i < 8; ++i) histogram[i] = 0;
}

int main(void) {
    for (int i = 0; i < 50; i++) record(i * i + 3);
    printf("%d calls, total %llu, busiest %d\n", calls, total, busiest());
    for (int i = 0; i < 8; i++) printf("%d%c", histogram[i], i == 7 ? '\n' : ' ');
    reset();
    record(9);
    printf("%d %llu %d\n", calls, total, busiest());
    return calls == 1 ? 0 : 1;
}
