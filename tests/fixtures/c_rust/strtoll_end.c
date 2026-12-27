#include <stdio.h>
#include <stdlib.h>
int main(void) { const char *p = "10 0x20 -3,zz"; char *end; long long sum = 0; for (;;) { long long v = strtoll(p, &end, 0); if (end == p) break; sum += v; p = end; } printf("%lld [%s]\n", sum, p); return 0; }
