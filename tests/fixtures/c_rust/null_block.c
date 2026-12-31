#include <stdio.h>
static int len(const int *p, int n) { int s = 0; for (int i = 0; i < n; i++) s += p[i]; return s; }
int main(void) { printf("%d\n", len(NULL, 0)); return 0; }
