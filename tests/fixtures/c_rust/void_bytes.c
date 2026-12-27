#include <stdio.h>
#include <stdint.h>
#include <string.h>
uint32_t fnv(const void *key, size_t n) { const uint8_t *p = key; uint32_t h = 2166136261u; while (n--) { h ^= *p++; h *= 16777619u; } return h; }
int main(void) { const char *t = "void pointers"; printf("%u %u\n", fnv(t, strlen(t)), fnv("", 0)); return 0; }
