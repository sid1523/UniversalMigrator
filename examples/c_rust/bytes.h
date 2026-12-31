#ifndef BYTES_H
#define BYTES_H
#include <stdint.h>

int encode(const uint8_t *src, int count, uint8_t *dest, int capacity);
uint32_t byte_sum(const uint8_t *src, int count);

#endif
