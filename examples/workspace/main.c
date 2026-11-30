#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
extern int64_t twice(int64_t x);
int main(void) {
    printf("%" PRId64 "\n", (int64_t)(twice(21LL)));
    return 0;
}
