#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static int cmp(const void *a, const void *b) { return strcmp(*(const char **)a, *(const char **)b); }
int main(void) { const char *w[4] = {"pear", "fig", "apple", "kiwi"}; qsort(w, 4, sizeof(char *), cmp); for (int i = 0; i < 4; i++) printf("%s ", w[i]); printf("\n"); return 0; }
