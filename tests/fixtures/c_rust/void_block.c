#include <stdio.h>
#include <stdlib.h>
void *make(size_t n) { void *p = malloc(n * sizeof(int)); return p; }
int main(void) { int *a = make(5); for (int i = 0; i < 5; i++) a[i] = i * i; int s = 0; for (int i = 0; i < 5; i++) s += a[i]; free(a); printf("%d\n", s); return 0; }
