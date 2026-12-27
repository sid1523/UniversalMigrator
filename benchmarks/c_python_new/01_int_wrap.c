#include <stdint.h>
#include <stdio.h>

static uint32_t mix32(uint32_t a, uint32_t b) {
    uint32_t s = a + b;
    uint32_t d = a - b;
    uint32_t p = a * b;
    return (s ^ d) + (~p);
}

static uint64_t mix64(uint64_t a, uint64_t b) {
    uint64_t x = a + b;
    uint64_t y = a - b;
    uint64_t z = x * (y | 1ULL);
    return z ^ (-y);
}

static int compare_signed_unsigned(int32_t s, uint32_t u) {
    return (s < u) ? 1 : 0;
}

int main(void) {
    uint8_t b = 250u;
    b = (uint8_t)(b + 15u);
    int8_t sb = (int8_t)b;
    uint16_t h = 65530u;
    h = (uint16_t)(h + 20u);
    int16_t sh = (int16_t)(32760 + 20);
    uint32_t u32 = mix32(0xFFFFFFF0u, 0x00000035u);
    uint32_t neg_u = -1u;
    uint64_t u64 = mix64(0xFFFFFFFFFFFFFFF0ULL, 0x0000000000000025ULL);
    int32_t neg = -1;
    uint32_t one = 1u;
    int64_t big = (int64_t)0x123456789ABCDEF0ULL;
    printf("u8=%u i8=%d u16=%u i16=%d\n", (unsigned)b, (int)sb, (unsigned)h, (int)sh);
    printf("u32=%08X neg_u=%u\n", u32, neg_u);
    printf("u64=%llu\n", (unsigned long long)u64);
    printf("cmp=%d neg_lt_one=%d\n", compare_signed_unsigned(neg, one), neg < one);
    printf("narrow=%d big=%lld\n", (int32_t)(uint32_t)big, (long long)big);
    return 0;
}
