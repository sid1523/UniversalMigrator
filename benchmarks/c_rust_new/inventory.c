#include <stdio.h>
#include <string.h>

#define MAX_ITEMS 4

struct item {
    char name[12];
    int count;
    double price;
};

struct store {
    struct item items[MAX_ITEMS];
    int used;
};

static struct store shop;

static struct item *find(struct store *s, const char *name) {
    for (int i = 0; i < s->used; i++)
        if (strcmp(s->items[i].name, name) == 0) return &s->items[i];
    return NULL;
}

static int add(struct store *s, const char *name, int count, double price) {
    struct item *it = find(s, name);
    if (it) {
        it->count += count;
        return 1;
    }
    if (s->used == MAX_ITEMS) return 0;
    it = &s->items[s->used++];
    strncpy(it->name, name, sizeof it->name - 1);
    it->name[sizeof it->name - 1] = '\0';
    it->count = count;
    it->price = price;
    return 1;
}

int main(void) {
    add(&shop, "bolt", 10, 0.25);
    add(&shop, "nut", 20, 0.10);
    add(&shop, "bolt", 5, 0.25);
    add(&shop, "washer", 7, 0.05);
    add(&shop, "gear", 1, 12.5);
    printf("full: %d\n", add(&shop, "belt", 1, 3.0));
    double total = 0;
    for (int i = 0; i < shop.used; i++) {
        const struct item *it = &shop.items[i];
        total += it->count * it->price;
        printf("%-8s %3d %6.2f\n", it->name, it->count, it->price);
    }
    printf("total %.3f\n", total);
    return find(&shop, "belt") == NULL ? 0 : 2;
}
