#include <stdio.h>
int main(void) { int e; double d; const char *w; for (int i = 0; i < 3; i++) { if (i == 0) { e = 4; d = 0.5; w = "set"; } else { e += i; d *= 2; } } printf("%d %g %s\n", e, d, w); return 0; }
