#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "xxhash.h"
int main(void) {
  static unsigned char b[3000]; unsigned x = 2654435761u; int i;
  for (i = 0; i < 3000; i++) { b[i] = (unsigned char)(x >> 24); x = x * 1103515245u + 12345u; }
  int n[] = {0,1,3,4,8,9,15,16,17,31,32,33,64,100,128,129,200,240,241,256,512,1000,1024,1025,2999};
  for (i = 0; i < 25; i++) {
    XXH128_hash_t h = XXH3_128bits_withSeed(b, n[i], 77);
    printf("%d %08x %016llx %016llx %016llx %016llx %016llx\n", n[i], XXH32(b, n[i], 1), (unsigned long long)XXH64(b, n[i], 5), (unsigned long long)XXH3_64bits(b, n[i]), (unsigned long long)XXH3_64bits_withSeed(b + 1, n[i], 9), (unsigned long long)h.low64, (unsigned long long)h.high64);
  }
  XXH64_state_t *s = XXH64_createState(); XXH64_reset(s, 3); for (i = 0; i < 2990; i += 13) XXH64_update(s, b + i, 13); printf("%016llx\n", (unsigned long long)XXH64_digest(s)); XXH64_freeState(s);
  XXH3_state_t *t = XXH3_createState(); XXH3_64bits_reset(t); for (i = 0; i < 2990; i += 37) XXH3_64bits_update(t, b + i, 37 < 2990 - i ? 37 : 2990 - i); printf("%016llx\n", (unsigned long long)XXH3_64bits_digest(t)); XXH3_freeState(t);
  return 0; }
