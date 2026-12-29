#include <stdio.h>
#include "stb_sprintf.h"
int main(void) {
  char b[512]; double v[] = {0.0, 1.0, -1.5, 3.14159265358979, 1e10, 1e-10, 123456789.123, 0.5, 2.5, 9.995, 1e22, 5e-324};
  for (int i = 0; i < 12; i++) { int n = stbsp_sprintf(b, "%f|%.0f|%.3f|%e|%.10e|%g|%.3g|%+12.4f|%-12.2f|%012.3f|%a", v[i], v[i], v[i], v[i], v[i], v[i], v[i], v[i], v[i], v[i], v[i]); printf("%d %s\n", n, b); }
  int iv[] = {0, 1, -1, 2147483647, -2147483647, 1234567};
  for (int i = 0; i < 6; i++) { int n = stbsp_sprintf(b, "%d|%5d|%-8d|%08d|%+d|%x|%X|%#x|%o|%u|%'d|%$d|%b", iv[i], iv[i], iv[i], iv[i], iv[i], iv[i], iv[i], iv[i], iv[i], iv[i], iv[i], iv[i], iv[i]); printf("%d %s\n", n, b); }
  printf("%d ", stbsp_snprintf(b, 8, "%s-%c-%%", "hello world", 'z')); printf("%s\n", b);
  printf("%d ", stbsp_sprintf(b, "%lld %llu %.3s %10s %-10s| %*d %.*f", -9223372036854775807LL, 18446744073709551615ULL, "abcdef", "r", "l", 6, 42, 2, 1.005)); printf("%s\n", b);
  return 0; }
