#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef struct { char name[8]; int age; } person;
static int calls;
static int by_age(const void *a, const void *b) { const person *x = a; const person *y = b; calls++; return x->age - y->age; }
static int by_name(const void *a, const void *b) { return strcmp(((const person *)a)->name, ((const person *)b)->name); }
int main(void) { person p[3] = {{"zed", 30}, {"amy", 41}, {"bob", 25}}; qsort(p, 3, sizeof(person), by_age); for (int i = 0; i < 3; i++) printf("%s ", p[i].name);
 qsort(p + 1, 2, sizeof(person), by_name); for (int i = 0; i < 3; i++) printf("%s ", p[i].name); printf("%d\n", calls > 0); return 0; }
