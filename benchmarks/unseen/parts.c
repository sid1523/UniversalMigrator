#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX 8

typedef struct {
    char name[16];
    int qty;
    double weight;
} Part;

static int find(const Part *parts, int n, const char *name) {
    for (int i = 0; i < n; i++) {
        if (strcmp(parts[i].name, name) == 0) return i;
    }
    return -1;
}

static int add(Part *parts, int *n, const char *name, int qty, double weight) {
    int at = find(parts, *n, name);
    if (at >= 0) {
        parts[at].qty += qty;
        return at;
    }
    if (*n == MAX) return -1;
    strcpy(parts[*n].name, name);
    parts[*n].qty = qty;
    parts[*n].weight = weight;
    return (*n)++;
}

int main(void) {
    Part parts[MAX];
    int n = 0;
    add(parts, &n, "bolt", 100, 0.02);
    add(parts, &n, "gear", 4, 1.5);
    add(parts, &n, "bolt", 50, 0.02);
    double total = 0;
    for (int i = 0; i < n; i++) {
        printf("%-6s %4d %6.2f\n", parts[i].name, parts[i].qty, parts[i].qty * parts[i].weight);
        total += parts[i].qty * parts[i].weight;
    }
    printf("total %.2f, gear at %d, nut at %d\n", total, find(parts, n, "gear"), find(parts, n, "nut"));
    return 0;
}
