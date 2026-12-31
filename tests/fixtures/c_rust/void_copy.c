#include <stdio.h>
#include <string.h>
static void put(void *dst, const void *src, size_t n) { memcpy(dst, src, n); }
int main(void) { double a[3] = {1.5, 2.5, 3.5}, b[3] = {0}; put(b, a, sizeof a); printf("%.1f %.1f %.1f\n", b[0], b[1], b[2]); return 0; }
