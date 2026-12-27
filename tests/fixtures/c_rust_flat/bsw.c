#include <stdio.h>
int main(void){printf("%x %llx %d %d %d\n",__builtin_bswap32(0x01020304u),__builtin_bswap64(0x0102030405060708ull),__builtin_clz(1u),__builtin_ctz(8u),__builtin_popcountll(255ull));return 0;}
