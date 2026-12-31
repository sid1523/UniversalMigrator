#include <stdint.h>
#include <stdio.h>
static uint32_t fnv1a(const char *s) {
    uint32_t h = 2166136261u;
    for (int i = 0; s[i] != '\0'; i++) {
        h ^= (uint8_t)s[i];
        h *= 16777619u;
    }
    return h;
}
int main(void) {
    printf("%u\n", fnv1a("universal"));
    return 0;
}
