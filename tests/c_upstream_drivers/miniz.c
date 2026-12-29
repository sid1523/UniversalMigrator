#include <stdio.h>
#include <string.h>
#include "miniz.h"
int main(void) {
  static unsigned char in[20000], out[30000], back[20000]; unsigned x = 1;
  for (int k = 0; k < 4; k++) { int n = k == 3 ? 0 : 20000;
    for (int i = 0; i < n; i++) { x = x * 1103515245u + 12345u; in[i] = k == 0 ? (unsigned char)(x >> 24) : k == 1 ? (unsigned char)("the quick brown fox "[(i * 7 + (x >> 29)) % 20]) : 0; }
    for (int lv = 0; lv <= 9; lv += 3) { mz_ulong c = 30000, b = 20000; int r = mz_compress2(out, &c, in, n, lv); int q = mz_uncompress(back, &b, out, c);
      printf("%d %d %d %lu %08lx %08lx %d %lu %d\n", k, lv, r, (unsigned long)c, (unsigned long)mz_crc32(MZ_CRC32_INIT, out, c), (unsigned long)mz_adler32(MZ_ADLER32_INIT, in, n), q, (unsigned long)b, memcmp(in, back, n)); } }
  out[40] ^= 0x55; { mz_ulong b = 20000; printf("%d %s\n", mz_uncompress(back, &b, out, 60), mz_error(MZ_DATA_ERROR)); }
  return 0; }
