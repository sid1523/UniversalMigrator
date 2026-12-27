#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

typedef struct {
    int key;
    int val;
} Entry;

static int sum_entries(const Entry *items, int n) {
    int total = 0;
    for (int i = 0; i < n; i++) {
        total += items[i].key * items[i].val;
    }
    return total;
}

int main(void) {
    int n = 6;
    int *nums = (int *)malloc((size_t)n * sizeof(int));
    if (nums == NULL) return 1;
    for (int i = 0; i < n; i++) {
        nums[i] = i * i + 1;
    }
    int nsum = 0;
    for (int i = 0; i < n; i++) {
        nsum += nums[i];
    }
    free(nums);

    uint8_t *bytes = (uint8_t *)calloc(8, sizeof(uint8_t));
    if (bytes == NULL) return 2;
    for (int i = 0; i < 8; i++) {
        bytes[i] = (uint8_t)(i * 37);
    }
    unsigned bsum = 0u;
    for (int i = 0; i < 8; i++) {
        bsum += bytes[i];
    }
    free(bytes);

    Entry *table = (Entry *)calloc((size_t)4, sizeof(Entry));
    if (table == NULL) return 3;
    for (int i = 0; i < 4; i++) {
        table[i].key = i + 2;
        table[i].val = (i + 1) * 10;
    }
    int esum = sum_entries(table, 4);
    free(table);

    printf("nsum=%d bsum=%u esum=%d\n", nsum, bsum, esum);
    return 0;
}
